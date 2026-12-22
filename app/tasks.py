# worker para tratar as mensagens da fila Redis
import logging
import os
import redis as redis_lib
from celery import shared_task, group, chord
from whatsapp import notificar_admin_erro_sistema

logger = logging.getLogger(__name__)

_redis = redis_lib.from_url(os.getenv("REDIS_URL", "redis://redis:6379/0"), decode_responses=True)

# O gateway WhatsApp Web entrega "pelo menos uma vez" e reentrega por até 24 h (outbox em disco) após
# uma queda; mensagens_pedidos.message_id não é UNIQUE, então esta chave é a única barreira contra
# duplicata. 300 s bastava para a Meta (retry curto); para o gateway precisa cobrir a janela da outbox.
_WEBHOOK_DEDUPE_TTL_S = 25 * 3600

#TODO rever max_retries e countdown, para não ficar tentando para sempre em caso de erro persistente, e para não demorar muito para tentar novamente em caso de erro temporário
@shared_task(name="tasks.processar_webhook", bind=True, max_retries=0)
def processar_webhook(self, body):
    # Deduplicação: WhatsApp pode entregar o mesmo webhook mais de uma vez (at-least-once delivery)
    redis_key = None
    try:
        msg_id = body['entry'][0]['changes'][0]['value']['messages'][0]['id']
        redis_key = f"wha:msg:{msg_id}"
        if not _redis.set(redis_key, 1, nx=True, ex=_WEBHOOK_DEDUPE_TTL_S):
            logger.warning(f"[TASK-WEBHOOK] ⚠️ Webhook duplicado ignorado: {msg_id}")
            return
    except (KeyError, IndexError):
        pass  # sem message_id (status updates, notificações) → processa normalmente
    except Exception as redis_err:
        # Redis fora do ar não deve matar a task; processa sem garantia de dedup
        logger.warning(f"[TASK-WEBHOOK] ⚠️ Redis indisponível para dedup, processando sem garantia: {redis_err}")
        redis_key = None

    logger.info("=" * 120)
    logger.info(f"[TASK-WEBHOOK] 📦 Dados recebidos para processamento da mensagem webhook:  {body}")
    from whatsapp_orquestrador import recebe_webhook
    try:
        # ============================================================================================
        #processa a mensagem do webhook, que pode ser uma mensagem nova do cliente, ou uma resposta do cliente a uma mensagem enviada, ou outras interações. O processamento envolve extrair os dados relevantes da mensagem, identificar o pedido associado (se houver), determinar o fluxo de atendimento adequado (introdução, envio de produto, etc) e enfileirar a tarefa correspondente para cada fluxo.
        recebe_webhook(body)
        logger.info("[TASK-WEBHOOK] ✅ Mensagem processada com sucesso!")
        logger.info("=" * 120)
    except Exception as exc:
        # Libera a chave para permitir retry em caso de crash (acks_late=True)
        if redis_key:
            try:
                _redis.delete(redis_key)
            except Exception:
                pass
        _contato_val = body.get('entry', [{}])[0].get('changes', [{}])[0].get('value', {}).get('contacts', [{}])[0]
        telefone = _contato_val.get('wa_id') or _contato_val.get('user_id', '?')
        logger.exception(f"[TASK-WEBHOOK] ❌ tel: {telefone} | body: {str(body)[:500]} | Erro: {exc}. Tentativa {self.request.retries + 1} de {self.max_retries + 1}")
        notificar_admin_erro_sistema(f"TASK-WEBHOOK | tel: {telefone} | {type(exc).__name__}")
        raise self.retry(exc=exc, countdown=30)



@shared_task(name="tasks.enviar_introducao_dinamico", bind=True, max_retries=0)
def fluxo_enviar_introducao_dinamico(self, pedido, mensagem_whatsapp=None, ordem=1, message_id=None):
    from database import listar_acoes_fluxo, salvar_mensagem_pedido, atualizar_estado_pedido
    from fluxos._executor_acao import executar_acao, filtrar_e_ordenar, calcular_delay, selecionar_variantes

    _TAG = "TASK-INTRODUCAO-DIN"
    produto_id = pedido['produto_id']
    pedido_id  = pedido['id']

    try:
        if ordem == 1:
            logger.info("=" * 120)
            logger.info(f"[{_TAG}] 📦 pedido #{pedido_id} | iniciando fluxo")
            dados_msg    = mensagem_whatsapp['entry'][0]['changes'][0]['value']['messages'][0]
            message_id   = dados_msg['id']
            mensagem_txt = dados_msg.get('text', {}).get('body', '') or ''
            salvar_mensagem_pedido(message_id, pedido_id, mensagem_txt, tipo_mensagem='recebida')
        else:
            logger.debug(f"[{_TAG}] ▶ pedido #{pedido_id} | retomando na ordem={ordem}")

        todas_acoes = listar_acoes_fluxo(produto_id, 'introducao')
        acoes = filtrar_e_ordenar(todas_acoes, ('sempre',))
        acoes = selecionar_variantes(acoes)

        if not acoes:
            raise ValueError(f"[{_TAG}] Nenhuma ação configurada para 'introducao' do produto {produto_id}")

        restantes = [a for a in acoes if a['ordem'] >= ordem]

        i = 0
        while i < len(restantes):
            acao = restantes[i]
            logger.debug(f"[{_TAG}] ▶ Executando #{acao['ordem']} [{acao['acao']}]")
            executar_acao(acao, pedido, message_id, pedido_id, tag=_TAG, aplicar_delay=False)
            i += 1

            if i < len(restantes):
                delay = calcular_delay(restantes[i])
                if delay > 0:
                    logger.debug(f"[{_TAG}] ⏳ Agendando #{restantes[i]['ordem']} em {delay:.1f}s")
                    fluxo_enviar_introducao_dinamico.apply_async(
                        kwargs={
                            'pedido':      pedido,
                            'ordem':       restantes[i]['ordem'],
                            'message_id':  message_id,
                        },
                        countdown=delay,
                    )
                    return

        atualizar_estado_pedido(pedido_id, 2)
        logger.info(f"[{_TAG}] ✅ Fluxo concluído. Estado pedido #{pedido_id} → 2.")
        logger.info("=" * 120)

    except Exception as exc:
        if self.request.retries >= self.max_retries:
            from database import atualizar_estado_pedido
            atualizar_estado_pedido(pedido_id, 1)
            logger.warning(f"[{_TAG}] 🔓 Estado revertido → 1 para pedido #{pedido_id} após erro")
        msg_txt = '(sem texto)'
        if mensagem_whatsapp:
            msg_txt = mensagem_whatsapp.get('entry', [{}])[0].get('changes', [{}])[0].get('value', {}).get('messages', [{}])[0].get('text', {}).get('body', '(sem texto)')
        logger.exception(f"[{_TAG}] ❌ pedido #{pedido_id} | tel: {pedido.get('contact_phone')} | msg: {str(msg_txt)[:500]} | Erro: {exc}")
        notificar_admin_erro_sistema(f"TASK-INTRODUCAO-DIN | pedido #{pedido_id} | tel: {pedido.get('contact_phone')} | {type(exc).__name__}")
        raise self.retry(exc=exc, countdown=30)


