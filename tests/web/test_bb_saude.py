"""Saúde da API Pix do BB (app/bb_saude.py) e a proteção da tela do Pix (web.checkout.verificar_pagamento).

Dez/2026: na pane de 20/12 (403 por duas horas) a tela seguiu perguntando ao BB, o lembrete "falta só o pagamento"
foi para quem já tinha pago e três contestaram o Pix."""
from datetime import datetime

import pytest
import requests

import bb_saude
import database
import importlib

checkout = importlib.import_module('web.checkout')

T = 'lsn-livros'


class RedisFake:
    def __init__(self):
        self.d = {}

    def get(self, k):
        return self.d.get(k)

    def set(self, k, v, nx=False, ex=None):
        if nx and k in self.d:
            return None
        self.d[k] = str(v)
        return True

    def delete(self, k):
        return 1 if self.d.pop(k, None) is not None else 0


class RedisFora:
    def __getattr__(self, nome):
        def falha(*a, **k):
            raise ConnectionError('redis fora')
        return falha


@pytest.fixture
def relogio(monkeypatch):
    agora = {'t': 1_000_000.0}
    monkeypatch.setattr(bb_saude.time, 'time', lambda: agora['t'])
    return agora


@pytest.fixture
def redis(monkeypatch):
    r = RedisFake()
    monkeypatch.setattr(bb_saude, '_r', lambda: r)
    return r


def test_erro_grava_o_inicio_so_na_primeira_vez_e_sucesso_apaga(redis, relogio):
    bb_saude.registrar_erro(T, 'HTTP 403')
    relogio['t'] += 30
    bb_saude.registrar_erro(T, 'HTTP 403')
    assert float(redis.d['bb_pix:erro_desde:lsn-livros']) == 1_000_000.0          # a 1ª falha
    assert float(redis.d['bb_pix:ultimo_erro_em:lsn-livros']) == 1_000_030.0      # a mais recente
    bb_saude.registrar_sucesso(T)
    assert 'bb_pix:erro_desde:lsn-livros' not in redis.d
    bb_saude.registrar_erro(T)                                                   # nova falha = novo início
    assert float(redis.d['bb_pix:erro_desde:lsn-livros']) == 1_000_030.0


def test_banco_lento_so_depois_de_um_minuto_sem_sucesso(redis, relogio):
    assert not bb_saude.bb_lento(T)
    bb_saude.registrar_erro(T)
    relogio['t'] += 30
    assert not bb_saude.bb_lento(T)        # um timeout isolado não assusta ninguém
    relogio['t'] += 60
    assert bb_saude.bb_lento(T)
    bb_saude.registrar_sucesso(T)
    assert not bb_saude.bb_lento(T)
    assert not bb_saude.bb_lento('lbe-livros')   # por conta


def test_espera_um_minuto_depois_do_ultimo_erro(redis, relogio):
    assert not bb_saude.esperar_para_consultar(T)
    bb_saude.registrar_erro(T)
    relogio['t'] += 59
    assert bb_saude.esperar_para_consultar(T)
    relogio['t'] += 2
    assert not bb_saude.esperar_para_consultar(T)   # a próxima pergunta testa o BB de novo


def test_cobranca_so_depois_que_o_bb_voltou_e_uma_rodada_completa_rodou(redis, relogio):
    assert bb_saude.pode_avisar_cobranca(T)          # nunca falhou
    bb_saude.registrar_erro(T)
    assert not bb_saude.pode_avisar_cobranca(T)
    relogio['t'] += 120
    bb_saude.registrar_sucesso(T)
    assert not bb_saude.pode_avisar_cobranca(T)      # voltou, mas a reserva ainda não passou por todos
    relogio['t'] += 10
    bb_saude.registrar_rodada_ok(T)
    assert bb_saude.pode_avisar_cobranca(T)
    relogio['t'] += 10
    bb_saude.registrar_erro(T)                       # caiu de novo depois da rodada
    assert not bb_saude.pode_avisar_cobranca(T)
    assert bb_saude.pode_avisar_cobranca('lbe-livros')


def test_falhou_desde(redis, relogio):
    antes = relogio['t']
    assert not bb_saude.falhou_desde(T, antes)
    bb_saude.registrar_erro(T)
    assert bb_saude.falhou_desde(T, antes)
    assert not bb_saude.falhou_desde(T, antes + 1)


