"""Vitrine do clipe animado na prévia (docs/MUSICA.md "Clipe animado"): o cartão do plano com clipe diz o que vem,
mostra o exemplo em vídeo (só com o arquivo no servidor e a flag ligada) e o popup "última chance" oferece o clipe."""
import pytest

from musica import config, rotas
from tests.musica.test_oferta_previa import MUSICA, _plano
from tests.musica.test_rotas_idiomas import RESPOSTAS, _previa
from tests.musica.test_rotas_idiomas import cliente as _cliente  # noqa: F401 (fixture base)

CLIPE = {**_plano(21, 'clipe', 0, 29.9, desconto=5), 'clipe': True}


@pytest.fixture
def cliente(_cliente, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rotas, '_planos_a_venda', lambda: [MUSICA, CLIPE])
    return _cliente


@pytest.fixture
def com_arquivo(tmp_path, monkeypatch):
    (tmp_path / 'vitrine').mkdir()
    for ext in ('mp4', 'jpg'):
        (tmp_path / 'vitrine' / f'clipe-exemplo.{ext}').write_bytes(b'x')
    monkeypatch.setattr(rotas.bp, 'static_folder', str(tmp_path))
    monkeypatch.setattr(config, 'VITRINE_CLIPE', True)


def test_planos_a_venda_marcam_o_plano_com_clipe(monkeypatch):
    import database
    planos = {'musica': {'slug': 'musica', 'nome': 'Música', 'padrao': 1, 'preco_promocional': 19.9,
                         'principais': [{'tipo': 'musica', 'recurso': 'musica'}]},
              'clipe': {'slug': 'clipe', 'nome': 'Música + Clipe animado', 'padrao': 0, 'preco_promocional': 29.9,
                        'principais': [{'tipo': 'musica', 'recurso': 'musica'}, {'tipo': 'musica', 'recurso': 'animacao'}]},
              'clipe-avulso': {'slug': 'clipe-avulso', 'nome': 'Clipe', 'padrao': 0, 'preco_promocional': 14.9,
                               'principais': [{'tipo': 'musica', 'recurso': 'animacao'}]}}
    monkeypatch.setattr(database, 'listar_planos_produto', lambda pid: [
        {'slug': 'musica', 'ativo': 1}, {'slug': 'clipe', 'ativo': 1}, {'slug': 'clipe-avulso', 'ativo': 1, 'renovacao': 1}])
    monkeypatch.setattr(database, 'get_plano_venda', lambda pid, slug=None: planos[slug])
    monkeypatch.setattr(rotas, '_pid', lambda: 30)
    lista = rotas._planos_a_venda()
    assert [(p['slug'], p['clipe']) for p in lista] == [('musica', False), ('clipe', True)]   # o avulso fica de fora


def test_previa_leva_o_exemplo_do_clipe(cliente, s, com_arquivo):
    token = _previa(s, 'pt-BR', RESPOSTAS)
    dados = cliente.get(f'/musica/api/musicas/{token}').get_json()
    assert [p['clipe'] for p in dados['planos']] == [False, True]
    assert dados['vitrine_clipe']['video'].endswith('/vitrine/clipe-exemplo.mp4')
    assert dados['vitrine_clipe']['capa'].endswith('/vitrine/clipe-exemplo.jpg')
    assert dados['oferta']['clipe'] is True   # o popup oferece o clipe


def test_sem_arquivo_ou_com_a_flag_desligada_nao_ha_video(cliente, s, com_arquivo, tmp_path, monkeypatch):
    token = _previa(s, 'pt-BR', RESPOSTAS)
    monkeypatch.setattr(config, 'VITRINE_CLIPE', False)
    assert cliente.get(f'/musica/api/musicas/{token}').get_json()['vitrine_clipe'] is None
    monkeypatch.setattr(config, 'VITRINE_CLIPE', True)
    (tmp_path / 'vitrine' / 'clipe-exemplo.mp4').unlink()
    assert cliente.get(f'/musica/api/musicas/{token}').get_json()['vitrine_clipe'] is None


def test_sem_plano_com_clipe_a_previa_nao_fala_de_vitrine(cliente, s, com_arquivo, monkeypatch):
    monkeypatch.setattr(rotas, '_planos_a_venda', lambda: [MUSICA])
    token = _previa(s, 'pt-BR', RESPOSTAS)
    assert 'vitrine_clipe' not in cliente.get(f'/musica/api/musicas/{token}').get_json()


def test_pagina_da_previa_tem_os_textos_do_clipe(cliente, s):
    token = _previa(s, 'pt-BR', RESPOSTAS)
    html = cliente.get(f'/musica/p/{token}').get_data(as_text=True)
    for chave in ('inclui_clipe', 'quero_clipe', 'vitrine_clipe', 'ultima_titulo_clipe'):
        assert f'"{chave}"' in html
    assert 'Disney' not in html and 'Pixar' not in html
