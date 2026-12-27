import re
import requests
import os
import logging
import pytz
from datetime import datetime
from config import WHATSAPP_API_URL
from database import (
    Pedido, get_whatsapp_token, get_token_env_key, garantir_guid_pedido,
    get_whatsapp_api_url, get_provedor_numero, numero_empresa_operacional, atualizar_status_api_numero,
)
from whatsapp_seguranca import dominio_por_token_env_key

logger = logging.getLogger(__name__)


class ErroTransienteWhatsApp(Exception):
    pass


class ChipForaDoArWhatsApp(ErroTransienteWhatsApp):
    """Número do gateway WhatsApp Web com status_api != CONNECTED (queda, logout, QR pendente).
    Levantada ANTES de tentar enviar, para os fluxos automáticos adiarem o pedido em vez de disparar
    uma rajada de 503 (o pedido continua elegível, pois o estado não avança)."""


def _timeout_envio(phone_number_id: str, midia: bool = False) -> int:
    """Timeout (s) da chamada de envio. Meta: 30 s. Gateway WhatsApp Web: o app precisa esperar mais que o
    pior caso do gateway, senão desiste antes de receber o erro estruturado (is_transient) e o envio pode
    completar sem o app saber. Gateway: texto até 25 s + espera na fila serial do chip; mídia baixa o link
    (30 s) e envia (até 120 s)."""
    if get_provedor_numero(phone_number_id) != 'wpp_web':
        return 30
    return 180 if midia else 60


def _gateway_confirma_conectado(phone_number_id: str) -> bool:
    """Pergunta ao gateway (GET /{id}) se o chip está CONNECTED. Qualquer falha = não confirma."""
    try:
        resp = requests.get(
            f"{get_whatsapp_api_url(phone_number_id)}{phone_number_id}",
            headers={"Authorization": f"Bearer {get_whatsapp_token(phone_number_id)}"},
            timeout=5,
        )
        return resp.ok and resp.json().get('status') == 'CONNECTED'
    except Exception:
        return False


def _exigir_provedor_meta(phone_number_id: str, tag: str, recurso: str):
    if get_provedor_numero(phone_number_id) == 'wpp_web':
        raise ValueError(f"[{tag}] ❌ '{recurso}' só existe na API oficial da Meta; não há no gateway WhatsApp Web "
                         f"(número {phone_number_id}).")


def exigir_numero_operacional(pedido: dict):
    """Só números do gateway (wpp_web): bloqueia o envio quando o chip está fora do ar.

    status_api só é atualizado de hora em hora (e ao parear pelo admin), então um status ruim pode estar
    velho: o chip já voltou e mensagens de clientes chegam. Por isso, com status ruim, o gateway é
    consultado na hora antes de bloquear; se ele confirmar CONNECTED, o status é corrigido e o envio segue.
    O caso inverso (chip caiu e o status ainda diz CONNECTED) cai no 503 transitório do gateway + retry.

    Raises:
        ChipForaDoArWhatsApp: chip do pedido fora do ar (a ação atual não foi enviada).
    """
    phone_number_id = pedido.get('phone_number_id')
    if not phone_number_id or get_provedor_numero(phone_number_id) != 'wpp_web':
        return
    if numero_empresa_operacional(phone_number_id):
        return
    if _gateway_confirma_conectado(phone_number_id):
        atualizar_status_api_numero(phone_number_id, 'CONNECTED')
        logger.info(f"[WHATSAPP-CHIP] ✅ Chip {phone_number_id} confirmado CONNECTED pelo gateway; status_api corrigido.")
        return
    raise ChipForaDoArWhatsApp(
        f"Chip {phone_number_id} fora do ar (status_api != CONNECTED); pedido #{pedido.get('id')} adiado."
    )


def _host_da_base_url(valor: str) -> str:
    """Só o host de uma URL base (APP_BASE_URL=https://x.com/). Diferente do dns_origem (vem de um header do
    cliente, tratado com rigor), este valor é configuração nossa, então tolera esquema, porta, caminho e caixa.
    'http://localhost' (padrão do compose sem APP_BASE_URL) não tem ponto e é recusado adiante."""
    v = re.sub(r'^https?://', '', (valor or '').strip().lower())
    return re.split(r'[/:]', v, maxsplit=1)[0]


