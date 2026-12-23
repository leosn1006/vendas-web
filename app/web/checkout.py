"""
Serviço de Web Checkout — orquestra BB Pay e banco de dados.

Isolado de app.py para manter as rotas Flask como roteadores puros.
"""
import base64
import io
import logging
import os
import re
import shutil
from datetime import datetime, timedelta

import qrcode as qrcode_lib

logger = logging.getLogger(__name__)

COOKIE_MAX_AGE_FUNIL = 86400  # 24h — alinhado à validade do PIX do BB Pay (gerar_pix: expiracao = now + 24h)


# Clique do Google: gclid, ou wbraid/gbraid (iPhone, no lugar do gclid). Vão juntos para a planilha do Ads, que
# usa um só por linha (fluxo_upload_google_ads.identificador_do_clique).
CLIQUE_GOOGLE = ('gclid', 'wbraid', 'gbraid')


def _clique_google(origem) -> tuple:
    """Os três como o banco os guarda (da_url corta em 255): a URL e o rascunho se comparam iguais no F5."""
    from database import da_url
    return tuple(da_url(origem.get(c)) for c in CLIQUE_GOOGLE)


def _clique_novo_no_rascunho(args, pedido: dict, clique: dict | None) -> bool:
    """A visita traz um clique que substitui o do rascunho? Sem clique na URL (ex.: navegou da landing para o
    checkout, link da bio), mantém a campanha que já está no pedido. O mesmo clique de novo (F5) não troca nada."""
    from meta_clique import fbclid_do_fbc

    google = _clique_google(args)
    if any(google):
        return google != _clique_google(pedido)
    if clique:
        if any(_clique_google(pedido)):
            return True
        if clique['fbclid']:
            return clique['fbclid'] != fbclid_do_fbc(pedido.get('fbc'))  # o mesmo fbclid é F5
        return clique['campaignid'] != (pedido.get('campaignid') or '')
    return False


def _clique_meta_do_corpo(body: dict, produto_id: int) -> dict | None:
    """Pedido criado sem rascunho: o clique da Meta vem no corpo do checkout (utmData)."""
    from meta_clique import clique_meta, registrar_campanha_meta

    clique = clique_meta(body, chave_campanha='campaignid')
    if clique:
        registrar_campanha_meta(produto_id, clique['campaignid'], venda_web=True)
    return clique


def _gravar_navegador(pedido_id: int) -> None:
    """IP e navegador vão no evento da Meta. Falha aqui nunca derruba o checkout."""
    try:
        from flask import request
        from database import gravar_clique_pedido
        from meta_clique import ip_e_navegador

        ip, navegador = ip_e_navegador(request)
        gravar_clique_pedido(pedido_id, ip=ip, navegador=navegador)
    except Exception as e:
        logger.error(f'[WEB-CHECKOUT] Erro ao gravar IP e navegador do pedido #{pedido_id}: {e}')


def rastrear_visita_funil(request_obj, produto_id: int, estado_novo: int, cookie_prefixo: str = 'pedido_web') -> int:
    """
    Cria ou reaproveita um pedido "não finalizado" (estado 1004 = chegou na página de vendas,
    1003 = chegou no checkout) pra essa visita, usando um cookie por produto
    (`<cookie_prefixo>_<produto_id>`). Mesma ideia do fluxo WhatsApp (`criar_pedido`), que já
    cria um pedido no clique do botão, antes de qualquer identidade do cliente.

    `cookie_prefixo` isola o cookie do checkout v2 (/pay2/<produto_id>, prefixo
    'pedido_web_v2') do checkout v1 (/pay/<produto_id>, prefixo default 'pedido_web') — sem
    isso, visitar os dois checkouts do mesmo produto na mesma janela de 24h reaproveitaria a
    mesma linha de pedido rascunho entre as duas variantes, corrompendo a marcação de
    variante_checkout do teste A/B.

    - Se o cookie aponta pra um pedido desse produto ainda em 1004/1003: reaproveita a mesma
      linha (evita criar um pedido novo a cada F5), avançando pra `estado_novo` se for o caso
      (nunca regride de 1003 de volta pra 1004).
    - Senão: cria um pedido novo em `estado_novo`, só com dados de campanha da querystring
      (sem nome/e-mail — isso só é preenchido em `finalizar_pedido_web`, no Finalizar Compra).

    Retorna o pedido_id. Quem chamar deve gravar/renovar o cookie na resposta com esse valor.
    """
    from database import (get_pedido_nao_finalizado, avancar_pedido_web, criar_pedido_web_inicial,
                          atualizar_campanha_rascunho)
    from meta_clique import clique_meta, registrar_campanha_meta

    cookie_nome = f'{cookie_prefixo}_{produto_id}'
    pedido_id_cookie = request_obj.cookies.get(cookie_nome, '')
    args = request_obj.args
    clique = clique_meta(args)
    if clique:
        registrar_campanha_meta(produto_id, clique['campaignid'], venda_web=True)

    if pedido_id_cookie.isdigit():
        pedido = get_pedido_nao_finalizado(int(pedido_id_cookie), produto_id)
        if pedido:
            if pedido['estado_id'] == 1004 and estado_novo == 1003:
                avancar_pedido_web(pedido['id'], 1003)
            # Voltou por outro anúncio: vale o último clique, e campanha, gclid e fbc trocam juntos (a venda vai
            # para um canal só).
            if _clique_novo_no_rascunho(args, pedido, clique):
                atualizar_campanha_rascunho(
                    pedido['id'], gclid=args.get('gclid', ''), wbraid=args.get('wbraid', ''),
                    gbraid=args.get('gbraid', ''), campaignid=args.get('gad_campaignid', ''),
                    adgroupid=args.get('adgroupid', ''), creative=args.get('creative', ''),
                    matchtype=args.get('matchtype', ''), device=args.get('device', ''),
                    placement=args.get('placement', ''), video_id=args.get('video_id', ''),
                    fbc=clique['fbc'] if clique else None)
            return pedido['id']

    dns_origem = (request_obj.headers.get('X-Forwarded-Host') or request_obj.host or '').split(':')[0].lower()
    return criar_pedido_web_inicial(
        produto_id, estado_novo, dns_origem=dns_origem,
        gclid=args.get('gclid', ''),
        wbraid=args.get('wbraid', ''),
        gbraid=args.get('gbraid', ''),
        campaignid=args.get('gad_campaignid', ''),
        adgroupid=args.get('adgroupid', ''),
        creative=args.get('creative', ''),
        matchtype=args.get('matchtype', ''),
        device=args.get('device', ''),
        placement=args.get('placement', ''),
        video_id=args.get('video_id', ''),
        fbc=clique['fbc'] if clique else None,
    )


def pedido_do_plano(pedido: dict, plano: dict) -> bool:
    """O pedido pode ser retomado/reaproveitado neste plano? Rascunho (1003/1004) ainda não tem plano:
    serve para qualquer um. Pedido de antes da migration 085 (plano_id NULL) conta como do plano padrão."""
    if pedido['estado_id'] in (1003, 1004):
        return True
    if pedido.get('plano_id') is None:
        return bool(plano.get('padrao'))
    return pedido['plano_id'] == plano['id']


def get_pedido_finalizado_via_cookie(request_obj, produto_id: int, cookie_prefixo: str = 'pedido_web'):
    """
    Verifica se o cookie pedido_web_<produto_id> aponta pra um pedido que já saiu da
    pré-identificação (1000 pago, 1001 identidade preenchida, 1002 aguardando pix,
    1005 aguardando autorização de cartão, 1006 cartão negado nesta tentativa).
    Usado por /pay/<produto_id> pra decidir se redireciona pro fluxo de retomada
    (?pedido=<id>, já tratado pelo JS de checkout.html) em vez de criar um pedido
    1003 novo via rastrear_visita_funil.

    Retorna o pedido_id nesse caso, ou None (cookie ausente/expirado, pedido de
    outro produto, ou ainda em 1004/1003 — segue fluxo normal).
    """
    from database import get_pedido

    cookie_nome = f'{cookie_prefixo}_{produto_id}'
    pedido_id_cookie = request_obj.cookies.get(cookie_nome, '')
    if not pedido_id_cookie.isdigit():
        return None

    pedido = get_pedido(int(pedido_id_cookie))
    if pedido and pedido['produto_id'] == produto_id and pedido['estado_id'] in (1000, 1001, 1002, 1005, 1006, 1007):
        return pedido['id']
    return None


def _formatar_documento(numero: str, tipo: int) -> str:
    """Formata CPF ou CNPJ. Suporta CNPJ alfanumérico (Receita Federal jun/2026)."""
    d = re.sub(r'[^A-Za-z0-9]', '', str(numero))
    if tipo == 1 and len(d) == 11:   # CPF
        return f'{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}'
    if tipo == 2 and len(d) == 14:   # CNPJ
        return f'{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}'
    return d


