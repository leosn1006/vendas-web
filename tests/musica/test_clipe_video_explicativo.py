"""Vídeo explicativo do clipe fora do WhatsApp (28/12/2026, docs/MUSICA.md "Vídeo explicativo do clipe"): ~1/3 de
quem compra o clipe nunca manda as fotos e o texto não bastava. O vídeo de como fazer na área da compra (só no toque),
nos e-mails (capa com ▶ e link curto marcado) e nas respostas do atendimento; o da oferta no bloco de quem comprou só
a música; o erro do envio das fotos registrado; e o aviso do clipe novo depois da troca de fotos (música 13818)."""
import io
import os
from pathlib import Path

import pytest

os.environ.setdefault('OPENAI_API_KEY', 'sk-teste-nao-usada')

from musica import casos_de_uso as uc  # noqa: E402
from musica import idiomas, integracao, mensagens, rotas  # noqa: E402
from musica.casos_de_uso import Recusa  # noqa: E402
from tests.musica.test_clipe_compra import cliente  # noqa: E402,F401  (fixture)
from tests.musica.test_idiomas_pos_compra import _paga  # noqa: E402

STATIC = Path(__file__).resolve().parents[2] / 'static'


def _com_clipe(s, idioma='pt-BR'):
    return _paga(s, idioma=idioma, recursos=('musica', 'animacao'), guid='g-clipe')


def _foto(s, papel='quem_recebe', primeira=True):
    return uc.receber_foto_clipe(s, 'g-clipe', papel, io.BytesIO(b'foto'), primeira)


def _pronto(s):
    musica = _com_clipe(s)
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    uc.fazer_clipe(s, musica['id'])
    return s.repositorio.por_id(musica['id'])


# ------------------------------------------------------------ os vídeos de cada idioma

def test_videos_do_brasil_existem_com_capa_e_poster():
    for qual in ('como_fazer_clipe', 'oferta_clipe'):
        v = idiomas.video('pt-BR', qual)
        assert v['inicio'] > 0
        for caminho in (v['video'], v['capa'], v['poster']):
            assert caminho.startswith('/static/musica/')
            arquivo = STATIC / caminho.removeprefix('/static/')
            assert arquivo.exists(), caminho
            if caminho.endswith('.jpg'):
                assert arquivo.stat().st_size < 150 * 1024   # imagem de e-mail e de página: leve


def test_mexico_sem_video():
    assert idiomas.video('es-MX', 'como_fazer_clipe') is None and idiomas.video('es-MX', 'oferta_clipe') is None


@pytest.mark.parametrize('chave', ['emails.clipe_trocado_assunto', 'emails.clipe_trocado_texto',
                                   'emails.clipe_trocado_texto_sem_nome', 'emails.video_clipe_texto',
                                   'emails.video_clipe_alt', 'emails.video_clipe_link', 'compra.clipe_como_botao',
                                   'compra.oferta_video_botao'])
def test_textos_novos_nos_dois_idiomas(chave):
    def busca(idioma):
        atual = idiomas.textos(idioma)
        for parte in chave.split('.'):
            atual = atual.get(parte) if isinstance(atual, dict) else None
        return atual
    pt, es = busca('pt-BR'), busca('es-MX')
    assert pt and es and pt != es


# ------------------------------------------------------------ o link marcado

def test_link_do_video_marcado_leva_a_compra_com_o_video_aberto(s):
    musica = _com_clipe(s)
    video = uc.link_do_video_clipe(s, musica, 'https://site.com/musica/compra/g-clipe#clipe', 'site.com', 'lembrete')
    link = s.notificador.links[-1]
    assert link['marca'] == 'video-como-clipe-lembrete' and link['musica_id'] == musica['id']
    assert link['destino'] == 'https://site.com/musica/compra/g-clipe?como=1#clipe'
    assert video['endereco'].endswith(f"/m/V{link['id']}")
    assert video['capa'] == 'https://site.com/static/musica/capa-whatsapp-com-clipe.jpg'