@shared_task(name="tasks.enviar_pedido_dinamico", bind=True, max_retries=0)
def fluxo_enviar_pedido_dinamico(self, pedido, mensagem_whatsapp=None, ordem=1, message_id=None, condicoes=None):
    from database import (
        listar_acoes_fluxo, salvar_mensagem_pedido, atualizar_estado_pedido,
        atualizar_pedido_com_interesse_produto, atualizar_pedido_com_data_envio_pedido,
    )
    from fluxos._executor_acao import executar_acao, filtrar_e_ordenar, calcular_delay, selecionar_variantes
    from agente_verifica_interesse import classificar_interesse_compra

    _TAG = "TASK-PEDIDO-DIN"
    produto_id = pedido['produto_id']
    pedido_id  = pedido['id']

    try:
        if ordem == 1:
            logger.info("=" * 120)
            logger.info(f"[{_TAG}] 📦 pedido #{pedido_id} | iniciando fluxo")
            dados_msg    = mensagem_whatsapp['entry'][0]['changes'][0]['value']['messages'][0]
            message_id   = dados_msg['id']
            mensagem_txt = dados_msg.get('text', {}).get('body', '') or ''
            salvar_mensagem_pedido(message_id, pedido_id, mensagem_txt, tipo_mensagem='recebida')

            logger.debug(f"[{_TAG}] 🤖 Classificando interesse...")
            interesse_raw  = classificar_interesse_compra(mensagem_txt)
            interesse      = interesse_raw.strip().rstrip('.!?').lower() == 'sim'
            condicao_ativa = 'interesse_sim' if interesse else 'interesse_nao'
            logger.debug(f"[{_TAG}] 🤖 Interesse: {interesse} → condicao='{condicao_ativa}' (IA: '{interesse_raw}')")
            atualizar_pedido_com_interesse_produto(pedido_id, interesse)
            condicoes = ['sempre', condicao_ativa]
        else:
            logger.debug(f"[{_TAG}] ▶ pedido #{pedido_id} | retomando na ordem={ordem}")

        todas_acoes = listar_acoes_fluxo(produto_id, 'pedido')
        acoes = filtrar_e_ordenar(todas_acoes, tuple(condicoes))
        acoes = selecionar_variantes(acoes)

        if not acoes:
            raise ValueError(f"[{_TAG}] Nenhuma ação configurada para 'pedido' do produto {produto_id}")

        restantes = [a for a in acoes if a['ordem'] >= ordem]

        i = 0
        while i < len(restantes):
            acao = restantes[i]
            logger.debug(f"[{_TAG}] ▶ Executando #{acao['ordem']} [{acao['acao']}] ({acao['condicao']})")
            executar_acao(acao, pedido, message_id, pedido_id, tag=_TAG, aplicar_delay=False)
            i += 1

            if i < len(restantes):
                delay = calcular_delay(restantes[i])
                if delay > 0:
                    logger.debug(f"[{_TAG}] ⏳ Agendando #{restantes[i]['ordem']} em {delay:.1f}s")
                    fluxo_enviar_pedido_dinamico.apply_async(
                        kwargs={
                            'pedido':     pedido,
                            'ordem':      restantes[i]['ordem'],
                            'message_id': message_id,
                            'condicoes':  condicoes,
                        },
                        countdown=delay,
                    )
                    return

        atualizar_estado_pedido(pedido_id, 3)
        atualizar_pedido_com_data_envio_pedido(pedido_id)
        logger.info(f"[{_TAG}] ✅ Fluxo concluído. Estado pedido #{pedido_id} → 3.")
        logger.info("=" * 120)

    except Exception as exc:
        if self.request.retries >= self.max_retries:
            from database import atualizar_estado_pedido
            atualizar_estado_pedido(pedido_id, 2)
            logger.warning(f"[{_TAG}] 🔓 Estado revertido → 2 para pedido #{pedido_id} após erro")
        msg_txt = '(sem texto)'
        if mensagem_whatsapp:
            msg_txt = mensagem_whatsapp.get('entry', [{}])[0].get('changes', [{}])[0].get('value', {}).get('messages', [{}])[0].get('text', {}).get('body', '(sem texto)')
        logger.exception(f"[{_TAG}] ❌ pedido #{pedido_id} | tel: {pedido.get('contact_phone')} | msg: {str(msg_txt)[:500]} | Erro: {exc}")
        notificar_admin_erro_sistema(f"TASK-PEDIDO-DIN | pedido #{pedido_id} | tel: {pedido.get('contact_phone')} | {type(exc).__name__}")
        raise self.retry(exc=exc, countdown=30)



@shared_task(name="tasks.responder_mensagem", bind=True, max_retries=2)
def fluxo_responder_mensagem(self, pedido, mensagem_whatsapp, tentativa_espera=0):
    logger.info("=" * 120)
    logger.info(f"[TASK-RESPONDER-MENSAGEM] 📦 Dados recebidos para responder mensagem: \n Pedido: {pedido},  \n Mensagem WhatsApp: {mensagem_whatsapp}")
    from fluxos.fluxo_responder import executar
    try:
        executar(pedido, mensagem_whatsapp, tentativa_espera=tentativa_espera)
        logger.info(f"[TASK-RESPONDER-MENSAGEM] ✅ Mensagem processada com sucesso!")
        logger.info("=" * 120)
    except Exception as exc:
        msg_txt = mensagem_whatsapp.get('entry', [{}])[0].get('changes', [{}])[0].get('value', {}).get('messages', [{}])[0].get('text', {}).get('body', '(sem texto)')
        logger.exception(f"[TASK-RESPONDER-MENSAGEM] ❌ pedido #{pedido.get('id')} | tel: {pedido.get('contact_phone')} | msg: {str(msg_txt)[:500]} | Erro: {exc}. Tentativa {self.request.retries + 1} de {self.max_retries + 1}")
        notificar_admin_erro_sistema(f"TASK-RESPONDER-MENSAGEM | pedido #{pedido.get('id')} | tel: {pedido.get('contact_phone')} | {type(exc).__name__}")
        raise

@shared_task(name="tasks.enviar_resposta_cliente", bind=True, max_retries=2)
def fluxo_enviar_resposta_cliente(self, pedido, resposta_cliente, pedido_id):
    logger.info(f"[TASK-ENVIAR-RESPOSTA] 📤 pedido #{pedido_id} | tel: {pedido.get('contact_phone')}")
    from fluxos.fluxo_responder import enviar_resposta
    from whatsapp import ErroTransienteWhatsApp
    try:
        enviar_resposta(pedido, resposta_cliente, pedido_id)
        logger.info(f"[TASK-ENVIAR-RESPOSTA] ✅ pedido #{pedido_id}")
    except ErroTransienteWhatsApp as exc:
        logger.warning(f"[TASK-ENVIAR-RESPOSTA] ⚠️ Erro transiente, reagendando | pedido #{pedido_id} | Tentativa {self.request.retries + 1} de {self.max_retries + 1}")
        raise self.retry(exc=exc, countdown=60)
    except Exception as exc:
        logger.exception(f"[TASK-ENVIAR-RESPOSTA] ❌ pedido #{pedido_id} | Erro: {exc}. Tentativa {self.request.retries + 1} de {self.max_retries + 1}")
        notificar_admin_erro_sistema(f"TASK-ENVIAR-RESPOSTA | pedido #{pedido_id} | tel: {pedido.get('contact_phone')} | {type(exc).__name__}")
        raise


@shared_task(name="tasks.conferir_comprovante_dinamico", bind=True, max_retries=0)
def fluxo_conferir_comprovante_dinamico(self, pedido, mensagem_whatsapp):
    logger.info("=" * 120)
    logger.info(f"[TASK-COMPROVANTE-DIN] 📦 Dados recebidos: \n Pedido: {pedido}")
    from fluxos.fluxo_comprovante_dinamico import executar
    try:
        executar(pedido, mensagem_whatsapp)
        logger.info(f"[TASK-COMPROVANTE-DIN] ✅ Mensagem processada com sucesso!")
        logger.info("=" * 120)
    except Exception as exc:
        if self.request.retries >= self.max_retries:
            # pedido['estado_id'] é o estado lido pelo orquestrador ANTES de travar no 13
            from fluxos.fluxo_comprovante_dinamico import destravar_apos_erro
            destravar_apos_erro(pedido.get('id'), pedido.get('estado_id'))
        msg_txt = mensagem_whatsapp.get('entry', [{}])[0].get('changes', [{}])[0].get('value', {}).get('messages', [{}])[0].get('text', {}).get('body', '(sem texto)')
        logger.exception(f"[TASK-COMPROVANTE-DIN] ❌ pedido #{pedido.get('id')} | tel: {pedido.get('contact_phone')} | msg: {str(msg_txt)[:500]} | Erro: {exc}. Tentativa {self.request.retries + 1} de {self.max_retries + 1}")
        notificar_admin_erro_sistema(f"TASK-COMPROVANTE-DIN | pedido #{pedido.get('id')} | tel: {pedido.get('contact_phone')} | {type(exc).__name__}")
        raise self.retry(exc=exc, countdown=30)


@shared_task(name="tasks.confirmar_pagamento_informado", bind=True, max_retries=0)
def fluxo_confirmar_pagamento_informado(self, pedido, message_id, valor=None):
    logger.info(f"[TASK-PAGAMENTO-INFORMADO] 📦 pedido #{pedido.get('id')} | valor citado: {valor}")
    from fluxos.fluxo_comprovante_dinamico import executar_pagamento_informado
    try:
        executar_pagamento_informado(pedido, message_id, valor)
    except Exception as exc:
        # o destravamento (0 se já pago, senão o estado anterior) é feito em executar_pagamento_informado
        logger.exception(f"[TASK-PAGAMENTO-INFORMADO] ❌ pedido #{pedido.get('id')} | Erro: {exc}")
        notificar_admin_erro_sistema(f"TASK-PAGAMENTO-INFORMADO | pedido #{pedido.get('id')} | tel: {pedido.get('contact_phone')} | {type(exc).__name__}")
        raise