_HOSTNAME_RE = re.compile(r'^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$')



def marcar_como_lida(message_id: str, phone_number_id: str = None):

    phone_number_id = phone_number_id or os.getenv('WHATSAPP_PHONE_NUMBER_ID')
    url = f"{get_whatsapp_api_url(phone_number_id)}{phone_number_id}/messages"
    token = get_whatsapp_token(phone_number_id)

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json"
    }

    dados = {
        "messaging_product": "whatsapp",
        "status": "read",
        "message_id": message_id  # wamid.xxx que vem no webhook
    }

    response = requests.post(url, headers=headers, json=dados, timeout=_timeout_envio(phone_number_id))
    response.raise_for_status()
    return response.json()

def enviar_reacao(message_id: str, numero: str, emoji: str, phone_number_id: str = None):
    """Reage a uma mensagem específica do cliente (wamid) em vez de enviar uma mensagem de texto nova."""
    phone_number_id = phone_number_id or os.getenv('WHATSAPP_PHONE_NUMBER_ID')
    url = f"{get_whatsapp_api_url(phone_number_id)}{phone_number_id}/messages"
    token = get_whatsapp_token(phone_number_id)

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json"
    }

    dados = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": numero,
        "type": "reaction",
        "reaction": {
            "message_id": message_id,
            "emoji": emoji
        }
    }

    logger.info(f"[REACAO-ENVIAR] Reagindo a {message_id} para {numero} com '{emoji}'")

    response = requests.post(url, headers=headers, json=dados, timeout=_timeout_envio(phone_number_id))

    if response.status_code == 200:
        id_message = response.json().get('messages', [{}])[0].get('id')
        logger.info(f"[REACAO-ENVIAR] Reação enviada com sucesso! ID da mensagem: {id_message}")
        return id_message

    msg = f"[REACAO-ENVIAR] ❌ Erro ao enviar reação: status={response.status_code} body={response.text}"
    if response.status_code >= 500:
        raise ErroTransienteWhatsApp(msg)
    raise ValueError(msg)


def bloquear_numero_whatsapp(numero: str, phone_number_id: str = None):
    """Bloqueia o contato de fato na Cloud API da Meta (Block Users API), além da flag interna `pedidos.bloqueado`."""
    phone_number_id = phone_number_id or os.getenv('WHATSAPP_PHONE_NUMBER_ID')
    _exigir_provedor_meta(phone_number_id, 'BLOQUEAR-NUMERO', 'block_users')
    url = f"{WHATSAPP_API_URL}{phone_number_id}/block_users"
    token = get_whatsapp_token(phone_number_id)

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json"
    }

    dados = {
        "messaging_product": "whatsapp",
        "block_users": [{"user": numero}]
    }

    logger.info(f"[BLOQUEAR-NUMERO] Bloqueando {numero} na Cloud API")

    response = requests.post(url, headers=headers, json=dados, timeout=30)

    if response.status_code == 200:
        logger.info(f"[BLOQUEAR-NUMERO] Número {numero} bloqueado com sucesso na Cloud API")
        return response.json()

    msg = f"[BLOQUEAR-NUMERO] ❌ Erro ao bloquear número: status={response.status_code} body={response.text}"
    if response.status_code >= 500:
        raise ErroTransienteWhatsApp(msg)
    raise ValueError(msg)


def desbloquear_numero_whatsapp(numero: str, phone_number_id: str = None):
    """Reverte bloquear_numero_whatsapp() — útil caso o bloqueio tenha sido um engano."""
    phone_number_id = phone_number_id or os.getenv('WHATSAPP_PHONE_NUMBER_ID')
    _exigir_provedor_meta(phone_number_id, 'DESBLOQUEAR-NUMERO', 'block_users')
    url = f"{WHATSAPP_API_URL}{phone_number_id}/block_users"
    token = get_whatsapp_token(phone_number_id)

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json"
    }

    dados = {
        "messaging_product": "whatsapp",
        "block_users": [{"user": numero}]
    }

    logger.info(f"[DESBLOQUEAR-NUMERO] Desbloqueando {numero} na Cloud API")

    response = requests.delete(url, headers=headers, json=dados, timeout=30)

    if response.status_code == 200:
        logger.info(f"[DESBLOQUEAR-NUMERO] Número {numero} desbloqueado com sucesso na Cloud API")
        return response.json()

    msg = f"[DESBLOQUEAR-NUMERO] ❌ Erro ao desbloquear número: status={response.status_code} body={response.text}"
    if response.status_code >= 500:
        raise ErroTransienteWhatsApp(msg)
    raise ValueError(msg)