def test_marca_fora_dos_lembretes_e_da_recompra(s):
    musica = _com_clipe(s)
    uc.link_do_video_clipe(s, musica, 'https://site.com/musica/compra/g-clipe', 'site.com', 'entrega')
    marca = s.notificador.links[-1]['marca']
    assert not marca.startswith(('email-', 'recompra-', 'sms-'))   # links_de_lembrete / links_de_recompra


def test_link_curto_que_falha_vai_o_direto(s):
    musica = _com_clipe(s)
    s.notificador.falhar_link = True
    video = uc.link_do_video_clipe(s, musica, 'https://site.com/musica/compra/g-clipe', 'site.com', 'lembrete')
    assert video == {'endereco': 'https://site.com/musica/compra/g-clipe?como=1#clipe', 'id': None,
                     'capa': 'https://site.com/static/musica/capa-whatsapp-com-clipe.jpg'}


def test_sem_video_no_idioma_ou_sem_dominio_nao_ha_link(s):
    mx = _com_clipe(s, idioma='es-MX')
    assert uc.link_do_video_clipe(s, mx, 'https://site.com/mx/cancion/compra/g-clipe', 'site.com', 'lembrete') is None
    br = {**mx, 'idioma': 'pt-BR'}
    assert uc.link_do_video_clipe(s, br, 'https://site.com/musica/compra/g-clipe', None, 'lembrete') is None
    assert not s.notificador.links


# ------------------------------------------------------------ e-mails

def test_bloco_do_video_no_email():
    html = mensagens.video_clipe({'endereco': 'https://site.com/m/V1', 'capa': 'https://site.com/static/musica/c.jpg'},
                                 'pt-BR')
    assert html.count('href="https://site.com/m/V1"') == 2                 # a capa e o link em texto
    assert '<img src="https://site.com/static/musica/c.jpg"' in html and 'alt="▶ Vídeo: como fazer' in html
    assert 'Ver o vídeo de como fazer' in html
    assert mensagens.video_clipe(None) == '' and mensagens.video_clipe({'endereco': '', 'capa': 'x'}) == ''


def test_lembrete_das_fotos_leva_o_video(s):
    musica = _com_clipe(s)
    s.repositorio.musicas[musica['id']]['_lembrar_clipe'] = True
    assert uc.lembrar_fotos_do_clipe(s) == 1
    email = s.notificador.emails[-1]
    link = s.notificador.links[-1]
    assert link['marca'] == 'video-como-clipe-lembrete'
    assert f"/m/V{link['id']}" in email['html'] and 'capa-whatsapp-com-clipe.jpg' in email['html']
    assert email['html'].index('capa-whatsapp') < email['html'].index('Fazer o meu clipe')   # o vídeo antes do botão
    assert '/musica/compra/g-clipe#clipe' in email['html']                 # o botão continua direto


def test_lembrete_que_nao_sai_apaga_o_link_do_video(s):
    musica = _com_clipe(s)
    s.repositorio.musicas[musica['id']]['_lembrar_clipe'] = True
    s.notificador.falhar_email = True
    assert uc.lembrar_fotos_do_clipe(s) == 0
    assert not s.notificador.links
    assert not s.repositorio.por_id(musica['id']).get('clipe_lembrete_em')


def test_lembrete_no_mexico_sem_video(s):
    musica = _com_clipe(s, idioma='es-MX')
    s.repositorio.musicas[musica['id']]['_lembrar_clipe'] = True
    assert uc.lembrar_fotos_do_clipe(s) == 1
    email = s.notificador.emails[-1]
    assert email['assunto'] == 'Tu video animado está esperando tus fotos 📸'
    assert '<img' not in email['html'] and not s.notificador.links


def test_email_de_entrega_leva_o_video(s, monkeypatch):
    monkeypatch.setattr(integracao, 'servicos', lambda: s)
    _com_clipe(s)
    html = integracao.bloco_video_da_entrega(700, 'https://site.com/musica/compra/g-clipe')
    assert s.notificador.links[-1]['marca'] == 'video-como-clipe-entrega'
    assert s.notificador.links[-1]['destino'] == 'https://site.com/musica/compra/g-clipe?como=1#clipe'
    assert 'https://site.com/static/musica/capa-whatsapp-com-clipe.jpg' in html
    assert 'https://site.com/musica/compra/g-clipe#clipe' in html


