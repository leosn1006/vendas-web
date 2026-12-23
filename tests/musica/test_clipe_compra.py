"""Clipe animado na área da compra (docs/MUSICA.md "Clipe animado"): até 3 fotos, cada uma no seu espaço ("Para mim":
só a dela), autorização das fotos obrigatória, uma troca de fotos grátis em 7 dias, e-mails de pronto e de lembrete
— em português e em espanhol (México)."""
import io
from datetime import datetime, timedelta

import pytest
from flask import Flask

from musica import casos_de_uso as uc
from musica import rotas
from musica.casos_de_uso import Recusa
from tests.musica.test_idiomas_pos_compra import PRODUTO, _paga


@pytest.fixture
def cliente(s, monkeypatch):
    monkeypatch.setattr(rotas, 'servicos', lambda: s)
    monkeypatch.setattr(rotas, '_produto', lambda idioma=None: {'id': PRODUTO, 'nome': 'X', 'email_nome_remetente': 'Marca'})
    monkeypatch.setattr(rotas, '_empresa', lambda: {'razao_social': 'LBE', 'cnpj': '1', 'email_suporte': 'a@b.c'})
    monkeypatch.setattr(rotas, '_origem_confiavel', lambda: True)
    app = Flask('teste')
    from musica import registrar
    registrar(app)
    return app.test_client()


def _com_clipe(s, idioma='pt-BR'):
    return _paga(s, idioma=idioma, recursos=('musica', 'animacao'), guid='g-clipe')


def _foto(s, papel='quem_recebe', primeira=True):
    return uc.receber_foto_clipe(s, 'g-clipe', papel, io.BytesIO(b'foto'), primeira)


# ------------------------------------------------------------------ fotos e início

def test_fotos_e_criar_agenda_o_clipe(s):
    musica = _com_clipe(s)
    assert _foto(s) == 1
    assert _foto(s, 'voce', primeira=False) == 2
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    m = s.repositorio.por_id(musica['id'])
    assert m['clipe_status'] == 'fazendo' and m['clipe_consentimento_em'] and m['clipe_versao'] == 1
    assert s.agenda.chamadas[-1] == ('clipe', musica['id'])


def test_primeira_foto_recomeca_a_escolha(s):
    musica = _com_clipe(s)
    _foto(s)
    _foto(s, 'mais_alguem', primeira=False)
    assert _foto(s, 'quem_recebe', primeira=True) == 1   # tentativa nova: a foto de "mais alguém" de antes saiu
    assert uc.fotos_guardadas_clipe(s, musica) == 1


def test_sem_autorizacao_ou_sem_a_foto_de_quem_recebe_nao_comeca(s):
    _com_clipe(s)
    _foto(s, 'voce')
    with pytest.raises(Recusa, match='autorização'):
        uc.iniciar_clipe(s, 'g-clipe', 1, False)
    with pytest.raises(Recusa, match='quem recebe'):
        uc.iniciar_clipe(s, 'g-clipe', 1, True)


def test_compra_sem_o_clipe_recusa(s):
    _paga(s, idioma='pt-BR', recursos=('musica',), guid='g-clipe')
    with pytest.raises(Recusa) as r:
        _foto(s)
    assert r.value.status == 403


def test_para_mim_so_aceita_a_foto_dela(s):
    musica = _com_clipe(s)
    s.repositorio.atualizar(musica['id'], respostas={**musica['respostas'], 'para_quem': 'Para mim'})
    assert uc.papeis_do_clipe(s.repositorio.por_id(musica['id'])) == ('quem_recebe',)
    with pytest.raises(Recusa):
        _foto(s, 'voce')


def test_papel_inventado_recusa(s):
    _com_clipe(s)
    with pytest.raises(Recusa):
        _foto(s, '../../etc')


def test_clipe_em_andamento_recusa_fotos_com_409(s):
    _com_clipe(s)
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    with pytest.raises(Recusa) as r:
        _foto(s)
    assert r.value.status == 409


def test_versao_2_so_se_a_musica_tiver_duas(s):
    musica = _com_clipe(s)
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 2, True)
    esperado = 2 if len(musica.get('faixas') or []) > 1 else 1
    assert s.repositorio.por_id(musica['id'])['clipe_versao'] == esperado


# ------------------------------------------------------------------ troca de fotos

def _pronto(s):
    musica = _com_clipe(s)
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    uc.fazer_clipe(s, musica['id'])
    return s.repositorio.por_id(musica['id'])