def formatar_cnpj(cnpj) -> str:
    """CNPJ com pontuação (aceita o alfanumérico); '' se não tiver 14 caracteres (rodapé e termos não mostram)."""
    d = re.sub(r'[^A-Za-z0-9]', '', str(cnpj or ''))
    return _formatar_documento(d, 2) if len(d) == 14 else ''


def _gerar_qrcode_base64(texto: str) -> str:
    img = qrcode_lib.make(texto)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return base64.b64encode(buf.getvalue()).decode()


def _erro_validacao_email(body: dict):
    """
    Checagem de e-mail compartilhada por gerar_pix e gerar_cartao — defesa contra bypass
    do client (o form já bloqueia isso antes de chamar a API). Retorna o dict de erro pronto
    pra jsonify, ou None se o e-mail passou.
    """
    from web.email_validacao import validar_email

    checagem = validar_email(body.get('email', ''))
    if not checagem['valido']:
        return {'erro_validacao': True, 'campo': 'email', 'motivo': checagem['motivo']}
    return None


def _erro_musica(plano, body: dict, produto_id: int):
    """Plano do produto Música: só se compra a partir de uma prévia pronta — o token vem do link (?musica=,
    repassado no payload; nunca é buscado pelo pedido_id do corpo, que vem do navegador). Devolve o dict de
    erro para o front (ou None se está tudo certo)."""
    from musica.dominio.recursos import plano_vende_musica   # sem dependências: não derruba o checkout dos e-books
    if not plano_vende_musica(plano):
        return None
    from musica.integracao import Recusa, conferir_para_checkout
    try:
        conferir_para_checkout(body.get('musica'), produto_id, plano)
    except Recusa as recusa:
        return {'musica_invalida': True, 'mensagem': recusa.mensagem}
    return None


def _vincular_musica(plano, body: dict, pedido_id: int, produto_id: int) -> None:
    """Grava qual música este pedido compra (é por ela que o pagamento libera a música)."""
    from musica.dominio.recursos import plano_vende_musica
    if not plano_vende_musica(plano):
        return
    try:
        from musica.integracao import vincular_ao_pedido
        vincular_ao_pedido(body.get('musica'), pedido_id, produto_id, body.get('whatsapp'), body.get('ddi') or '55',
                           plano=plano)
    except Exception as e:
        # Já conferido por _erro_musica antes de criar o pedido: só uma corrida (ex.: outra aba comprou).
        # A reconciliação não acharia a música — avisa para o atendimento.
        logger.error(f'[WEB-CHECKOUT] ❌ Pedido #{pedido_id} sem música vinculada: {e}')


def _whatsapp_do_checkout(body: dict) -> str:
    """WhatsApp digitado no checkout (opcional) no formato do webhook: DDI na frente (vem do
    front, padrão 55) e celular BR sem o 9º dígito. Vazio se ela não preencheu."""
    ddi = re.sub(r'\D', '', body.get('ddi') or '55') or '55'
    fone = re.sub(r'\D', '', body.get('whatsapp') or '')
    if not fone:
        return ''
    if ddi == '55':
        # Brasil: DDD + número (10/11 dígitos) ainda não tem o DDI — olhar só o prefixo
        # confundiria o DDD 55 (RS) com o DDI.
        if len(fone) in (10, 11):
            fone = '55' + fone
        if len(fone) == 13 and fone.startswith('55') and fone[4] == '9':  # 5561981163324 → 556181163324
            fone = fone[:4] + fone[5:]
    elif not fone.startswith(ddi):
        fone = ddi + fone
    return fone


# Pedido de teste da equipe (Leo, Bruno): e-mail ou WhatsApp do checkout em CHECKOUT_CONTATOS_TESTE (no .env, nunca
# no código — o repositório é público) paga R$ 1,00 por qualquer plano, sem bumps cobrados e em 1x no cartão.
VALOR_PEDIDO_TESTE = 1.00


def _email_normalizado(email) -> str:
    """Minúsculo e sem o sufixo +algo (fulano+teste3@gmail.com = fulano@gmail.com). Vazio se não for e-mail."""
    usuario, arroba, dominio = str(email or '').strip().lower().partition('@')
    return f'{usuario.split("+")[0]}@{dominio}' if arroba and usuario and dominio else ''


def _eh_contato_de_teste(body: dict) -> bool:
    """E-mail OU WhatsApp do corpo está em CHECKOUT_CONTATOS_TESTE (separados por vírgula). O telefone dos dois lados
    passa pela mesma normalização do checkout (DDI 55 e sem o 9º dígito): com ou sem +55, com ou sem o 9, bate."""
    contatos = [c.strip() for c in os.getenv('CHECKOUT_CONTATOS_TESTE', '').split(',') if c.strip()]
    if not contatos:
        return False
    emails = {_email_normalizado(c) for c in contatos if '@' in c} - {''}
    fones = {_whatsapp_do_checkout({'whatsapp': c}) for c in contatos if '@' not in c} - {'', None}
    email = _email_normalizado(body.get('email'))
    fone = _whatsapp_do_checkout(body)
    return bool(email and email in emails) or bool(fone and fone in fones)


def _phone_number_id_do_produto(produto_id: int) -> str:
    from database import get_phone_number_id_produto
    return get_phone_number_id_produto(produto_id) or os.getenv('WHATSAPP_PHONE_NUMBER_ID', '')