def test_uma_pergunta_por_pedido_a_cada_20s(redis):
    assert bb_saude.reservar_consulta(10)
    assert not bb_saude.reservar_consulta(10)
    assert bb_saude.reservar_consulta(11)


def test_redis_fora_volta_ao_comportamento_de_antes(monkeypatch):
    monkeypatch.setattr(bb_saude, '_r', lambda: RedisFora())
    bb_saude.registrar_erro(T); bb_saude.registrar_sucesso(T); bb_saude.registrar_rodada_ok(T)   # não explode
    assert not bb_saude.bb_lento(T)
    assert not bb_saude.esperar_para_consultar(T)
    assert bb_saude.pode_avisar_cobranca(T)
    assert bb_saude.reservar_consulta(10)            # sem Redis, pergunta sempre


def test_o_que_conta_como_falha_do_bb():
    for s in (401, 403, 429, 500, 503):
        assert bb_saude.eh_falha(s), s
    for s in (200, 400, 404, 422):
        assert not bb_saude.eh_falha(s), s


# ── bb_pix._consultar registra a saúde ─────────────────────────────────────────────────────────────────────────

class _Resp:
    def __init__(self, status):
        self.status_code = status
        self.ok = 200 <= status < 300


@pytest.mark.parametrize('status,esperado', [(200, 'sucesso'), (404, 'sucesso'), (403, 'erro'), (502, 'erro'),
                                             (400, None)])
def test_consulta_ao_bb_registra_o_resultado(monkeypatch, status, esperado):
    import bb_pix
    chamadas = []
    monkeypatch.setattr(bb_saude, 'registrar_sucesso', lambda t: chamadas.append('sucesso'))
    monkeypatch.setattr(bb_saude, 'registrar_erro', lambda t, m='': chamadas.append('erro'))
    monkeypatch.setattr(bb_pix.requests, 'get', lambda url, **k: _Resp(status))
    assert bb_pix._consultar(T, 'https://bb/pix').status_code == status
    assert chamadas == ([esperado] if esperado else [])


def test_timeout_do_bb_e_erro_e_continua_subindo(monkeypatch):
    import bb_pix
    chamadas = []
    monkeypatch.setattr(bb_saude, 'registrar_erro', lambda t, m='': chamadas.append(m))

    def estoura(url, **k):
        raise requests.Timeout('demorou')
    monkeypatch.setattr(bb_pix.requests, 'get', estoura)
    with pytest.raises(requests.Timeout):
        bb_pix._consultar(T, 'https://bb/pix')
    assert chamadas == ['Timeout']


# ── A tela do Pix (verificar_pagamento) ─────────────────────────────────────────────────────────────────────────

@pytest.fixture
def pedido_aguardando(monkeypatch):
    """Pedido 1002 de QR estático, sem Pix no nosso banco; conta lsn-livros."""
    pedido = {'id': 77, 'produto_id': 17, 'estado_id': 1002, 'numero_solicitacao_bb': None,
              'data_ultima_atualizacao': datetime(2026, 12, 20, 6, 0), 'valor_pago': 19.9, 'fluxo_inicial': 'web'}
    monkeypatch.setattr(database, 'get_pedido', lambda pid: pedido if pid == 77 else None)
    monkeypatch.setattr(database, 'buscar_pagamento_pix_por_txid', lambda txid: None)
    monkeypatch.setattr(database, 'buscar_chave_pix_tenant_web', lambda pid: {'tenant_slug': T})
    perguntas = []
    import bb_pix
    monkeypatch.setattr(bb_pix, 'consultar_pix_por_txid', lambda *a, **k: perguntas.append(a[0]))
    return perguntas


def test_tela_pergunta_ao_bb_quando_esta_tudo_bem(redis, relogio, pedido_aguardando):
    assert checkout.verificar_pagamento('77') == {'pago': False, 'banco_lento': False}
    assert pedido_aguardando == ['77']


def test_tela_nao_pergunta_ao_bb_logo_depois_de_uma_falha(redis, relogio, pedido_aguardando):
    bb_saude.registrar_erro(T)
    relogio['t'] += 10
    assert checkout.verificar_pagamento('77') == {'pago': False, 'banco_lento': False}
    assert pedido_aguardando == []                   # só leu o nosso banco


