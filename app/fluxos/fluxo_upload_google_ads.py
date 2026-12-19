import os
import json
import logging
import traceback
from datetime import datetime, timedelta
from types import SimpleNamespace
from collections import defaultdict

import pytz
import gspread
from google.ads.googleads.client import GoogleAdsClient
from google.oauth2.service_account import Credentials
from database import busca_vendas_pendentes_google, busca_vendas_pendentes_google_por_dns, marcar_venda_como_enviada_ao_google_ads

logger = logging.getLogger(__name__)

def executar():
    logger.info("=" * 120)
    logger.info(f"[FLUXO-UPLOAD-GOOGLE-ADS] 🎬 Iniciando upload de conversões")

    # Recomendo carregar o cliente FORA do loop para performance
    client = GoogleAdsClient.load_from_storage("/app/google-ads.yaml")

    vendas = busca_vendas_pendentes_google()

    # Use o ID da SUBCONTA aqui
    customer_id = os.getenv("GOOGLE_ADS_SUBACCOUNT_ID") # ID da conta das campanhas
    conversion_action_id = os.getenv("GOOGLE_ADS_META_ID")  # Pegue o ID numérico no painel do Ads

    if not customer_id or not conversion_action_id:
        raise ValueError("Variáveis GOOGLE_ADS_SUBACCOUNT_ID e GOOGLE_ADS_META_ID são obrigatórias para upload no Google Ads")

    for venda in vendas:
        if isinstance(venda, dict):
            venda = SimpleNamespace(**venda)

        if isinstance(venda.data_pagamento, str):
            try:
                venda.data_pagamento = datetime.fromisoformat(venda.data_pagamento)
            except ValueError:
                venda.data_pagamento = datetime.strptime(venda.data_pagamento, "%Y-%m-%d %H:%M:%S")

        gclid = venda.gclid
        venda_id = venda.id

        # Garante o formato: 2023-10-27 14:30:00-03:00
        # Se sua data no banco já tiver timezone, o %z resolve.
        # Caso contrário, adicione manualmente o offset da sua região:
        conversion_date_time = venda.data_pagamento.strftime("%Y-%m-%d %H:%M:%S-03:00")
        VL_10 = 10.00 # valor fixo para não expor o valor real pago, por questões de privacidade e para evitar erros de formatação do valor na API do Google Ads, que pode causar falhas no upload da conversão. O ideal é configurar um valor padrão no produto ou campanha para usar nesse caso, para não precisar hardcodar esse valor no código.
        sucesso = enviar_gclid_ads(
            client,
            customer_id,
            conversion_action_id,
            gclid,
            conversion_date_time,
            #venda.valor_pago
            VL_10
        )

        if sucesso:
            marcar_venda_como_enviada_ao_google_ads(venda_id)

def enviar_gclid_ads(client, customer_id, conversion_action_id, gclid, conversion_date_time, conversion_value):
    service = client.get_service("ConversionUploadService")
    click_conversion = client.get_type("ClickConversion")

    # Monta o caminho obrigatório: customers/{customer_id}/conversionActions/{action_id}
    click_conversion.conversion_action = client.get_service("ConversionActionService").conversion_action_path(
        customer_id, conversion_action_id
    )

    click_conversion.gclid = gclid
    click_conversion.conversion_value = float(conversion_value)
    click_conversion.currency_code = "BRL"
    click_conversion.conversion_date_time = conversion_date_time

    request = client.get_type("UploadClickConversionsRequest")
    request.customer_id = customer_id
    request.conversions.append(click_conversion)
    request.partial_failure = True

    try:
        response = service.upload_click_conversions(request=request)

        # Como enviamos apenas 1 por vez, verificamos a primeira posição do resultado
        if response.partial_failure_error.code != 0:
            # Aqui ele pega erros como "GCLID muito recente" ou "expirado"
            logger.error(f"❌ Erro parcial no Google Ads: {response.partial_failure_error.message}")
            return False

        logger.info(f"✅ GCLID {gclid} enviado com sucesso!")
        return True

    except Exception as e:
        logger.error(f"💥 Erro crítico na chamada da API: {e}")
        return False


