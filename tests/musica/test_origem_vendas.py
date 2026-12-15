"""De onde veio a compra da Música (docs/MUSICA.md): cada lembrete sai com um link curto marcado; a venda é do último
lembrete clicado antes de pagar; sem clique, "recebeu e pagou sem clicar" ou "site (fluxo normal)"."""
from datetime import datetime, timedelta

import pytest

from musica import casos_de_uso as uc
from musica.dominio import regras

PAGOU = datetime(2026, 12, 7, 15, 0)


def _link(marca, enviado, clique=None, ultimo=None, cliques=None, email='a@b.com', partes=None, id_=None):
    if cliques is None:
        cliques = int(bool(clique))
    return {'id': id_ or hash((marca, enviado)), 'marca': marca, 'criado_em': enviado, 'primeiro_clique_em': clique,
            'ultimo_clique_em': ultimo or clique, 'cliques_humanos': cliques, 'email': email, 'sms_partes': partes}


# --------------------------------------------------------------- regra

def test_pagou_antes_de_qualquer_lembrete_e_site():
    link = _link('email-previa-1', PAGOU + timedelta(minutes=5))
    assert regras.origem_da_venda(PAGOU, [link])['grupo'] == 'site'
    assert regras.origem_da_venda(PAGOU, [])['grupo'] == 'site'


def test_recebeu_e_nao_clicou():
    assert regras.origem_da_venda(PAGOU, [_link('sms-previa-1', PAGOU - timedelta(hours=2))])['grupo'] == 'sem_clique'


def test_ultimo_clique_vence_entre_canais():
    sms = _link('sms-previa-1', PAGOU - timedelta(hours=3), clique=PAGOU - timedelta(hours=2))
    email = _link('email-previa-2', PAGOU - timedelta(hours=1), clique=PAGOU - timedelta(minutes=20))
    origem = regras.origem_da_venda(PAGOU, [sms, email])
    assert origem['grupo'] == 'lembrete' and origem['link'] is email and origem['voltas'] == 2


def test_clique_depois_de_pagar_nao_conta_mas_o_primeiro_vale():
    so_depois = _link('sms-checkout-1', PAGOU - timedelta(hours=1), clique=PAGOU + timedelta(minutes=5))
    assert regras.origem_da_venda(PAGOU, [so_depois])['grupo'] == 'sem_clique'
    antes_e_depois = _link('sms-checkout-1', PAGOU - timedelta(hours=1), clique=PAGOU - timedelta(minutes=30),
                           ultimo=PAGOU + timedelta(hours=1), cliques=2)
    assert regras.origem_da_venda(PAGOU, [antes_e_depois])['link'] is antes_e_depois


def test_clique_nos_primeiros_segundos_e_verificador_de_email():
    enviado = PAGOU - timedelta(hours=1)
    robo = _link('email-previa-1', enviado, clique=enviado + timedelta(seconds=3))
    assert regras.origem_da_venda(PAGOU, [robo])['grupo'] == 'sem_clique'
    robo_e_gente = _link('email-previa-1', enviado, clique=enviado + timedelta(seconds=3),
                         ultimo=enviado + timedelta(minutes=40), cliques=2)
    assert regras.origem_da_venda(PAGOU, [robo_e_gente])['grupo'] == 'lembrete'


@pytest.mark.parametrize('hora,faixa', [(0, 'madrugada'), (5, 'madrugada'), (6, 'manhã'), (12, 'tarde'),
                                        (18, 'noite'), (23, 'noite')])
def test_faixa_horario(hora, faixa):
    assert regras.faixa_horario(datetime(2026, 12, 7, hora, 30)) == faixa


def test_partes_da_marca():
    assert regras.partes_da_marca('sms-previa-1') == ('sms', 'previa', 1)
    assert regras.partes_da_marca('estranha') == ('estranha', '', 0)


# --------------------------------------------------------------- quadro

def test_quadro_fecha_com_as_compras_e_atribui_pela_pessoa(s):
    """Lembrete da música A e compra da B, mesma pessoa (o e-mail): conta para o lembrete."""
    inicio, fim = datetime(2026, 12, 7), datetime(2026, 12, 7, 23, 59, 59)
    s.repositorio.relatorio_links = [
        _link('email-previa-1', datetime(2026, 12, 7, 2, 0), clique=datetime(2026, 12, 7, 2, 30), email='ana@x.com'),
        _link('sms-previa-1', datetime(2026, 12, 7, 2, 0), email='ana@x.com', partes=1),
        _link('sms-checkout-2', datetime(2026, 12, 7, 9, 0), email='bia@x.com', partes=1),
        _link('sms-previa-1', datetime(2026, 12, 6, 20, 0), clique=datetime(2026, 12, 6, 21, 0), email='caio@x.com',
              partes=1),   # enviado antes do período: atribui a venda, não conta como enviado
    ]
    s.repositorio.relatorio_vendas = [
        {'pedido_id': 1, 'pago_em': datetime(2026, 12, 7, 3, 0), 'valor': 29.9, 'email': 'ana@x.com'},
        {'pedido_id': 2, 'pago_em': datetime(2026, 12, 7, 10, 0), 'valor': 19.9, 'email': 'bia@x.com'},
        {'pedido_id': 3, 'pago_em': datetime(2026, 12, 7, 11, 0), 'valor': 19.9, 'email': 'dani@x.com'},
        {'pedido_id': 4, 'pago_em': datetime(2026, 12, 7, 8, 0), 'valor': 39.9, 'email': 'caio@x.com'},
    ]
    q = uc.origem_das_vendas(s, 30, inicio, fim, 0.12)
    grupos = {g['chave']: g['vendas'] for g in q['grupos']}
    assert q['total'] == 4 and grupos == {'site': 1, 'lembrete': 2, 'sem_clique': 1, 'recompra': 0, 'cliente_antiga': 0}
    assert sum(grupos.values()) == q['total']
    por_marca = {m['marca']: m for m in q['lembretes']}
    assert por_marca['email-previa-1']['vendas'] == 1 and por_marca['email-previa-1']['valor'] == 29.9
    assert por_marca['sms-previa-1']['enviados'] == 1 and por_marca['sms-previa-1']['vendas'] == 1   # a do Caio
    assert por_marca['sms-previa-1']['custo'] == 0.12
    assert por_marca['sms-checkout-2']['vendas'] == 0 and por_marca['sms-checkout-2']['clicaram'] == 0
    assert [m['marca'] for m in q['lembretes']] == ['email-previa-1', 'sms-previa-1', 'sms-checkout-2']
    faixas = {f['faixa']: f for f in q['faixas']}
    assert faixas['madrugada']['enviados'] == 2 and faixas['madrugada']['vendas'] == 1
    assert faixas['noite']['vendas'] == 1 and faixas['noite']['enviados'] == 0


