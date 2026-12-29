"""Videoclipe, dez/2026: metade de quem pagou o vídeo não fazia — 29 de 35 nem tentavam (o vídeo ficava embaixo das
músicas) e 6 travavam no meio do envio. Agora: o vídeo em cima enquanto falta, "suas fotos já estão aqui" para quem
travou, e a medição do que só o celular dela vê (abriu a página, escolheu as fotos, erro no navegador)."""
import io
import os
import time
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


def _br(s, recursos=('musica', 'videoclipe')):
    return _paga(s, idioma='pt-BR', recursos=recursos, guid='g-br')


def _lembrada(s, musica, horas=2):
    """Já recebeu o lembrete normal das fotos há `horas` (a recuperação vem depois dele)."""
    s.repositorio.atualizar(musica['id'], video_lembrete_em=datetime.now() - timedelta(hours=horas))
    return s.repositorio.por_id(musica['id'])


def _fotos_antigas(s, musica, minutos=90):
    for f in (s.arquivos.pasta_video(musica['token']) / 'fotos').glob('*.jpg'):
        quando = time.time() - minutos * 60
        os.utime(f, (quando, quando))


# ------------------------------------------------------------ casos de uso

def test_fotos_guardadas_so_enquanto_o_video_nao_comecou(s):
    musica = _br(s)
    assert uc.fotos_guardadas(s, musica) == 0
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f1'), True)
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f2'), False)          # e saiu da página antes de criar o vídeo
    assert uc.fotos_guardadas(s, s.repositorio.por_id(musica['id'])) == 2
    uc.iniciar_video(s, 'g-br', 1, False)
    assert uc.fotos_guardadas(s, s.repositorio.por_id(musica['id'])) == 0
    s.repositorio.atualizar(musica['id'], video_status='erro')     # depois de um erro ela escolhe de novo
    assert uc.fotos_guardadas(s, s.repositorio.por_id(musica['id'])) == 0


def test_abriu_marca_so_a_primeira_vez(s):
    musica = _br(s)
    uc.evento_do_video(s, 'g-br', 'abriu')
    primeira = s.repositorio.por_id(musica['id'])['compra_aberta_em']
    assert primeira is not None
    uc.evento_do_video(s, 'g-br', 'abriu')
    assert s.repositorio.por_id(musica['id'])['compra_aberta_em'] == primeira


def test_evento_escolheu_vale_a_primeira_vez_e_erro_fica_o_ultimo_numa_linha(s):
    musica = _br(s)
    uc.evento_do_video(s, 'g-br', 'escolheu')
    escolheu = s.repositorio.por_id(musica['id'])['video_escolheu_em']
    uc.evento_do_video(s, 'g-br', 'escolheu')
    assert escolheu is not None and s.repositorio.por_id(musica['id'])['video_escolheu_em'] == escolheu
    uc.evento_do_video(s, 'g-br', 'erro', 'foto 2/5 · image/heic\n · The source image could not be decoded.')
    assert s.repositorio.por_id(musica['id'])['video_erro_navegador'] == \
        'foto 2/5 · image/heic · The source image could not be decoded.'
    s.repositorio.atualizar(musica['id'], video_erro_navegador='outro')
    uc.evento_do_video(s, 'g-br', 'erro', 'outro')                 # o mesmo de novo: não regrava
    uc.evento_do_video(s, 'g-br', 'erro', 'x' * 1000)
    assert s.repositorio.por_id(musica['id'])['video_erro_navegador'] == 'x' * 300


def test_evento_invalido_sem_video_ou_de_compra_que_nao_existe(s):
    musica = _br(s, recursos=('musica',))
    with pytest.raises(Recusa):
        uc.evento_do_video(s, 'g-br', 'qualquer')
    uc.evento_do_video(s, 'g-br', 'escolheu')                       # compra sem o vídeo: ignora
    assert not s.repositorio.por_id(musica['id']).get('video_escolheu_em')
    with pytest.raises(Recusa) as r:
        uc.evento_do_video(s, 'nao-existe', 'escolheu')
    assert r.value.status == 404


# ------------------------------------------------------------ área da compra