@shared_task(name="tasks.transcrever_audio", bind=True, max_retries=0)
def fluxo_transcrever_audio(self, pedido, mensagem_whatsapp, path_audio=None):
    logger.info("=" * 120)
    logger.info(f"[TASK-TRANSCRIBIR-AUDIO] 📦 Dados recebidos para transcrever áudio: \n Pedido: {pedido},  \n Mensagem WhatsApp: {mensagem_whatsapp}")
    from fluxos.fluxo_transcrever import executar
    try:
        executar(pedido, mensagem_whatsapp, path_audio=path_audio)
        logger.info(f"[TASK-TRANSCRIBIR-AUDIO] ✅ Mensagem processada com sucesso!")
        logger.info("=" * 120)
    except Exception as exc:
        msg = mensagem_whatsapp.get('entry', [{}])[0].get('changes', [{}])[0].get('value', {}).get('messages', [{}])[0]
        audio_id = msg.get('audio', {}).get('id', '?')
        logger.exception(f"[TASK-TRANSCRIBIR-AUDIO] ❌ pedido #{pedido.get('id')} | tel: {pedido.get('contact_phone')} | audio_id: {audio_id} | Erro: {exc}. Tentativa {self.request.retries + 1} de {self.max_retries + 1}")
        notificar_admin_erro_sistema(f"TASK-TRANSCRIBIR-AUDIO | pedido #{pedido.get('id')} | tel: {pedido.get('contact_phone')} | {type(exc).__name__}")
        raise self.retry(exc=exc, countdown=30)


@shared_task(name="tasks.followup_pagamento_dinamico", bind=True, max_retries=0)
def fluxo_followup_pagamento_dinamico(self):
    from fluxos.fluxo_followup_dinamico import executar
    try:
        executar()
        logger.info(f"[TASK-FOLLOWUP-DIN] ✅ rotina executada com sucesso!")
    except Exception as exc:
        logger.error(f"[TASK-FOLLOWUP-DIN] ❌ Erro: {exc}")
        import traceback
        traceback.print_exc()

@shared_task(name="tasks.followup_interesse_dinamico", bind=True, max_retries=0)
def fluxo_followup_interesse_dinamico(self):
    from fluxos.fluxo_followup_interesse_dinamico import executar
    try:
        executar()
        logger.info(f"[TASK-FOLLOWUP-INT] ✅ rotina executada com sucesso!")
    except Exception as exc:
        logger.error(f"[TASK-FOLLOWUP-INT] ❌ Erro: {exc}")
        import traceback
        traceback.print_exc()

@shared_task(name="tasks.reenviar_entregas_pendentes")
def reenviar_entregas_pendentes():
    """A cada 30 min: compra paga (site, últimos 3 dias, há mais de 20 min) sem o e-mail de entrega — reenvia. Rede de
    segurança para quando o Gmail recusou por cota e as novas tentativas da tarefa acabaram (cota_email.py)."""
    import cota_email
    import database as db
    if cota_email.estourada():
        logger.info('[TASK-EMAIL] Varredura de entregas: cota do Gmail ainda estourada; tenta na próxima')
        return 0
    # Só pedidos do site (os do WhatsApp também chegam a 1000 e não recebem este e-mail — mesmo critério de quem
    # enfileira a entrega: fluxo_inicial = 'web').
    pendentes = db.db.execute_query(
        """SELECT id FROM pedidos WHERE estado_id = 1000 AND fluxo_inicial = 'web' AND email IS NOT NULL
             AND email <> '' AND data_envio_ebook IS NULL AND data_pagamento >= NOW() - INTERVAL 3 DAY
             AND data_pagamento < NOW() - INTERVAL 20 MINUTE
           ORDER BY data_pagamento LIMIT 100""", fetch_all=True) or []
    entregues = 0
    for linha in pendentes:
        if cota_email.falhas(f"entrega:{linha['id']}") >= 6:
            continue   # falhou 6 vezes por outro motivo (ex.: endereço recusado): não trava a fila; o log já avisou
        try:
            if _entregar_pedido(linha['id']):
                entregues += 1
        except Exception as exc:
            logger.error(f"[TASK-EMAIL] Varredura: entrega do pedido #{linha['id']} falhou: {exc}")
            if cota_email.e_limite_do_gmail(exc):
                break   # sem cota: o resto fica para a próxima varredura
            cota_email.falhas(f"entrega:{linha['id']}", somar=True)
    if pendentes:
        logger.warning(f'[TASK-EMAIL] Varredura de entregas: {entregues} de {len(pendentes)} pendente(s) enviada(s)')
    return entregues


@shared_task(name="tasks.followup_pagamento_web", bind=True, max_retries=0)
def fluxo_followup_pagamento_web(self):
    from fluxos.fluxo_followup_web import executar
    import cota_email
    if cota_email.estourada():   # venda primeiro: o follow-up espera a cota do Gmail voltar
        logger.info("[TASK-FOLLOWUP-WEB] Esperando: a cota do Gmail estourou há menos de 1 h")
        return
    try:
        executar()
        logger.info(f"[TASK-FOLLOWUP-WEB] ✅ rotina executada com sucesso!")
    except Exception as exc:
        logger.error(f"[TASK-FOLLOWUP-WEB] ❌ Erro: {exc}")
        import traceback
        traceback.print_exc()

@shared_task(name="tasks.enviar_email_contribuicao_entrega", bind=True, max_retries=1)
def enviar_email_contribuicao_entrega(self, pedido_id: int):
    """Contribuição no site (docs/CONTRIBUICAO_WEB.md): 'seu livro chegou', logo depois do e-mail informado."""
    from fluxos.fluxo_contribuicao_email import enviar_entrega
    try:
        enviar_entrega(pedido_id)
    except Exception as exc:
        logger.error(f"[TASK-CONTRIBUICAO] ❌ Erro no e-mail de entrega do pedido #{pedido_id}: {exc}")
        raise self.retry(exc=exc, countdown=60)


@shared_task(name="tasks.reenviar_email_estante", bind=True, max_retries=0)
def reenviar_email_estante(self, pedido_id: int):
    """Botão "Reenviar o e-mail" da Estante 2 (web/estante_acesso.py; limites já checados na rota). Sem retry: um
    reenvio a menos é melhor que dois iguais. Entrega da contribuição (1009) usa o e-mail dela; pago, o de entrega."""
    import database as db
    try:
        pedido = db.get_pedido(pedido_id)
        if pedido and pedido['estado_id'] == db.ESTADO_CONTRIBUICAO_ENTREGUE:
            from fluxos.fluxo_contribuicao_email import enviar_entrega
            enviar_entrega(pedido_id, reenvio=True)
        else:
            from fluxos.entrega_pedido_email import executar
            executar(pedido_id, reenvio=True)
        logger.info(f"[TASK-ESTANTE-REENVIO] ✅ E-mail do pedido #{pedido_id} reenviado")
    except Exception as exc:
        logger.error(f"[TASK-ESTANTE-REENVIO] ❌ Erro ao reenviar o e-mail do pedido #{pedido_id}: {exc}")


@shared_task(name="tasks.lembretes_contribuicao", bind=True, max_retries=0)
def lembretes_contribuicao(self):
    """Contribuição no site: lembretes por e-mail (2h e 24h depois da entrega, das 8h às 22h)."""
    from fluxos.fluxo_contribuicao_email import executar_lembretes
    import cota_email
    if cota_email.estourada():   # venda primeiro: o follow-up espera a cota do Gmail voltar
        logger.info("[TASK-CONTRIBUICAO] Lembretes esperando: a cota do Gmail estourou há menos de 1 h")
        return
    try:
        enviados = executar_lembretes()
        if enviados:
            logger.info(f"[TASK-CONTRIBUICAO] ✅ {enviados} lembrete(s) enviado(s)")
    except Exception as exc:
        logger.error(f"[TASK-CONTRIBUICAO] ❌ Erro nos lembretes: {exc}")
        import traceback
        traceback.print_exc()


@shared_task(name="tasks.verificar_emails_clientes", bind=True, max_retries=0)
def verificar_emails_clientes(self):
    """Leitor da caixa de atendimento (admin@lsnlivros.com.br): triagem, vínculo com o pedido e
    resposta pronta na fila /admin/atendimento-email. Roda a cada 10min (ver celery_app.py)."""
    _TAG = "TASK-EMAIL-CONVERSAS"
    lock_key = "lock:email_conversas"
    if not _redis.set(lock_key, 1, nx=True, ex=590):  # TTL 9m50s — evita sobreposição entre rodadas de 10min
        logger.info(f"[{_TAG}] ⏭ Outra instância já em execução — ignorando")
        return
    try:
        from fluxos.fluxo_email_conversas import executar
        executar()
        logger.info(f"[{_TAG}] ✅ rotina executada com sucesso!")
    except Exception as exc:
        logger.error(f"[{_TAG}] ❌ Erro: {exc}")
        import traceback
        traceback.print_exc()
    finally:
        _redis.delete(lock_key)