def test_email_de_entrega_no_mexico_sem_video(s, monkeypatch):
    monkeypatch.setattr(integracao, 'servicos', lambda: s)
    _com_clipe(s, idioma='es-MX')
    html = integracao.bloco_video_da_entrega(700, 'https://site.com/mx/cancion/compra/g-clipe', 'es-MX')
    assert 'Hacer mi video' in html and '<img' not in html and not s.notificador.links


# ------------------------------------------------------------ atendimento

def test_respostas_do_atendimento_levam_o_video(s, monkeypatch):
    from tests.musica.test_atendimento_ficha import _comprada, _decide
    s.repositorio.produtos_musica = {rotas_produto()}
    monkeypatch.setattr(integracao, 'servicos', lambda: s)
    monkeypatch.setenv('APP_BASE_URL', 'https://lsnlivros.com.br')
    _comprada(s, recursos=('musica', 'animacao'))
    decisao, html = _decide(s, 'clipe_fotos')
    assert decisao.resposta_tipo == 'musica_clipe_fotos'
    link = s.notificador.links[-1]
    assert link['marca'] == 'video-como-clipe-atend-fotos' and link['destino'].endswith('/compra/g-500?como=1#clipe')
    assert f"/m/V{link['id']}" in html and 'capa-whatsapp-com-clipe.jpg' in html


def test_resposta_da_troca_leva_o_video(s, monkeypatch):
    from datetime import datetime
    from tests.musica.test_atendimento_ficha import _comprada, _decide
    s.repositorio.produtos_musica = {rotas_produto()}
    monkeypatch.setattr(integracao, 'servicos', lambda: s)
    monkeypatch.setenv('APP_BASE_URL', 'https://lsnlivros.com.br')
    _comprada(s, recursos=('musica', 'animacao'), clipe_status='pronto', clipe_pronto_em=datetime.now())
    decisao, html = _decide(s, 'clipe_problema')
    assert decisao.resposta_tipo == 'musica_clipe_trocar'
    assert s.notificador.links[-1]['marca'] == 'video-como-clipe-atend-trocar'
    assert 'capa-whatsapp-com-clipe.jpg' in html and 'Trocar as fotos' in html


def test_video_do_atendimento_que_falha_nao_derruba_a_resposta(s, monkeypatch):
    def quebra():
        raise RuntimeError('banco fora')
    monkeypatch.setattr(integracao, 'servicos', quebra)
    assert integracao.video_clipe_atendimento(1, 'https://site.com/musica/compra/g', 'site.com', 'atend-fotos') == ''


def rotas_produto():
    from tests.musica.test_casos_de_uso import PRODUTO
    return PRODUTO


# ------------------------------------------------------------ área da compra

def test_area_da_compra_tem_o_botao_e_nao_baixa_o_video(s, cliente):  # noqa: F811
    _com_clipe(s)
    html = cliente.get('/musica/compra/g-clipe').get_data(as_text=True)
    assert 'id="clipe-como"' in html and 'Veja como fazer' in html
    assert 'data-video="/static/musica/whatsapp-com-clipe.mp4#t=32"' in html
    assert 'data-poster="/static/musica/poster-whatsapp-com-clipe.jpg"' in html
    assert '<video' not in html.split('id="clipe-como"', 1)[1].split('</div>', 1)[0]   # o player nasce no toque
    assert 'abrirVideo(como, false)' not in html                                       # sem ?como=1
    form = html[html.index('id="clipe-form"'):]
    assert form.index('id="clipe-como"') < form.index('clipe-espaco-quem_recebe')       # perto das fotos


def test_link_do_email_abre_o_video_na_tela(s, cliente):  # noqa: F811
    _com_clipe(s)
    html = cliente.get('/musica/compra/g-clipe?como=1').get_data(as_text=True)
    assert 'abrirVideo(como, false)' in html


def test_na_troca_o_botao_esta_no_formulario_da_troca(s, cliente):  # noqa: F811
    _pronto(s)
    html = cliente.get('/musica/compra/g-clipe?como=1').get_data(as_text=True)
    assert 'id="clipe-trocar"' in html and 'id="clipe-como"' in html
    assert 'trocar.click()' in html