def gerar_pix(body: dict, url_base: str = '', dns_origem: str = '') -> dict:
    """
    Cria um pedido em `pedidos` (estado 1001) e gera uma solicitação PIX no BB Pay.

    Retorna dict pronto para jsonify com:
      txid, qrcode_texto, qrcode_base64, url_bbpay, valor, pedido_id
      (ou fallback=True em caso de falha no BB Pay)
    """
    from web.bb_pay import criar_solicitacao
    from database import (get_produto_disponivel_web, resolver_plano_checkout,
                          criar_pedido_web_unificado, atualizar_pedido_solicitacao_bb,
                          criar_itens_pedido_web,
                          listar_bumps_validos, get_pedido_nao_finalizado, finalizar_pedido_web)

    erro = _erro_validacao_email(body)
    if erro:
        return erro

    produto_id = int(body.get('produto_id', 1))
    produto = get_produto_disponivel_web(produto_id)
    plano, valor_principal = resolver_plano_checkout(produto_id, body.get('plano') or None)
    if not produto or not plano:
        # Defesa: a página de checkout já bloqueia plano que não está à venda antes de chegar
        # aqui — isso só acontece numa corrida rara (ex: admin desativa o plano entre o
        # carregamento da página e o envio do form) ou com payload adulterado.
        logger.error(f'[WEB-CHECKOUT] Produto #{produto_id} sem o plano {body.get("plano")!r} à venda ao gerar Pix.')
        return {'fallback': True}
    numero_convenio = int(produto.get('numero_convenio_bb', 0)) if produto else 0

    # Desconto de oferta (popup/Estante, migration 083): só com o token assinado do link, e o valor
    # vem do banco — nunca do cliente. Sem token, preço cheio.
    from web.oferta import desconto_da_oferta, gravar_desconto_pedido, oferta_divergente
    desconto = desconto_da_oferta(body.get('oferta'), plano, valor_principal)
    divergente = oferta_divergente(body, desconto)
    if divergente:
        return divergente
    valor_principal = round(valor_principal - desconto, 2)
    teste = _eh_contato_de_teste(body)
    if teste:
        desconto, valor_principal = 0, VALOR_PEDIDO_TESTE

    erro_musica = _erro_musica(plano, body, produto_id)
    if erro_musica:
        return erro_musica

    # Bumps: nunca confiar em preço vindo do cliente — releitura pelos ids escolhidos.
    bump_rows = listar_bumps_validos(plano, body.get('bump_ids'))
    if teste:
        bump_rows = [{**b, 'preco_promocional': 0} for b in bump_rows]
    valor = valor_principal + sum(float(b['preco_promocional']) for b in bump_rows)
    phone_number_id = _phone_number_id_do_produto(produto_id)
    _phone = _whatsapp_do_checkout(body)

    # Se a visita já tinha um pedido "não finalizado" (1004/1003, criado ao carregar a
    # landing/checkout), reaproveita essa linha em vez de criar uma nova — mantém o funil
    # inteiro (landing → checkout → finalizado → pago) num único registro. Se não houver (ou
    # já tiver sido finalizado antes, ex: cliente trocando de order bump), cria um pedido novo.
    pedido_id_body = body.get('pedido_id')
    pedido_existente = get_pedido_nao_finalizado(int(pedido_id_body), produto_id) if pedido_id_body else None

    if pedido_existente:
        pedido_id = pedido_existente['id']
        finalizar_pedido_web(
            pedido_id,
            phone_number_id=phone_number_id,
            contact_phone=_phone,
            contact_name=body.get('nome', ''),
            email=body.get('email', ''),
        )
    else:
        clique = _clique_meta_do_corpo(body, produto_id)
        pedido_id = criar_pedido_web_unificado(
            produto_id=produto_id,
            phone_number_id=phone_number_id,
            contact_phone=_phone,
            contact_name=body.get('nome', ''),
            dns_origem=dns_origem,
            email=body.get('email', ''),
            gclid=body.get('gclid', ''),
            wbraid=body.get('wbraid', ''),
            gbraid=body.get('gbraid', ''),
            campaignid=body.get('campaignid', ''),
            adgroupid=body.get('adgroupid', ''),
            creative=body.get('creative', ''),
            matchtype=body.get('matchtype', ''),
            device=body.get('device', ''),
            placement=body.get('placement', ''),
            video_id=body.get('video_id', ''),
            fbc=clique['fbc'] if clique else None,
        )
    if teste:
        logger.info(f'[WEB-CHECKOUT] Pedido #{pedido_id} de teste da equipe: Pix de R$ {valor:.2f}')
    _gravar_navegador(pedido_id)
    gravar_desconto_pedido(pedido_id, desconto)
    try:
        criar_itens_pedido_web(pedido_id, plano, valor_principal, bump_rows)
    except Exception as e:
        # Snapshot informativo — uma falha aqui não pode derrubar o checkout em si.
        logger.error(f'[WEB-CHECKOUT] Erro ao gravar itens do pedido #{pedido_id}: {e}')
    _vincular_musica(plano, body, pedido_id, produto_id)

    try:
        from web.pix_estatico import gerar_payload_pix, gerar_qrcode_base64 as _gerar_qr_estatico
        from database import buscar_chave_pix_venda_web
        from database import db as _db

        chave_pix = buscar_chave_pix_venda_web(produto_id)
        if not chave_pix:
            raise RuntimeError(f'Produto #{produto_id} sem chave PIX para venda web (para_venda_web=1)')

        # Ler nome_recebedor e cidade da config NF-e do produto
        cfg_nfe = _db.execute_query(
            """SELECT nc.razao_social, nc.x_mun
               FROM produtos p
               LEFT JOIN nfe_configuracao nc ON nc.id = p.nfe_config_id
               WHERE p.id = %s""",
            (produto_id,), fetch_one=True,
        )
        nome_recebedor = (cfg_nfe or {}).get('razao_social') or 'LBE LIVROS LTDA'
        cidade         = (cfg_nfe or {}).get('x_mun') or 'Brasilia'

        qrcode_texto = gerar_payload_pix(
            chave_pix=chave_pix,
            valor=valor,
            nome_recebedor=nome_recebedor,
            cidade=cidade,
            txid=str(pedido_id),
        )
        qrcode_b64 = _gerar_qr_estatico(qrcode_texto)
        atualizar_pedido_solicitacao_bb(
            pedido_id=pedido_id,
            numero_solicitacao_bb=None,   # QR estático — sem solicitação BB Pay
            url_bbpay=None,
            qr_code_pix=qrcode_texto,
            expiracao=None,               # QR estático não expira — campo fica NULL
        )
        resposta = {
            'txid':          str(pedido_id),
            'qrcode_texto':  qrcode_texto,
            'qrcode_base64': qrcode_b64,
            'url_bbpay':     None,
            'valor':         valor,
            'pedido_id':     pedido_id,
        }
        # Música: o link da página da música (/musica/compra/<guid>, o mesmo do e-mail de entrega) já vai para a
        # tela — sem confirmação em 8 min, ela leva para lá, onde a página espera o banco e abre sozinha.
        from musica.dominio.recursos import plano_vende_musica
        if plano_vende_musica(plano):
            try:   # sem o link, a tela só não leva para a página da música: nunca perder o Pix por isso
                from database import garantir_guid_pedido
                resposta['guid'] = garantir_guid_pedido(pedido_id)
            except Exception as e:
                logger.warning(f'[WEB-CHECKOUT] Pedido #{pedido_id} sem guid na resposta do Pix: {e}')
        return resposta

        # --- FLUXO BB PAY DINÂMICO (mantido para rollback) ---
        # if not url_base:
        #     url_base = os.getenv('APP_BASE_URL', 'http://localhost').rstrip('/')
        # url_retorno = f'{url_base}/pay/{produto_id}?pedido={pedido_id}'
        # _email = body.get('email', '')
        # _descricao = f'Pedido #{pedido_id} | {_email}' if _email else f'Pedido #{pedido_id}'
        # qr = criar_solicitacao(valor=valor, pedido_web_id=pedido_id,
        #                        numero_convenio=numero_convenio,
        #                        descricao=_descricao,
        #                        url_retorno=url_retorno)
        # expiracao = (datetime.now() + timedelta(hours=24)).strftime('%Y-%m-%d %H:%M:%S')
        # atualizar_pedido_solicitacao_bb(
        #     pedido_id=pedido_id,
        #     numero_solicitacao_bb=str(qr['numero_solicitacao']),
        #     url_bbpay=qr.get('url_solicitacao', ''),
        #     qr_code_pix=qr.get('qrcode_texto', ''),
        #     expiracao=expiracao,
        # )
        # qrcode_b64 = _gerar_qrcode_base64(qr['qrcode_texto']) if qr.get('qrcode_texto') else ''
        # return {
        #     'txid':          str(qr['numero_solicitacao']),
        #     'qrcode_texto':  qr.get('qrcode_texto', ''),
        #     'qrcode_base64': qrcode_b64,
        #     'url_bbpay':     qr.get('url_solicitacao', ''),
        #     'valor':         qr['valor'],
        #     'pedido_id':     pedido_id,
        # }
    except Exception as e:
        logger.error(f'[WEB-CHECKOUT] Erro ao gerar PIX estático: {e}')
        return {
            'txid': None, 'qrcode_texto': '', 'qrcode_base64': '',
            'url_bbpay': None,
            'valor': valor, 'pedido_id': pedido_id,
            'fallback': True,
        }