def test_troca_de_fotos_uma_vez_refaz_o_retrato(s):
    musica = _pronto(s)
    assert uc.pode_trocar_fotos_clipe(musica)
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    m = s.repositorio.por_id(musica['id'])
    assert m['clipe_status'] == 'fazendo' and m['clipe_fotos_trocadas'] == 1
    assert not (s.arquivos.pasta_clipe(musica['token']) / 'retrato.jpg').exists()   # fotos novas = retrato novo
    uc.fazer_clipe(s, musica['id'])
    m = s.repositorio.por_id(musica['id'])
    assert m['clipe_status'] == 'pronto' and not uc.pode_trocar_fotos_clipe(m)
    with pytest.raises(Recusa) as r:
        _foto(s)
    assert r.value.status == 409


def test_troca_so_ate_7_dias(s, monkeypatch):
    musica = _pronto(s)
    monkeypatch.setattr(uc, '_agora', lambda: musica['clipe_pronto_em'] + timedelta(days=8))
    assert not uc.pode_trocar_fotos_clipe(musica)


# ------------------------------------------------------------------ e-mails

def test_clipe_pronto_avisa_uma_vez(s):
    musica = _com_clipe(s)
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    antes = len(s.notificador.emails)
    uc.fazer_clipe(s, musica['id'])
    avisos = s.notificador.emails[antes:]
    assert len(avisos) == 1 and avisos[0]['assunto'] == 'Seu clipe animado ficou pronto 🎬'
    assert '/musica/compra/g-clipe#clipe' in avisos[0]['html'] and 'Ver o meu clipe' in avisos[0]['html']
    assert uc.refazer_clipe(s, musica['id'])                 # música ajustada: refaz sem avisar de novo
    uc.fazer_clipe(s, musica['id'])
    assert len(s.notificador.emails) == antes + 1


def test_clipe_pronto_em_espanhol(s):
    musica = _com_clipe(s, idioma='es-MX')
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    antes = len(s.notificador.emails)
    uc.fazer_clipe(s, musica['id'])
    aviso = s.notificador.emails[antes]
    assert aviso['assunto'] == 'Tu video animado ya quedó 🎬' and '/mx/cancion/compra/g-clipe#clipe' in aviso['html']
    assert s.montador_clipe.montados[-1]['titulo'].startswith('Para ')


def test_lembrete_das_fotos_do_clipe_uma_vez(s):
    musica = _com_clipe(s)
    s.repositorio.musicas[musica['id']]['_lembrar_clipe'] = True
    antes = len(s.notificador.emails)
    assert uc.lembrar_fotos_do_clipe(s) == 1
    assert s.notificador.emails[antes]['assunto'] == 'Seu clipe animado está esperando as suas fotos 📸'
    assert uc.lembrar_fotos_do_clipe(s) == 0


# ------------------------------------------------------------------ páginas

def test_area_da_compra_mostra_os_espacos_das_fotos(s, cliente):
    _com_clipe(s)
    html = cliente.get('/musica/compra/g-clipe').get_data(as_text=True)
    assert 'id="clipe"' in html and 'Seu clipe animado em 3D' in html
    assert 'id="clipe-quem_recebe"' in html and 'id="clipe-voce"' in html and 'id="clipe-mais_alguem"' in html
    assert 'Autorizo usar estas fotos' in html
    assert 'disney' not in html.lower() and 'pixar' not in html.lower()


def test_area_da_compra_sem_o_clipe_nao_mostra(s, cliente):
    _paga(s, idioma='pt-BR', recursos=('musica',), guid='g-clipe')
    assert 'id="clipe"' not in cliente.get('/musica/compra/g-clipe').get_data(as_text=True)


def test_rotas_das_fotos_e_do_inicio(s, cliente):
    musica = _com_clipe(s)
    r = cliente.post('/musica/api/compra/g-clipe/clipe/foto',
                     data={'foto': (io.BytesIO(b'f'), 'x.jpg'), 'papel': 'quem_recebe', 'primeira': '1'})
    assert r.status_code == 200 and r.get_json()['fotos'] == 1
    assert cliente.post('/musica/api/compra/g-clipe/clipe', json={'versao': 1}).status_code == 400   # sem autorização
    assert cliente.post('/musica/api/compra/g-clipe/clipe', json={'versao': 1, 'consentimento': True}).status_code == 200
    assert cliente.get('/musica/api/compra/g-clipe/clipe').get_json() == {'status': 'fazendo'}
    assert s.repositorio.por_id(musica['id'])['clipe_status'] == 'fazendo'


