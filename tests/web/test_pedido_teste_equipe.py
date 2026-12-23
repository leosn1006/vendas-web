"""Pedido de teste da equipe: e-mail ou WhatsApp em CHECKOUT_CONTATOS_TESTE paga R$ 1,00 (Pix e cartão), com os
itens gravados no mesmo valor. Sem rede, sem banco e sem Redis. Contatos fictícios (o repositório é público)."""
import importlib
import sys
import types

import pytest

import database
import web.cielo as cielo

checkout = importlib.import_module('web.checkout')  # `web.checkout` também é o nome de uma rota no pacote

CONTATOS = 'Equipe@Exemplo.com, 61999998888'
TOKEN = '0b9f3c1e-2d4a-4f6b-8c7d-9e0f1a2b3c4d'
PLANO = {'id': 1, 'slug': 'basico'}
BUMP = {'id': 9, 'preco_promocional': 12.9}


@pytest.fixture(autouse=True)
def contatos(monkeypatch):
    monkeypatch.setenv('CHECKOUT_CONTATOS_TESTE', CONTATOS)


# ─── Quem é contato de teste ──────────────────────────────────────────────────

@pytest.mark.parametrize('corpo', [
    {'email': 'equipe@exemplo.com'},
    {'email': ' EQUIPE@exemplo.com '},
    {'email': 'equipe+teste3@exemplo.com'},
    {'email': 'cliente@gmail.com', 'whatsapp': '61999998888'},
    {'email': 'cliente@gmail.com', 'whatsapp': '(61) 99999-8888'},
    {'email': 'cliente@gmail.com', 'whatsapp': '+55 61 99999-8888'},
    {'email': 'cliente@gmail.com', 'whatsapp': '5561999998888'},
    {'email': 'cliente@gmail.com', 'whatsapp': '6199998888'},       # sem o 9º dígito
    {'email': 'cliente@gmail.com', 'ddi': '55', 'whatsapp': '556199998888'},
])
def test_reconhece_email_ou_telefone(corpo):
    assert checkout._eh_contato_de_teste(corpo) is True


@pytest.mark.parametrize('corpo', [
    {'email': 'cliente@gmail.com'},
    {'email': 'equipe@exemplo.com.br'},
    {'email': 'outra.equipe@exemplo.com'},
    {'email': 'cliente@gmail.com', 'whatsapp': '61999998887'},
    {'email': 'cliente@gmail.com', 'ddi': '1', 'whatsapp': '61999998888'},   # outro país
    {'email': '', 'whatsapp': ''},
    {},
])
def test_nao_reconhece_outros(corpo):
    assert checkout._eh_contato_de_teste(corpo) is False


def test_sem_variavel_ninguem_e_teste(monkeypatch):
    monkeypatch.delenv('CHECKOUT_CONTATOS_TESTE')
    assert checkout._eh_contato_de_teste({'email': 'equipe@exemplo.com'}) is False


def test_telefone_na_lista_com_mais_55(monkeypatch):
    monkeypatch.setenv('CHECKOUT_CONTATOS_TESTE', '+55 (61) 99999-8888')
    assert checkout._eh_contato_de_teste({'whatsapp': '61999998888'}) is True


# ─── Pix e cartão ─────────────────────────────────────────────────────────────

