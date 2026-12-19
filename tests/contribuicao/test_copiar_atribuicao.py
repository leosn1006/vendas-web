"""copiar_atribuicao_pedido (contribuição e Novela, ?ref=): os três do Google vêm juntos e só para o destino sem
clique — um wbraid novo da URL não pode ganhar o gclid antigo da origem (que valeria mais na planilha)."""
import pytest

import database


@pytest.fixture
def chamadas(monkeypatch):
    feitas = []

    def falso(sql, params=None, fetch_one=False, fetch_all=False):
        feitas.append((sql, params))
        return falso.destino if fetch_one else None
    monkeypatch.setattr(database.db, 'execute_query', falso)
    return falso, feitas


@pytest.mark.parametrize('destino, sem_clique, sem_google', [
    ({'gclid': '', 'wbraid': '', 'gbraid': '', 'fbc': None}, True, True),     # vazio: herda tudo
    ({'gclid': '', 'wbraid': 'W_novo', 'gbraid': '', 'fbc': None}, False, False),   # wbraid da URL: fica
    ({'gclid': 'G', 'wbraid': '', 'gbraid': '', 'fbc': ''}, False, False),
    ({'gclid': '', 'wbraid': '', 'gbraid': '', 'fbc': 'fb.1.1.X'}, False, True),  # Meta: Google não vem
])
def test_flags_lidas_antes_do_update(chamadas, destino, sem_clique, sem_google):
    falso, feitas = chamadas
    falso.destino = destino
    database.copiar_atribuicao_pedido(10, 20)
    _, params = feitas[-1]
    assert params[:5] == (10, sem_clique, sem_clique, sem_clique, sem_google) and params[-1] == 20


def test_campos_de_campanha_cortados_em_255():
    assert database.da_url('x' * 400) == 'x' * 255
    assert database.da_url(None) == '' and database.da_url(123) == '123' and database.da_url(['a']) == ''