def enviar_audio(pedido: Pedido, url_audio: str):
    if pedido is None:
        raise ValueError("[AUDIO-ENVIAR] Não é possível enviar mensagem sem um pedido associado.")

    phone_number_id = pedido.get('phone_number_id') or os.getenv('WHATSAPP_PHONE_NUMBER_ID')
    url = f"{get_whatsapp_api_url(phone_number_id)}{phone_number_id}/messages"
    token = get_whatsapp_token(phone_number_id)

    headers_reais = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json"
    }

    numero_remetente = pedido.get("contact_to") or pedido.get("contact_phone")

    dados = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": numero_remetente,
        "type": "audio",
        "audio": {
            "link": url_audio,
            "voice": True
        }
    }

    logger.info(f"[AUDIO-ENVIAR] Enviando mensagem para {numero_remetente} com o seguinte payload:")
    logger.info(f"[AUDIO-ENVIAR] dados: {dados}")

    response = requests.post(url, headers=headers_reais, json=dados, timeout=_timeout_envio(phone_number_id, midia=True))

    if response.status_code == 200:
        id_message = response.json().get('messages', [{}])[0].get('id')
        logger.info(f"[AUDIO-ENVIAR] Mensagem enviada com sucesso! ID da mensagem: {id_message}")
        return id_message

    msg = f"[AUDIO-ENVIAR] ❌ Erro ao enviar audio: status={response.status_code} body={response.text}"
    if response.status_code >= 500:
        raise ErroTransienteWhatsApp(msg)
    raise ValueError(msg)

def enviar_mensagem(pedido: Pedido, mensagem: str):
    if pedido is None:
        raise ValueError("[MENSAGEM-ENVIAR] Não é possível enviar mensagem sem um pedido associado.")

    phone_number_id = pedido.get('phone_number_id') or os.getenv('WHATSAPP_PHONE_NUMBER_ID')
    url = f"{get_whatsapp_api_url(phone_number_id)}{phone_number_id}/messages"
    token = get_whatsapp_token(phone_number_id)

    headers_reais = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json"
    }

    numero_remetente = pedido.get("contact_to") or pedido.get("contact_phone")

    dados = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": numero_remetente,
        "type": "text",
        "text": {
            "preview_url": True,
            "body": mensagem
        }
    }

    logger.info(f"[MENSAGEM-ENVIAR] Enviando mensagem para {numero_remetente} com o seguinte payload:")
    logger.info(f"[MENSAGEM-ENVIAR] dados: {dados}")

    response = requests.post(url, headers=headers_reais, json=dados, timeout=_timeout_envio(phone_number_id))

    if response.status_code == 200:
        id_message = response.json().get('messages', [{}])[0].get('id')
        logger.info(f"[MENSAGEM-ENVIAR] Mensagem enviada com sucesso! ID da mensagem: {id_message}")
        return id_message

    msg = f"[MENSAGEM-ENVIAR] ❌ Erro ao enviar mensagem: status={response.status_code} body={response.text}"
    if response.status_code >= 500:
        raise ErroTransienteWhatsApp(msg)
    try:
        is_transient = response.json().get('error', {}).get('is_transient', False)
    except Exception:
        is_transient = False
    if is_transient:
        raise ErroTransienteWhatsApp(msg)
    raise ValueError(msg)