VALOR_CONVERSAO_FIXO = "10.00"


def valor_conversao(venda) -> str:
    """Valor da conversão mandado ao Google Ads (decisão do Leo em 16/10/2026):

    - Venda pelo site (estado 1000): o valor REAL pago (plano + bumps, com desconto) — o PIX/cartão
      é casado com o pedido, então o valor é confiável e o Completo conta mais que o Básico.
    - Venda pelo WhatsApp (estado 0) e qualquer pedido sem valor pago: R$ 10 fixo (o comprovante do
      WhatsApp não é validado, o valor digitado pode não ser o pago).
    """
    if getattr(venda, 'estado_id', None) == 1000:
        try:
            pago = float(getattr(venda, 'valor_pago', 0) or 0)
        except (TypeError, ValueError):
            pago = 0.0
        if pago > 0:
            return f"{pago:.2f}"
    return VALOR_CONVERSAO_FIXO


_DIAS_NA_PLANILHA = 60  # o Google Ads recusa conversão de clique com mais de 90 dias, e linhas assim travam a importação


def _data_da_linha(valor: str):
    """'2026-10-30 12:00:00 America/Sao_Paulo' (o formato que gravamos) ou só a data. None se não der para ler."""
    texto = (valor or '').strip()
    for tamanho, formato in ((19, "%Y-%m-%d %H:%M:%S"), (10, "%Y-%m-%d")):
        try:
            return datetime.strptime(texto[:tamanho], formato)
        except ValueError:
            continue
    return None


def _linhas_antigas(valores: list, limite: datetime) -> list:
    """Trechos (início, fim) de linhas com Conversion Time anterior ao limite, numerados como na planilha (1 = cabeçalho,
    que nunca sai) e do fim para o começo, para apagar um a um sem deslocar os seguintes. Linha vazia ou com data
    ilegível fica: nunca apaga o que não entende. Não supõe ordem cronológica."""
    trechos = []
    for numero, valor in enumerate(valores[1:], start=2):
        data = _data_da_linha(valor)
        if data is None or data >= limite:
            continue
        if trechos and trechos[-1][1] == numero - 1:
            trechos[-1][1] = numero
        else:
            trechos.append([numero, numero])
    return [tuple(t) for t in reversed(trechos)]


def _limpar_linhas_antigas(ws, agora_sp: datetime) -> tuple:
    """Apaga da aba as conversões com mais de _DIAS_NA_PLANILHA dias, numa única chamada. Devolve quantas saíram e
    quantas ficaram por ter a data ilegível."""
    limite = agora_sp.replace(tzinfo=None) - timedelta(days=_DIAS_NA_PLANILHA)
    valores = ws.col_values(3)
    ilegiveis = sum(1 for v in valores[1:] if (v or '').strip() and _data_da_linha(v) is None)
    trechos = _linhas_antigas(valores, limite)
    if not trechos:
        return 0, ilegiveis
    ws.spreadsheet.batch_update({'requests': [
        {'deleteDimension': {'range': {'sheetId': ws.id, 'dimension': 'ROWS', 'startIndex': inicio - 1, 'endIndex': fim}}}
        for inicio, fim in trechos
    ]})
    return sum(fim - inicio + 1 for inicio, fim in trechos), ilegiveis


def identificador_do_clique(venda) -> tuple:
    """(gclid, wbraid, gbraid) com UM só preenchido: o Google aceita um identificador por conversão e recusa a linha
    que traz mais de um. Vale o gclid; sem ele, o wbraid (iPhone, web); sem os dois, o gbraid (iPhone, app)."""
    gclid, wbraid, gbraid = ((getattr(venda, c, '') or '').strip() for c in ('gclid', 'wbraid', 'gbraid'))
    if gclid:
        return gclid, '', ''
    if wbraid:
        return '', wbraid, ''
    return '', '', gbraid