def test_tela_avisa_banco_lento(redis, relogio, pedido_aguardando):
    bb_saude.registrar_erro(T)
    relogio['t'] += 90                               # falha sem sucesso há 1 min e meio
    assert checkout.verificar_pagamento('77') == {'pago': False, 'banco_lento': True}


def test_varias_abas_do_mesmo_pedido_perguntam_uma_vez_a_cada_20s(redis, relogio, pedido_aguardando):
    checkout.verificar_pagamento('77'); checkout.verificar_pagamento('77'); checkout.verificar_pagamento('77')
    assert pedido_aguardando == ['77']


def test_tela_sem_redis_pergunta_sempre(monkeypatch, pedido_aguardando):
    monkeypatch.setattr(bb_saude, '_r', lambda: RedisFora())
    checkout.verificar_pagamento('77'); checkout.verificar_pagamento('77')
    assert pedido_aguardando == ['77', '77']


def test_cobranca_segura_enquanto_o_bb_nao_responde(redis, relogio):
    bb_saude.registrar_erro(T)
    relogio['t'] += 10
    bb_saude.registrar_rodada_ok(T)                  # rodada sem pendentes: não perguntou nada ao BB
    assert not bb_saude.pode_avisar_cobranca(T)
    bb_saude.registrar_sucesso(T)
    assert bb_saude.pode_avisar_cobranca(T)


# ── Retomada do Pix (/api/v1/pix/pedido/<id>) ───────────────────────────────────────────────────────────────────

@pytest.fixture
def api(monkeypatch):
    from flask import Flask
    import web
    pedidos = {}
    monkeypatch.setattr(database, 'get_pedido', lambda pid: pedidos.get(pid))
    monkeypatch.setattr(database, 'listar_itens_pedido', lambda pid: [])
    monkeypatch.setattr(database, 'garantir_guid_pedido', lambda pid: pedidos[pid]['guid'])
    app = Flask('teste')
    app.add_url_rule('/api/v1/pix/pedido/<int:pedido_id>', view_func=web.pix_pedido)
    return pedidos, app.test_client()


def test_retomada_do_qr_estatico_devolve_o_txid_e_nao_o_guid(api):
    pedidos, c = api
    pedidos[5] = {'id': 5, 'estado_id': 1002, 'guid': 'g-5', 'qr_code_pix': '000201...', 'numero_solicitacao_bb': None}
    d = c.get('/api/v1/pix/pedido/5').get_json()
    assert d['txid'] == '5' and d['qrcode_texto'] == '000201...'   # reabre o mesmo QR, não o formulário
    assert d['guid'] is None                                        # id sequencial: não expõe o guid de não pago


def test_retomada_de_pedido_pago_devolve_o_guid(api):
    pedidos, c = api
    pedidos[6] = {'id': 6, 'estado_id': 1000, 'guid': 'g-6', 'qr_code_pix': '000201...', 'numero_solicitacao_bb': None}
    d = c.get('/api/v1/pix/pedido/6').get_json()
    assert d['pago'] and d['guid'] == 'g-6'



def test_sonda_uma_por_conta_so_com_o_bb_em_falha(redis):
    assert bb_saude.pode_sondar(T) and bb_saude.pode_sondar(T)      # BB bem: todas perguntam
    bb_saude.registrar_erro(T)
    assert bb_saude.pode_sondar(T)                                  # a 1ª testa
    assert not bb_saude.pode_sondar(T)                              # as outras só leem o banco
    assert bb_saude.pode_sondar('lbe-livros')
    bb_saude.registrar_sucesso(T)
    assert bb_saude.pode_sondar(T)


def test_fim_da_pausa_nao_solta_todas_as_telas_juntas(redis, relogio, pedido_aguardando):
    bb_saude.registrar_erro(T)
    relogio['t'] += 61                               # acabou a pausa de 1 min
    checkout.verificar_pagamento('77')
    redis.delete('bb_pix:consulta:77')               # outra tela (outro pedido, na prática)
    checkout.verificar_pagamento('77')
    assert pedido_aguardando == ['77']               # só a 1ª perguntou ao BB