@pytest.mark.parametrize('idioma, caminho, titulo, botao', [
    ('pt-BR', '/musica/compra/g-br', 'Falta só você: o seu videoclipe', 'Escolher as fotos'),
    ('es-MX', '/mx/cancion/compra/g-mx', 'Solo faltas tú: tu videoclip', 'Elegir las fotos'),
])
def test_video_em_cima_enquanto_falta(cliente, s, idioma, caminho, titulo, botao):
    musica = _paga(s, idioma=idioma, recursos=('musica', 'videoclipe'), guid=caminho.rsplit('/', 1)[1])
    html = cliente.get(caminho).get_data(as_text=True)
    assert titulo in html and botao in html
    assert html.index('id="video-topo"') < html.index('class="player"')          # antes das músicas
    assert '<label class="botao" for="fotos">' in html                             # abre a galeria (iPhone)
    s.repositorio.atualizar(musica['id'], video_status='pronto')
    assert 'id="video-topo"' not in cliente.get(caminho).get_data(as_text=True)


def test_sem_video_na_compra_nao_tem_o_aviso(cliente, s):
    _br(s, recursos=('musica',))
    assert 'id="video-topo"' not in cliente.get('/musica/compra/g-br').get_data(as_text=True)


@pytest.mark.parametrize('idioma, caminho, guardadas, criar', [
    ('pt-BR', '/musica/compra/g-br', 'As suas 2 fotos já estão aqui.', 'Criar o vídeo com essas fotos'),
    ('es-MX', '/mx/cancion/compra/g-mx', 'Tus 2 fotos ya están aquí.', 'Crear el video con esas fotos'),
])
def test_quem_travou_no_meio_cria_com_as_fotos_guardadas(cliente, s, idioma, caminho, guardadas, criar):
    guid = caminho.rsplit('/', 1)[1]
    _paga(s, idioma=idioma, recursos=('musica', 'videoclipe'), guid=guid)
    uc.receber_foto(s, guid, io.BytesIO(b'f1'), True)
    uc.receber_foto(s, guid, io.BytesIO(b'f2'), False)
    html = cliente.get(caminho).get_data(as_text=True)
    assert guardadas in html and criar in html and 'id="video-criar-guardadas"' in html
    assert '2' in html[html.index('id="video-topo"'):html.index('class="player"')]   # "suas 2 fotos já chegaram"


def test_abriu_vem_do_navegador_e_a_equipe_nao_conta(cliente, s, monkeypatch):
    musica = _br(s)
    html = cliente.get('/musica/compra/g-br').get_data(as_text=True)
    assert not s.repositorio.por_id(musica['id']).get('compra_aberta_em')   # robô que só baixa o link não marca
    assert 'medir("video", "abriu")' in html
    monkeypatch.setattr(rotas, '_da_equipe', lambda: True)
    cliente.post('/musica/api/compra/g-br/video/evento', json={'tipo': 'abriu'})
    assert not s.repositorio.por_id(musica['id']).get('compra_aberta_em')
    monkeypatch.setattr(rotas, '_da_equipe', lambda: False)
    cliente.post('/musica/api/compra/g-br/video/evento', json={'tipo': 'abriu'})
    assert s.repositorio.por_id(musica['id'])['compra_aberta_em'] is not None



def test_rota_do_evento(cliente, s, monkeypatch):
    musica = _br(s)
    r = cliente.post('/musica/api/compra/g-br/video/evento', json={'tipo': 'erro', 'detalhe': 'envio 3/8 · Load failed'})
    assert r.status_code == 200
    assert s.repositorio.por_id(musica['id'])['video_erro_navegador'] == 'envio 3/8 · Load failed'
    assert cliente.post('/musica/api/compra/g-br/video/evento', json={'tipo': 'x'}).status_code == 400
    monkeypatch.setattr(rotas, '_origem_confiavel', lambda: False)
    assert cliente.post('/musica/api/compra/g-br/video/evento', json={'tipo': 'escolheu'}).status_code == 403


# ------------------------------------------------------------ recuperação (musica/ferramentas/recuperar_videos.py)

