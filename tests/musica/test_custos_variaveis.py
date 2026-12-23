"""Custos variáveis do ROI (custos_variaveis.py): ApiFrame = créditos × US$ por crédito × PTAX × (1 + IOF do ApiFrame);
SMS = partes que saíram × SMS_CUSTO_UNITARIO; uma fonte com erro não derruba a outra."""
import types

import pytest

import custos_variaveis as cv


@pytest.fixture
def banco(monkeypatch):
    respostas = {'musica_geracoes': [{'produto_id': 17, 'geracoes': 10, 'creditos': 110}],
                 'clipe': [],
                 'sms_envios': [{'produto_id': 17, 'partes': 100}, {'produto_id': 12, 'partes': 3}]}
    chamadas = []

    def execute_query(sql, params, fetch_all=False):
        chamadas.append((sql, params))
        tabela = ('clipe' if "etapa <> 'musica'" in sql else 'musica_geracoes') if 'musica_geracoes' in sql \
            else 'sms_envios'
        if isinstance(respostas[tabela], Exception):
            raise respostas[tabela]
        return respostas[tabela]
    monkeypatch.setattr(cv, 'db', types.SimpleNamespace(execute_query=execute_query))
    import cotacao
    monkeypatch.setattr(cotacao, 'obter_ptax_usd', lambda: {'valor': 5.0, 'data': None, 'fallback': False})
    from sms import config as config_sms
    monkeypatch.setattr(config_sms, 'CUSTO_UNITARIO', 0.09)
    monkeypatch.delenv('APIFRAME_USD_POR_CREDITO', raising=False)
    monkeypatch.delenv('APIFRAME_IOF', raising=False)
    monkeypatch.delenv('CUSTOS_IA_USD', raising=False)
    return types.SimpleNamespace(respostas=respostas, chamadas=chamadas)


def test_apiframe_e_sms_por_produto(banco):
    c = cv.custos_variaveis_periodo('2026-12-01', '2026-12-06')
    musica = c[17]
    assert musica['geracoes'] == 10 and musica['creditos'] == 110
    assert musica['apiframe_usd'] == pytest.approx(110 * 0.0099)
    assert musica['apiframe_reais'] == pytest.approx(110 * 0.0099 * 5.0)   # IOF padrão 0 (cartão do Leo)
    assert musica['sms_qtd'] == 100 and musica['sms_reais'] == pytest.approx(9.0)
    assert musica['total_reais'] == pytest.approx(110 * 0.0099 * 5.0 + 9.0)
    assert c[12]['apiframe_reais'] == 0 and c[12]['total_reais'] == pytest.approx(0.27)


def test_iof_e_preco_do_credito_vem_do_env(banco, monkeypatch):
    monkeypatch.setenv('APIFRAME_USD_POR_CREDITO', '0.01')
    monkeypatch.setenv('APIFRAME_IOF', '3.5')
    c = cv.custos_variaveis_periodo('2026-12-01', '2026-12-06')
    assert c[17]['apiframe_reais'] == pytest.approx(110 * 0.01 * 5.0 * 1.035)


def test_sms_conta_o_que_saiu_e_o_dia_final_inteiro(banco):
    cv.custos_variaveis_periodo('2026-12-01', '2026-12-06', produto_id=17)
    sql_sms, params = next(c for c in banco.chamadas if 'sms_envios' in c[0])
    assert 'enviado_em IS NOT NULL' in sql_sms   # a mesma regra de Admin → SMS enviados
    assert 'DATE_ADD(%s, INTERVAL 1 DAY)' in sql_sms and 'produto_id = %s' in sql_sms
    assert params == ('2026-12-01', '2026-12-06', 17)


def test_erro_numa_fonte_mantem_a_outra(banco):
    banco.respostas['musica_geracoes'] = RuntimeError("Table 'musica_geracoes' doesn't exist")
    c = cv.custos_variaveis_periodo('2026-12-01', '2026-12-06')
    assert c[17]['apiframe_reais'] == 0 and c[17]['sms_reais'] == pytest.approx(9.0)


def test_clipe_animado_soma_cada_gerador_pelo_seu_preco(banco):
    banco.respostas['clipe'] = [
        {'produto_id': 17, 'gerador': 'fal:muse-image-2', 'unidade': 'imagem', 'quantidade': 40},
        {'produto_id': 17, 'gerador': 'fal:gpt-image-2', 'unidade': 'imagem', 'quantidade': 2},
        {'produto_id': 17, 'gerador': 'openai:whisper-1', 'unidade': 'minuto', 'quantidade': 2.5},
        {'produto_id': 17, 'gerador': 'openai:gpt-5.4-mini', 'unidade': 'token_saida', 'quantidade': 4000},
    ]
    c = cv.custos_variaveis_periodo('2026-12-01', '2026-12-06')[17]
    usd = 40 * 0.01 + 2 * 0.017 + 2.5 * 0.006 + 4000 * 4.5 / 1_000_000
    assert c['clipe_usd'] == pytest.approx(usd)
    assert c['clipe_reais'] == pytest.approx(usd * 5.0)
    assert c['geracoes'] == 10   # o clipe não conta como geração de música (funil de prévias, custo por geração)
    assert c['total_reais'] == pytest.approx(110 * 0.0099 * 5.0 + usd * 5.0 + 9.0)