def enviar_template(phone_number_id: str, destino: str, nome: str, parametros: list, payload_botao: str = None,
                    idioma: str = 'pt_BR', video_link: str = None, botao_url: str = None) -> str:
    """Envia um template aprovado da Meta com parâmetros de texto no corpo (posicionais: {{1}}, {{2}}...) e, se houver:
    - payload_botao: a "etiqueta" do botão de resposta rápida 0 — a Meta a devolve no webhook quando a pessoa toca nele;
    - video_link: o vídeo do cabeçalho (template com cabeçalho de vídeo: o vídeo vai em todo envio — o da aprovação é
      só exemplo). Endereço público https, mp4 até 16 MB; a Meta o baixa;
    - botao_url: o final do endereço do botão de link 0 (o {{1}} da URL dinâmica cadastrada no template).
    Devolve o wamid. Mesmo endereço/token dos outros envios (no dev: endereço morto, nunca chega à Meta).
    Template só existe na API oficial: número do gateway (wpp_web) é recusado. Falha de rede = erro transitório."""
    if get_provedor_numero(phone_number_id) == 'wpp_web':
        raise ValueError(f"[TEMPLATE-ENVIAR] {nome}: o número {phone_number_id} é do gateway (wpp_web), sem templates")
    url = f"{get_whatsapp_api_url(phone_number_id)}{phone_number_id}/messages"
    componentes = []
    if video_link:
        componentes.append({"type": "header", "parameters": [{"type": "video", "video": {"link": video_link}}]})
    componentes.append({"type": "body", "parameters": [{"type": "text", "text": str(p)} for p in parametros]})
    if payload_botao:
        componentes.append({"type": "button", "sub_type": "quick_reply", "index": "0",
                            "parameters": [{"type": "payload", "payload": payload_botao}]})
    if botao_url:
        componentes.append({"type": "button", "sub_type": "url", "index": "0",
                            "parameters": [{"type": "text", "text": str(botao_url)}]})
    dados = {
        "messaging_product": "whatsapp", "recipient_type": "individual", "to": destino, "type": "template",
        "template": {"name": nome, "language": {"code": idioma}, "components": componentes},
    }
    logger.info(f"[TEMPLATE-ENVIAR] {nome} para {destino} pelo número {phone_number_id}")
    try:
        response = requests.post(url, json=dados, timeout=_timeout_envio(phone_number_id), headers={
            "Authorization": f"Bearer {get_whatsapp_token(phone_number_id)}",
            "Content-Type": "application/json; charset=utf-8", "Accept": "application/json"})
    except requests.exceptions.RequestException as e:
        raise ErroTransienteWhatsApp(f"[TEMPLATE-ENVIAR] ❌ {nome}: falha de rede ({e})") from e
    if response.status_code == 200:
        return response.json().get('messages', [{}])[0].get('id')
    msg = f"[TEMPLATE-ENVIAR] ❌ {nome}: status={response.status_code} body={response.text}"
    try:
        is_transient = response.json().get('error', {}).get('is_transient', False)
    except Exception:
        is_transient = False
    if response.status_code >= 500 or is_transient:
        raise ErroTransienteWhatsApp(msg)
    raise ValueError(msg)

def montar_link_estante(pedido: dict, caminho: str = '/pedido') -> str:
    """Monta o link absoluto da Estante (`<caminho>/<guid>`) usando o domínio do
    número que está enviando (resolvido via token_env_key cadastrado em
    telefones_produto). Número do gateway (wpp_web): dns_origem do pedido, ou APP_BASE_URL
    quando o cliente veio direto pelo WhatsApp (sem dns_origem).

    `caminho` default '/pedido' é a estante v1; o dispatcher de 'enviar_produto'
    (`app/fluxos/_executor_acao.py`) passa '/pedido2' quando a ação está marcada pro
    piloto da estante v2 (ver plano peaceful-seeking-pizza.md).
    """
    guid = pedido.get('guid') or garantir_guid_pedido(pedido['id'])
    phone_number_id = pedido.get('phone_number_id') or os.getenv('WHATSAPP_PHONE_NUMBER_ID')
    if get_provedor_numero(phone_number_id) == 'wpp_web':
        # Chip do gateway não tem token por domínio (todos usam o mesmo GATEWAY_TOKEN_WPP). O domínio do link é o de
        # onde o cliente veio (pedidos.dns_origem, gravado no clique da landing/checkout). Cliente que mandou mensagem
        # direto ao WhatsApp não tem dns_origem: cai no domínio de APP_BASE_URL (o mesmo que o e-mail de entrega e os
        # follow-ups da web já usam para montar links).
        dominio = (pedido.get('dns_origem') or '').split(':')[0].strip().lower()
        if not _HOSTNAME_RE.match(dominio):
            base_url = os.getenv('APP_BASE_URL', '')
            padrao = _host_da_base_url(base_url)
            if not _HOSTNAME_RE.match(padrao):
                raise ValueError(
                    f"[LINK-ESTANTE] ❌ Pedido {pedido.get('id')} sem dns_origem válido ({dominio!r}) e APP_BASE_URL "
                    f"sem domínio válido no .env ({base_url!r}); número wpp_web ({phone_number_id}) não tem "
                    f"domínio para montar o link."
                )
            dominio = padrao
        return f"https://{dominio}{caminho}/{guid}"
    env_key = get_token_env_key(phone_number_id)
    dominio = dominio_por_token_env_key(env_key)
    if not dominio:
        raise ValueError(
            f"[LINK-ESTANTE] ❌ Domínio não mapeado para '{env_key}' (phone_number_id={phone_number_id}). "
            f"Cadastre o host correspondente em whatsapp_seguranca._HOST_ACCESS_TOKEN_MAP."
        )
    return f"https://{dominio}{caminho}/{guid}"


