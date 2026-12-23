"""Custos variáveis do produto para as telas de ROI (docs/MUSICA.md "Custos"): o que cada venda gasta além do anúncio,
do imposto e do WhatsApp da Meta (este tem coluna própria). Hoje só a Música tem:

- Gerador da música (ApiFrame e kie.ai; as chaves ainda se chamam apiframe_*): créditos de musica_geracoes (sem os
  devolvidos: GERACAO_DEVOLVIDA) × o US$ do crédito DO PROVEDOR (APIFRAME_USD_POR_CREDITO ou KIE_USD_POR_CREDITO: o
  crédito da kie vale ~metade) × PTAX × (1 + APIFRAME_IOF).
- Clipe animado (fal + OpenAI): as outras linhas de musica_geracoes (etapa retrato | roteiro | cena | whisper), cada
  uma com quantidade × unidade (imagem, token, minuto) × o preço do par gerador/unidade (PRECOS_IA_USD, que o env
  CUSTOS_IA_USD pode trocar) × PTAX × (1 + IOF do cartão, o mesmo do ApiFrame).
- SMS (Comtele): partes de sms_envios que saíram (enviado_em preenchido, a mesma regra de Admin → SMS enviados:
  inclui o que a operadora recusou depois) × SMS_CUSTO_UNITARIO.

Nada é gravado em reais: a quantidade fica no banco e o preço vem da configuração, convertido na hora, como o Custo
WPP. Um custo novo (OpenAI, comissão da Hotmart, taxa do cartão) entra aqui, sem coluna nova na tela.
"""
import json
import logging
import os

from database import db

logger = logging.getLogger(__name__)


def _float_env(nome: str, padrao: float) -> float:
    try:
        return float(os.getenv(nome, '') or padrao)
    except ValueError:
        return padrao


def usd_por_credito() -> float:
    return _float_env('APIFRAME_USD_POR_CREDITO', 0.0099)


def usd_por_credito_kie() -> float:
    """US$ de um crédito da kie.ai (dez/2026: ~US$ 0,005; Suno V5_5 = 12 créditos ≈ US$ 0,06 por geração)."""
    return _float_env('KIE_USD_POR_CREDITO', 0.005)


def usd_por_credito_do_gerador(chave: str | None) -> float:
    """US$ de um crédito do gerador `chave` ('kie:suno', 'apiframe:mureka'...)."""
    return usd_por_credito_kie() if (chave or '').startswith('kie:') else usd_por_credito()


def usd_dos_creditos(creditos: int, creditos_kie: int) -> float:
    """US$ de `creditos` (todos os provedores somados), dos quais `creditos_kie` são da kie e o resto da Apiframe."""
    return (creditos - creditos_kie) * usd_por_credito() + creditos_kie * usd_por_credito_kie()


def iof_apiframe() -> float:
    """IOF (%) do cartão que paga o ApiFrame: 0 no cartão do Leo (dez/2026); separado do IOF da Meta."""
    return _float_env('APIFRAME_IOF', 0.0)


# US$ por unidade de cada par (gerador, unidade) do clipe animado (dez/2026, conferidos no painel do fal e na tabela da
# OpenAI). GPT Image 2 é cobrado por token no fal: 0,017 é a média medida por cena (low, com a referência).
PRECOS_IA_USD = {
    ('fal:muse-image-2', 'imagem'): 0.01,
    ('fal:gpt-image-2', 'imagem'): 0.017,
    ('openai:whisper-1', 'minuto'): 0.006,
    ('openai:gpt-5.4-mini', 'token_entrada'): 0.75 / 1_000_000,
    ('openai:gpt-5.4-mini', 'token_saida'): 4.50 / 1_000_000,
    ('simulado', 'imagem'): 0.0,
    ('simulado', 'minuto'): 0.0,
    ('simulado', 'token_entrada'): 0.0,
    ('simulado', 'token_saida'): 0.0,
}


def precos_ia() -> dict:
    """PRECOS_IA_USD + o env CUSTOS_IA_USD (JSON {"gerador|unidade": preço}, ex.: {"fal:muse-image-2|imagem": 0.012})
    para corrigir um preço sem deploy. Um JSON inválido fica de fora (log)."""
    precos = dict(PRECOS_IA_USD)
    bruto = os.getenv('CUSTOS_IA_USD', '').strip()
    if bruto:
        try:
            for chave, valor in json.loads(bruto).items():
                gerador, unidade = chave.split('|', 1)
                precos[(gerador, unidade)] = float(valor)
        except Exception as e:
            logger.error(f"[CUSTOS] ❌ CUSTOS_IA_USD inválido ({e}): usando os preços do código")
    return precos


def cotacao_apiframe() -> dict:
    """R$ por US$ do ApiFrame: PTAX do dia × (1 + IOF do ApiFrame). Mesmo formato de cotacao.custo_wpp_para_tela."""
    from cotacao import obter_ptax_usd
    ptax = obter_ptax_usd()
    iof = iof_apiframe()
    return {'ptax': ptax['valor'], 'ptax_data': ptax['data'], 'ptax_fallback': ptax['fallback'], 'iof': iof,
            'fator': ptax['valor'] * (1 + iof / 100)}