def verificar_pagamento(txid: str) -> dict:
    """
    Verifica se o pedido foi pago e confirma se positivo.

    txid = str(pedido_id) para pedidos com QR estático (novo fluxo).
    txid = numero_solicitacao_bb para pedidos BB Pay dinâmico (fallback de transição).

    Retorna {'pago': bool} (ou {'pago': False, 'erro': True} em caso de falha).
    """
    from database import (get_pedido, get_pedido_by_solicitacao_bb,
                          get_produto_disponivel_web, confirmar_pagamento_web,
                          listar_itens_pedido, garantir_guid_pedido,
                          buscar_pagamento_pix_por_txid, vincular_pedido_ao_pagamento_pix,
                          buscar_chave_pix_tenant_web, salvar_pagamento_pix)
    try:
        # Tenta interpretar txid como pedido_id numérico (QR estático)
        pedido = None
        _usa_bb_pay = False
        if txid.isdigit():
            pedido = get_pedido(int(txid))
            # Se pedido existe mas foi criado com BB Pay dinâmico, usar fallback
            if pedido and pedido.get('numero_solicitacao_bb'):
                _usa_bb_pay = True

        if pedido is None:
            # txid numérico sem match direto, ou txid não-numérico → tenta como numero_solicitacao_bb
            pedido = get_pedido_by_solicitacao_bb(txid)
            _usa_bb_pay = True

        if not pedido:
            return {'pago': False}

        # --- FALLBACK BB PAY (pedidos legados com numero_solicitacao_bb) ---
        if _usa_bb_pay:
            from web.bb_pay import consultar_pagamentos
            produto = get_produto_disponivel_web(pedido['produto_id'])
            numero_convenio = int(produto['numero_convenio_bb']) if produto else 0
            solicitacao_id = pedido.get('numero_solicitacao_bb') or txid
            data = consultar_pagamentos(int(solicitacao_id), numero_convenio)
            pago = data['pago']
            if pago and pedido['estado_id'] != 1000:
                pag = data['pagamento']
                confirmou_agora = confirmar_pagamento_web(
                    pedido_id=pedido['id'],
                    valor=pag.get('valorOriginalPagamento', pedido.get('valor_pago', 0)),
                    nome_pagador=pag.get('nomePagador', ''),
                    cpf_cnpj_pagador=_formatar_documento(
                        pag.get('numeroDocumentoPagador', ''),
                        pag.get('tipoDocumentoPagador', 0),
                    ),
                    valor_liquido=pag.get('valorLiquidoRecebedor'),
                    data_repasse=pag.get('dataRepassePagamento'),
                    e2e_id=pag.get('e2eId', ''),
                )
                if confirmou_agora and pedido.get('fluxo_inicial') == 'web':
                    import tasks
                    tasks.enviar_email_entrega.delay(pedido['id'])
            if not pago:
                return {'pago': False}

        # --- FLUXO PIX ESTÁTICO (txid numérico sem numero_solicitacao_bb) ---
        else:
            pix = buscar_pagamento_pix_por_txid(str(pedido['id']))

            chave_info = None
            if not pix:
                # Fallback: consulta BB API diretamente por txid para confirmação imediata
                # (sem esperar o beat horário ou a rodada de reconciliação de 15 min).
                # Proteção (bb_saude): depois de uma falha do BB, 1 min sem perguntar (a tela só lê o banco local,
                # que a reserva vai preenchendo), no máximo 1 pergunta por pedido a cada 20 s e, com o BB em falha, uma só
                # tela por conta testando a cada 30 s — numa pane, as telas
                # abertas não penduram os workers no BB (timeout de 15 s) e derrubam o site e o webhook.
                import bb_saude
                chave_info = buscar_chave_pix_tenant_web(pedido['produto_id'])
                if (chave_info and not bb_saude.esperar_para_consultar(chave_info['tenant_slug'])
                        and bb_saude.reservar_consulta(pedido['id'])
                        and bb_saude.pode_sondar(chave_info['tenant_slug'])):
                    try:
                        from bb_pix import consultar_pix_por_txid
                        from datetime import timezone, timedelta as _td
                        _sp = timezone(_td(hours=-3))
                        _dt_base = pedido['data_ultima_atualizacao']
                        if _dt_base.tzinfo is None:
                            _dt_base = _dt_base.replace(tzinfo=_sp)
                        _inicio = _dt_base - _td(hours=1)  # margem para clock skew
                        _fim    = datetime.now(_sp)
                        pix_bb = consultar_pix_por_txid(
                            str(pedido['id']), _inicio, _fim,
                            tenant_slug=chave_info['tenant_slug'],
                        )
                        if pix_bb:
                            salvar_pagamento_pix(
                                pix_bb, pedido['produto_id'],
                                tenant_slug=chave_info['tenant_slug'],
                            )
                            # Re-fetch sempre: INSERT IGNORE retorna None se já existia
                            # pelo e2e_id sem txid, mas o registro está no banco
                            pix = buscar_pagamento_pix_por_txid(str(pedido['id']))
                    except Exception as _exc:
                        logger.warning(f'[WEB-CHECKOUT] Fallback per-txid falhou para pedido #{pedido["id"]}: {_exc}')

            if not pix and pedido['estado_id'] != 1000:
                import bb_saude
                tenant = (chave_info or buscar_chave_pix_tenant_web(pedido['produto_id']) or {}).get('tenant_slug')
                return {'pago': False, 'banco_lento': bool(tenant) and bb_saude.bb_lento(tenant)}
            if pix:
                # Vincular pagamento ao pedido (idempotente; marca duplicatas também)
                vincular_pedido_ao_pagamento_pix(pix['id'], pedido['id'])
                if pedido['estado_id'] != 1000:
                    _valor_recebido = float(pix.get('valor', 0))
                    _valor_esperado = float(pedido.get('valor_pago', 0))
                    if _valor_recebido < _valor_esperado - 0.01:
                        logger.warning(
                            f'[WEB-CHECKOUT] Pedido #{pedido["id"]} valor insuficiente: '
                            f'recebido=R${_valor_recebido:.2f}, esperado=R${_valor_esperado:.2f}'
                        )
                        return {'pago': False}
                    # confirmar_pagamento_web é idempotente — só o primeiro retorna True
                    confirmou_agora = confirmar_pagamento_web(
                        pedido_id=pedido['id'],
                        valor=_valor_recebido,
                        nome_pagador=pix.get('nome_pagador', ''),
                        cpf_cnpj_pagador=pix.get('cpf_cnpj', ''),
                        valor_liquido=None,
                        data_repasse=None,
                        e2e_id=pix.get('e2e_id', ''),
                    )
                    if confirmou_agora and pedido.get('fluxo_inicial') == 'web':
                        import tasks
                        tasks.enviar_email_entrega.delay(pedido['id'])

        # Pago (agora ou já estava) — devolve itens para botões de download
        itens = [
            {'id': item['id'], 'tipo': item['tipo'], 'nome': item['nome'], 'valor': float(item['valor'])}
            for item in listar_itens_pedido(pedido['id'])
        ]
        return {'pago': True, 'pedido_id': pedido['id'], 'guid': garantir_guid_pedido(pedido['id']), 'itens': itens}
    except Exception as e:
        logger.error(f'[WEB-CHECKOUT] Erro ao verificar pagamento {txid}: {e}')
        return {'pago': False, 'erro': True}


def categorizar_erro_cielo(status, return_code, return_message) -> tuple:
    """
    Mapeia o resultado técnico da Cielo pra uma categoria + mensagem amena. Nunca expor
    ReturnCode/ReturnMessage crus ao cliente — prática de mercado pra recusa de cartão é uma
    explicação objetiva + sempre uma alternativa, sem código técnico.

    Códigos vistos nos cartões de teste do sandbox (scripts/testar_cielo_sandbox.py):
    05=negada, 57=expirado, 78=bloqueado, 77=cancelado, 70=problema, 99=timeout.
    Produção (11/11/2026, teste do SOP): 54 = validade errada/cartão vencido.
    """
    if status is None:
        return 'instabilidade', 'Tivemos uma instabilidade ao confirmar seu pagamento. Tente novamente ou pague com Pix.'
    if str(return_code) == '99':
        return 'instabilidade', 'Tivemos uma instabilidade ao confirmar seu pagamento. Tente novamente ou pague com Pix.'
    if str(return_code) in ('54', '57', '78', '77', '70'):
        return 'cartao_problema', 'Não conseguimos processar esse cartão. Confira os dados e a validade, ou tente outro.'
    return 'recusa_generica', 'Seu banco não autorizou a compra agora. Tente outro cartão ou pague com Pix.'


# Campos de cartão aberto que o checkout mandava antes do SOP. O backend não pode mais
# recebê-los (PCI SAQ A-EP): se aparecerem, a compra é recusada e o valor é descartado sem log.
_CAMPOS_CARTAO_ABERTO = ('numero_cartao', 'cvv', 'card_number', 'security_code')
_RE_PAYMENT_TOKEN = re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')
_MSG_INSTABILIDADE_CARTAO = 'Tivemos uma instabilidade ao confirmar seu pagamento. Tente novamente ou pague com Pix.'
# Aba aberta antes do deploy do SOP ainda roda o JS antigo (manda o cartão aberto): só recarregando.
_MSG_RECARREGAR_CARTAO = 'Atualize a página (puxe a tela para baixo ou aperte F5) e tente de novo. Nada foi cobrado.'


def _descartar_cartao_aberto(body: dict) -> list:
    """Remove do corpo qualquer campo de cartão aberto e devolve os NOMES encontrados
    (nunca os valores — não podem ir para log)."""
    achados = [c for c in _CAMPOS_CARTAO_ABERTO if c in body]
    for c in achados:
        body.pop(c, None)
    return achados


def _credencial_do_corpo(body: dict):
    """Credencial do cartão vinda do checkout: {'tipo': 'sop', 'payment_token', 'bin', 'bandeira'}.
    Devolve None se faltar ou estiver malformada."""
    from web.cielo import TIPOS_CREDENCIAL
    credencial = body.get('credencial')
    if not isinstance(credencial, dict) or credencial.get('tipo') not in TIPOS_CREDENCIAL:
        return None
    token = str(credencial.get('payment_token') or '')
    if not _RE_PAYMENT_TOKEN.match(token):
        return None
    bin_numero = re.sub(r'\D', '', str(credencial.get('bin') or ''))[:6]
    return {'tipo': credencial['tipo'], 'payment_token': token,
            'bin': bin_numero if len(bin_numero) == 6 else '',
            'bandeira': str(credencial.get('bandeira') or '')[:20]}


def _cartao_mascarado_da_resposta(payment: dict):
    """A Cielo devolve o número já mascarado (ex.: 453211******3703) — com o SOP é a única
    fonte dos 4 últimos dígitos. Só aceita se vier de fato mascarado."""
    numero = str((payment.get('CreditCard') or {}).get('CardNumber') or '')
    return numero[:20] if '*' in numero else None


def _resposta_para_auditoria(resposta: dict) -> dict:
    """Cópia da resposta da Cielo sem o PaymentToken (a Cielo pode ecoá-lo em CreditCard)."""
    import copy
    limpa = copy.deepcopy(resposta or {})
    cartao = (limpa.get('Payment') or {}).get('CreditCard')
    if isinstance(cartao, dict) and cartao.get('PaymentToken'):
        cartao['PaymentToken'] = '<omitido>'
    return limpa