def enviar_botao_link(pedido: Pedido, texto: str, url: str, texto_botao: str):
    """Envia mensagem de sessão (Cloud API) com botão nativo de link (interactive/cta_url).
    Não precisa de template aprovado pela Meta, mas só funciona dentro da janela de 24h.
    """
    if pedido is None:
        raise ValueError("[BOTAO-LINK-ENVIAR] Não é possível enviar mensagem sem um pedido associado.")

    phone_number_id = pedido.get('phone_number_id') or os.getenv('WHATSAPP_PHONE_NUMBER_ID')
    url_api = f"{get_whatsapp_api_url(phone_number_id)}{phone_number_id}/messages"
    token = get_whatsapp_token(phone_number_id)

    headers_reais = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json"
    }

    numero_remetente = pedido.get("contact_to") or pedido.get("contact_phone")

    dados = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": numero_remetente,
        "type": "interactive",
        "interactive": {
            "type": "cta_url",
            "body": {"text": texto},
            "action": {
                "name": "cta_url",
                "parameters": {"display_text": texto_botao, "url": url}
            }
        }
    }

    logger.info(f"[BOTAO-LINK-ENVIAR] Enviando botão de link para {numero_remetente} com o seguinte payload:")
    logger.info(f"[BOTAO-LINK-ENVIAR] dados: {dados}")

    response = requests.post(url_api, headers=headers_reais, json=dados, timeout=_timeout_envio(phone_number_id))

    if response.status_code == 200:
        id_message = response.json().get('messages', [{}])[0].get('id')
        logger.info(f"[BOTAO-LINK-ENVIAR] Mensagem enviada com sucesso! ID da mensagem: {id_message}")
        return id_message

    msg = f"[BOTAO-LINK-ENVIAR] ❌ Erro ao enviar botão de link: status={response.status_code} body={response.text}"
    if response.status_code >= 500:
        raise ErroTransienteWhatsApp(msg)
    try:
        is_transient = response.json().get('error', {}).get('is_transient', False)
    except Exception:
        is_transient = False
    if is_transient:
        raise ErroTransienteWhatsApp(msg)
    raise ValueError(msg)


def enviar_mensagem_digitando(message_id: str, phone_number_id: str = None):
    if message_id is None:
        raise ValueError("[MENSAGEM-DIGITANDO] Não é possível enviar mensagem sem um ID de mensagem associado.")

    phone_number_id = phone_number_id or os.getenv('WHATSAPP_PHONE_NUMBER_ID')
    url = f"{get_whatsapp_api_url(phone_number_id)}{phone_number_id}/messages"
    token = get_whatsapp_token(phone_number_id)

    headers_reais = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json"
    }

    dados = {
        "messaging_product": "whatsapp",
        "status": "read",
        "message_id": message_id,
        "typing_indicator": {
            "type": "text"
        }
    }

    logger.info(f"[MENSAGEM-DIGITANDO] Enviando status de digitando para a mensagem ID {message_id} com o seguinte payload:")
    logger.info(f"[MENSAGEM-DIGITANDO] dados: {dados}")

    response = requests.post(url, headers=headers_reais, json=dados, timeout=_timeout_envio(phone_number_id))

    if response.status_code == 200:
        id_message = response.json().get('messages', [{}])[0].get('id')
        logger.info(f"[MENSAGEM-DIGITANDO] Mensagem enviada com sucesso! ID da mensagem: {id_message}")
        return id_message

    raise ValueError(f"[MENSAGEM-DIGITANDO] ❌ Erro ao enviar digitando: status={response.status_code} body={response.text}")