def test_recuperacao_sem_fotos_manda_o_email_uma_vez(s):
    musica = _br(s)
    assert s.repositorio.videos_para_recuperar(musica['liberada_em']) == []      # antes do lembrete normal: não
    _lembrada(s, musica, horas=0.5)
    assert s.repositorio.videos_para_recuperar(musica['liberada_em']) == []      # lembrete há menos de 1 h: ainda não
    _lembrada(s, musica)
    assert [m['id'] for m in s.repositorio.videos_para_recuperar(musica['liberada_em'])] == [musica['id']]
    antes = len(s.notificador.emails)
    assert uc.recuperar_video(s, musica['id']) == 'email' and len(s.notificador.emails) == antes   # só diz
    assert uc.recuperar_video(s, musica['id'], executar=True) == 'email'
    aviso = s.notificador.emails[antes]
    assert aviso['assunto'].startswith('O videoclipe de ') and 'ainda está esperando você' in aviso['assunto']
    assert '/musica/compra/g-br#video' in aviso['html'] and 'Fazer o meu vídeo' in aviso['html']
    assert uc.recuperar_video(s, musica['id'], executar=True) == 'pulada'                          # uma vez só
    assert s.repositorio.videos_para_recuperar(musica['liberada_em']) == []


def test_recuperacao_em_espanhol(s):
    musica = _paga(s, recursos=('musica', 'videoclipe'))
    antes = len(s.notificador.emails)
    assert uc.recuperar_video(s, musica['id'], executar=True) == 'email'
    aviso = s.notificador.emails[antes]
    assert 'todavía te está esperando' in aviso['assunto'] and 'Se arma con <b>TUS</b> fotos' in aviso['html']
    assert '/mx/cancion/compra/g-mx#video' in aviso['html']


def test_recuperacao_com_fotos_monta_o_video_e_avisa_quando_fica_pronto(s):
    musica = _br(s)
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f1'), True)          # travou no meio do envio
    assert uc.recuperar_video(s, musica['id'], executar=True) == 'fotos_recentes'   # pode estar escolhendo agora
    assert s.repositorio.por_id(musica['id'])['video_status'] is None
    _fotos_antigas(s, musica)
    antes = len(s.notificador.emails)
    assert uc.recuperar_video(s, musica['id']) == 'montar'
    assert s.repositorio.por_id(musica['id'])['video_status'] is None   # sem --executar não mexe
    assert uc.recuperar_video(s, musica['id'], executar=True) == 'montar'
    assert s.agenda.chamadas[-1] == ('video', musica['id']) and len(s.notificador.emails) == antes
    uc.fazer_video(s, musica['id'])
    assert s.repositorio.por_id(musica['id'])['video_status'] == 'pronto'
    assert s.notificador.emails[-1]['assunto'] == 'Seu videoclipe ficou pronto 🎬'


def test_recuperacao_pula_quem_fez_sem_video_ou_sem_cota(s, monkeypatch):
    musica = _br(s)
    monkeypatch.setattr(s.notificador, 'cota_livre', lambda: False)
    assert uc.recuperar_video(s, musica['id'], executar=True) == 'sem_cota'
    assert not s.repositorio.por_id(musica['id']).get('video_recuperacao_em')   # entra numa rodada seguinte
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f1'), True)
    _fotos_antigas(s, musica)
    assert uc.recuperar_video(s, musica['id'], executar=True) == 'sem_cota'     # montar também: o aviso de pronto
    assert s.repositorio.por_id(musica['id'])['video_status'] is None
    s.repositorio.atualizar(musica['id'], video_status='pronto')
    assert uc.recuperar_video(s, musica['id'], executar=True) == 'pulada'


def test_recuperacao_pula_compra_sem_video(s):
    musica = _br(s, recursos=('musica',))
    assert uc.recuperar_video(s, musica['id'], executar=True) == 'pulada'


def test_video_em_andamento_recusa_foto_com_409_nao_400(cliente, s):
    """A página pula a foto em 400/413 (não abriu, grande demais); "já está sendo feito" não é problema da foto."""
    _br(s)
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f1'), True)
    uc.iniciar_video(s, 'g-br', 1, False)
    r = cliente.post('/musica/api/compra/g-br/fotos', data={'foto': (io.BytesIO(b'f'), 'x.jpg'), 'primeira': '1'})
    assert r.status_code == 409 and 'já está sendo feito' in r.get_json()['erro']


def test_recuperacao_nao_atropela_quem_criou_o_video_ao_mesmo_tempo(s, monkeypatch):
    musica = _br(s)
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f1'), True)
    _fotos_antigas(s, musica)
    original = s.repositorio.comecar_video

    def ela_criou_antes(musica_id, **campos):      # entre a leitura e a troca, ela tocou em "Criar o vídeo"
        s.repositorio.musicas[musica_id]['video_status'] = 'fazendo'
        return original(musica_id, **campos)
    monkeypatch.setattr(s.repositorio, 'comecar_video', ela_criou_antes)
    chamadas = len(s.agenda.chamadas)
    assert uc.recuperar_video(s, musica['id'], executar=True) == 'pulada'
    assert len(s.agenda.chamadas) == chamadas and not s.repositorio.por_id(musica['id']).get('video_recuperacao_em')