def test_area_da_compra_no_mexico_sem_o_botao(s, cliente):  # noqa: F811
    _com_clipe(s, idioma='es-MX')
    html = cliente.get('/mx/cancion/compra/g-clipe').get_data(as_text=True)
    assert 'id="clipe-form"' in html and 'id="clipe-como"' not in html and 'whatsapp-com-clipe' not in html


def test_oferta_do_clipe_com_o_video_da_oferta(s, cliente, monkeypatch):  # noqa: F811
    _paga(s, idioma='pt-BR', recursos=('musica',), guid='g-so')
    monkeypatch.setattr(rotas, '_oferta_clipe',
                        lambda musica, recursos: {'preco': 'R$ 19,90', 'valor': 19.9, 'link': '/pay/1?x'})
    html = cliente.get('/musica/compra/g-so').get_data(as_text=True)
    bloco = html[html.index('id="clipe-oferta"'):]
    assert bloco.index('id="oferta-video"') < bloco.index('Quero o clipe por R$ 19,90')
    assert 'data-video="/static/musica/whatsapp-oferta-clipe.mp4#t=32"' in html and 'data-alvo="oferta"' in html
    assert 'Veja como fica o clipe' in html and 'id="clipe-como"' not in html


def test_oferta_em_outro_preco_sem_o_video_que_fala_19_90(s, cliente, monkeypatch):  # noqa: F811
    # 31/12/2026: o avulso voltou a R$ 14,90 — o botão fica (com o preço do plano), o vídeo que fala R$ 19,90 sai
    _paga(s, idioma='pt-BR', recursos=('musica',), guid='g-so')
    monkeypatch.setattr(rotas, '_oferta_clipe',
                        lambda musica, recursos: {'preco': 'R$ 14,90', 'valor': 14.9, 'link': '/pay/1?x'})
    html = cliente.get('/musica/compra/g-so').get_data(as_text=True)
    assert 'Quero o clipe por R$ 14,90' in html
    assert 'oferta-video' not in html and 'whatsapp-oferta-clipe' not in html


def test_sem_oferta_sem_o_video_da_oferta(s, cliente, monkeypatch):  # noqa: F811
    _paga(s, idioma='pt-BR', recursos=('musica',), guid='g-so')
    monkeypatch.setattr(rotas, '_oferta_clipe', lambda musica, recursos: None)
    assert 'oferta-video' not in cliente.get('/musica/compra/g-so').get_data(as_text=True)


# ------------------------------------------------------------ registro do que só o celular dela vê

def test_eventos_do_clipe(s):
    musica = _com_clipe(s)
    uc.evento_do_video(s, 'g-clipe', 'como', alvo='clipe')
    uc.evento_do_video(s, 'g-clipe', 'escolheu', alvo='clipe')
    m = s.repositorio.por_id(musica['id'])
    como, escolheu = m['clipe_como_em'], m['clipe_escolheu_em']
    assert como and escolheu
    uc.evento_do_video(s, 'g-clipe', 'como', alvo='clipe')                 # a 1ª vez fica
    assert s.repositorio.por_id(musica['id'])['clipe_como_em'] == como
    uc.evento_do_video(s, 'g-clipe', 'erro', 'envio quem_recebe 1/1 · servidor 413\n · image/heic · 4100 KB',
                       alvo='clipe')
    m = s.repositorio.por_id(musica['id'])
    assert m['clipe_erro_navegador'] == 'envio quem_recebe 1/1 · servidor 413 · image/heic · 4100 KB'
    assert not m.get('video_erro_navegador')                               # o do videoclipe não muda


def test_evento_do_clipe_em_compra_sem_clipe_e_ignorado(s):
    musica = _paga(s, idioma='pt-BR', recursos=('musica',), guid='g-so')
    uc.evento_do_video(s, 'g-so', 'erro', 'x', alvo='clipe')
    uc.evento_do_video(s, 'g-so', 'como', alvo='oferta')
    m = s.repositorio.por_id(musica['id'])
    assert not m.get('clipe_erro_navegador') and m['oferta_video_em']