def enviar_documento(pedido: Pedido, url_documento: str, caption: str, filename: str):
    if pedido is None:
        raise ValueError("[DOCUMENTO-ENVIAR] Não é possível enviar mensagem sem um pedido associado.")

    phone_number_id = pedido.get('phone_number_id') or os.getenv('WHATSAPP_PHONE_NUMBER_ID')
    url = f"{get_whatsapp_api_url(phone_number_id)}{phone_number_id}/messages"
    token = get_whatsapp_token(phone_number_id)

    headers_reais = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json"
    }

    numero_remetente = pedido.get("contact_to") or pedido.get("contact_phone")

    dados = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": numero_remetente,
        "type": "document",
        "document": {
            "link": url_documento,
            "filename": filename,
            "caption": caption
        }
    }

    logger.info(f"[DOCUMENTO-ENVIAR] Enviando mensagem para {numero_remetente} com o seguinte payload:")
    logger.info(f"[DOCUMENTO-ENVIAR] dados: {dados}")

    response = requests.post(url, headers=headers_reais, json=dados, timeout=_timeout_envio(phone_number_id, midia=True))

    if response.status_code == 200:
        id_message = response.json().get('messages', [{}])[0].get('id')
        logger.info(f"[DOCUMENTO-ENVIAR] Mensagem enviada com sucesso! ID da mensagem: {id_message}")
        return id_message

    msg = f"[DOCUMENTO-ENVIAR] ❌ Erro ao enviar documento: status={response.status_code} body={response.text}"
    if response.status_code >= 500:
        raise ErroTransienteWhatsApp(msg)
    raise ValueError(msg)

LIMITE_LEGENDA_IMAGEM = 1024  # Meta e gateway (api-wpp-web) recusam legenda maior


def normalizar_legenda(texto: str | None) -> str:
    """Legenda como o WhatsApp conta: sem espaços nas pontas e quebra de linha '\\n' (formulário manda '\\r\\n')."""
    return (texto or '').replace('\r\n', '\n').strip()


def enviar_imagem(pedido: Pedido, url_imagem: str, caption: str = ''):
    """Envia uma imagem; `caption` (opcional) vai como legenda na MESMA mensagem — Meta e gateway
    aceitam. Juntar imagem + texto numa mensagem só reduz o custo. Legenda acima do limite é cortada
    (com log) em vez de derrubar o envio: a cliente recebe a imagem de qualquer jeito."""
    if pedido is None:
        raise ValueError("[IMAGEM-ENVIAR] Não é possível enviar mensagem sem um pedido associado.")

    phone_number_id = pedido.get('phone_number_id') or os.getenv('WHATSAPP_PHONE_NUMBER_ID')
    url = f"{get_whatsapp_api_url(phone_number_id)}{phone_number_id}/messages"
    token = get_whatsapp_token(phone_number_id)

    headers_reais = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json"
    }

    numero_remetente = pedido.get("contact_to") or pedido.get("contact_phone")

    dados = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": numero_remetente,
        "type": "image",
        "image": {
            "link": url_imagem
        }
    }
    legenda = normalizar_legenda(caption)
    if len(legenda) > LIMITE_LEGENDA_IMAGEM:
        logger.warning(f"[IMAGEM-ENVIAR] ⚠️ Legenda com {len(legenda)} caracteres cortada em "
                       f"{LIMITE_LEGENDA_IMAGEM} (pedido #{pedido.get('id')}).")
        legenda = legenda[:LIMITE_LEGENDA_IMAGEM - 1].rstrip() + '…'
    if legenda:
        dados["image"]["caption"] = legenda

    logger.info(f"[IMAGEM-ENVIAR] Enviando mensagem para {numero_remetente} com o seguinte payload:")
    logger.info(f"[IMAGEM-ENVIAR] dados: {dados}")

    response = requests.post(url, headers=headers_reais, json=dados, timeout=_timeout_envio(phone_number_id, midia=True))

    if response.status_code == 200:
        id_message = response.json().get('messages', [{}])[0].get('id')
        logger.info(f"[IMAGEM-ENVIAR] Mensagem enviada com sucesso! ID da mensagem: {id_message}")
        return id_message

    msg = f"[IMAGEM-ENVIAR] ❌ Erro ao enviar imagem: status={response.status_code} body={response.text}"
    if response.status_code >= 500:
        raise ErroTransienteWhatsApp(msg)
    raise ValueError(msg)