def gerar_access_token_sop(produto_id: int, ip: str) -> dict:
    """AccessToken do Silent Order Post para o navegador tokenizar UM cartão (vale ~20 min).
    Só para produto com cartão ativo, e com limite por IP (cada chamada custa uma requisição à
    Cielo; também freia quem testa cartões em série)."""
    from database import get_config_cartao_produto, get_produto_disponivel_web
    from web import cielo

    if not get_config_cartao_produto(produto_id) or not get_produto_disponivel_web(produto_id):
        return {'erro': 'indisponivel', '_status': 404}
    # 30/10 min: folga para várias clientes atrás do mesmo IP de operadora (CGNAT) e novas tentativas.
    if _excedeu_limite_ip('sop_token', ip, maximo=30, janela_segundos=600):
        logger.warning(f'[WEB-CHECKOUT] Limite de AccessToken SOP excedido — IP {ip}')
        return {'erro': 'limite', 'mensagem': 'Muitas tentativas seguidas. Aguarde alguns minutos ou pague com Pix.',
                '_status': 429}
    try:
        return {'access_token': cielo.gerar_access_token_sop(), 'ambiente': cielo.SOP_AMBIENTE}
    except Exception as e:
        logger.error(f'[WEB-CHECKOUT] Erro ao gerar AccessToken SOP (produto #{produto_id}): {e}')
        return {'erro': 'instabilidade', 'mensagem': _MSG_INSTABILIDADE_CARTAO, '_status': 503}


def _excedeu_limite_ip(acao: str, ip: str, maximo: int, janela_segundos: int, sem_redis_bloqueia: bool = False) -> bool:
    """Contador por IP (ou outra chave) no Redis (INCR + EXPIRE). Redis fora do ar = sem limite (não bloqueia venda);
    `sem_redis_bloqueia` para limites de custo (ex.: microfone da Música), que preferem recusar."""
    if not ip:
        return False
    try:
        from web.cielo import _redis
        r = _redis()
        chave = f'limite:{acao}:{ip}'
        # A chave nasce já com prazo (SET NX EX); o INCR só soma. Assim nunca fica uma chave sem
        # expiração (que bloquearia o IP para sempre) se algo falhar entre as duas chamadas.
        r.set(chave, 0, ex=janela_segundos, nx=True)
        return r.incr(chave) > maximo
    except Exception as e:
        logger.warning(f'[WEB-CHECKOUT] Redis indisponível no limite por IP ({acao}): {e}')
        return sem_redis_bloqueia