def test_quadro_sem_vendas(s):
    q = uc.origem_das_vendas(s, 30, datetime(2026, 12, 7), datetime(2026, 12, 8), 0.12)
    assert q['total'] == 0 and q['lembretes'] == [] and q['voltas_media'] is None


def test_lembrete_so_traz_a_compra_seguinte(s):
    """Clicou, comprou; dias depois comprou outra sem lembrete novo: a 2ª não é do clique antigo — é de quem já tinha
    comprado (voltou sem convite)."""
    s.repositorio.relatorio_links = [_link('sms-previa-1', datetime(2026, 12, 7, 9, 0),
                                           clique=datetime(2026, 12, 7, 9, 5), partes=1)]
    s.repositorio.relatorio_vendas = [
        {'pedido_id': 2, 'pago_em': datetime(2026, 12, 9, 10, 0), 'valor': 19.9, 'email': 'a@b.com'},
        {'pedido_id': 1, 'pago_em': datetime(2026, 12, 7, 9, 10), 'valor': 19.9, 'email': 'a@b.com'},
    ]
    q = uc.origem_das_vendas(s, 30, datetime(2026, 12, 7), datetime(2026, 12, 10), 0.12)
    assert {g['chave']: g['vendas'] for g in q['grupos']} == {'site': 0, 'lembrete': 1, 'sem_clique': 0, 'recompra': 0,
                                                             'cliente_antiga': 1}


def test_compra_antes_do_periodo_gasta_o_lembrete(s):
    """Clicou em 02/12, comprou em 03/12 (fora do período); em 06/12 comprou outra sem clicar em nada: não é do
    lembrete — é de quem já tinha comprado."""
    s.repositorio.relatorio_links = [_link('email-previa-1', datetime(2026, 12, 2, 9, 0),
                                           clique=datetime(2026, 12, 2, 9, 5))]
    s.repositorio.relatorio_vendas = [
        {'pedido_id': 1, 'pago_em': datetime(2026, 12, 3, 10, 0), 'valor': 19.9, 'email': 'a@b.com'},
        {'pedido_id': 2, 'pago_em': datetime(2026, 12, 6, 10, 0), 'valor': 19.9, 'email': 'a@b.com'},
    ]
    q = uc.origem_das_vendas(s, 30, datetime(2026, 12, 5), datetime(2026, 12, 6, 23, 59), 0.12)
    assert q['total'] == 1 and {g['chave']: g['vendas'] for g in q['grupos']}['cliente_antiga'] == 1
    assert q['lembretes'] == []                                              # o envio foi antes do período


def test_lembrete_de_antes_do_periodo_traz_a_compra_do_comeco(s):
    s.repositorio.relatorio_links = [_link('sms-previa-1', datetime(2026, 11, 20, 9, 0),
                                           clique=datetime(2026, 11, 20, 9, 5), partes=1)]
    s.repositorio.relatorio_vendas = [{'pedido_id': 1, 'pago_em': datetime(2026, 11, 29, 10, 0), 'valor': 19.9,
                                       'email': 'a@b.com'}]
    q = uc.origem_das_vendas(s, 30, datetime(2026, 11, 29), datetime(2026, 11, 30), 0.12)
    assert {g['chave']: g['vendas'] for g in q['grupos']}['lembrete'] == 1


def test_venda_sem_email_nao_herda_lembrete_de_ninguem(s):
    s.repositorio.relatorio_links = [_link('sms-previa-1', datetime(2026, 12, 7, 9, 0),
                                           clique=datetime(2026, 12, 7, 9, 5), email=None, partes=1)]
    s.repositorio.relatorio_vendas = [{'pedido_id': 1, 'pago_em': datetime(2026, 12, 7, 10, 0), 'valor': 19.9,
                                       'email': None}]
    q = uc.origem_das_vendas(s, 30, datetime(2026, 12, 7), datetime(2026, 12, 8), 0.12)
    assert {g['chave']: g['vendas'] for g in q['grupos']}['site'] == 1