def enviar_produto_whatsapp(pedido: dict, template_name: str, language: str,
                            doc_url: str, doc_filename: str, body_params: list) -> str:
    """
    Envia uma WhatsApp Template Message com documento no header e parâmetros de texto no body.
    Usado para iniciar conversas pelo sistema (ex: entrega de ebook após compra web),
    onde a API exige templates pré-aprovados pois não há janela de 24h ativa.
    """
    phone_number_id = pedido.get('phone_number_id') or os.getenv('WHATSAPP_PHONE_NUMBER_ID')
    if get_provedor_numero(phone_number_id) == 'wpp_web':
        raise ValueError(
            f"[PRODUTO-WHATSAPP] ❌ Template não existe no gateway WhatsApp Web (número {phone_number_id}). "
            f"Troque a ação 'enviar_produto_whatsapp' por 'enviar_produto' ou 'enviar_mensagem' neste fluxo."
        )
    url = f"{WHATSAPP_API_URL}{phone_number_id}/messages"
    token = get_whatsapp_token(phone_number_id)

    headers_reais = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json"
    }

    numero_remetente = pedido.get("contact_to") or pedido.get("contact_phone")

    dados = {
        "messaging_product": "whatsapp",
        "to": numero_remetente,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": language or "pt_BR"},
            "components": [
                {
                    "type": "header",
                    "parameters": [
                        {"type": "document", "document": {
                            "link": doc_url,
                            "filename": doc_filename
                        }}
                    ]
                },
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": p} for p in body_params
                    ]
                }
            ]
        }
    }

    logger.info(f"[TEMPLATE-ENVIAR] Enviando template '{template_name}' para {numero_remetente}")
    logger.info(f"[TEMPLATE-ENVIAR] dados: {dados}")

    response = requests.post(url, headers=headers_reais, json=dados, timeout=30)

    if response.status_code == 200:
        id_message = response.json().get('messages', [{}])[0].get('id')
        logger.info(f"[TEMPLATE-ENVIAR] Template enviado com sucesso! ID: {id_message}")
        return id_message

    msg = f"[TEMPLATE-ENVIAR] ❌ Erro ao enviar template: status={response.status_code} body={response.text}"
    if response.status_code >= 500:
        raise ErroTransienteWhatsApp(msg)
    raise ValueError(msg)


def notificar_admin_pedido(pedido: dict, mensagem: str):
    """Envia notificação ao admin pelo mesmo número WhatsApp do produto (phone_number_id do pedido)."""
    admin_phone = os.getenv('ADMIN_WHATSAPP_NUMBER', '').replace('+', '')
    if not admin_phone:
        logger.warning("[NOTIF-ADMIN] ADMIN_WHATSAPP_NUMBER não configurado — notificação ignorada")
        return
    pedido_admin = {
        'phone_number_id': pedido.get('phone_number_id'),
        'contact_phone': admin_phone,
    }
    try:
        enviar_mensagem(pedido_admin, mensagem)
        logger.info(f"[NOTIF-ADMIN] ✅ Notificação enviada para {admin_phone}")
    except Exception as e:
        logger.error(f"[NOTIF-ADMIN] ❌ Falha ao notificar admin: {e}")


