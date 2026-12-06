"""Videoclipe (02/12/2026): ~1 em cada 10 compradores escrevia "paguei e só veio o áudio". O e-mail de entrega diz que
o vídeo é montado com as fotos DELA (botão "Fazer o meu vídeo"), sai um aviso quando fica pronto e um lembrete se ela
não fez em 24 h — em português e em espanhol (México)."""
import io
from datetime import datetime, timedelta

import pytest

from musica import casos_de_uso as uc
from musica import mensagens
from tests.musica.test_casos_de_uso import _com_previa, _pagar
from tests.musica.test_idiomas_pos_compra import _paga as _paga_idioma


@pytest.mark.parametrize('idioma, botao, texto', [
    ('pt-BR', 'Fazer o meu vídeo', 'SUAS</b> fotos'),
    ('es-MX', 'Hacer mi video', 'TUS</b> fotos'),
])
def test_bloco_do_video_no_email_de_entrega(idioma, botao, texto):
    html = mensagens.bloco_video_entrega('https://site/musica/compra/g#video', 20, idioma)
    assert botao in html and texto in html and 'https://site/musica/compra/g#video' in html and '20' in html


def _com_video_pronto(s):
    musica = _com_previa(s)
    _pagar(s, musica, recursos=('musica', 'videoclipe'))
    uc.receber_foto(s, 'g-500', io.BytesIO(b'f1'), True)
    uc.iniciar_video(s, 'g-500', 1, False)
    return musica


def test_video_pronto_avisa_quem_comprou_uma_vez_so(s):
    musica = _com_video_pronto(s)
    antes = len(s.notificador.emails)
    uc.fazer_video(s, musica['id'])
    avisos = s.notificador.emails[antes:]
    assert len(avisos) == 1 and avisos[0]['assunto'] == 'Seu videoclipe ficou pronto 🎬'
    assert avisos[0]['destino'] == 'patricia@exemplo.com' and '/musica/compra/g-500#video' in avisos[0]['html']
    s.repositorio.atualizar(musica['id'], video_status='fazendo')   # refez o vídeo (trocou as fotos)
    uc.fazer_video(s, musica['id'])
    assert len(s.notificador.emails) == antes + 1                     # não avisa de novo


def test_video_pronto_em_espanhol(s):
    musica = _paga_idioma(s)
    uc.receber_foto(s, 'g-mx', io.BytesIO(b'f1'), True)
    uc.iniciar_video(s, 'g-mx', 1, False)
    antes = len(s.notificador.emails)
    uc.fazer_video(s, musica['id'])
    aviso = s.notificador.emails[antes]
    assert aviso['assunto'] == 'Tu videoclip ya quedó 🎬' and '/mx/cancion/compra/g-mx#video' in aviso['html']
    assert 'Ver mi video' in aviso['html']


def test_lembrete_das_fotos_depois_de_2h_uma_vez_a_qualquer_hora(s, monkeypatch):
    musica = _com_previa(s)
    _pagar(s, musica, recursos=('musica', 'videoclipe'))
    monkeypatch.setattr(uc, '_agora', lambda: datetime(2026, 12, 2, 3, 0))   # madrugada: também sai
    s.repositorio.atualizar(musica['id'], liberada_em=datetime.now() - timedelta(hours=1, minutes=50))
    assert uc.lembrar_fotos_do_video(s) == 0                          # ainda não deu 2 h
    s.repositorio.atualizar(musica['id'], liberada_em=datetime.now() - timedelta(hours=2, minutes=5))
    antes = len(s.notificador.emails)
    assert uc.lembrar_fotos_do_video(s) == 1
    aviso = s.notificador.emails[antes]
    assert aviso['assunto'] == 'Seu videoclipe está esperando as suas fotos 📸' and 'Fazer o meu vídeo' in aviso['html']
    assert uc.lembrar_fotos_do_video(s) == 0                          # uma vez só


def test_lembrete_das_fotos_nao_vai_para_quem_ja_fez_ou_nao_comprou_video(s, monkeypatch):
    monkeypatch.setattr(uc, '_agora', lambda: datetime(2026, 12, 2, 10, 0))
    feito = _com_video_pronto(s)
    uc.fazer_video(s, feito['id'])
    s.repositorio.atualizar(feito['id'], liberada_em=datetime.now() - timedelta(hours=30))
    so_musica = _com_previa(s)
    _pagar(s, so_musica, pedido_id=501, guid='g-501')
    s.repositorio.atualizar(so_musica['id'], liberada_em=datetime.now() - timedelta(hours=30))
    assert uc.lembrar_fotos_do_video(s) == 0