def gerar_cartao(body: dict, url_base: str = '', dns_origem: str = '') -> dict:
    """
    Cria/reaproveita um pedido (estado 1001, mesmas funções do Pix), avança pra 1005
    (aguardando autorização Cielo) ANTES de chamar a Cielo, autoriza com Capture=True e
    Interest=ByMerchant, e confirma o pagamento reaproveitando confirmar_pagamento_web — mesmo
    caminho do Pix, já método-agnóstico.

    Retorna dict pronto para jsonify:
      aprovado=True: {aprovado, pedido_id, itens}
      aprovado=False: {aprovado, pedido_id, mensagem (amena), permite_retry}

    O cartão chega TOKENIZADO (`credencial`, Silent Order Post): número e CVV nunca passam por
    aqui. Corpo com cartão aberto é recusado antes de qualquer outra coisa.
    """
    achados = _descartar_cartao_aberto(body)
    if achados:
        logger.warning(f'[WEB-CHECKOUT] Corpo com cartão aberto recusado (campos: {achados}) — '
                       f'página antiga do checkout ou chamada direta à API')
        return {'aprovado': False, 'permite_retry': True, 'mensagem': _MSG_RECARREGAR_CARTAO}
    credencial = _credencial_do_corpo(body)
    if not credencial:
        logger.warning('[WEB-CHECKOUT] Cartão sem credencial válida (PaymentToken ausente ou malformado)')
        return {'aprovado': False, 'permite_retry': True, 'mensagem': _MSG_INSTABILIDADE_CARTAO}

    from web import cielo
    from web.parcelamento_cartao import calcular_total, parcelas_maximas_efetivas
    from database import (get_produto_disponivel_web, get_config_cartao_produto,
                          resolver_plano_checkout, garantir_guid_pedido,
                          criar_pedido_web_unificado, get_pedido_cartao_para_retry, finalizar_pedido_web,
                          atualizar_identidade_pedido,
                          criar_itens_pedido_web, listar_bumps_validos, listar_itens_pedido,
                          avancar_pedido_cartao_aguardando, criar_tentativa_pagamento_cartao,
                          atualizar_tentativa_pagamento_cartao, confirmar_pagamento_web,
                          marcar_pedido_cartao_negado)

    erro = _erro_validacao_email(body)
    if erro:
        return erro

    produto_id = int(body.get('produto_id', 1))
    produto = get_produto_disponivel_web(produto_id)
    config_cartao = get_config_cartao_produto(produto_id)
    if not produto or not config_cartao:
        # Defesa: o front não deveria nem mostrar a aba Cartão nesse caso.
        return {'aprovado': False, 'mensagem': 'Cartão de crédito não disponível para este produto no momento.'}

    plano, valor_principal = resolver_plano_checkout(produto_id, body.get('plano') or None)
    if not plano:
        # Defesa: a página de checkout já bloqueia plano que não está à venda (ver gerar_pix).
        logger.error(f'[WEB-CHECKOUT] Produto #{produto_id} sem o plano {body.get("plano")!r} à venda ao gerar cartão.')
        return {'aprovado': False, 'mensagem': 'Produto não disponível no momento.'}

    # Pedido de uma tentativa anterior (1006/1007) só é reaproveitado se for do MESMO plano: os itens
    # gravados nele são os daquele plano (pedido de antes da migration 085, sem plano, conta como o
    # padrão). Rascunho (1003/1004) ainda não tem plano — serve para qualquer um.
    pedido_id_body = body.get('pedido_id')
    pedido_existente = (get_pedido_cartao_para_retry(int(pedido_id_body), produto_id)
                        if pedido_id_body and str(pedido_id_body).isdigit() else None)
    if pedido_existente and not pedido_do_plano(pedido_existente, plano):
        pedido_existente = None

    # Desconto de oferta (ver gerar_pix): juros do parcelamento incidem sobre o valor já com desconto.
    from web.oferta import desconto_da_oferta, desconto_valido, gravar_desconto_pedido, oferta_divergente
    desconto = desconto_da_oferta(body.get('oferta'), plano, valor_principal)
    # Nova tentativa (1006/1007) de um pedido que JÁ ganhou o desconto: mantém o desconto concedido,
    # mesmo que a cliente tenha voltado por um link sem ?oferta= (ex.: retomada ?pedido=).
    _ja_concedido = float((pedido_existente or {}).get('desconto') or 0)
    if desconto <= 0 and pedido_existente and pedido_existente['estado_id'] in (1006, 1007) and _ja_concedido > 0:
        desconto = desconto_valido(_ja_concedido, valor_principal, produto_id)
    else:
        divergente = oferta_divergente(body, desconto)
        if divergente:
            return {'aprovado': False, **divergente}
    valor_principal = round(valor_principal - desconto, 2)
    teste = _eh_contato_de_teste(body)
    if teste:
        desconto, valor_principal = 0, VALOR_PEDIDO_TESTE

    erro_musica = _erro_musica(plano, body, produto_id)
    if erro_musica:
        return {'aprovado': False, **erro_musica}

    bump_rows = listar_bumps_validos(plano, body.get('bump_ids'))
    if teste:
        bump_rows = [{**b, 'preco_promocional': 0} for b in bump_rows]
    valor_original = valor_principal + sum(float(b['preco_promocional']) for b in bump_rows)

    max_efetivo = 1 if teste else parcelas_maximas_efetivas(valor_original, config_cartao['max_parcelas'])
    parcelas = max(1, min(int(body.get('parcelas', 1) or 1), max_efetivo))  # nunca confiar no client
    valor_total = calcular_total(valor_original, parcelas, config_cartao['parcelas_sem_juros'],
                                 float(config_cartao['taxa_juros_mensal']))
    valor_centavos = round(valor_total * 100)

    # Cria/reaproveita pedido (pedido_existente, acima) — mesma ideia do Pix, mas também aceita 1006
    # (negado numa tentativa anterior), pra tentar outro cartão não criar um pedido novo a cada vez.
    # 1006 (negado) e 1007 (não processado): nova tentativa no MESMO pedido, cujos itens já foram
    # gravados na primeira — não regravar (duplicaria pedido_itens).
    eh_retry_de_negado = bool(pedido_existente and pedido_existente['estado_id'] in (1006, 1007))
    # WhatsApp opcional do formulário — mesmo tratamento do Pix (ver gerar_pix).
    phone_number_id = _phone_number_id_do_produto(produto_id)
    _phone = _whatsapp_do_checkout(body)
    if pedido_existente:
        pedido_id = pedido_existente['id']
        if eh_retry_de_negado:
            # finalizar_pedido_web é no-op em estado 1006 (WHERE só aceita 1003/1004).
            # Atualiza identidade explicitamente para capturar nome/e-mail/WhatsApp corrigidos pelo cliente.
            atualizar_identidade_pedido(pedido_id, body.get('nome', ''), body.get('email', ''),
                                        contact_phone=_phone, phone_number_id=phone_number_id)
        else:
            finalizar_pedido_web(pedido_id, phone_number_id=phone_number_id, contact_phone=_phone,
                                 contact_name=body.get('nome', ''), email=body.get('email', ''))
    else:
        clique = _clique_meta_do_corpo(body, produto_id)
        pedido_id = criar_pedido_web_unificado(
            produto_id=produto_id, phone_number_id=phone_number_id, contact_phone=_phone,
            contact_name=body.get('nome', ''), dns_origem=dns_origem, email=body.get('email', ''),
            gclid=body.get('gclid', ''), wbraid=body.get('wbraid', ''), gbraid=body.get('gbraid', ''),
            campaignid=body.get('campaignid', ''),
            adgroupid=body.get('adgroupid', ''), creative=body.get('creative', ''),
            matchtype=body.get('matchtype', ''), device=body.get('device', ''),
            placement=body.get('placement', ''), video_id=body.get('video_id', ''),
            fbc=clique['fbc'] if clique else None,
        )
    if teste:
        logger.info(f'[WEB-CHECKOUT] Pedido #{pedido_id} de teste da equipe: cartão de R$ {valor_total:.2f}')
    _gravar_navegador(pedido_id)

    # Nova tentativa no mesmo pedido (1006/1007): regrava o desconto (mesmo 0) e o item principal,
    # para o pedido refletir o que será cobrado agora.
    gravar_desconto_pedido(pedido_id, desconto, sempre=eh_retry_de_negado)
    if eh_retry_de_negado:
        from web.oferta import sincronizar_bumps, sincronizar_item_principal
        sincronizar_item_principal(pedido_id, valor_principal)
        sincronizar_bumps(pedido_id, bump_rows)

    # Só grava o snapshot de itens na primeira finalização — num retry após negação (1006), os
    # itens já foram gravados na tentativa anterior; gravar de novo duplicaria as linhas em
    # pedido_itens (afeta downloads e qualquer soma de receita sobre essa tabela).
    if not eh_retry_de_negado:
        try:
            criar_itens_pedido_web(pedido_id, plano, valor_principal, bump_rows)
        except Exception as e:
            logger.error(f'[WEB-CHECKOUT] Erro ao gravar itens do pedido cartão #{pedido_id}: {e}')
    _vincular_musica(plano, body, pedido_id, produto_id)

    cpf = re.sub(r'\D', '', body.get('cpf', ''))
    titular = str(body.get('titular') or body.get('nome') or '')[:100]
    # Resolve a bandeira real pelo BIN (cache/Consulta BIN Cielo) antes de montar o payload — só
    # cai pro palpite do front (ou vazio) se a resolução falhar; nunca bloqueia a autorização.
    from web.bandeira_bin import resolver_bandeira
    bandeira = (resolver_bandeira(credencial['bin']) if credencial['bin'] else None) or credencial['bandeira']
    credencial['bandeira'] = bandeira
    merchant_order_id = cielo.merchant_order_id(pedido_id)
    # Antes da resposta só conhecemos o BIN; os 4 últimos dígitos vêm mascarados pela Cielo.
    cartao_mascarado = f'{credencial["bin"]}******' if credencial['bin'] else ''

    avancar_pedido_cartao_aguardando(pedido_id)

    # Auditoria: NUNCA gravar número, CVV nem o PaymentToken.
    request_para_auditoria = {
        'MerchantOrderId': merchant_order_id, 'Amount': valor_centavos, 'Installments': parcelas,
        'Credencial': credencial['tipo'],
        'CreditCard': {'Bin': credencial['bin'], 'Holder': titular, 'Brand': bandeira},
    }
    tentativa_id = criar_tentativa_pagamento_cartao(
        pedido_id=pedido_id, merchant_order_id=merchant_order_id,
        valor_original=valor_original, valor=valor_total, parcelas=parcelas,
        bandeira=bandeira, cartao_mascarado=cartao_mascarado, nome_titular=titular,
        request_json=request_para_auditoria, origem=credencial['tipo'],
    )

    try:
        resposta = cielo.criar_transacao(
            merchant_order_id=merchant_order_id, valor_centavos=valor_centavos, parcelas=parcelas,
            soft_descriptor=config_cartao['soft_descriptor'], nome=body.get('nome', ''), cpf=cpf,
            credencial=credencial,
        )
    except Exception as e:
        # Timeout/erro de rede: pedido fica em 1005 (sinal pro sweep de reconciliação),
        # a tentativa de auditoria fica sem payment_id.
        logger.error(f'[WEB-CHECKOUT] Erro de rede/timeout na autorização Cielo — pedido #{pedido_id}: {e}')
        return {'aprovado': False, 'pedido_id': pedido_id, 'permite_retry': True, 'mensagem': _MSG_INSTABILIDADE_CARTAO}

    payment = resposta.get('Payment', {})
    status = payment.get('Status')
    # Payment.CreditCard.Brand da resposta: no sandbox, confirmamos que é só eco do que foi
    # enviado (Brand="Undefined" quando omitido, ou o valor errado que mandamos de propósito
    # num teste) — não é uma validação independente contra o PAN real, pelo menos aqui. Não
    # temos como confirmar se produção se comporta diferente (validação real contra a rede do
    # cartão), então mantemos essa sobrescrita como uma aposta de custo zero: se em produção
    # for mesmo autoritativa, corrige de graça; se for só eco como no sandbox, é um no-op
    # inofensivo (COALESCE mantém o valor resolvido antes do envio quando não vier nada aqui).
    bandeira_confirmada = (payment.get('CreditCard', {}).get('Brand') or '').lower() or None
    if bandeira_confirmada == 'undefined':
        bandeira_confirmada = None

    if status == 2:
        atualizar_tentativa_pagamento_cartao(
            tentativa_id, payment_id=payment.get('PaymentId'), tid=payment.get('Tid'),
            authorization_code=payment.get('AuthorizationCode'), status_cielo=status,
            return_code=payment.get('ReturnCode'), return_message=payment.get('ReturnMessage'),
            response_json=_resposta_para_auditoria(resposta), bandeira=bandeira_confirmada,
            cartao_mascarado=_cartao_mascarado_da_resposta(payment),
        )
        confirmou_agora = confirmar_pagamento_web(
            pedido_id=pedido_id, valor=valor_total, nome_pagador=body.get('nome', ''),
            cpf_cnpj_pagador=_formatar_documento(cpf, 1),
        )
        if confirmou_agora:
            import tasks
            tasks.enviar_email_entrega.delay(pedido_id)
        itens = [
            {'id': item['id'], 'tipo': item['tipo'], 'nome': item['nome'], 'valor': float(item['valor'])}
            for item in listar_itens_pedido(pedido_id)
        ]
        guid = garantir_guid_pedido(pedido_id)
        return {'aprovado': True, 'pedido_id': pedido_id, 'guid': guid, 'itens': itens}

    # Negado — resposta HTTP ok (201), mas Status diferente de aprovado.
    categoria, mensagem = categorizar_erro_cielo(status, payment.get('ReturnCode'), payment.get('ReturnMessage'))
    atualizar_tentativa_pagamento_cartao(
        tentativa_id, payment_id=payment.get('PaymentId'), tid=payment.get('Tid'),
        authorization_code=payment.get('AuthorizationCode'), status_cielo=status,
        return_code=payment.get('ReturnCode'), return_message=payment.get('ReturnMessage'),
        categoria_erro=categoria, response_json=_resposta_para_auditoria(resposta), bandeira=bandeira_confirmada,
        cartao_mascarado=_cartao_mascarado_da_resposta(payment),
    )
    marcar_pedido_cartao_negado(pedido_id)
    return {'aprovado': False, 'pedido_id': pedido_id, 'mensagem': mensagem, 'permite_retry': True}