def test_foto_que_nao_abre_e_422_para_a_pagina_pular(cliente, s, monkeypatch):
    _br(s)

    def nao_abre(origem, destino):
        raise OSError('cannot identify image file')
    monkeypatch.setattr(s.video, 'preparar_foto', nao_abre)
    r = cliente.post('/musica/api/compra/g-br/fotos', data={'foto': (io.BytesIO(b'f'), 'x.jpg'), 'primeira': '1'})
    assert r.status_code == 422 and 'Não conseguimos abrir uma das fotos' in r.get_json()['erro']


def test_duas_montagens_ao_mesmo_tempo_nao(s):
    musica = _br(s)
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f1'), True)
    s.repositorio.atualizar(musica['id'], video_status=None)
    assert s.repositorio.comecar_video(musica['id'], video_versao=1)           # outra aba começou
    with pytest.raises(Recusa) as r:
        uc.iniciar_video(s, 'g-br', 2, True)                                    # ela, na aba antiga
    assert r.value.status == 409
    s.repositorio.atualizar(musica['id'], video_status='pronto')
    uc.iniciar_video(s, 'g-br', 2, True)                                        # refazer depois de pronto continua
    assert s.repositorio.por_id(musica['id'])['video_versao'] == 2


def test_evento_com_corpo_que_nao_e_objeto(cliente, s):
    _br(s)
    assert cliente.post('/musica/api/compra/g-br/video/evento', json=[1]).status_code == 400


def test_montagem_da_recuperacao_que_falha_avisa_a_cliente(s, monkeypatch):
    musica = _br(s)
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f1'), True)
    _fotos_antigas(s, musica)
    assert uc.recuperar_video(s, musica['id'], executar=True) == 'montar'

    def falha(*a, **k):
        raise RuntimeError('ffmpeg: foto estragada')
    monkeypatch.setattr(s.video, 'montar', falha)
    antes = len(s.notificador.emails)
    uc.fazer_video(s, musica['id'])
    assert s.repositorio.por_id(musica['id'])['video_status'] == 'erro'
    assert len(s.notificador.emails) == antes + 1 and 'ainda está esperando você' in s.notificador.emails[-1]['assunto']


def test_montagem_normal_que_falha_nao_manda_o_email_da_recuperacao(s, monkeypatch):
    musica = _br(s)
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f1'), True)
    uc.iniciar_video(s, 'g-br', 1, False)                       # ela estava na página: vê o erro lá
    monkeypatch.setattr(s.video, 'montar', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('x')))
    antes = len(s.notificador.emails)
    uc.fazer_video(s, musica['id'])
    assert len(s.notificador.emails) == antes


def test_falha_de_video_feito_por_ela_depois_da_recuperacao_por_email_nao_manda_o_email_de_novo(s, monkeypatch):
    musica = _br(s)
    assert uc.recuperar_video(s, musica['id'], executar=True) == 'email'    # recuperação só por e-mail
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f1'), True)
    uc.iniciar_video(s, 'g-br', 1, False)                                     # depois ela fez na página
    monkeypatch.setattr(s.video, 'montar', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('x')))
    antes = len(s.notificador.emails)
    uc.fazer_video(s, musica['id'])
    assert len(s.notificador.emails) == antes                                 # ela está vendo o erro na página


def test_montagem_sem_fotos_vira_erro_para_ela_escolher_de_novo(s):
    musica = _br(s)
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f1'), True)
    uc.iniciar_video(s, 'g-br', 1, False)
    for f in (s.arquivos.pasta_video(musica['token']) / 'fotos').glob('*.jpg'):
        f.unlink()                                                            # recomeçou a escolha no meio
    uc.fazer_video(s, musica['id'])
    assert s.repositorio.por_id(musica['id'])['video_status'] == 'erro'      # a página recarrega e pede as fotos