@shared_task(name="tasks.enviar_confirmacao_web", bind=True, max_retries=2)
def fluxo_enviar_confirmacao_web(self, pedido_id: int):
    logger.info("=" * 120)
    logger.info(f"[TASK-CONFIRMACAO-WEB] 🛒 Iniciando entrega web para pedido #{pedido_id}")
    from fluxos.fluxo_confirmacao_web_dinamico import executar
    try:
        executar(pedido_id)
        logger.info(f"[TASK-CONFIRMACAO-WEB] ✅ Entrega concluída para pedido #{pedido_id}")
        logger.info("=" * 120)
    except Exception as exc:
        logger.error(f"[TASK-CONFIRMACAO-WEB] ❌ Erro: {exc}. Tentativa {self.request.retries + 1} de {self.max_retries + 1}")
        import traceback
        traceback.print_exc()
        logger.info("=" * 120)
        raise self.retry(exc=exc, countdown=60)


@shared_task(bind=True, max_retries=1)
def processar_uploads_google_ads(self):
    from google.ads.googleads.client import GoogleAdsClient
    try:
        logger.info(f"[TASK-GOOGLE-ADS] 📦 Iniciando processamento de uploads para Google Ads...")
        from fluxos.fluxo_upload_google_ads import executar
        executar()
        logger.info(f"[TASK-GOOGLE-ADS] ✅ rotina executada com sucesso!")

    except Exception as exc:
        logger.error(f"[TASK-GOOGLE-ADS] ❌ Erro: {exc}. Tentativa {self.request.retries + 1} de {self.max_retries + 1} ")
        import traceback
        traceback.print_exc()
        logger.info("=" * 120)
        # Se a API cair ou houver erro de rede, tenta novamente em 10 min
        raise self.retry(exc=exc, countdown=600)

@shared_task(bind=True, max_retries=1)
def processar_uploads_google_sheets(self):
    try:
        logger.info("[TASK-GOOGLE-SHEETS] 📦 Iniciando exportação para Google Sheets...")
        from fluxos.fluxo_upload_google_ads import exportar_para_google_sheets
        exportar_para_google_sheets()
        logger.info("[TASK-GOOGLE-SHEETS] ✅ Rotina executada com sucesso!")
    except Exception as exc:
        logger.error(f"[TASK-GOOGLE-SHEETS] ❌ Erro: {exc}")
        import traceback
        traceback.print_exc()
        raise self.retry(exc=exc, countdown=600)


@shared_task(bind=True, max_retries=1)
def processar_orcamento_sheets(self, data_str=None):
    lock_key = "lock:orcamento_sheets"
    if not _redis.set(lock_key, 1, nx=True, ex=3300):  # TTL 55 min — evita sobreposição entre execuções horárias
        logger.info("[TASK-ORCAMENTO-SHEETS] ⏭ Outra instância já em execução — ignorando")
        return

    try:
        from datetime import datetime, timezone, timedelta
        _SP_TZ = timezone(timedelta(hours=-3))
        agora = datetime.now(_SP_TZ)

        if data_str:
            datas = [data_str]
        else:
            hoje  = agora.strftime('%Y-%m-%d')
            ontem = (agora - timedelta(days=1)).strftime('%Y-%m-%d')
            datas = [hoje]
            if agora.hour <= 4:  # Google Ads ainda apura o dia anterior até ~04h
                datas.append(ontem)

        from fluxos.fluxo_orcamento_sheets import processar_orcamento_sheets as _fn
        for data in datas:
            logger.info(f"[TASK-ORCAMENTO-SHEETS] 📊 Processando data={data}...")
            resultado = _fn(data)
            logger.info(f"[TASK-ORCAMENTO-SHEETS] ✅ {data}: {resultado}")
    except Exception as exc:
        logger.error(f"[TASK-ORCAMENTO-SHEETS] ❌ Erro: {exc}")
        import traceback
        traceback.print_exc()
        raise self.retry(exc=exc, countdown=600)
    finally:
        _redis.delete(lock_key)


@shared_task
def processar_orcamento_meta(data_str=None):
    """Destino das vendas e investimento das campanhas da Meta. Sem retry: a leitura se repete na hora seguinte."""
    lock_key = "lock:orcamento_meta"
    if not _redis.set(lock_key, 1, nx=True, ex=3300):  # TTL 55 min — evita sobreposição entre execuções horárias
        logger.info("[TASK-ORCAMENTO-META] ⏭ Outra instância já em execução — ignorando")
        return

    try:
        from fluxos.fluxo_orcamento_meta import processar_orcamento_meta as _fn
        _fn(data_str)
    except Exception as exc:
        logger.error(f"[TASK-ORCAMENTO-META] ❌ Erro: {type(exc).__name__}: {exc}")
    finally:
        _redis.delete(lock_key)


@shared_task
def processar_conversoes_meta():
    """Sem retry: o que não foi aceito volta na hora seguinte."""
    lock_key = "lock:conversoes_meta"
    if not _redis.set(lock_key, 1, nx=True, ex=3300):  # TTL 55 min — evita sobreposição entre execuções horárias
        logger.info("[TASK-CONVERSOES-META] ⏭ Outra instância já em execução — ignorando")
        return

    try:
        from fluxos.fluxo_meta_conversoes import executar
        executar()
    except Exception as exc:
        logger.error(f"[TASK-CONVERSOES-META] ❌ Erro: {type(exc).__name__}: {exc}")
    finally:
        _redis.delete(lock_key)


def _extrair_waba_id(data):
    """health_status traz a cadeia de entidades (PHONE_NUMBER, WABA, BUSINESS, APP) —
    extrai o id da entidade WABA, se presente."""
    entidades = (data.get('health_status') or {}).get('entities', [])
    for e in entidades:
        if e.get('entity_type') == 'WABA':
            return e.get('id')
    return None


def _registrar_mudancas_estado(t, nova_qualidade, novo_status):
    """Grava em notificacoes_telefone só quando quality_rating ou status_api realmente
    mudaram em relação ao que já estava salvo — inclusive na primeira checagem
    (UNKNOWN/None → primeiro valor real), por decisão explícita do usuário."""
    from database import criar_notificacao_telefone

    velha_qualidade = t.get('quality_rating')
    if velha_qualidade != nova_qualidade:
        de = velha_qualidade or 'nunca checado'
        criar_notificacao_telefone(
            t['id'], t['produto_id'], 'quality_rating_change',
            f"Qualidade mudou de {de} para {nova_qualidade}",
            payload_raw={'de': velha_qualidade, 'para': nova_qualidade, 'origem': 'polling'}
        )

    velho_status = t.get('status_api')
    if novo_status and velho_status != novo_status:
        de = velho_status or 'nunca checado'
        criar_notificacao_telefone(
            t['id'], t['produto_id'], 'status_change',
            f"Status mudou de {de} para {novo_status}",
            payload_raw={'de': velho_status, 'para': novo_status, 'origem': 'polling'}
        )


def _checar_qualidade_telefone(t, _TAG):
    """Consulta a Graph API (ou o gateway WhatsApp Web, conforme o provedor do número) pra um número e persiste o resultado. Roda em thread própria
    (chamada via ThreadPoolExecutor) — cada chamada usa sua própria conexão do pool do MySQL,
    então é segura em paralelo. Retorna True em caso de sucesso, False em falha."""
    import requests
    from database import (get_whatsapp_token, get_whatsapp_api_url, atualizar_qualidade_telefone,
                           registrar_erro_qualidade_telefone, normalizar_quality_rating)

    telefone_id = t['id']
    try:
        token = get_whatsapp_token(t['api_phone_number_id'])
        url_base = get_whatsapp_api_url(t['api_phone_number_id'])
    except ValueError as e:
        registrar_erro_qualidade_telefone(telefone_id, str(e)[:255])
        logger.warning(f"[{_TAG}] ⚠️ Telefone #{telefone_id} ({t['telefone']}): {e}")
        return False
    try:
        resp = requests.get(
            f"{url_base}{t['api_phone_number_id']}",
            headers={"Authorization": f"Bearer {token}"},
            params={"fields": "quality_rating,status,name_status,health_status"},
            timeout=15,
        )
        if not resp.ok:
            registrar_erro_qualidade_telefone(telefone_id, f"HTTP {resp.status_code}: {resp.text[:200]}")
            logger.warning(f"[{_TAG}] ⚠️ Telefone #{telefone_id} ({t['telefone']}): HTTP {resp.status_code} — {resp.text[:200]}")
            return False

        data = resp.json()
        nova_qualidade = normalizar_quality_rating(data.get('quality_rating'))
        novo_status = data.get('status')
        waba_id = _extrair_waba_id(data)

        _registrar_mudancas_estado(t, nova_qualidade, novo_status)

        atualizar_qualidade_telefone(telefone_id, nova_qualidade, novo_status, data.get('name_status'), waba_id)
        return True
    except Exception as e:
        registrar_erro_qualidade_telefone(telefone_id, str(e)[:255])
        logger.warning(f"[{_TAG}] ⚠️ Telefone #{telefone_id} ({t['telefone']}): erro — {e}")
        return False