def test_oferta_so_para_quem_nao_tem_clipe(s):
    musica = _com_clipe(s)
    uc.evento_do_video(s, 'g-clipe', 'como', alvo='oferta')
    assert not s.repositorio.por_id(musica['id']).get('oferta_video_em')


def test_abriu_vale_para_qualquer_compra(s):
    musica = _com_clipe(s)
    uc.evento_do_video(s, 'g-clipe', 'abriu')
    assert s.repositorio.por_id(musica['id'])['compra_aberta_em']


@pytest.mark.parametrize('alvo, tipo', [('clipe', 'inventado'), ('oferta', 'erro'), ('outro', 'abriu'),
                                        ('video', 'como')])
def test_evento_ou_alvo_invalido(s, alvo, tipo):
    _com_clipe(s)
    with pytest.raises(Recusa):
        uc.evento_do_video(s, 'g-clipe', tipo, alvo=alvo)


def test_rota_do_evento_com_alvo(s, cliente, monkeypatch):  # noqa: F811
    musica = _com_clipe(s)
    r = cliente.post('/musica/api/compra/g-clipe/video/evento', json={'alvo': 'clipe', 'tipo': 'erro',
                                                                      'detalhe': 'faltou marcar a autorização'})
    assert r.status_code == 200
    assert s.repositorio.por_id(musica['id'])['clipe_erro_navegador'] == 'faltou marcar a autorização'
    monkeypatch.setattr(rotas, '_da_equipe', lambda: True)
    cliente.post('/musica/api/compra/g-clipe/video/evento', json={'alvo': 'clipe', 'tipo': 'como'})
    assert not s.repositorio.por_id(musica['id']).get('clipe_como_em')       # a equipe não conta


def test_pagina_registra_os_erros_do_clipe(s, cliente):  # noqa: F811
    _com_clipe(s)
    html = cliente.get('/musica/compra/g-clipe').get_data(as_text=True)
    assert 'medir("clipe", "escolheu")' in html and 'erroMedido(etapa, x, foto)' in html
    assert 'faltou marcar a autorização' in html and 'não abre neste aparelho' in html
    assert 'x.status === 413 ? T.foto_grande' in html                       # o 413 do nginx vem sem a nossa mensagem


def test_foto_que_nao_abre_vai_ao_log_com_o_motivo(s, caplog):
    _com_clipe(s)

    def quebra(origem, destino):
        raise ValueError('cannot identify image file')
    s.montador_clipe.preparar_foto = quebra
    with pytest.raises(Recusa):
        _foto(s)
    assert 'ValueError: cannot identify image file' in caplog.text


# ------------------------------------------------------------ aviso depois da troca de fotos (música 13818)

def test_troca_de_fotos_avisa_o_clipe_novo_uma_vez(s):
    musica = _pronto(s)
    antes = len(s.notificador.emails)
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    uc.fazer_clipe(s, musica['id'])
    avisos = s.notificador.emails[antes:]
    assert len(avisos) == 1 and avisos[0]['assunto'] == 'Seu clipe novo ficou pronto 🎬'
    assert 'fotos novas que você escolheu' in avisos[0]['html'] and '/musica/compra/g-clipe#clipe' in avisos[0]['html']
    m = s.repositorio.por_id(musica['id'])
    assert m['clipe_troca_avisada_em'] and m['clipe_pronto_em'] == musica['clipe_pronto_em']   # o prazo não muda
    assert uc.refazer_clipe(s, musica['id'])                               # música ajustada depois: sem aviso
    uc.fazer_clipe(s, musica['id'])
    assert len(s.notificador.emails) == antes + 1


def test_troca_em_espanhol(s):
    musica = _com_clipe(s, idioma='es-MX')
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    uc.fazer_clipe(s, musica['id'])
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    uc.fazer_clipe(s, musica['id'])
    assert s.notificador.emails[-1]['assunto'] == 'Tu nuevo video animado ya quedó 🎬'


def test_musica_ajustada_sem_troca_nao_avisa(s):
    musica = _pronto(s)
    antes = len(s.notificador.emails)
    assert uc.refazer_clipe(s, musica['id'])
    uc.fazer_clipe(s, musica['id'])
    assert len(s.notificador.emails) == antes


