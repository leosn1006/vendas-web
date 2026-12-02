"""Venda primeiro (dez/2026): os lembretes esgotavam a cota do Gmail do admin@ e a entrega de quem pagou falhava. Com
a cota estourada os follow-ups esperam, os lembretes da Música têm teto, e a entrega insiste até sair (cota_email.py)."""
from datetime import timedelta

import pytest

import cota_email
import tasks


class RedisFalso:
    def __init__(self):
        self.d = {}

    def set(self, chave, valor, ex=None, nx=False):
        if nx and chave in self.d:
            return False
        self.d[chave] = valor
        return True

    def get(self, chave):
        return self.d.get(chave)

    def incr(self, chave):
        self.d[chave] = int(self.d[chave]) + 1
        return self.d[chave]

    def delete(self, chave):
        self.d.pop(chave, None)


class Erro429(Exception):
    class resp:
        status = 429


@pytest.fixture
def redis(monkeypatch):
    falso = RedisFalso()
    monkeypatch.setattr(cota_email, '_redis', lambda: falso)
    return falso


def test_sinal_de_cota_e_teto_do_dia(redis):
    assert cota_email.e_limite_do_gmail(Erro429()) and cota_email.e_limite_do_gmail(Exception('rateLimitExceeded'))
    assert not cota_email.e_limite_do_gmail(Exception('timeout'))
    assert not cota_email.estourada()
    cota_email.marcar_estourada()
    assert cota_email.estourada()
    assert cota_email.cabe_no_dia('x', 2)
    cota_email.contar('x'); cota_email.contar('x')
    assert not cota_email.cabe_no_dia('x', 2)          # só o que saiu conta
    assert cota_email.cabe_no_dia('y', 0) is False     # teto 0 = desligado
    assert cota_email.travar('p1') and not cota_email.travar('p1')
    cota_email.destravar('p1')
    assert cota_email.travar('p1')
    assert cota_email.falhas('p9') == 0 and cota_email.falhas('p9', somar=True) == 1


def test_sem_redis_nada_e_bloqueado(monkeypatch):
    def quebrado():
        raise ConnectionError('redis fora')
    monkeypatch.setattr(cota_email, '_redis', quebrado)
    assert cota_email.estourada() is False and cota_email.cabe_no_dia('x', 1) is True


def test_gmail_recusando_por_limite_liga_o_sinal(redis, monkeypatch):
    from fluxos import _email_gmail

    class Envio:
        def execute(self):
            raise Erro429('User-rate limit exceeded')

    class Servico:
        def users(self):
            return self

        def messages(self):
            return self

        def send(self, **k):
            return Envio()
    monkeypatch.setenv('GOOGLE_SA_JSON_P6', '{}')
    monkeypatch.setattr(_email_gmail.Credentials, 'from_service_account_info', lambda *a, **k: None)
    monkeypatch.setattr(_email_gmail, 'build', lambda *a, **k: Servico())
    with pytest.raises(Erro429):
        _email_gmail.enviar(destinatario='a@b.com', remetente='x@lsnlivros.com.br', nome_remetente='X',
                            subject='s', html='<p>')
    assert cota_email.estourada()


def test_entrega_com_cota_estourada_tenta_de_novo_em_30_min(monkeypatch):
    pedidos = []

    def falha(pid):
        pedidos.append(pid)
        raise Erro429('rateLimitExceeded')
    monkeypatch.setattr(tasks, '_entregar_pedido', falha)
    tentativas = []

    class Tentar(Exception):
        pass

    def retry(exc=None, countdown=None, **k):
        tentativas.append(countdown)
        return Tentar()
    monkeypatch.setattr(tasks.enviar_email_entrega, 'retry', retry)
    with pytest.raises(Tentar):
        tasks.enviar_email_entrega(5)
    assert pedidos == [5] and tentativas == [1800]


def test_varredura_reenvia_pendentes_e_para_sem_cota(redis, monkeypatch):
    import database
    consultas = []
    monkeypatch.setattr(database.db, 'execute_query', lambda sql, *a, **k: consultas.append(sql) or [{'id': 1}, {'id': 2}, {'id': 3}])
    enviados = []

    def entregar(pid):
        if pid == 2:
            raise Erro429('rateLimitExceeded')
        enviados.append(pid)
        return True
    monkeypatch.setattr(tasks, '_entregar_pedido', entregar)
    assert tasks.reenviar_entregas_pendentes() == 1 and enviados == [1]      # parou no 2 (sem cota); o 3 fica
    assert "fluxo_inicial = 'web'" in consultas[0]                           # só pedidos do site
    redis.set(cota_email.CHAVE_ESTOURADA, '1')
    assert tasks.reenviar_entregas_pendentes() == 0                          # cota estourada: nem tenta


def test_follow_ups_esperam_a_cota(redis, monkeypatch):
    from fluxos import fluxo_contribuicao_email, fluxo_followup_web
    chamados = []
    monkeypatch.setattr(fluxo_followup_web, 'executar', lambda: chamados.append('pix'))
    monkeypatch.setattr(fluxo_contribuicao_email, 'executar_lembretes', lambda: chamados.append('contribuicao') or 0)
    redis.set(cota_email.CHAVE_ESTOURADA, '1')
    tasks.fluxo_followup_pagamento_web()
    tasks.lembretes_contribuicao()
    assert chamados == []


def test_varredura_pula_pedido_que_sempre_falha(redis, monkeypatch):
    import database
    monkeypatch.setattr(database.db, 'execute_query', lambda *a, **k: [{'id': 7}, {'id': 8}])
    tentou = []

    def entregar(pid):
        tentou.append(pid)
        if pid == 7:
            raise ValueError('endereço recusado')
        return True
    monkeypatch.setattr(tasks, '_entregar_pedido', entregar)
    for _ in range(7):
        tasks.reenviar_entregas_pendentes()
    assert tentou.count(7) == 6 and tentou.count(8) == 7   # o 7 é pulado depois de 6 falhas; o 8 sempre passa


def test_entrega_travada_por_outra_execucao_nao_manda_de_novo(redis, monkeypatch):
    from fluxos import entrega_pedido_email
    mandou = []
    monkeypatch.setattr(entrega_pedido_email, 'executar', lambda pid, reenvio=False: mandou.append(pid))
    import apps._nucleo.licenca as licenca
    monkeypatch.setattr(licenca, 'liberar_licencas_do_pedido', lambda pid: None)
    from musica import casos_de_uso as musica_uc
    monkeypatch.setattr(musica_uc, 'liberar_do_pedido', lambda s, pid: None)
    import musica.fabrica
    monkeypatch.setattr(musica.fabrica, 'servicos', lambda: None)
    cota_email.travar('entrega:9')                       # a tarefa está entregando agora
    assert tasks._entregar_pedido(9) is False and mandou == []
    cota_email.destravar('entrega:9')
    assert tasks._entregar_pedido(9) is True and mandou == [9]