def notificar_admin_via_template(pedido: dict, nome_produto: str, mensagem: str):
    """
    Envia notificação ao admin usando o template 'administrativa_resposta'.
    Usa phone_number_id fixo (974838442380155) onde o template está aprovado,
    independente do produto. Obrigatório para mensagens fora da janela de 24h.
    Parâmetros do template: {{1}} pedido, {{2}} nome_produto, {{3}} mensagem.
    """
    admin_phone = os.getenv('ADMIN_WHATSAPP_NUMBER', '').replace('+', '')
    if not admin_phone:
        logger.warning("[NOTIF-ADMIN-TEMPLATE] ADMIN_WHATSAPP_NUMBER não configurado — ignorado")
        return

    ADMIN_PHONE_NUMBER_ID = '974838442380155'
    url = f"{WHATSAPP_API_URL}{ADMIN_PHONE_NUMBER_ID}/messages"
    token = os.getenv('WHATSAPP_ACCESS_TOKEN', '')
    pedido_num = f"#{pedido.get('id', '?')}"

    dados = {
        "messaging_product": "whatsapp",
        "to": admin_phone,
        "type": "template",
        "template": {
            "name": "administrativa_resposta",
            "language": {"code": "pt_BR"},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": pedido_num},
                        {"type": "text", "text": nome_produto or "Desconhecido"},
                        {"type": "text", "text": mensagem[:1024]},
                    ]
                }
            ]
        }
    }

    try:
        response = requests.post(url, headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        }, json=dados, timeout=10)
        if response.status_code == 200:
            logger.info(f"[NOTIF-ADMIN-TEMPLATE] ✅ Enviado para {admin_phone} — pedido {pedido_num}")
        else:
            logger.error(f"[NOTIF-ADMIN-TEMPLATE] ❌ Erro {response.status_code}: {response.text}")
    except Exception as e:
        logger.error(f"[NOTIF-ADMIN-TEMPLATE] ❌ Exceção: {e}")


def notificar_admin_erro_sistema(descricao: str, log: str = "log_worker"):
    """
    Notifica o admin via template 'administrativa_erro_sistema' quando um worker falha.
    Parâmetros do template: {{1}} momento (horário SP), {{2}} descrição breve.
    """
    return  # temporariamente desabilitado — rate limit
    admin_phone = os.getenv('ADMIN_WHATSAPP_NUMBER', '').replace('+', '')
    if not admin_phone:
        logger.warning("[NOTIF-ADMIN-ERRO-SISTEMA] ADMIN_WHATSAPP_NUMBER não configurado — ignorado")
        return

    momento = datetime.now(pytz.timezone('America/Sao_Paulo')).strftime('%d/%m %H:%M')
    descricao = f"{descricao} | log: {log}"

    ADMIN_PHONE_NUMBER_ID = '974838442380155'
    url = f"{WHATSAPP_API_URL}{ADMIN_PHONE_NUMBER_ID}/messages"
    token = os.getenv('WHATSAPP_ACCESS_TOKEN', '')

    dados = {
        "messaging_product": "whatsapp",
        "to": admin_phone,
        "type": "template",
        "template": {
            "name": "administrativa_erro_sistema",
            "language": {"code": "pt_BR"},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": momento},
                        {"type": "text", "text": descricao[:512]},
                    ]
                }
            ]
        }
    }

    try:
        response = requests.post(url, headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        }, json=dados, timeout=10)
        if response.status_code == 200:
            logger.info(f"[NOTIF-ADMIN-ERRO-SISTEMA] ✅ Enviado para {admin_phone} — {descricao[:80]}")
        else:
            logger.error(f"[NOTIF-ADMIN-ERRO-SISTEMA] ❌ Erro {response.status_code}: {response.text}")
    except Exception as e:
        logger.error(f"[NOTIF-ADMIN-ERRO-SISTEMA] ❌ Exceção: {e}")


def criar_notificacao_admin(pedido_id: int, produto_id: int, motivo: str, mensagem: str = '',
                            mesmo_em_analise: bool = False) -> None:
    """Persiste notificação para o admin no banco em vez de enviar WhatsApp. `mesmo_em_analise` grava mesmo com
    outra notificação aberta no pedido (usado para risco à vida, que não pode sumir atrás de um estorno)."""
    from database import criar_notificacao_pedido
    try:
        criada = criar_notificacao_pedido(pedido_id, produto_id, motivo, mensagem, mesmo_em_analise=mesmo_em_analise)
        if criada:
            logger.info(f"[NOTIF-ADMIN] 📋 Notificação criada — pedido #{pedido_id} | motivo: {motivo}")
        else:
            logger.info(f"[NOTIF-ADMIN] ℹ️ Pedido #{pedido_id} já em análise; notificação ignorada")
    except Exception as e:
        logger.error(f"[NOTIF-ADMIN] ❌ Erro ao criar notificação: {e}")