def _executar_checagem_qualidade(telefones, _TAG):
    """Roda _checar_qualidade_telefone em paralelo pra uma lista de números e loga o
    resultado. Compartilhado pela rodada horária (todos os números) e pela rodada sob
    demanda (só os números de um produto)."""
    from concurrent.futures import ThreadPoolExecutor

    logger.info(f"[{_TAG}] 🔍 Checando qualidade de {len(telefones)} números...")

    # Chamadas de rede em paralelo (I/O-bound) — o pool de conexões do MySQL tem
    # pool_size=5, então limitamos a mesma quantidade de threads simultâneas.
    with ThreadPoolExecutor(max_workers=5) as pool:
        resultados = list(pool.map(lambda t: _checar_qualidade_telefone(t, _TAG), telefones))

    ok = sum(1 for r in resultados if r)
    falhas = len(resultados) - ok
    logger.info(f"[{_TAG}] ✅ Concluído: {ok} ok, {falhas} falha(s) de {len(telefones)}")
    # Alerta só em falha generalizada (ex: WHATSAPP_API_URL errado, Graph API fora do ar) —
    # não a cada execução por causa de 1-2 tokens já conhecidos como quebrados (ex: placeholder
    # não preenchido), senão o alerta vira ruído e passa a ser ignorado.
    if telefones and falhas / len(telefones) >= 0.3:
        notificar_admin_erro_sistema(f"{_TAG} | {falhas} de {len(telefones)} número(s) com falha na checagem — pode ser problema sistêmico")
    return ok, falhas


@shared_task(name="tasks.verificar_qualidade_whatsapp", bind=True, max_retries=0)
def verificar_qualidade_whatsapp(self):
    """Checa quality_rating/status/name_status de todos os números cadastrados, via Graph API,
    e persiste em telefones_produto. Roda de hora em hora (min :20). Substitui a checagem
    manual via scripts/diagnostico_whatsapp_estado.py."""
    _TAG = "TASK-QUALIDADE-WPP"
    lock_key = "lock:qualidade_whatsapp"
    if not _redis.set(lock_key, 1, nx=True, ex=3300):  # TTL 55 min — evita sobreposição entre execuções horárias
        logger.info(f"[{_TAG}] ⏭ Outra instância já em execução — ignorando")
        return
    try:
        from database import listar_telefones_com_token
        _executar_checagem_qualidade(listar_telefones_com_token(), _TAG)
    except Exception as exc:
        logger.error(f"[{_TAG}] ❌ Erro geral: {exc}")
        import traceback
        traceback.print_exc()
        notificar_admin_erro_sistema(f"{_TAG} | erro geral: {type(exc).__name__}")
    finally:
        _redis.delete(lock_key)


@shared_task(name="tasks.coletar_custo_whatsapp", bind=True, max_retries=1)
def coletar_custo_whatsapp(self, data=None, fonte='intradia'):
    """Lê o custo das mensagens da Meta (pricing_analytics) e grava em whatsapp_custo_diario.
    Agendada a cada 30 min (:25/:55, 6h–23h) para o dia D e às 05h55 para o fechamento do D-1.
    data='AAAA-MM-DD' força um dia específico (backfill); sem data: hoje, ou ontem se fonte='fechamento'.
    Fora de produção não chama a Meta (ver whatsapp_custo.coletar_dia)."""
    import datetime
    from zoneinfo import ZoneInfo
    from whatsapp_custo import coletar_dia
    _TAG = "TASK-CUSTO-WPP"
    if data:
        dia = datetime.date.fromisoformat(data)
    else:
        dia = datetime.datetime.now(ZoneInfo('America/Sao_Paulo')).date()
        if fonte == 'fechamento':
            dia -= datetime.timedelta(days=1)
    if not _redis.set("lock:custo_whatsapp", 1, nx=True, ex=900):
        logger.info(f"[{_TAG}] ⏭ Outra instância já em execução — ignorando")
        if fonte == 'fechamento' and self.request.retries < self.max_retries:
            # Fechamento não pode ser pulado (o dia ficaria parcial): tenta de novo quando o lock liberar
            raise self.retry(kwargs={'data': dia.isoformat(), 'fonte': fonte}, countdown=1200)
        if fonte == 'fechamento':
            logger.error(f"[{_TAG}] ❌ Fechamento de {dia} pulado: lock ocupado também na nova tentativa")
        return
    problema = None  # descrição da falha que merece alerta (só WABAs de número CONNECTED ou erro geral)
    try:
        r = coletar_dia(dia, fonte)
        if r['falhas_conectados']:
            problema = (f"{len(r['falhas_conectados'])} WABA(s) de número CONNECTED falharam em {dia} ({fonte}): "
                        f"{', '.join(r['falhas_conectados'])}")
    except Exception as exc:
        import traceback
        traceback.print_exc()
        problema = f"erro geral em {dia} ({fonte}): {type(exc).__name__}: {exc}"
    finally:
        _redis.delete("lock:custo_whatsapp")
    if not problema:
        return
    if fonte != 'fechamento':
        # A intradia não reagenda nem alerta (seria a cada 30 min): a próxima rodada já tenta de novo e o
        # fechamento das 05h55 é quem garante o dia completo.
        logger.warning(f"[{_TAG}] ⚠️ {problema}")
        return
    # Sem o fechamento o dia fica "parcial" para sempre (falta o trecho 23h55–24h): tenta de novo em 20 min
    # (06h15, antes da intradia das 06h25 disputar o lock); se ainda falhar, registra erro e alerta.
    reagendar = self.request.retries < self.max_retries
    if reagendar:
        logger.warning(f"[{_TAG}] ⚠️ {problema} — nova tentativa em 20 min")
    else:
        logger.error(f"[{_TAG}] ❌ {problema}")
        notificar_admin_erro_sistema(f"{_TAG} | {problema}"[:200])
    if reagendar:
        # Data fixa: se a nova tentativa cair depois da meia-noite, ainda relê o mesmo dia
        raise self.retry(kwargs={'data': dia.isoformat(), 'fonte': fonte}, countdown=1200)


@shared_task(name="tasks.verificar_status_wpp_web", bind=True, max_retries=0)
def verificar_status_wpp_web(self):
    """Checagem rápida (a cada 2 min) só dos chips do gateway WhatsApp Web.

    A checagem horária de qualidade é lenta para o gateway: se o chip cai (logout pelo celular, conflito de
    sessão), o vendas-web só descobre no minuto :20 seguinte e, até lá, os fluxos automáticos continuam
    tentando enviar. Aqui a consulta é leve (GET no gateway, nunca na Meta) e reaproveita
    _checar_qualidade_telefone, que grava status_api e registra a mudança em notificacoes_telefone.

    Não usa _executar_checagem_qualidade de propósito: aquela dispara alerta ao admin com >=30% de falhas, e
    com poucos chips um gateway fora do ar seria 100% de falha a cada 2 minutos (spam)."""
    _TAG = "TASK-STATUS-WPP-WEB"
    if not _redis.set("lock:status_wpp_web", 1, nx=True, ex=90):
        logger.info(f"[{_TAG}] ⏭ Outra instância já em execução — ignorando")
        return
    try:
        from database import listar_telefones_com_token
        for t in listar_telefones_com_token():
            if t.get('provedor') == 'wpp_web':
                _checar_qualidade_telefone(t, _TAG)
    except Exception as exc:
        logger.error(f"[{_TAG}] ❌ Erro geral: {exc}")