def test_lembrete_das_fotos_em_espanhol(s, monkeypatch):
    musica = _paga_idioma(s)
    s.repositorio.atualizar(musica['id'], liberada_em=datetime.now() - timedelta(hours=26))
    antes = len(s.notificador.emails)
    assert uc.lembrar_fotos_do_video(s) == 1
    aviso = s.notificador.emails[antes]
    assert aviso['assunto'] == 'Tu videoclip está esperando tus fotos 📸' and 'Elige hasta 20 fotos' in aviso['html']


from tests.musica.test_idiomas_pos_compra import cliente  # noqa: E402,F401  (fixture da área da compra)


def test_area_da_compra_mostra_o_video_logo_depois_da_musica_com_o_falta_so_voce(cliente, s):
    _paga_idioma(s)
    html = cliente.get('/mx/cancion/compra/g-mx').get_data(as_text=True)
    assert 'Solo faltas tú' in html and 'TUS fotos' in html
    assert html.index('id="video"') < html.index('id="presente"')   # o vídeo vem antes da entrega e do QR
    musica = _paga_idioma(s, idioma='pt-BR', guid='g-br')
    html = cliente.get('/musica/compra/g-br').get_data(as_text=True)
    assert 'Falta só você' in html and 'SUAS fotos' in html
    s.repositorio.atualizar(musica['id'], video_status='pronto')
    assert 'Falta só você' not in cliente.get('/musica/compra/g-br').get_data(as_text=True)


def test_lembrete_das_fotos_so_ate_7_dias_e_so_pedido_pago(s, monkeypatch):
    monkeypatch.setattr(uc, '_agora', lambda: datetime(2026, 12, 2, 10, 0))
    velha = _com_previa(s)
    _pagar(s, velha, recursos=('musica', 'videoclipe'))
    s.repositorio.atualizar(velha['id'], liberada_em=datetime.now() - timedelta(days=8))
    assert uc.lembrar_fotos_do_video(s) == 0


def test_refazer_pelo_admin_nao_manda_video_pronto(s):
    from tests.musica.test_refazer import _gerar
    musica = _com_video_pronto(s)
    uc.fazer_video(s, musica['id'])
    s.repositorio.atualizar(musica['id'], video_avisado_em=None)          # vídeo de antes da migration 112
    rascunho = _gerar(s, uc.criar_rascunho(s, musica['id'], {}))
    assert uc.usar_rascunho(s, rascunho['id'], avisar=False)['video'] is True
    antes = len(s.notificador.emails)
    uc.fazer_video(s, musica['id'])
    assert len(s.notificador.emails) == antes                              # o admin escolheu não avisar


def test_aviso_do_video_espera_a_cota_e_nao_se_perde(s, monkeypatch):
    monkeypatch.setattr(uc, '_agora', lambda: datetime(2026, 12, 2, 10, 0))
    musica = _com_previa(s)
    _pagar(s, musica, recursos=('musica', 'videoclipe'))
    s.repositorio.atualizar(musica['id'], liberada_em=datetime.now() - timedelta(hours=25))
    s.notificador.cota = False
    assert uc.lembrar_fotos_do_video(s) == 0
    assert s.repositorio.por_id(musica['id'])['video_lembrete_em'] is None      # não marcou: sai depois
    s.notificador.cota = True
    assert uc.lembrar_fotos_do_video(s) == 1


def test_lembrete_das_fotos_espera_o_email_da_compra(s, monkeypatch):
    """Com a cota do Gmail estourada, a entrega pode atrasar: o "falta suas fotos" não chega antes dela."""
    musica = _com_previa(s)
    _pagar(s, musica, recursos=('musica', 'videoclipe'))
    s.repositorio.atualizar(musica['id'], liberada_em=datetime.now() - timedelta(hours=3))
    s.repositorio.pedidos[500]['data_envio_ebook'] = None
    assert uc.lembrar_fotos_do_video(s) == 0
    s.repositorio.pedidos[500]['data_envio_ebook'] = datetime.now()
    assert uc.lembrar_fotos_do_video(s) == 1