def exportar_para_google_sheets():
    logger.info("=" * 120)
    logger.info("[FLUXO-GOOGLE-SHEETS] 🎬 Iniciando exportação de GCLIDs para Google Sheets")

    HEADER = ["Google Click ID", "Conversion Name", "Conversion Time", "Conversion Value", "Currency Code", "wbraid", "gbraid"]
    scopes = ["https://www.googleapis.com/auth/spreadsheets"]

    vendas = busca_vendas_pendentes_google_por_dns()
    if not vendas:
        logger.info("[FLUXO-GOOGLE-SHEETS] ✅ Nenhuma venda pendente.")
        return

    grupos = defaultdict(list)
    for venda in vendas:
        if isinstance(venda, dict):
            venda = SimpleNamespace(**venda)
        key = (venda.produto_id, venda.google_sheets_spreadsheet_id,
               venda.google_sheets_sheet_name, venda.google_ads_conversion_name,
               venda.google_sa_env_var)
        grupos[key].append(venda)

    sp_tz = pytz.timezone("America/Sao_Paulo")
    now_sp = datetime.now(sp_tz)

    for (produto_id, spreadsheet_id, sheet_name, conversion_name, sa_env_var), grupo_vendas in grupos.items():
        sa_json = os.getenv(sa_env_var)
        if not sa_json:
            logger.error(f"[FLUXO-GOOGLE-SHEETS] ❌ {sa_env_var} não encontrada — produto {produto_id} ignorado")
            continue
        try:
            creds = Credentials.from_service_account_info(json.loads(sa_json), scopes=scopes)
            gc = gspread.authorize(creds)
            ws = gc.open_by_key(spreadsheet_id).worksheet(sheet_name)

            if not ws.row_values(1):
                ws.insert_row(HEADER, index=1)


            rows = []
            ids = []
            for venda in grupo_vendas:
                if isinstance(venda.data_pagamento, str):
                    try:
                        venda.data_pagamento = datetime.fromisoformat(venda.data_pagamento)
                    except ValueError:
                        venda.data_pagamento = datetime.strptime(venda.data_pagamento, "%Y-%m-%d %H:%M:%S")

                dp = venda.data_pagamento
                if dp.date() > now_sp.date():
                    logger.info(f"[FLUXO-GOOGLE-SHEETS] 📅 venda {venda.id}: data_pagamento futura ({dp.date()}) ajustada para {now_sp.date()} (now_sp)")
                    dp = now_sp

                conversion_time = dp.strftime("%Y-%m-%d %H:%M:%S") + " America/Sao_Paulo"
                conversion_value = valor_conversao(venda)
                gclid, wbraid, gbraid = identificador_do_clique(venda)
                rows.append([gclid, conversion_name, conversion_time, conversion_value, "BRL", wbraid, gbraid])
                ids.append(venda.id)

            ws.append_rows(rows, value_input_option="USER_ENTERED")

            for venda_id in ids:
                marcar_venda_como_enviada_ao_google_ads(venda_id)

            logger.info(f"[FLUXO-GOOGLE-SHEETS] ✅ {len(rows)} GCLIDs exportados — produto {produto_id} / aba '{sheet_name}'")

            # Depois de acrescentar: com as vendas novas na aba, a limpeza nunca apaga todas as linhas abaixo do
            # cabeçalho (com o cabeçalho congelado, a planilha recusaria).
            try:
                removidas, ilegiveis = _limpar_linhas_antigas(ws, now_sp)
                if removidas:
                    logger.info(f"[FLUXO-GOOGLE-SHEETS] 🧹 {removidas} linhas com mais de {_DIAS_NA_PLANILHA} dias removidas — produto {produto_id} / aba '{sheet_name}'")
                if ilegiveis:
                    logger.warning(f"[FLUXO-GOOGLE-SHEETS] ⚠️ {ilegiveis} linhas com Conversion Time ilegível mantidas — produto {produto_id} / aba '{sheet_name}'")
            except Exception as e:  # a limpeza não pode afetar as vendas já enviadas
                logger.error(f"[FLUXO-GOOGLE-SHEETS] ❌ Erro ao limpar linhas antigas — produto {produto_id} / aba '{sheet_name}': {e}\n{traceback.format_exc()}")

        except Exception as e:
            logger.error(f"[FLUXO-GOOGLE-SHEETS] ❌ Erro produto {produto_id} / planilha {spreadsheet_id}: {e}\n{traceback.format_exc()}")