@shared_task(name="tasks.verificar_qualidade_whatsapp_produto", bind=True, max_retries=0)
def verificar_qualidade_whatsapp_produto(self, produto_id):
    """Versão sob demanda de verificar_qualidade_whatsapp, escopada a um produto — disparada
    pelo botão 'Atualizar agora' em admin/numeros_whatsapp.html. Lock próprio (curto, só
    contra clique duplo) pra não disputar com a rodada horária global."""
    _TAG = "TASK-QUALIDADE-WPP-PRODUTO"
    lock_key = f"lock:qualidade_whatsapp:produto:{produto_id}"
    if not _redis.set(lock_key, 1, nx=True, ex=30):
        logger.info(f"[{_TAG}] ⏭ Já em execução pro produto #{produto_id} — ignorando clique duplicado")
        return
    try:
        from database import listar_telefones_com_token
        _executar_checagem_qualidade(listar_telefones_com_token(produto_id), _TAG)
    except Exception as exc:
        logger.error(f"[{_TAG}] ❌ Erro geral (produto #{produto_id}): {exc}")
        import traceback
        traceback.print_exc()
    finally:
        _redis.delete(lock_key)


@shared_task(name="tasks.processar_evento_conta_whatsapp", bind=True, max_retries=1)
def processar_evento_conta_whatsapp(self, body):
    """Persiste eventos de webhook de nível-número (qualidade, nome) e de nível-conta
    (WABA/Business Manager). Roteada na fila 'normal' — separada da fila 'urgente' usada
    por tasks.processar_webhook (fluxo de mensagens/vendas)."""
    try:
        from whatsapp_eventos_conta import processar_evento_conta
        processar_evento_conta(body)
    except Exception as exc:
        logger.error(f"[TASK-EVENTO-CONTA] ❌ Erro: {exc}")
        import traceback
        traceback.print_exc()
        if self.request.retries >= self.max_retries:
            notificar_admin_erro_sistema(f"TASK-EVENTO-CONTA | falha definitiva: {type(exc).__name__}")
        raise self.retry(exc=exc, countdown=60)


@shared_task(bind=True, max_retries=0)
def processar_pagamentos_pix(self, tenant_slug: str = 'lsn-livros'):
    try:
        logger.info(f'[TASK-PIX-BB][{tenant_slug}] Iniciando coleta de PIX recebidos')
        from fluxos.fluxo_pix_bb import executar
        executar(tenant_slug=tenant_slug)
        logger.info(f'[TASK-PIX-BB][{tenant_slug}] ✅ Concluído')
    except Exception as exc:
        logger.error(f'[TASK-PIX-BB][{tenant_slug}] ❌ Erro: {exc}')
        import traceback
        traceback.print_exc()


@shared_task(bind=True, max_retries=0)
def processar_pagamentos_pix_fechamento(self, tenant_slug: str = 'lsn-livros'):
    """Busca PIX de ontem para cobrir o gap 23:15–23:59 não capturado na última execução do dia."""
    try:
        from datetime import datetime, timezone, timedelta
        from fluxos.fluxo_pix_bb import executar
        _SP_TZ = timezone(timedelta(hours=-3))
        ontem = (datetime.now(_SP_TZ) - timedelta(days=1)).strftime('%d/%m/%Y')
        logger.info(f'[TASK-PIX-BB-FECHAMENTO][{tenant_slug}] Buscando PIX de ontem ({ontem})')
        executar(ontem, tenant_slug=tenant_slug)
        logger.info(f'[TASK-PIX-BB-FECHAMENTO][{tenant_slug}] ✅ Concluído')
    except Exception as exc:
        logger.error(f'[TASK-PIX-BB-FECHAMENTO][{tenant_slug}] ❌ Erro: {exc}')
        import traceback
        traceback.print_exc()


@shared_task(bind=True, max_retries=0)
def verificar_pagamentos_pendentes(self):
    try:
        logger.info('[TASK-RESILIENCIA-PGTO] Iniciando sweep de pagamentos BB Pay pendentes')
        from fluxos.fluxo_verificar_pagamentos_pendentes import executar
        executar()
        logger.info('[TASK-RESILIENCIA-PGTO] ✅ Sweep concluído')
    except Exception as exc:
        logger.error(f'[TASK-RESILIENCIA-PGTO] ❌ Erro: {exc}')
        import traceback
        traceback.print_exc()


@shared_task(bind=True, max_retries=0)
def verificar_cartao_pendente(self):
    try:
        logger.info('[TASK-RESILIENCIA-CARTAO] Iniciando sweep de cartão Cielo pendente')
        from fluxos.fluxo_verificar_cartao_pendente import executar
        executar()
        logger.info('[TASK-RESILIENCIA-CARTAO] ✅ Sweep concluído')
    except Exception as exc:
        logger.error(f'[TASK-RESILIENCIA-CARTAO] ❌ Erro: {exc}')
        import traceback
        traceback.print_exc()


def _entregar_pedido(pedido_id: int) -> bool:
    """O caminho único da entrega do site (a tarefa e a varredura): libera os apps e a música e manda o e-mail.
    Trava curta por pedido: a tarefa e a varredura não mandam o mesmo e-mail ao mesmo tempo. False = outro processo
    está entregando este pedido agora."""
    import cota_email
    from fluxos.entrega_pedido_email import executar
    if not cota_email.travar(f'entrega:{pedido_id}'):
        logger.info(f"[TASK-EMAIL] Pedido #{pedido_id}: outra execução está entregando agora")
        return False
    try:
        # Todo caminho que confirma pagamento web passa por aqui: é o ponto único para liberar os apps
        # (App Fatias etc.) que o produto dá — antes do e-mail, para ele já levar o botão do app.
        # Idempotente; se falhar, a rota "abrir app" da Estante e a reconciliação de hora em hora cobrem.
        try:
            from apps._nucleo.licenca import liberar_licencas_do_pedido
            liberar_licencas_do_pedido(pedido_id)
        except Exception as exc:
            logger.error(f"[TASK-EMAIL] ❌ Erro ao liberar apps do pedido #{pedido_id}: {exc}")
        # Mesmo ponto para a Música (o e-mail já leva o botão "Ouvir minha música"); se falhar, a área da
        # compra e a manutenção de 5 em 5 min (musica.manutencao) liberam.
        try:
            from musica import casos_de_uso as musica_uc
            from musica.fabrica import servicos as musica_servicos
            musica_uc.liberar_do_pedido(musica_servicos(), pedido_id)
        except Exception as exc:
            logger.error(f"[TASK-EMAIL] ❌ Erro ao liberar a música do pedido #{pedido_id}: {exc}")
        executar(pedido_id)   # idempotente: não reenvia se a entrega já saiu
        return True
    finally:
        cota_email.destravar(f'entrega:{pedido_id}')


@shared_task(bind=True, max_retries=48)
def enviar_email_entrega(self, pedido_id: int):
    logger.info("=" * 120)
    logger.info(f"[TASK-EMAIL] 📧 Iniciando entrega por e-mail para pedido #{pedido_id}")
    try:
        if not _entregar_pedido(pedido_id):
            return   # outra execução (a varredura) está entregando este pedido agora
        logger.info(f"[TASK-EMAIL] ✅ E-mail entregue para pedido #{pedido_id}")
        logger.info("=" * 120)
    except Exception as exc:
        import cota_email
        logger.error(f"[TASK-EMAIL] ❌ Erro: {exc}. Tentativa {self.request.retries + 1}")
        import traceback
        traceback.print_exc()
        logger.info("=" * 120)
        if cota_email.e_limite_do_gmail(exc):
            # Cota do Gmail estourada: a entrega de quem pagou insiste de 30 em 30 min por até 24 h (e a varredura
            # reenviar_entregas_pendentes cobre o que passar disso).
            raise self.retry(exc=exc, countdown=1800)
        if self.request.retries >= 1:
            raise
        raise self.retry(exc=exc, countdown=60)