def test_clipe_pronto_na_compra_e_no_presente(s, cliente):
    musica = _pronto(s)
    compra = cliente.get('/musica/compra/g-clipe').get_data(as_text=True)
    assert f"/musica/m/{musica['token']}/clipe.mp4" in compra and 'Trocar as fotos' in compra
    presente = cliente.get(f"/musica/m/{musica['token']}").get_data(as_text=True)
    assert f"/musica/m/{musica['token']}/clipe.mp4" in presente
    assert cliente.get(f"/musica/m/{musica['token']}/clipe.mp4").status_code == 200


def test_arquivo_do_clipe_so_quando_pronto(s, cliente):
    musica = _com_clipe(s)
    assert cliente.get(f"/musica/m/{musica['token']}/clipe.mp4").status_code == 404


@pytest.mark.parametrize('idioma, botao, texto', [
    ('pt-BR', 'Fazer o meu clipe', 'SUAS</b> fotos'),
    ('es-MX', 'Hacer mi video', 'TUS</b> fotos'),
])
def test_bloco_do_clipe_no_email_de_entrega(idioma, botao, texto):
    from musica import mensagens
    html = mensagens.bloco_clipe_entrega('https://site/musica/compra/g#clipe', idioma)
    assert botao in html and texto in html and 'https://site/musica/compra/g#clipe' in html


def test_email_de_entrega_usa_o_bloco_do_clipe(s, monkeypatch):
    from musica import integracao
    monkeypatch.setattr(integracao, 'servicos', lambda: s)
    _com_clipe(s)
    html = integracao.bloco_video_da_entrega(700, 'https://site/musica/compra/g-clipe')
    assert '#clipe' in html and 'clipe animado' in html
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    assert integracao.bloco_video_da_entrega(700, 'https://site/musica/compra/g-clipe') == ''   # já está fazendo



def test_troca_que_falha_mantem_o_clipe_de_antes_e_devolve_a_troca(s, cliente):
    from musica.adaptadores.imagem_simulada import GeradorImagemSimulado
    musica = _pronto(s)
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    compra = cliente.get('/musica/compra/g-clipe').get_data(as_text=True)
    assert f"/musica/m/{musica['token']}/clipe.mp4" in compra          # durante a troca, o de antes continua
    assert cliente.get(f"/musica/m/{musica['token']}/clipe.mp4").status_code == 200
    s.imagens = [GeradorImagemSimulado(falhar_com='portrait'), GeradorImagemSimulado(falhar_com='portrait')]
    uc.fazer_clipe(s, musica['id'])
    m = s.repositorio.por_id(musica['id'])
    assert m['clipe_status'] == 'pronto' and m['clipe_erro'] and m['clipe_fotos_trocadas'] == 0
    assert cliente.get(f"/musica/m/{musica['token']}").get_data(as_text=True).count('clipe.mp4') >= 1


def test_tentar_de_novo_com_as_mesmas_fotos_reaproveita_o_retrato(s):
    from musica.adaptadores.imagem_simulada import GeradorImagemSimulado
    musica = _com_clipe(s)
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    s.montador_clipe.falhar = True
    uc.fazer_clipe(s, musica['id'])
    assert s.repositorio.por_id(musica['id'])['clipe_status'] == 'erro'
    pagas = len(s.repositorio.custos)
    s.montador_clipe.falhar = False
    uc.iniciar_clipe(s, 'g-clipe', 1, True)                        # "Tentar de novo com as mesmas fotos"
    uc.fazer_clipe(s, musica['id'])
    assert s.repositorio.por_id(musica['id'])['clipe_status'] == 'pronto'
    assert len(s.repositorio.custos) == pagas                       # nada pago de novo


def test_aviso_de_pronto_que_nao_saiu_sai_na_manutencao(s):
    musica = _com_clipe(s)
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    s.notificador.cota = False                                      # cota do Gmail cheia na hora
    uc.fazer_clipe(s, musica['id'])
    assert not s.repositorio.por_id(musica['id'])['clipe_avisado_em']
    s.notificador.cota = True
    assert uc.avisar_clipes_prontos(s) == 1
    assert uc.avisar_clipes_prontos(s) == 0


def test_foto_que_nao_abre_tem_mensagem_no_idioma(cliente, s):
    """HEIC no Chrome do computador (22/12): o erro cru do navegador ("The image could not be decoded") nunca vai
    para a tela — as frases ficam no T da página, nos dois idiomas."""
    _com_clipe(s)
    html = cliente.get('/musica/compra/g-clipe').get_data(as_text=True)
    assert '"foto_nao_abre"' in html and '"clipe_sem_internet"' in html and 'textoDoErro' in html
    from musica import idiomas
    for idioma in ('pt-BR', 'es-MX'):
        js = idiomas.textos(idioma)['compra']['js']
        assert js['foto_nao_abre'] and js['clipe_sem_internet']
