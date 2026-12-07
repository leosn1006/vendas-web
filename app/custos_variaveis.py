"""Custos variáveis do produto para as telas de ROI (docs/MUSICA.md "Custos"): o que cada venda gasta além do anúncio,
do imposto e do WhatsApp da Meta (este tem coluna própria). Hoje só a Música tem:

- ApiFrame (gerador da música): créditos de musica_geracoes × APIFRAME_USD_POR_CREDITO × PTAX × (1 + APIFRAME_IOF).
- SMS (Comtele): partes de sms_envios que saíram (enviado_em preenchido, a mesma regra de Admin → SMS enviados:
  inclui o que a operadora recusou depois) × SMS_CUSTO_UNITARIO.

Nada é gravado em reais: a quantidade fica no banco e o preço vem da configuração, convertido na hora, como o Custo
WPP. Um custo novo (OpenAI, comissão da Hotmart, taxa do cartão) entra aqui, sem coluna nova na tela.
"""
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


def iof_apiframe() -> float:
    """IOF (%) do cartão que paga o ApiFrame: 0 no cartão do Leo (dez/2026); separado do IOF da Meta."""
    return _float_env('APIFRAME_IOF', 0.0)


def cotacao_apiframe() -> dict:
    """R$ por US$ do ApiFrame: PTAX do dia × (1 + IOF do ApiFrame). Mesmo formato de cotacao.custo_wpp_para_tela."""
    from cotacao import obter_ptax_usd
    ptax = obter_ptax_usd()
    iof = iof_apiframe()
    return {'ptax': ptax['valor'], 'ptax_data': ptax['data'], 'ptax_fallback': ptax['fallback'], 'iof': iof,
            'fator': ptax['valor'] * (1 + iof / 100)}


def _vazio() -> dict:
    return {'geracoes': 0, 'creditos': 0, 'apiframe_usd': 0.0, 'apiframe_reais': 0.0,
            'sms_qtd': 0, 'sms_reais': 0.0, 'total_reais': 0.0}


def _filtro_produto(produto_id):
    return (" AND produto_id = %s", (produto_id,)) if produto_id is not None else ("", ())


def custos_variaveis_periodo(data_ini_date: str, data_fim_date: str, produto_id=None) -> dict:
    """{produto_id: {geracoes, creditos, apiframe_usd, apiframe_reais, sms_qtd, sms_reais, total_reais}} das datas
    (inclusive, AAAA-MM-DD). Só produtos com algum custo. Cada fonte com erro fica de fora (log) — o ROI continua."""
    from sms import config as config_sms
    filtro, params = _filtro_produto(produto_id)
    periodo = (data_ini_date, data_fim_date)

    def somar(sql, nome):
        try:
            return db.execute_query(sql + filtro + " GROUP BY produto_id", periodo + params, fetch_all=True) or []
        except Exception as e:
            logger.error(f"[CUSTOS] ❌ Erro ao somar o custo de {nome}: {e}")
            return []

    geracoes = somar("SELECT produto_id, COUNT(*) AS geracoes, SUM(creditos) AS creditos FROM musica_geracoes "
                     "WHERE criado_em >= %s AND criado_em < DATE_ADD(%s, INTERVAL 1 DAY)", 'ApiFrame')
    sms = somar("SELECT produto_id, SUM(partes) AS partes FROM sms_envios "
                "WHERE enviado_em IS NOT NULL AND produto_id IS NOT NULL "
                "AND criado_em >= %s AND criado_em < DATE_ADD(%s, INTERVAL 1 DAY)", 'SMS')

    custos: dict = {}
    if geracoes:
        fator, usd_credito = cotacao_apiframe()['fator'], usd_por_credito()
        for g in geracoes:
            c = custos.setdefault(g['produto_id'], _vazio())
            c['geracoes'], c['creditos'] = int(g['geracoes'] or 0), int(g['creditos'] or 0)
            c['apiframe_usd'] = c['creditos'] * usd_credito
            c['apiframe_reais'] = c['apiframe_usd'] * fator
    for s in sms:
        c = custos.setdefault(s['produto_id'], _vazio())
        c['sms_qtd'] = int(s['partes'] or 0)
        c['sms_reais'] = c['sms_qtd'] * config_sms.CUSTO_UNITARIO
    for c in custos.values():
        c['total_reais'] = c['apiframe_reais'] + c['sms_reais']
    return custos