@shared_task(name='tasks.emitir_nfe', bind=True, max_retries=3)
def emitir_nfe(self, pagamento_pix_id: int, config_id: int | None = None, valor_override: float | None = None):
    """
    Emite NF-e para um pagamento PIX. Retry com backoff exponencial.

    Sempre retorna um dict (nunca deixa exceção escapar) — necessário pro chord da
    rotina diária (tasks.finalizar_execucao_nfe_diaria só roda se todas as tasks do
    grupo terminarem sem exceção não tratada).
    """
    _TAG = 'TASK-NFE'
    try:
        from fiscal.nfe_service import emitir_nfe as _emitir
        resultado = _emitir(pagamento_pix_id, config_id=config_id, valor_override=valor_override)
        status = resultado.get('status', '?')
        nfe_id = resultado.get('nfe_id')
        logger.info(f'[{_TAG}] PIX={pagamento_pix_id} nfe_id={nfe_id} → {status}')
        return {
            'pagamento_pix_id': pagamento_pix_id, 'nfe_id': nfe_id, 'status': status,
            'c_stat': resultado.get('c_stat'), 'x_motivo': resultado.get('x_motivo'),
        }
    except (ValueError, RuntimeError) as exc:
        # Erros permanentes (config faltando, XSD inválido, PIX não encontrado)
        logger.error(f'[{_TAG}] ❌ Erro permanente PIX={pagamento_pix_id}: {exc}')
        notificar_admin_erro_sistema(f'TASK-NFE | PIX={pagamento_pix_id} | {type(exc).__name__}: {str(exc)[:200]}')
        return {
            'pagamento_pix_id': pagamento_pix_id, 'nfe_id': None, 'status': 'erro_permanente',
            'c_stat': None, 'x_motivo': f'{type(exc).__name__}: {str(exc)[:200]}',
        }
    except Exception as exc:
        tentativa = self.request.retries + 1
        countdown  = 60 * (2 ** self.request.retries)   # 60s → 120s → 240s
        if self.request.retries >= self.max_retries:
            logger.exception(f'[{_TAG}] ❌ PIX={pagamento_pix_id} | esgotou {tentativa} tentativas: {exc}')
            notificar_admin_erro_sistema(f'TASK-NFE | PIX={pagamento_pix_id} | esgotou retries | {type(exc).__name__}')
            return {
                'pagamento_pix_id': pagamento_pix_id, 'nfe_id': None, 'status': 'erro_transiente_esgotado',
                'c_stat': None, 'x_motivo': f'{type(exc).__name__}: {str(exc)[:200]}',
            }
        logger.exception(
            f'[{_TAG}] ❌ PIX={pagamento_pix_id} | '
            f'Tentativa {tentativa}/{self.max_retries + 1} | retry em {countdown}s: {exc}'
        )
        raise self.retry(exc=exc, countdown=countdown)


@shared_task(name='tasks.reprocessar_nfe_pendentes', bind=True, max_retries=0)
def reprocessar_nfe_pendentes(self, config_id: int | None = None, limite: int = 50):
    """Substituída por emitir_nfe_diaria_lbe — mantida para compatibilidade de beat existente."""
    logger.info('[TASK-NFE-REPRO] Desabilitada — usar emitir_nfe_diaria_lbe')


@shared_task(name='tasks.emitir_nfe_cartao', bind=True, max_retries=3)
def emitir_nfe_cartao(self, pagamento_cartao_id: int, config_id: int | None = None):
    """
    Emite NF-e para um pagamento por cartão de crédito. Retry com backoff exponencial.

    Sempre retorna um dict (nunca deixa exceção escapar) — necessário pro chord da
    rotina diária, mesmo motivo de tasks.emitir_nfe.
    """
    _TAG = 'TASK-NFE-CARTAO'
    try:
        from fiscal.nfe_service import emitir_nfe_cartao as _emitir
        resultado = _emitir(pagamento_cartao_id, config_id=config_id)
        status = resultado.get('status', '?')
        nfe_id = resultado.get('nfe_id')
        logger.info(f'[{_TAG}] CARTAO={pagamento_cartao_id} nfe_id={nfe_id} → {status}')
        return {
            'pagamento_cartao_id': pagamento_cartao_id, 'nfe_id': nfe_id, 'status': status,
            'c_stat': resultado.get('c_stat'), 'x_motivo': resultado.get('x_motivo'),
        }
    except (ValueError, RuntimeError) as exc:
        logger.error(f'[{_TAG}] ❌ Erro permanente CARTAO={pagamento_cartao_id}: {exc}')
        notificar_admin_erro_sistema(f'TASK-NFE-CARTAO | CARTAO={pagamento_cartao_id} | {type(exc).__name__}: {str(exc)[:200]}')
        return {
            'pagamento_cartao_id': pagamento_cartao_id, 'nfe_id': None, 'status': 'erro_permanente',
            'c_stat': None, 'x_motivo': f'{type(exc).__name__}: {str(exc)[:200]}',
        }
    except Exception as exc:
        tentativa = self.request.retries + 1
        countdown  = 60 * (2 ** self.request.retries)
        if self.request.retries >= self.max_retries:
            logger.exception(f'[{_TAG}] ❌ CARTAO={pagamento_cartao_id} | esgotou {tentativa} tentativas: {exc}')
            notificar_admin_erro_sistema(f'TASK-NFE-CARTAO | CARTAO={pagamento_cartao_id} | esgotou retries | {type(exc).__name__}')
            return {
                'pagamento_cartao_id': pagamento_cartao_id, 'nfe_id': None, 'status': 'erro_transiente_esgotado',
                'c_stat': None, 'x_motivo': f'{type(exc).__name__}: {str(exc)[:200]}',
            }
        logger.exception(
            f'[{_TAG}] ❌ CARTAO={pagamento_cartao_id} | '
            f'Tentativa {tentativa}/{self.max_retries + 1} | retry em {countdown}s: {exc}'
        )
        raise self.retry(exc=exc, countdown=countdown)


@shared_task(name='tasks.emitir_nfe_diaria_lbe', bind=True, max_retries=0)
def emitir_nfe_diaria_lbe(self):
    """
    Rotina diária às 00h10 (São Paulo) — emite NF-e para todos os pagamentos LBE
    (PIX + cartão) com mais de 2 dias (janela de devolução/garantia).
    Descarta pagamentos < R$2 (testes) e PIX com devolução total.

    Só dispara as emissões individuais (não espera o resultado) — o relatório final
    é montado por tasks.finalizar_execucao_nfe_diaria, encadeado via chord, que só
    roda depois que TODAS as emissões da rodada realmente terminarem.
    """
    _TAG = 'TASK-NFE-DIARIA'
    LBE_TENANT_SLUG = 'lbe-livros'
    LBE_CONFIG_ID   = 2
    LIMITE          = 500

    try:
        from database import buscar_pagamentos_pix_sem_nfe, buscar_pagamentos_cartao_sem_nfe, criar_execucao_nfe

        pix_list = buscar_pagamentos_pix_sem_nfe(
            tenant_slug=LBE_TENANT_SLUG, dias_minimos=2, valor_minimo=2.0, limite=LIMITE,
        )
        cartao_list = buscar_pagamentos_cartao_sem_nfe(
            config_id=LBE_CONFIG_ID, dias_minimos=2, valor_minimo=2.0, limite=LIMITE,
        )

        execucao_id = criar_execucao_nfe(
            tenant_id=LBE_CONFIG_ID,
            pix_elegiveis=len(pix_list),
            pix_limite_atingido=len(pix_list) == LIMITE,
            cartao_elegiveis=len(cartao_list),
            cartao_limite_atingido=len(cartao_list) == LIMITE,
        )

        if not pix_list and not cartao_list:
            from database import finalizar_execucao_nfe
            finalizar_execucao_nfe(execucao_id, [])
            logger.info(f'[{_TAG}] Nada elegível — execucao_id={execucao_id} fechada sem disparos')
            return

        signatures = [
            emitir_nfe.s(item['id'], config_id=LBE_CONFIG_ID, valor_override=item['valor_liquido'])
            for item in pix_list
        ] + [
            emitir_nfe_cartao.s(item['id'], config_id=LBE_CONFIG_ID)
            for item in cartao_list
        ]

        chord(group(signatures))(finalizar_execucao_nfe_diaria.s(execucao_id))

        logger.info(
            f'[{_TAG}] {len(pix_list)} PIX + {len(cartao_list)} cartão agendados para NF-e '
            f'(execucao_id={execucao_id})'
        )
    except Exception as exc:
        logger.error(f'[{_TAG}] ❌ Erro na rotina diária: {exc}')
        notificar_admin_erro_sistema(f'TASK-NFE-DIARIA | {type(exc).__name__}: {str(exc)[:200]}')


@shared_task(name='tasks.finalizar_execucao_nfe_diaria', bind=True, max_retries=0)
def finalizar_execucao_nfe_diaria(self, resultados: list[dict], execucao_id: int):
    """
    Callback do chord da rotina diária — roda uma única vez, depois que todas as
    emissões da rodada (emitir_nfe/emitir_nfe_cartao) terminaram de verdade.
    Agrega os resultados e fecha o relatório em nfe_execucoes (ver
    /admin/fiscal/nfe/execucoes).
    """
    _TAG = 'TASK-NFE-DIARIA-RELATORIO'
    try:
        from database import finalizar_execucao_nfe
        finalizar_execucao_nfe(execucao_id, resultados)
        logger.info(f'[{_TAG}] execucao_id={execucao_id} finalizada — {len(resultados)} resultado(s)')
    except Exception as exc:
        logger.error(f'[{_TAG}] ❌ Erro ao finalizar execucao_id={execucao_id}: {exc}')
        notificar_admin_erro_sistema(f'TASK-NFE-DIARIA-RELATORIO | execucao_id={execucao_id} | {type(exc).__name__}: {str(exc)[:200]}')