def reconciliar_cartao(pedido_id: int) -> dict:
    """
    Rechecagem de um pedido preso em 1005 (chamado pelo sweep do Celery Beat a cada 15 min,
    só para pedidos há mais de 5 min nesse estado). Busca a tentativa mais recente: se já tem
    payment_id, consulta direto por ele; senão (timeout puro, a chamada original nunca
    respondeu), consulta por MerchantOrderId (=pedido_id em texto, reaproveitado em cada
    retry de propósito) — que devolve só uma lista de PaymentIds, então cada um precisa ser
    consultado individualmente para saber o Status. Aprovado → confirmar_pagamento_web (mesmo
    caminho do Pix). Nenhuma resposta conclusiva → não mexe, próxima rodada tenta de novo.
    """
    from web import cielo
    from database import (get_ultima_tentativa_pagamento_cartao, confirmar_pagamento_web,
                          marcar_pedido_cartao_negado, atualizar_tentativa_pagamento_cartao,
                          marcar_pedido_nao_processado, buscar_idade_pedido)

    _DIAS_EXPIRACAO_CARTAO = 7

    tentativa = get_ultima_tentativa_pagamento_cartao(pedido_id)
    if not tentativa:
        return {'pago': False}
    # Com prefixo (dev apontando para a Cielo de produção), só reconcilia tentativas feitas com ele:
    # as antigas (sandbox, sem prefixo) têm números que na produção são de vendas de outras pessoas.
    if cielo.PREFIXO_PEDIDO and not str(tentativa.get('merchant_order_id') or '').startswith(cielo.PREFIXO_PEDIDO):
        return {'pago': False}

    if tentativa.get('payment_id'):
        payment_ids = [tentativa['payment_id']]
    else:
        try:
            resultado = cielo.consultar_por_merchant_order_id(
                tentativa.get('merchant_order_id') or cielo.merchant_order_id(pedido_id))
        except Exception as e:
            logger.error(f'[WEB-CHECKOUT] Erro ao consultar MerchantOrderId #{pedido_id} na Cielo: {e}')
            return {'pago': False}
        payment_ids = [p['PaymentId'] for p in resultado.get('Payments', []) if p.get('PaymentId')]
        if not payment_ids:
            # Cielo não tem registro — verifica se o pedido já expirou (≥7 dias sem resposta).
            idade = buscar_idade_pedido(pedido_id)
            if idade and idade.days >= _DIAS_EXPIRACAO_CARTAO:
                if marcar_pedido_nao_processado(pedido_id):
                    logger.info(f'[WEB-CHECKOUT] Pedido #{pedido_id} expirado ({idade.days}d) sem registro Cielo → 1007')
            return {'pago': False}

    aprovado = None
    teve_resposta = False
    for payment_id in payment_ids:
        try:
            resposta = cielo.consultar_por_payment_id(payment_id)
        except Exception as e:
            logger.error(f'[WEB-CHECKOUT] Erro ao consultar PaymentId {payment_id}: {e}')
            continue
        payment = resposta.get('Payment', {})
        teve_resposta = True
        if payment.get('Status') == 2:
            aprovado = payment
            break

    if aprovado:
        atualizar_tentativa_pagamento_cartao(
            tentativa['id'], payment_id=aprovado.get('PaymentId'), tid=aprovado.get('Tid'),
            authorization_code=aprovado.get('AuthorizationCode'), status_cielo=2,
            return_code=aprovado.get('ReturnCode'), return_message=aprovado.get('ReturnMessage'),
            cartao_mascarado=_cartao_mascarado_da_resposta(aprovado),
        )
        confirmou_agora = confirmar_pagamento_web(pedido_id=pedido_id, valor=float(tentativa['valor']))
        if confirmou_agora:
            import tasks
            tasks.enviar_email_entrega.delay(pedido_id)
        return {'pago': True, 'pedido_id': pedido_id}

    if teve_resposta:
        # Teve resposta conclusiva da Cielo (Status != 2) e não é aprovado — negado.
        marcar_pedido_cartao_negado(pedido_id)
    else:
        # Sem resposta conclusiva — verifica se o pedido já expirou (≥7 dias).
        idade = buscar_idade_pedido(pedido_id)
        if idade and idade.days >= _DIAS_EXPIRACAO_CARTAO:
            if marcar_pedido_nao_processado(pedido_id):
                logger.info(f'[WEB-CHECKOUT] Pedido #{pedido_id} expirado ({idade.days}d) sem resposta Cielo → 1007')
    return {'pago': False}


def _resolver_caminho_entregavel(nome_arquivo_fisico: str):
    """
    Resolve o caminho físico em `storage/entregaveis/` para um nome de arquivo — pasta própria
    do checkout web, não exposta publicamente pelo nginx (diferente de `static/arquivos/`, que
    continua pública de propósito para o fluxo WhatsApp, que entrega antes do pagamento).

    Auto-cura: se ninguém copiou o arquivo pra cá ainda (ex: bônus/bump cadastrado recentemente
    no admin), busca em static/arquivos/ (onde o admin de fato salva o arquivo) e copia na hora,
    pra não depender de um passo manual que é fácil esquecer. Nunca deixa um erro de I/O
    (permissão, disco cheio, corrida entre duas requisições copiando ao mesmo tempo) derrubar a
    requisição — na pior hipótese, cai no (None, 500) abaixo.

    Retorna (caminho, None) em caso de sucesso, ou (None, 404/500) em caso de falha.
    """
    caminho = os.path.join(os.path.dirname(__file__), '..', 'storage', 'entregaveis',
                            nome_arquivo_fisico)

    if os.path.exists(caminho):
        return caminho, None

    origem = os.path.join(os.path.dirname(__file__), '..', '..', 'static', 'arquivos',
                          nome_arquivo_fisico)
    try:
        if os.path.exists(origem):
            os.makedirs(os.path.dirname(caminho), exist_ok=True)
            tmp = f'{caminho}.tmp-{os.getpid()}'
            shutil.copyfile(origem, tmp)
            os.replace(tmp, caminho)  # atômico — evita servir arquivo parcialmente copiado
            logger.info(f'[WEB-CHECKOUT] Copiado automaticamente para storage/entregaveis: {nome_arquivo_fisico}')
            return caminho, None
        else:
            logger.error(f'[WEB-CHECKOUT] Arquivo não encontrado em static/arquivos/: {nome_arquivo_fisico}')
            return None, 404
    except OSError as e:
        logger.error(f'[WEB-CHECKOUT] Falha ao copiar {nome_arquivo_fisico} para storage/entregaveis: {e}')
        return None, 500


def baixar_item_pedido(pedido_id: int, item_id: int):
    """
    Retorna (caminho, nome_arquivo) de um item de `pedido_itens` (principal, bônus ou bump),
    desde que o pedido esteja confirmado como pago (estado_id = 1000).

    Os arquivos usados pelo checkout web são cópias colocadas em `storage/entregaveis/`, não os
    originais (ver `_resolver_caminho_entregavel`).

    Retorna (None, 403) se o pedido não existe, não pertence ao item, ou não está pago.
    """
    from database import get_pedido, get_item_pedido

    item = get_item_pedido(item_id, pedido_id)
    if not item:
        return None, 403
    if not item.get('path_arquivo'):  # item principal de produto do tipo app: não há arquivo
        return None, 404

    pedido = get_pedido(pedido_id)
    if not pedido or pedido.get('estado_id') != 1000:
        return None, 403

    # pedido_itens.path_arquivo é um snapshot do catálogo de origem (e-book/bônus/bump) no
    # momento da compra, preenchido no admin como URL pública completa (convenção do fluxo
    # WhatsApp, que precisa de link pra enviar como mídia) — aqui só interessa o nome do
    # arquivo em si, pra juntar com as pastas locais. os.path.basename funciona tanto pra URL
    # completa quanto pra nome puro (caso do produto principal).
    nome_arquivo_fisico = os.path.basename(item['path_arquivo'])

    caminho, erro = _resolver_caminho_entregavel(nome_arquivo_fisico)
    if erro:
        return None, erro

    return caminho, item['nome_arquivo']


def _pedido_pago(pedido) -> bool:
    """Pago via web (estado_id == 1000) ou via WhatsApp (estado_id == 0) — mesma convenção
    usada em outras queries de receita do database.py (estado_id IN (0, 1000))."""
    return pedido['estado_id'] in (0, 1000)


def _produto_ja_entregue_whatsapp(pedido) -> bool:
    """No WhatsApp, o e-book principal só foi de fato entregue por mensagem quando o fluxo de
    'pedido' roda e manda o arquivo pro cliente — marcado por `data_envio_pedido` (setado junto
    com estado_id=3, ver fluxo_pedido_dinamico.py). Antes disso (estado 1='clicou no anúncio'),
    nada foi entregue ainda, mesmo que o pedido já tenha guid/pedido_itens criados desde a hora
    da criação do lead. Pedido pago (estado_id=0) sempre conta como entregue também, como rede
    de segurança.

    A partir de estado_id=2 ('respondeu a introdução' em diante — inclui o lock temporário 12
    durante a execução do fluxo de pedido) o principal já libera como preview/isca, com o bônus
    ainda bloqueado (ver resolver_pedido_por_guid) — usado pelo botão de link da Estante mandado
    logo na introdução, antes da entrega de verdade."""
    estado_id = pedido.get('estado_id') or 0
    return pedido.get('data_envio_pedido') is not None or _pedido_pago(pedido) or estado_id >= 2