# Geração da música cujos créditos voltaram: a Apiframe devolve os da que ELA disse que falhou (conferido no painel em
# 23/12/2026; FAILED/ERROR/CANCELED/TIMEOUT viram 'falhou' em gerador_apiframe.interpretar_job). Não entram: "travou" e
# "sem_audio" (o job terminou ou pode terminar e foi cobrado), sem resultado (antes de 22/12/2026 ou ainda gerando) e
# falha de outro provedor (gerador_suno.py, quando existir: a regra de devolução dele é outra). Com <=> nunca dá NULL.
# Usada no ROI (aqui), no funil das prévias (admin/views.py) e no painel do gerador (repositorio_mysql.py).
GERACAO_DEVOLVIDA = "(resultado <=> 'falhou' AND LEFT(gerador, 9) <=> 'apiframe:')"
# Créditos da kie.ai (preço próprio, usd_por_credito_kie): a falha dela fica no custo até conferirmos no painel que o
# crédito volta (a kie diz que sim). Mesma regra nas três telas, como GERACAO_DEVOLVIDA.
CREDITOS_KIE_SQL = f"SUM(IF(NOT {GERACAO_DEVOLVIDA} AND LEFT(gerador, 4) <=> 'kie:', creditos, 0))"


def _vazio() -> dict:
    return {'geracoes': 0, 'geracoes_cobradas': 0, 'creditos': 0, 'creditos_kie': 0, 'apiframe_usd': 0.0, 'apiframe_reais': 0.0,
            'clipe_usd': 0.0, 'clipe_reais': 0.0, 'sms_qtd': 0, 'sms_reais': 0.0, 'total_reais': 0.0}


def _filtro_produto(produto_id):
    return (" AND produto_id = %s", (produto_id,)) if produto_id is not None else ("", ())


def custos_variaveis_periodo(data_ini_date: str, data_fim_date: str, produto_id=None) -> dict:
    """{produto_id: {geracoes, geracoes_cobradas, creditos (todos os provedores), creditos_kie, apiframe_usd e
    apiframe_reais (o gerador da música, Apiframe + kie), clipe_usd, clipe_reais, sms_qtd, sms_reais, total_reais}} das datas
    (inclusive, AAAA-MM-DD). Só produtos com algum custo. Cada fonte com erro fica de fora (log) — o ROI continua."""
    from sms import config as config_sms
    filtro, params = _filtro_produto(produto_id)
    periodo = (data_ini_date, data_fim_date)

    def somar(sql, nome, agrupar="produto_id"):
        try:
            return db.execute_query(sql + filtro + f" GROUP BY {agrupar}", periodo + params, fetch_all=True) or []
        except Exception as e:
            logger.error(f"[CUSTOS] ❌ Erro ao somar o custo de {nome}: {e}")
            return []

    # Gerações = todas (o volume, como no painel do gerador); cobradas e créditos = sem as devolvidas (GERACAO_DEVOLVIDA).
    geracoes = somar(f"SELECT produto_id, COUNT(*) AS geracoes, SUM(NOT {GERACAO_DEVOLVIDA}) AS cobradas, "
                     f"SUM(IF({GERACAO_DEVOLVIDA}, 0, creditos)) AS creditos, {CREDITOS_KIE_SQL} AS creditos_kie "
                     "FROM musica_geracoes "
                     "WHERE etapa = 'musica' AND criado_em >= %s AND criado_em < DATE_ADD(%s, INTERVAL 1 DAY)",
                     'gerador da música')
    clipe = somar("SELECT produto_id, gerador, unidade, SUM(quantidade) AS quantidade FROM musica_geracoes "
                  "WHERE etapa <> 'musica' AND criado_em >= %s AND criado_em < DATE_ADD(%s, INTERVAL 1 DAY)",
                  'clipe animado', agrupar="produto_id, gerador, unidade")
    sms = somar("SELECT produto_id, SUM(partes) AS partes FROM sms_envios "
                "WHERE enviado_em IS NOT NULL AND produto_id IS NOT NULL "
                "AND criado_em >= %s AND criado_em < DATE_ADD(%s, INTERVAL 1 DAY)", 'SMS')

    custos: dict = {}
    if geracoes:
        fator = cotacao_apiframe()['fator']
        for g in geracoes:
            c = custos.setdefault(g['produto_id'], _vazio())
            c['geracoes'], c['creditos'] = int(g['geracoes'] or 0), int(g['creditos'] or 0)
            c['geracoes_cobradas'] = int(g.get('cobradas') or 0)
            c['creditos_kie'] = int(g.get('creditos_kie') or 0)
            c['apiframe_usd'] = usd_dos_creditos(c['creditos'], c['creditos_kie'])
            c['apiframe_reais'] = c['apiframe_usd'] * fator
    if clipe:
        fator, precos = cotacao_apiframe()['fator'], precos_ia()
        for g in clipe:
            chave = (g['gerador'] or '', g['unidade'] or '')
            if chave not in precos:   # gerador novo sem preço: aparece no log em vez de sumir calado do ROI
                logger.error(f"[CUSTOS] ❌ Sem preço para {chave}: fora do custo do clipe")
                continue
            c = custos.setdefault(g['produto_id'], _vazio())
            usd = float(g['quantidade'] or 0) * precos[chave]
            c['clipe_usd'] += usd
            c['clipe_reais'] += usd * fator
    for s in sms:
        c = custos.setdefault(s['produto_id'], _vazio())
        c['sms_qtd'] = int(s['partes'] or 0)
        c['sms_reais'] = c['sms_qtd'] * config_sms.CUSTO_UNITARIO
    for c in custos.values():
        c['total_reais'] = c['apiframe_reais'] + c['clipe_reais'] + c['sms_reais']
    return custos
