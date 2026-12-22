"""A página da música enquanto o Pix não confirma (dez/2026): a tela do Pix leva para /musica/compra/<guid> depois de
8 min sem confirmação; lá a cliente vê que estamos esperando o banco (nada da música), o botão reabre o MESMO pedido
no checkout e a página confere sozinha em /status até virar a área da compra."""
import importlib

import pytest

from musica import casos_de_uso as uc
from musica import idiomas
Recusa = uc.Recusa
from tests.musica.test_casos_de_uso import _com_previa, _pagar
from tests.musica.test_rotas_idiomas import cliente  # noqa: F401  (fixture)

checkout = importlib.import_module('web.checkout')


def _aguardando(s, pedido_id=600, guid='g-600', plano_slug=None):
    musica = _com_previa(s)
    s.repositorio.pedidos[pedido_id] = {'id': pedido_id, 'guid': guid, 'email': 'patricia@exemplo.com',
                                        'estado_id': 1002, 'produto_id': musica['produto_id'],
                                        'plano_slug': plano_slug, 'dns_origem': 'site.com.br'}
    s.repositorio.vincular_pedido(musica['id'], pedido_id)
    return s.repositorio.por_id(musica['id'])


def test_pedido_esperando_o_pix_vira_aguardando(s):
    musica = _aguardando(s)
    with pytest.raises(uc.Aguardando) as e:
        uc.compra(s, 'g-600')
    assert e.value.status == 402 and e.value.pedido['id'] == 600 and e.value.musica['id'] == musica['id']


def test_outros_estados_nao_pagos_continuam_nao_encontrada(s):
    _aguardando(s)
    s.repositorio.pedidos[600]['estado_id'] = 1001
    with pytest.raises(Recusa) as e:
        uc.compra(s, 'g-600')
    assert e.value.status == 404 and not isinstance(e.value, uc.Aguardando)


def test_pagina_de_espera_sem_nada_da_musica(cliente, s):
    musica = _aguardando(s, plano_slug='videoclipe')
    r = cliente.get('/musica/compra/g-600?de=pix')
    html = r.get_data(as_text=True)
    t = idiomas.textos('pt-BR')['aguardando']
    assert r.status_code == 200 and t['h1'] in html
    assert 'pa••••••@exemplo.com' in html and 'patricia@' not in html   # pedido não pago: e-mail mascarado
    assert t['voltar_qr'] in html and t['abrir_pagamento'] not in html
    assert f"/pay/{musica['produto_id']}?pedido=600&amp;plano=videoclipe&amp;musica={musica['token']}" in html
    assert '<audio' not in html and 'letra' not in html.lower().split('<script')[0].split('</style>')[-1]
    assert '/compra/g-600/status' in html


def test_quem_chega_por_outro_caminho_ve_abrir_o_pagamento(cliente, s):
    _aguardando(s)
    html = cliente.get('/musica/compra/g-600').get_data(as_text=True)
    t = idiomas.textos('pt-BR')['aguardando']
    assert t['abrir_pagamento'] in html and t['voltar_qr'] not in html


def test_pagina_de_espera_no_idioma_da_musica(cliente, s):
    _aguardando(s)
    s.repositorio.atualizar(s.repositorio.do_pedido(600)['id'], idioma='es-MX')
    html = cliente.get('/musica/compra/g-600').get_data(as_text=True)
    assert idiomas.textos('es-MX')['aguardando']['h1'] in html


def test_status_pergunta_pelo_mesmo_caminho_da_tela_do_pix(cliente, s, monkeypatch):
    _aguardando(s)
    perguntas = []
    monkeypatch.setattr(checkout, 'verificar_pagamento',
                        lambda txid: perguntas.append(txid) or {'pago': False, 'banco_lento': True})
    assert cliente.get('/musica/compra/g-600/status').get_json() == {'pago': False, 'banco_lento': True}
    assert perguntas == ['600']


def test_status_de_pedido_pago_nao_pergunta_ao_banco(cliente, s, monkeypatch):
    musica = _com_previa(s)
    _pagar(s, musica)
    monkeypatch.setattr(checkout, 'verificar_pagamento', lambda txid: pytest.fail('não devia perguntar'))
    assert cliente.get('/musica/compra/g-500/status').get_json() == {'pago': True}


def test_status_de_pedido_desconhecido_ou_cancelado_e_404(cliente, s):
    assert cliente.get('/musica/compra/nao-existe/status').status_code == 404
    _aguardando(s)
    s.repositorio.pedidos[600]['estado_id'] = 1001
    assert cliente.get('/musica/compra/g-600/status').status_code == 404


def test_textos_da_espera_nos_dois_idiomas():
    chaves = set(idiomas.textos('pt-BR')['aguardando'])
    assert chaves == set(idiomas.textos('es-MX')['aguardando'])
    assert '{email}' in idiomas.textos('pt-BR')['aguardando']['sub']
    assert '{email}' in idiomas.textos('es-MX')['aguardando']['sub']
