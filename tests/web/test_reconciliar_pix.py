"""Reserva do Pix (tasks.reconciliar_pix_pendentes_web): a completa (24 h, de 15 em 15 min) prova que o BB voltou e
libera os lembretes de pagamento; a rápida (30 min, de 2 em 2 min) confirma logo quem pagou e saiu da tela."""
from datetime import datetime

import pytest

import bb_pix
import bb_saude
import database
import tasks
from tests.web.test_bb_saude import RedisFake


@pytest.fixture
def ambiente(monkeypatch):
    r = RedisFake()
    monkeypatch.setattr(bb_saude, '_r', lambda: r)
    monkeypatch.setattr(tasks, '_redis', r)
    estado = {'pendentes': [], 'janela': [], 'perguntas': [], 'falhar': set(), 'confirmados': []}

    def pendentes(minutos=None):
        estado['janela'].append(minutos)
        return estado['pendentes']

    def consultar(txid, inicio, fim, tenant_slug):
        estado['perguntas'].append(txid)
        if tenant_slug in estado['falhar']:
            bb_saude.registrar_erro(tenant_slug, 'HTTP 403')
        else:
            bb_saude.registrar_sucesso(tenant_slug)     # como bb_pix._consultar: o BB respondeu
        return None

    monkeypatch.setattr(database, 'buscar_pedidos_pendentes_pix_estatico', pendentes)
    monkeypatch.setattr(database, 'buscar_pagamento_pix_por_txid', lambda txid: None)
    monkeypatch.setattr(database, 'confirmar_pagamento_web', lambda **k: estado['confirmados'].append(k) or True)
    monkeypatch.setattr(bb_pix, 'consultar_pix_por_txid', consultar)
    monkeypatch.setattr(bb_pix, 'TENANTS', ('lsn-livros', 'lbe-livros'))
    estado['redis'] = r
    return estado


def _pedido(pid, tenant='lsn-livros'):
    return {'id': pid, 'tenant_slug': tenant, 'produto_id': 17, 'valor_pago': 19.9, 'fluxo_inicial': 'web',
            'data_ultima_atualizacao': datetime(2026, 12, 20, 6, 0)}


def test_rodada_completa_sem_falha_libera_as_duas_contas(ambiente):
    bb_saude.registrar_erro('lsn-livros')
    bb_saude._r().d['bb_pix:ultimo_erro_em:lsn-livros'] = '1'   # erro antigo (antes da rodada)
    ambiente['pendentes'] = [_pedido(1), _pedido(2, 'lbe-livros')]
    tasks.reconciliar_pix_pendentes_web()
    assert ambiente['janela'] == [None] and ambiente['perguntas'] == ['1', '2']
    assert bb_saude.pode_avisar_cobranca('lsn-livros') and bb_saude.pode_avisar_cobranca('lbe-livros')


def test_rodada_completa_sem_pendentes_tambem_conta(ambiente):
    bb_saude.registrar_erro('lsn-livros')
    bb_saude._r().d['bb_pix:ultimo_erro_em:lsn-livros'] = '1'
    bb_saude.registrar_sucesso('lsn-livros')          # o BB já respondeu (ex.: a varredura de hora em hora)
    tasks.reconciliar_pix_pendentes_web()
    assert bb_saude.pode_avisar_cobranca('lsn-livros')


def test_rodada_sem_nada_para_perguntar_nao_prova_que_o_bb_voltou(ambiente):
    bb_saude.registrar_erro('lsn-livros')
    bb_saude._r().d['bb_pix:ultimo_erro_em:lsn-livros'] = '1'
    tasks.reconciliar_pix_pendentes_web()             # sem pendentes: ninguém perguntou ao BB
    assert not bb_saude.pode_avisar_cobranca('lsn-livros')


def test_para_de_perguntar_a_conta_que_falhou_e_nao_libera_os_lembretes(ambiente):
    ambiente['falhar'] = {'lsn-livros'}
    ambiente['pendentes'] = [_pedido(1), _pedido(2), _pedido(3, 'lbe-livros')]
    tasks.reconciliar_pix_pendentes_web()
    assert ambiente['perguntas'] == ['1', '3']        # o 2 (mesma conta) nem foi perguntado
    assert not bb_saude.pode_avisar_cobranca('lsn-livros')
    assert bb_saude.pode_avisar_cobranca('lbe-livros')   # uma conta não segura a outra


def test_rodada_rapida_olha_30_min_e_nao_grava_rodada_ok(ambiente):
    ambiente['pendentes'] = [_pedido(1)]
    tasks.reconciliar_pix_pendentes_web(minutos=30)
    assert ambiente['janela'] == [30] and ambiente['perguntas'] == ['1']
    assert not any(k.startswith('bb_pix:rodada_ok_em') for k in ambiente['redis'].d)
    assert 'lock:reconciliar_pix_rapida' not in ambiente['redis'].d   # solta o lock no fim


def test_rodada_rapida_nao_sobrepoe(ambiente):
    ambiente['redis'].d['lock:reconciliar_pix_rapida'] = '1'
    tasks.reconciliar_pix_pendentes_web(minutos=30)
    assert ambiente['janela'] == []
    assert 'lock:reconciliar_pix_rapida' in ambiente['redis'].d       # não apaga o lock da outra


def test_rodada_rapida_respeita_a_espera_depois_de_uma_falha_e_a_completa_nao(ambiente):
    bb_saude.registrar_erro('lsn-livros')
    ambiente['pendentes'] = [_pedido(1)]
    tasks.reconciliar_pix_pendentes_web(minutos=30)
    assert ambiente['perguntas'] == []
    tasks.reconciliar_pix_pendentes_web()
    assert ambiente['perguntas'] == ['1']             # é a completa que testa se o BB voltou