def _entrega_contribuicao(pedido) -> bool:
    """Entrega da contribuição no site (estado 1009, web/contribuicao.py): pedido web ainda não pago que, como o
    do WhatsApp, já recebeu o livro — o principal libera e o bônus fica com cadeado até a contribuição (que é outro
    pedido, vinculado; os bônus liberam pela regra 'liberado prevalece' de listar_itens_ebook_do_cliente)."""
    return pedido.get('estado_id') == 1009


def resolver_pedido_por_guid(guid: str, item_id: int = None):
    """
    Resolve o guid público (link /pedido/<guid>) num pedido, com a regra de acesso por canal:

      - Pedido web (estado_id >= 1000): tudo (principal/bônus/bump) só fica acessível com
        estado_id == 1000 (pago) — igual sempre funcionou. Exceção: a entrega da contribuição
        (1009, ver _entrega_contribuicao) segue a regra do WhatsApp (principal livre, bônus com
        cadeado); antes de abrir o livro (1008) ainda não foi entregue.
      - Pedido WhatsApp (estado_id < 1000): o principal só fica acessível depois que o produto
        foi de fato entregue por mensagem OU o cliente já respondeu a introdução (estado_id >= 2,
        ver _produto_ja_entregue_whatsapp) — um lead recém-criado (acabou de clicar no anúncio,
        estado 1) ainda não recebeu nada nem interagiu, mesmo já tendo guid/pedido_itens. A
        partir daí o principal fica acessível como preview/isca; só os itens tipo='bonus'
        exigem estado_id == 0 (pago) — o bônus aparece na lista mesmo bloqueado, como chamariz
        pro cliente mandar o comprovante.

    Retorna (pedido, item, erro):
      - guid inexistente:                                 (None, None, 'nao_encontrado')
      - pedido web não pago:                               (pedido, None, 'aguardando_pagamento')
      - pedido whatsapp ainda não entregue:                (pedido, None, 'ainda_nao_entregue')
      - item_id informado mas não pertence ao pedido:      (pedido, None, 'item_invalido')
      - item bônus do whatsapp sem pagamento confirmado:   (pedido, item, 'aguardando_pagamento')
      - tudo ok:                                           (pedido, item_ou_None, None)

    Usa get_item_pedido_ebook (não get_item_pedido) para que o item já venha com
    nome/imagens/arquivo resolvidos a partir do catálogo de e-books — o item retornado aqui é
    reaproveitado tanto pela tela do leitor quanto pela rota que serve o PDF.
    """
    from database import get_pedido_by_guid, get_item_pedido_ebook

    pedido = get_pedido_by_guid(guid)
    if not pedido:
        return None, None, 'nao_encontrado'

    canal_web = pedido['estado_id'] >= 1000
    pago = _pedido_pago(pedido)

    contribuicao = _entrega_contribuicao(pedido)

    if pedido['estado_id'] == 1008:  # contribuição: clicou, ainda sem e-mail — nada entregue
        return pedido, None, 'ainda_nao_entregue'

    if canal_web and not pago and not contribuicao:
        return pedido, None, 'aguardando_pagamento'

    if not canal_web and not _produto_ja_entregue_whatsapp(pedido):
        return pedido, None, 'ainda_nao_entregue'

    if item_id is not None:
        item = get_item_pedido_ebook(item_id, pedido['id'])
        # Item sem arquivo = item app do plano: não há o que ler/baixar (o app abre por "Meus apps").
        if not item or not item.get('path_arquivo'):
            return pedido, None, 'item_invalido'
        if (not canal_web or contribuicao) and item['tipo'] == 'bonus' and not pago:
            return pedido, item, 'aguardando_pagamento'
        return pedido, item, None

    return pedido, None, None


def listar_itens_ebook_do_cliente(pedido):
    """Junta todos os e-books pagos do cliente pra tela /pedido/<guid> — não só os do pedido que
    gerou o guid da URL, mas também os de outros pedidos pagos achados pelo mesmo email e/ou
    contact_phone (ver listar_pedidos_pagos_relacionados). Deduplica por e-book (não por linha
    de pedido_itens): o mesmo e-book pode ter sido vendido como principal num produto e como
    bônus/bump em outro, e o cliente pode ter comprado os dois.

    Regra de 'liberado prevalece': se o mesmo e-book aparecer bloqueado num pedido (bônus do
    WhatsApp ainda não pago) e liberado em outro pedido pago do cliente, mostra liberado — o
    cliente já tem acesso a esse e-book por outra via, não faz sentido escondê-lo.

    Só é chamada depois que resolver_pedido_por_guid já confirmou que o pedido do guid da URL
    está pago (web) ou que o produto já foi entregue (whatsapp) — ver ali as regras de acesso.
    """
    from database import (listar_itens_pedido_ebook, listar_pedidos_pagos_relacionados,
                          listar_pedidos_vinculados_pagos,
                          listar_itens_pedido_ebook_multiplos, garantir_guid_pedido)

    canal_web = pedido['estado_id'] >= 1000
    pago = _pedido_pago(pedido)

    linhas = []
    for item in listar_itens_pedido_ebook(pedido['id']):
        item = dict(item)
        item['guid_pedido'] = pedido['guid']
        item['bloqueado'] = ((not canal_web or _entrega_contribuicao(pedido)) and item['tipo'] == 'bonus' and not pago)
        linhas.append(item)

    # União de dois sinais de "mesmo cliente": o heurístico por e-mail/telefone (não pega se o
    # cliente trocou o contato no cross-sell da v2) e o vínculo explícito gravado em
    # /pay2?ref=<guid> (não depende do contato digitado). Dedup por id — o mesmo pedido pode
    # aparecer nos dois.
    # Entrega da contribuição (1009): o e-mail foi digitado na entrega, sem verificação nem pagamento — qualquer um
    # digita o de outra pessoa. Nada de juntar pedidos pelo contato: só o vínculo explícito (o checkout ?ref= dela).
    relacionados_por_id = {} if _entrega_contribuicao(pedido) else {
        r['id']: r for r in listar_pedidos_pagos_relacionados(
            pedido['id'], pedido.get('email'), pedido.get('contact_phone')
        )
    }
    for r in listar_pedidos_vinculados_pagos(pedido['id']):
        relacionados_por_id.setdefault(r['id'], r)
    relacionados = list(relacionados_por_id.values())
    outros_ids = [r['id'] for r in relacionados]
    if outros_ids:
        # Só chama garantir_guid_pedido pra quem realmente não tem guid ainda (a maioria já
        # tem, gerado na criação — ver criar_pedido_web_unificado) — evita um SELECT+UPDATE
        # redundante por pedido relacionado em toda visita à página. Envolto em try/except
        # porque um erro aqui é sobre um pedido OUTRO que não o da URL — não pode derrubar a
        # página inteira por causa de um pedido relacionado que nem é o que o cliente abriu
        # (mesmo espírito do try/except em criar_pedido/gerar_pix pra criar_itens_pedido_web:
        # é um extra que enriquece a página, não algo que pode quebrá-la).
        for relacionado in relacionados:
            if not relacionado.get('guid'):
                try:
                    garantir_guid_pedido(relacionado['id'])
                except Exception as e:
                    logger.error(f"[ESTANTE] Erro ao gerar guid pro pedido relacionado #{relacionado['id']}: {e}")
        # Sempre busca por todos os outros_ids (não só os que já tinham guid) — quem passou
        # pelo garantir_guid_pedido acima com sucesso já está com guid gravado no banco a
        # tempo desta query; se algum tiver falhado (raro, já logado acima), o item aparece
        # com guid_pedido nulo — link de leitura quebrado só pra aquele item, não a página.
        for item in listar_itens_pedido_ebook_multiplos(outros_ids):
            item = dict(item)
            item['bloqueado'] = False  # já filtrado por estado_id IN (0,1000) na query
            linhas.append(item)

    # Item app (do plano comprado) não tem arquivo: ele aparece em "Meus apps" (pela licença), não
    # como livro.
    linhas = [l for l in linhas if l.get('path_arquivo')]
    return _consolidar_itens_ebook(linhas)


def _consolidar_itens_ebook(linhas):
    """Deduplica itens pelo e-book real (entregavel_id; cai pra path_arquivo nos itens antigos sem
    ebook_produto_id, de antes da migration 061), preservando a ordem de primeira aparição
    (já vem ordenada por data de pagamento mais recente primeiro). Quando a mesma chave aparece
    mais de uma vez, prevalece a versão não-bloqueada — ver regra em listar_itens_ebook_do_cliente."""
    escolhidos = {}
    ordem = []
    for item in linhas:
        chave = item['entregavel_id'] if item.get('entregavel_id') else f"legacy:{item['path_arquivo']}"
        atual = escolhidos.get(chave)
        if atual is None:
            escolhidos[chave] = item
            ordem.append(chave)
        elif atual['bloqueado'] and not item['bloqueado']:
            escolhidos[chave] = item
    return [escolhidos[chave] for chave in ordem]