@pytest.fixture
def compra(monkeypatch):
    """gerar_pix/gerar_cartao com banco, Pix e Cielo simulados; devolve o que foi gravado/enviado."""
    reg = {'itens': None, 'pix': None, 'cielo': None, 'tentativa': None}
    simples = {
        'get_produto_disponivel_web': {'id': 1}, 'resolver_plano_checkout': (PLANO, 47.9),
        'get_config_cartao_produto': {'max_parcelas': 6, 'parcelas_sem_juros': 1, 'taxa_juros_mensal': 2.5,
                                      'soft_descriptor': 'LBE'},
        'listar_bumps_validos': [BUMP], 'criar_pedido_web_unificado': 77, 'get_pedido_nao_finalizado': None,
        'garantir_guid_pedido': 'g77', 'listar_itens_pedido': [], 'get_pedido_cartao_para_retry': None,
        'buscar_chave_pix_venda_web': 'chave@exemplo.com', 'atualizar_pedido_solicitacao_bb': None,
        'avancar_pedido_cartao_aguardando': None, 'atualizar_tentativa_pagamento_cartao': None,
        'confirmar_pagamento_web': False,
    }
    for nome, valor in simples.items():
        monkeypatch.setattr(database, nome, lambda *a, _v=valor, **k: _v)
    monkeypatch.setattr(database, 'criar_itens_pedido_web',
                        lambda pid, plano, valor, bumps: reg.update(itens=(valor, bumps)))
    monkeypatch.setattr(database, 'criar_tentativa_pagamento_cartao', lambda **k: reg.update(tentativa=k) or 5)
    monkeypatch.setattr(database.db, 'execute_query', lambda *a, **k: None)
    for nome in ('_gravar_navegador', '_vincular_musica', '_erro_validacao_email', '_erro_musica',
                 '_clique_meta_do_corpo'):
        monkeypatch.setattr(checkout, nome, lambda *a, **k: None)
    monkeypatch.setattr(checkout, '_phone_number_id_do_produto', lambda pid: 'PH')
    import web.oferta as oferta
    monkeypatch.setattr(oferta, 'desconto_da_oferta', lambda *a, **k: 0)
    monkeypatch.setattr(oferta, 'oferta_divergente', lambda *a, **k: None)
    monkeypatch.setattr(oferta, 'gravar_desconto_pedido', lambda *a, **k: None)
    import web.pix_estatico as pix_estatico
    monkeypatch.setattr(pix_estatico, 'gerar_payload_pix', lambda **k: reg.update(pix=k) or 'PAYLOAD')
    monkeypatch.setattr(pix_estatico, 'gerar_qrcode_base64', lambda texto: 'QR')
    import web.bandeira_bin as bandeira_bin
    monkeypatch.setattr(bandeira_bin, 'resolver_bandeira', lambda b: 'visa')
    monkeypatch.setitem(sys.modules, 'tasks', types.SimpleNamespace(
        enviar_email_entrega=types.SimpleNamespace(delay=lambda pid: None)))
    monkeypatch.setattr(cielo, 'criar_transacao',
                        lambda **k: reg.update(cielo=k) or {'Payment': {'Status': 3, 'ReturnCode': '05'}})
    monkeypatch.setattr(database, 'marcar_pedido_cartao_negado', lambda pid: None)
    return reg


CORPO = {'produto_id': 1, 'nome': 'Leo', 'bump_ids': [9]}


def test_pix_de_teste_cobra_1_real_e_grava_itens_em_1_real(compra):
    r = checkout.gerar_pix({**CORPO, 'email': 'equipe@exemplo.com'})
    assert r['valor'] == 1.00 and compra['pix']['valor'] == 1.00
    valor_item, bumps = compra['itens']
    assert valor_item == 1.00 and [b['preco_promocional'] for b in bumps] == [0]
    assert BUMP['preco_promocional'] == 12.9   # não altera o registro do banco


def test_pix_de_cliente_cobra_preco_cheio(compra):
    r = checkout.gerar_pix({**CORPO, 'email': 'cliente@gmail.com'})
    assert r['valor'] == pytest.approx(47.9 + 12.9) and compra['itens'][0] == 47.9


def test_cartao_de_teste_cobra_1_real_em_1x(compra):
    checkout.gerar_cartao({**CORPO, 'email': 'cliente@gmail.com', 'whatsapp': '+55 61 99999-8888', 'parcelas': 6,
                           'credencial': {'tipo': 'sop', 'payment_token': TOKEN, 'bin': '453211'}})
    assert compra['cielo']['valor_centavos'] == 100 and compra['cielo']['parcelas'] == 1
    assert compra['tentativa']['valor'] == 1.00 and compra['itens'][0] == 1.00


@pytest.mark.parametrize('email, valor_bump', [('equipe@exemplo.com', 0), ('cliente@gmail.com', 12.9)])
def test_nova_tentativa_de_cartao_ajusta_os_bumps_gravados(compra, monkeypatch, email, valor_bump):
    """Os itens não são regravados na nova tentativa (1006): o bump já gravado passa ao valor cobrado agora, nos
    dois sentidos (1ª tentativa com e-mail errado e 2ª de teste, ou o contrário)."""
    monkeypatch.setattr(database, 'get_pedido_cartao_para_retry',
                        lambda *a, **k: {'id': 77, 'estado_id': 1006, 'plano_id': PLANO['id'], 'desconto': 0})
    monkeypatch.setattr(database, 'atualizar_identidade_pedido', lambda *a, **k: None)
    sqls = []
    monkeypatch.setattr(database.db, 'execute_query', lambda sql, params=None, **k: sqls.append((sql, params)))
    checkout.gerar_cartao({**CORPO, 'email': email, 'pedido_id': 77,
                           'credencial': {'tipo': 'sop', 'payment_token': TOKEN, 'bin': '453211'}})
    assert compra['itens'] is None   # não regravou
    bumps = [p for s, p in sqls if "tipo = 'bump'" in s]
    assert bumps == [(valor_bump, 77, BUMP['id'])]