@shared_task(name='tasks.reconciliar_pix_pendentes_web', bind=True, max_retries=0)
def reconciliar_pix_pendentes_web(self, minutos: int = None):
    """
    Beat task — confirma pedidos web em estado_id=1002 com QR estático
    que não foram confirmados pelo polling do checkout (browser fechado, timeout etc.).

    Duas rodadas (docs/CARTAO.md não cobre; ver bb_saude.py):
      - completa (sem `minutos`, a cada 15 min): todos os pendentes das últimas 24 h. Terminando sem nenhuma falha
        do BB, grava `rodada_ok_em` da conta — é ela que libera de novo os lembretes de pagamento depois de uma pane.
      - rápida (`minutos=30`, a cada 2 min): só os Pix gerados nos últimos 30 min — quem acabou de pagar e saiu da
        tela não espera a de 15 min. Com lock (não sobrepõe) e respeitando a espera de 1 min depois de uma falha.

    Para cada pedido pendente:
      1. Verifica banco local (rápido, sem custo de API)
      2. Se não encontrou: consulta BB API diretamente por txid (per-txid)
      3. Se encontrou: salva PIX, confirma e envia e-mail (se fluxo_inicial='web')
    Na 1ª falha do BB de uma conta, a rodada para de perguntar por aquela conta (não martela o BB numa pane).

    O beat horário (executar_pix_bb) continua responsável pela ingestion completa
    de todos os PIX do dia — este task é focado em confirmação de pedidos pendentes.
    """
    _TAG = 'TASK-RECONCILIA-PIX' + ('-RAPIDA' if minutos else '')
    lock_key = 'lock:reconciliar_pix_rapida'
    if minutos:
        try:
            if not _redis.set(lock_key, 1, nx=True, ex=110):
                logger.info(f'[{_TAG}] ⏭ Outra rodada rápida em execução — ignorando')
                return
        except Exception as exc_lock:   # Redis fora: segue sem lock (confirmar é idempotente)
            logger.warning(f'[{_TAG}] Sem lock (Redis indisponível): {exc_lock}')
    try:
        import time as _time
        import bb_pix as _bb_pix
        import bb_saude
        from datetime import datetime, timezone, timedelta
        from database import (buscar_pedidos_pendentes_pix_estatico,
                               buscar_pagamento_pix_por_txid,
                               salvar_pagamento_pix,
                               confirmar_pagamento_web,
                               vincular_pedido_ao_pagamento_pix)

        _SP_TZ = timezone(timedelta(hours=-3))

        _inicio_rodada = _time.time()
        pendentes = buscar_pedidos_pendentes_pix_estatico(minutos)
        falharam = set()   # contas cujo BB falhou nesta rodada
        confirmados = 0
        if pendentes:
            logger.info(f'[{_TAG}] {len(pendentes)} pedido(s) pendente(s) — iniciando reconciliação per-txid')
        else:
            logger.debug(f'[{_TAG}] Nenhum pedido pendente')

        for pedido in pendentes:
            pedido_id = pedido['id']
            tenant = pedido.get('tenant_slug', 'lsn-livros')
            try:
                pix = buscar_pagamento_pix_por_txid(str(pedido_id))

                if not pix:
                    if tenant in falharam or (minutos and bb_saude.esperar_para_consultar(tenant)):
                        continue
                    # Consulta BB API por txid — mais cirúrgico que varredura diária
                    _dt_base = pedido['data_ultima_atualizacao']
                    if _dt_base.tzinfo is None:
                        _dt_base = _dt_base.replace(tzinfo=_SP_TZ)
                    _inicio = _dt_base - timedelta(hours=1)
                    _fim    = datetime.now(_SP_TZ)
                    _antes = _time.time()
                    try:
                        pix_bb = _bb_pix.consultar_pix_por_txid(
                            str(pedido_id), _inicio, _fim, tenant_slug=tenant,
                        )
                    finally:
                        if bb_saude.falhou_desde(tenant, _antes):
                            falharam.add(tenant)
                            logger.warning(f'[{_TAG}] BB da conta {tenant} falhou — parando de consultá-la nesta rodada')
                    if pix_bb:
                        salvar_pagamento_pix(
                            pix_bb, pedido['produto_id'], tenant_slug=tenant,
                        )
                        # Re-fetch sempre: INSERT IGNORE retorna None se já existia pelo
                        # e2e_id (beat diário gravou sem txid), mas o registro está no banco
                        pix = buscar_pagamento_pix_por_txid(str(pedido_id))

                if not pix:
                    continue

                valor_recebido = float(pix.get('valor', 0))
                valor_esperado = float(pedido.get('valor_pago', 0))
                if valor_recebido < valor_esperado - 0.01:
                    logger.warning(
                        f'[{_TAG}] ⚠️ Pedido #{pedido_id} valor insuficiente: '
                        f'recebido=R${valor_recebido:.2f}, esperado=R${valor_esperado:.2f} — vinculando sem confirmar'
                    )
                    vincular_pedido_ao_pagamento_pix(pix['id'], pedido_id)
                    continue

                confirmou = confirmar_pagamento_web(
                    pedido_id=pedido_id,
                    valor=valor_recebido,
                    nome_pagador=pix.get('nome_pagador', ''),
                    cpf_cnpj_pagador=pix.get('cpf_cnpj', ''),
                    valor_liquido=None,
                    data_repasse=None,
                    e2e_id=pix.get('e2e_id', ''),
                )
                if confirmou:
                    vincular_pedido_ao_pagamento_pix(pix['id'], pedido_id)
                    if pedido.get('fluxo_inicial') == 'web':
                        enviar_email_entrega.apply_async(args=[pedido_id])
                    confirmados += 1
                    logger.info(f'[{_TAG}] ✅ Pedido #{pedido_id} confirmado (fluxo={pedido.get("fluxo_inicial")})')
            except Exception as exc_pedido:
                logger.error(f'[{_TAG}] ❌ Erro ao processar pedido #{pedido_id}: {exc_pedido}')

        if confirmados:
            logger.info(f'[{_TAG}] ✅ {confirmados} pedido(s) confirmado(s) nesta rodada')
        if not minutos:
            # Rodada completa: as contas sem falha (inclusive as sem pendentes — não há quem confirmar) ficam "ok".
            # Falha registrada por outro caminho durante a rodada (a tela do Pix, o beat horário) também segura.
            for tenant in _bb_pix.TENANTS:
                if tenant not in falharam and not bb_saude.falhou_desde(tenant, _inicio_rodada):
                    bb_saude.registrar_rodada_ok(tenant)
    except Exception as exc:
        logger.error(f'[{_TAG}] ❌ Erro: {exc}')
        import traceback
        traceback.print_exc()
    finally:
        if minutos:
            try:
                _redis.delete(lock_key)
            except Exception:
                pass


# ============ APPS DAS CLIENTES (App Fatias etc.) ============

@shared_task(name='tasks.apps_rotina_diaria', bind=True, max_retries=0)
def apps_rotina_diaria(self):
    """Avisos de vencimento das licenças e limpeza de sessões/códigos vencidos (ver apps/_nucleo/avisos.py)."""
    try:
        from apps._nucleo.avisos import rotina_diaria
        rotina_diaria()
    except Exception as exc:
        logger.error(f'[APPS] ❌ Erro na rotina diária: {exc}')
        import traceback
        traceback.print_exc()


@shared_task(name='tasks.apps_reconciliar_licencas', bind=True, max_retries=0)
def apps_reconciliar_licencas(self):
    """Libera licenças de pedidos pagos que, por algum erro, não liberaram na entrega."""
    try:
        from apps._nucleo.licenca import reconciliar_licencas
        n = reconciliar_licencas()
        if n:
            logger.info(f'[APPS] Reconciliação liberou {n} licença(s)')
    except Exception as exc:
        logger.error(f'[APPS] ❌ Erro na reconciliação de licenças: {exc}')


# ============ CERTIFICADOS SSL ============

@shared_task(name='tasks.verificar_certificados_ssl', bind=True, max_retries=3)
def verificar_certificados_ssl(self):
    """Avisa o admin@ por e-mail quando um certificado está perto de vencer (ver certificados_ssl.py).
    Se o envio falhar (Gmail fora, token), tenta de novo em 30 min: o aviso não pode se perder."""
    try:
        from certificados_ssl import verificar_certificados
        verificar_certificados()
    except Exception as exc:
        logger.exception(f'[SSL] ❌ Erro na verificação dos certificados: {exc}')
        raise self.retry(exc=exc, countdown=1800)