def test_aviso_da_troca_que_nao_saiu_sai_na_manutencao(s):
    musica = _pronto(s)
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    s.notificador.cota = False
    uc.fazer_clipe(s, musica['id'])
    assert not s.repositorio.por_id(musica['id']).get('clipe_troca_avisada_em')
    s.notificador.cota = True
    antes = len(s.notificador.emails)
    assert uc.avisar_clipes_prontos(s) == 1
    assert s.notificador.emails[antes]['assunto'] == 'Seu clipe novo ficou pronto 🎬'
    assert uc.avisar_clipes_prontos(s) == 0


def test_troca_que_falha_nao_avisa(s):
    from musica.adaptadores.imagem_simulada import GeradorImagemSimulado
    musica = _pronto(s)
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    s.imagens = [GeradorImagemSimulado(falhar_com='portrait'), GeradorImagemSimulado(falhar_com='portrait')]
    antes = len(s.notificador.emails)
    uc.fazer_clipe(s, musica['id'])
    assert len(s.notificador.emails) == antes and uc.avisar_clipes_prontos(s) == 0


# ------------------------------------------------------------ achados da revisão

def test_reenvio_da_entrega_reaproveita_o_link(s, monkeypatch):
    monkeypatch.setattr(integracao, 'servicos', lambda: s)
    _com_clipe(s)
    for _ in range(3):   # 1º envio + 2 reenvios pela Estante
        integracao.bloco_video_da_entrega(700, 'https://site.com/musica/compra/g-clipe')
    assert [l['marca'] for l in s.notificador.links] == ['video-como-clipe-entrega']


def test_musica_ajustada_depois_de_uma_troca_antiga_nao_avisa_troca(s):
    musica = _pronto(s)
    # trocou antes do deploy (sem a marca do aviso) e agora a música foi ajustada: o clipe é refeito pelo retrato
    s.repositorio.atualizar(musica['id'], clipe_fotos_trocadas=1, clipe_troca_avisada_em=None)
    antes = len(s.notificador.emails)
    assert uc.refazer_clipe(s, musica['id'])
    uc.fazer_clipe(s, musica['id'])
    assert len(s.notificador.emails) == antes
    assert s.repositorio.por_id(musica['id'])['clipe_troca_avisada_em']    # fechado: a manutenção não manda depois
    assert uc.avisar_clipes_prontos(s) == 0


def test_pronto_que_nao_saiu_e_depois_a_troca_manda_um_email_so(s):
    musica = _com_clipe(s)
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    s.notificador.cota = False
    uc.fazer_clipe(s, musica['id'])                                        # o "pronto" não saiu (cota)
    s.notificador.cota = True
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)                                # e ela trocou as fotos
    antes = len(s.notificador.emails)
    uc.fazer_clipe(s, musica['id'])
    assert [e['assunto'] for e in s.notificador.emails[antes:]] == ['Seu clipe animado ficou pronto 🎬']
    assert uc.avisar_clipes_prontos(s) == 0


def test_fotos_que_sobraram_sem_comecar_a_troca_nao_avisam_troca(s):
    musica = _pronto(s)
    _foto(s)                                   # mandou as fotos da troca, mas a internet caiu antes de "Criar"
    antes = len(s.notificador.emails)
    assert uc.refazer_clipe(s, musica['id'])   # depois, a música ajustada refaz o clipe pelo retrato
    uc.fazer_clipe(s, musica['id'])
    assert len(s.notificador.emails) == antes and uc.avisar_clipes_prontos(s) == 0


def test_aviso_da_troca_antigo_nao_volta(s):
    from datetime import datetime, timedelta
    musica = _pronto(s)
    _foto(s)
    uc.iniciar_clipe(s, 'g-clipe', 1, True)
    s.notificador.cota = False
    uc.fazer_clipe(s, musica['id'])            # o aviso da troca não saiu
    s.notificador.cota = True
    s.repositorio.atualizar(musica['id'], clipe_consentimento_em=datetime.now() - timedelta(days=3))
    assert uc.avisar_clipes_prontos(s) == 0    # passou da janela de 2 dias da troca: não manda mais