def test_montagem_da_recuperacao_parada_e_retomada_que_falha_ainda_avisa(s, monkeypatch):
    musica = _br(s)
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f1'), True)
    _fotos_antigas(s, musica)
    assert uc.recuperar_video(s, musica['id'], executar=True) == 'montar'
    s.repositorio.musicas[musica['id']]['_parado'] = True       # o worker reiniciou no meio
    uc.manutencao(s)
    assert s.repositorio.por_id(musica['id'])['video_erro'] == 'retomado-recuperacao'
    monkeypatch.setattr(s.video, 'montar', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('x')))
    antes = len(s.notificador.emails)
    uc.fazer_video(s, musica['id'])
    assert len(s.notificador.emails) == antes + 1


def test_montagem_da_recuperacao_que_para_duas_vezes_avisa_ela(s):
    musica = _br(s)
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f1'), True)
    _fotos_antigas(s, musica)
    assert uc.recuperar_video(s, musica['id'], executar=True) == 'montar'
    s.repositorio.musicas[musica['id']]['_parado'] = True
    uc.manutencao(s)                                               # retoma uma vez
    antes = len(s.notificador.emails)
    uc.manutencao(s)                                               # parou de novo
    m = s.repositorio.por_id(musica['id'])
    assert m['video_status'] == 'erro' and len(s.notificador.emails) == antes + 1


def test_evento_nao_mexe_no_atualizado_em(s, monkeypatch):
    musica = _br(s)
    chamadas = []
    monkeypatch.setattr(s.repositorio, 'atualizar', lambda *a, **k: chamadas.append(k))
    uc.evento_do_video(s, 'g-br', 'abriu')
    uc.evento_do_video(s, 'g-br', 'erro', 'x')
    assert chamadas == []                                          # só marcar_medicao (SQL: atualizado_em = atualizado_em)


def test_foto_que_nao_abre_e_apagada_e_pulada(s, monkeypatch):
    musica = _br(s)
    def quebra(origem, destino):
        destino.write_bytes(b'meio')
        raise ValueError('não é imagem')
    monkeypatch.setattr(s.video, 'preparar_foto', quebra)
    with pytest.raises(Recusa) as e:
        uc.receber_foto(s, 'g-br', io.BytesIO(b'x'), True)
    assert e.value.status == 422
    assert s.arquivos.quantas_fotos(musica['token']) == 0          # o meio arquivo não fica


def test_disco_cheio_nao_vira_foto_pulada(s, monkeypatch):
    musica = _br(s)
    def cheio(origem, destino):
        destino.write_bytes(b'meio')
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr(s.video, 'preparar_foto', cheio)
    with pytest.raises(OSError):                                   # 500: o problema é nosso, não da foto
        uc.receber_foto(s, 'g-br', io.BytesIO(b'x'), True)
    assert s.arquivos.quantas_fotos(musica['token']) == 0


def test_montagem_marca_o_comeco_de_verdade(s, monkeypatch):
    musica = _br(s)
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f1'), True)
    uc.iniciar_video(s, 'g-br', 1, False)
    chamadas = []
    original = s.repositorio.atualizar
    monkeypatch.setattr(s.repositorio, 'atualizar', lambda i, **k: (chamadas.append(k), original(i, **k)))
    uc.fazer_video(s, musica['id'])
    assert 'atualizado_em' in chamadas[0]                          # a espera na fila não conta como "parada"


def test_script_deixa_para_depois_o_que_passa_do_limite_de_montagens(s, monkeypatch, capsys):
    from musica.ferramentas import recuperar_videos
    musica = _br(s)
    uc.receber_foto(s, 'g-br', io.BytesIO(b'f1'), True)
    _fotos_antigas(s, musica)
    _lembrada(s, musica)
    monkeypatch.setattr(recuperar_videos, 'servicos', lambda: s)
    recuperar_videos.main(['--desde', '2000-01-01', '--executar', '--max-montagens', '0'])
    assert 'montar_depois' in capsys.readouterr().out
    assert s.repositorio.por_id(musica['id'])['video_status'] is None      # não montou
    recuperar_videos.main(['--desde', '2000-01-01', '--executar'])
    assert s.repositorio.por_id(musica['id'])['video_status'] == 'fazendo'


def test_script_segue_quando_uma_da_erro(s, monkeypatch, capsys):
    from musica.ferramentas import recuperar_videos
    musica = _br(s)
    _lembrada(s, musica)
    monkeypatch.setattr(recuperar_videos, 'servicos', lambda: s)
    monkeypatch.setattr(uc, 'recuperar_video', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('redis')))
    assert recuperar_videos.main(['--desde', '2000-01-01', '--executar']) == 0
    assert 'falhou (RuntimeError: redis)' in capsys.readouterr().out