def test_clipe_sem_preco_fica_fora_e_preco_vem_do_env(banco, monkeypatch):
    banco.respostas['clipe'] = [{'produto_id': 17, 'gerador': 'fal:novo', 'unidade': 'imagem', 'quantidade': 10},
                                {'produto_id': 17, 'gerador': 'fal:muse-image-2', 'unidade': 'imagem', 'quantidade': 10}]
    monkeypatch.setenv('CUSTOS_IA_USD', '{"fal:muse-image-2|imagem": 0.02}')
    c = cv.custos_variaveis_periodo('2026-12-01', '2026-12-06')[17]
    assert c['clipe_usd'] == pytest.approx(10 * 0.02)


def test_geracoes_da_musica_e_do_clipe_em_consultas_separadas(banco):
    cv.custos_variaveis_periodo('2026-12-01', '2026-12-06')
    sqls = [sql for sql, _ in banco.chamadas if 'musica_geracoes' in sql]
    assert any("etapa = 'musica'" in sql for sql in sqls) and any("etapa <> 'musica'" in sql for sql in sqls)


def test_geracao_que_falhou_nao_conta_custo(banco):
    """A Apiframe devolve os créditos da que falhou; sem resultado (antigas, gerando) e "travou" contam."""
    cv.custos_variaveis_periodo('2026-12-01', '2026-12-31')
    sql = next(sql for sql, _ in banco.chamadas if "etapa = 'musica'" in sql)
    assert "SUM(IF((resultado <=> 'falhou' AND LEFT(gerador, 9) <=> 'apiframe:'), 0, creditos))" in sql   # <=>: NULL não vira "desconhecido" (e some da soma)


def test_custo_por_geracao_usa_as_cobradas(banco):
    """geracoes = todas (volume); geracoes_cobradas = sem as devolvidas, para o custo por geração do ROI."""
    banco.respostas['musica_geracoes'] = [{'produto_id': 17, 'geracoes': 4, 'cobradas': 2, 'creditos': 22}]
    musica = cv.custos_variaveis_periodo('2026-12-01', '2026-12-06')[17]
    assert (musica['geracoes'], musica['geracoes_cobradas'], musica['creditos']) == (4, 2, 22)
    sql = next(sql for sql, _ in banco.chamadas if "etapa = 'musica'" in sql)
    assert f"SUM(NOT {cv.GERACAO_DEVOLVIDA}) AS cobradas" in sql


def test_creditos_da_kie_no_preco_dela(banco, monkeypatch):
    """Gerações da kie (US$ 0,005 o crédito) e da Apiframe (US$ 0,0099) somadas cada uma no seu preço."""
    monkeypatch.delenv('KIE_USD_POR_CREDITO', raising=False)
    banco.respostas['musica_geracoes'] = [{'produto_id': 17, 'geracoes': 3, 'cobradas': 3, 'creditos': 35,
                                           'creditos_kie': 24}]
    musica = cv.custos_variaveis_periodo('2026-12-01', '2026-12-06')[17]
    assert musica['creditos_kie'] == 24
    assert musica['apiframe_usd'] == pytest.approx(24 * 0.005 + 11 * 0.0099)
    assert musica['apiframe_reais'] == pytest.approx((24 * 0.005 + 11 * 0.0099) * 5.0)
    sql = next(sql for sql, _ in banco.chamadas if "etapa = 'musica'" in sql)
    assert f"{cv.CREDITOS_KIE_SQL} AS creditos_kie" in sql
    # a falha da kie conta custo (até conferirmos que o crédito volta): GERACAO_DEVOLVIDA continua só da Apiframe
    assert "LEFT(gerador, 9) <=> 'apiframe:'" in cv.GERACAO_DEVOLVIDA


def test_preco_do_credito_da_kie_vem_do_env(monkeypatch):
    monkeypatch.setenv('KIE_USD_POR_CREDITO', '0.006')
    assert cv.usd_por_credito_do_gerador('kie:suno') == 0.006
    monkeypatch.delenv('APIFRAME_USD_POR_CREDITO', raising=False)
    assert cv.usd_por_credito_do_gerador('apiframe:mureka') == 0.0099
