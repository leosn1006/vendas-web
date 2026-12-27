import sys
import os
from celery import Celery
from celery.schedules import crontab


# Garante que /app está no path para subpacotes como fluxos.*
sys.path.insert(0, '/app')

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")

celery_app = Celery(
    "vendas",
    broker=REDIS_URL,
    backend=REDIS_URL,
    include=["tasks", "musica.tarefas", "sms.tarefas", "hotmart.tarefas"]  # era "app.tasks", agora só "tasks"; musica.tarefas = produto Música; sms.tarefas = SMS (docs/SMS.md); hotmart.tarefas = conciliação (docs/HOTMART.md)
)

celery_app.conf.beat_schedule = {
    'followup-pagamento-dinamico': {
        'task': 'tasks.followup_pagamento_dinamico',
        'schedule': crontab(minute='*/30', hour='7-22'),  # a cada 30min das 7h às 22h30
        'options': {'queue': 'baixa'},
    },
    'followup-interesse-dinamico': {
        'task': 'tasks.followup_interesse_dinamico',
        'schedule': crontab(minute='*/5', hour='7-22'),  # a cada 5min das 7h às 22h55
        'options': {'queue': 'normal'},
    },
    # Rede de segurança da entrega: compra paga sem o e-mail de entrega (ex.: Gmail recusou por cota) — reenvia.
    'reenviar-entregas-pendentes': {
        'task': 'tasks.reenviar_entregas_pendentes',
        'schedule': crontab(minute='10,40'),
        'options': {'queue': 'normal'},
    },
    'followup-pagamento-web': {
        'task': 'tasks.followup_pagamento_web',
        'schedule': crontab(minute='5,35'),  # a cada 30min, nos minutos :05 e :35
        'options': {'queue': 'baixa'},
    },
#parar um por enquanto, certificado de acesso com problemas
#    'upload-conversoes-google-ads': {
#        'task': 'tasks.processar_uploads_google_ads',
#        'schedule': crontab(minute=0),  # todo hora cheia
#        'options': {'queue': 'baixa'},
#    },
    'upload-gclids-google-sheets': {
        'task': 'tasks.processar_uploads_google_sheets',
        'schedule': crontab(minute=30, hour='22,0'),  # 22h30 e 00h30 (antes do upload do Google Ads às 01h-02h)
        'options': {'queue': 'baixa'},
    },
    # Chips do gateway WhatsApp Web: status a cada 2 min (a checagem horária de qualidade é lenta demais para
    # perceber um chip deslogado). Só consulta o gateway, nunca a Graph API da Meta.
    'verificar-status-wpp-web': {
        'task': 'tasks.verificar_status_wpp_web',
        'schedule': crontab(minute='*/2'),
        'options': {'queue': 'baixa'},
    },
    'verificar-pagamentos-bb-pay': {
        'task': 'tasks.verificar_pagamentos_pendentes',
        'schedule': crontab(minute='*/10'),  # a cada 10 minutos
        'options': {'queue': 'baixa'},
    },
    'verificar-pagamentos-cartao-cielo': {
        'task': 'tasks.verificar_cartao_pendente',
        'schedule': crontab(minute='*/15'),  # a cada 15 minutos
        'options': {'queue': 'baixa'},
    },
    'processar-pagamentos-pix': {
        'task': 'tasks.processar_pagamentos_pix',
        'schedule': crontab(minute=15, hour='5-23,0'),  # de hora em hora às :15 (5h15 a 00h15)
        'options': {'queue': 'baixa'},
    },
    'processar-pagamentos-pix-fechamento': {
        'task': 'tasks.processar_pagamentos_pix_fechamento',
        'schedule': crontab(minute=5, hour=0),  # 00h05 — captura PIX de 23:15–23:59 do dia anterior
        'options': {'queue': 'baixa'},
    },
    # PIX — LBE LIVROS LTDA (conta BB nova, chaves migrando gradualmente da lsn-livros)
    'processar-pagamentos-pix-lbe': {
        'task': 'tasks.processar_pagamentos_pix',
        'schedule': crontab(minute=20, hour='5-23,0'),  # mesmo ritmo horário, deslocado +5min
        'kwargs': {'tenant_slug': 'lbe-livros'},
        'options': {'queue': 'baixa'},
    },
    'processar-pagamentos-pix-fechamento-lbe': {
        'task': 'tasks.processar_pagamentos_pix_fechamento',
        'schedule': crontab(minute=7, hour=0),  # 00h07 — captura PIX de 23:15–23:59 (LBE) do dia anterior
        'kwargs': {'tenant_slug': 'lbe-livros'},
        'options': {'queue': 'baixa'},
    },
    # PIX estático — reconcilia pedidos web estado_id=1002 que foram pagos mas não confirmados
    'reconciliar-pix-pendentes-web': {
        'task': 'tasks.reconciliar_pix_pendentes_web',
        'schedule': crontab(minute='*/15'),
        'options': {'queue': 'baixa'},
    },
    # Reserva rápida: só os Pix gerados nos últimos 30 min (quem pagou e saiu da tela não espera a de 15 min).
    # Com lock e parando na 1ª falha do BB (bb_saude.py), não enche a fila baixa numa pane.
    'reconciliar-pix-pendentes-web-rapida': {
        'task': 'tasks.reconciliar_pix_pendentes_web',
        'schedule': crontab(minute='*/2'),
        'kwargs': {'minutos': 30},
        'options': {'queue': 'baixa'},
    },
    # NF-e — LBE LIVROS LTDA: emite para PIX e cartão com mais de 2 dias (garantia)
    # dhEmi usa data do pagamento (validado com contador — prazo DF: até dia 20 do mês seguinte)
    # Religada em 2026-09-13: causa raiz era ambiente=1 (produção) no banco de dev, que emitiu
    # 1002 NF-e reais (números 6-1007) sem persistir em produção — reconciliado via
    # scripts/backfill_nfe_lbe_producao.py; ultimo_numero_nfe corrigido pra 1007.
    # Fila unificada em 'normal' (2026-09-13) — orquestrador e emissão individual no mesmo
    # worker/log, mais fácil de acompanhar.
    'emitir-nfe-diaria-lbe': {
        'task': 'tasks.emitir_nfe_diaria_lbe',
        'schedule': crontab(hour=0, minute=10),  # 00h10 São Paulo
        'options': {'queue': 'normal'},
    },
    'orcamento-sheets-horario': {
        'task': 'tasks.processar_orcamento_sheets',
        'schedule': crontab(minute=10),  # toda hora no :10 — hoje sempre; ontem também entre 00h–04h
        'options': {'queue': 'baixa'},
    },
    # Meta: primeiro o destino das vendas e o investimento; depois, as compras para a API de Conversões.
    'orcamento-meta-horario': {
        'task': 'tasks.processar_orcamento_meta',
        'schedule': crontab(minute=17),  # toda hora no :17
        'options': {'queue': 'baixa'},
    },
    'conversoes-meta-horario': {
        'task': 'tasks.processar_conversoes_meta',
        'schedule': crontab(minute=23),  # toda hora no :23
        'options': {'queue': 'baixa'},
    },
    'qualidade-whatsapp-horario': {
        'task': 'tasks.verificar_qualidade_whatsapp',
        'schedule': crontab(minute=20),  # toda hora no :20
        'options': {'queue': 'baixa'},
    },
    'verificar-emails-clientes': {
        'task': 'tasks.verificar_emails_clientes',
        'schedule': crontab(minute='*/10'),  # a cada 10 minutos
        'options': {'queue': 'baixa'},
    },
    # Custo das mensagens da Meta (pricing_analytics). :25/:55 são minutos livres na fila baixa
    # (não batem com */10, */15, */30, :05/:35, :15, :20 nem com o */2, que só pega minutos pares).
    'custo-whatsapp-intradia': {
        'task': 'tasks.coletar_custo_whatsapp',
        'schedule': crontab(minute='25,55', hour='6-23'),  # dia D, parcial
        'options': {'queue': 'baixa'},
    },
    'custo-whatsapp-fechamento': {
        'task': 'tasks.coletar_custo_whatsapp',
        'schedule': crontab(minute=55, hour=5),  # 05h55 — relê o D-1 inteiro (valor final)
        'kwargs': {'fonte': 'fechamento'},
        'options': {'queue': 'baixa'},
    },
    # Apps das clientes (App Fatias): avisos de vencimento às 9h e reconciliação de licenças.
    'apps-rotina-diaria': {
        'task': 'tasks.apps_rotina_diaria',
        'schedule': crontab(hour=9, minute=2),
        'options': {'queue': 'baixa'},
    },
    'apps-reconciliar-licencas': {
        'task': 'tasks.apps_reconciliar_licencas',
        'schedule': crontab(minute=47),  # toda hora no :47
        'options': {'queue': 'baixa'},
    },
    # Produto Música (docs/MUSICA.md): presentes por e-mail na hora marcada, destravar tarefas perdidas e
    # reconciliar pagos; lembretes de quem parou na letra, na prévia ou no checkout; limpeza das não pagas de 90+ dias.
    'musica-manutencao': {
        'task': 'musica.manutencao',
        'schedule': crontab(minute='*/5'),
        'options': {'queue': 'normal'},
    },
    'musica-lembretes': {
        'task': 'musica.lembretes',
        'schedule': crontab(minute='*/5'),   # 15 min / 3 h / 24 h por etapa; o horário (8h–22h) fica no código
        'options': {'queue': 'normal'},
    },
    # Contribuição no site (docs/CONTRIBUICAO_WEB.md): lembretes por e-mail; o horário (8h–22h) fica no código.
    'contribuicao-lembretes': {
        'task': 'tasks.lembretes_contribuicao',
        'schedule': crontab(minute='3-59/10'),  # :03, :13, :23...
        'options': {'queue': 'normal'},
    },
    # Link curto: apaga os acessos (IP) com mais de 90 dias (docs/SMS.md).
    'sms-manutencao': {
        'task': 'sms.manutencao',
        'schedule': crontab(minute='7,37'),
        'options': {'queue': 'baixa'},
    },
    # Hotmart: conciliação com a API de vendas (docs/HOTMART.md); confirma pedido pago cujo webhook se perdeu.
    'hotmart-conciliar': {
        'task': 'hotmart.conciliar',
        'schedule': crontab(minute=17),
        'options': {'queue': 'baixa'},
    },
    'sms-limpeza': {
        'task': 'sms.limpeza',
        'schedule': crontab(hour=4, minute=23),
        'options': {'queue': 'baixa'},
    },
    'musica-limpeza': {
        'task': 'musica.limpeza',
        'schedule': crontab(hour=4, minute=13),
        'options': {'queue': 'baixa'},
    },
    # Certificados SSL: e-mail ao admin@ se algum estiver a 20 dias ou menos de vencer (certificados_ssl.py).
    'verificar-certificados-ssl': {
        'task': 'tasks.verificar_certificados_ssl',
        'schedule': crontab(hour=4, minute=41),
        'options': {'queue': 'baixa'},
    },
}

from celery.signals import worker_process_init

@worker_process_init.connect
def init_worker_logging(**kwargs):
    from logging_setup import setup_rotating_file_logging
    worker_name = os.getenv("WORKER_NAME", "worker")
    setup_rotating_file_logging(worker_name)


celery_app.conf.update(
    timezone="America/Sao_Paulo",
    enable_utc=True,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    result_expires=86400,
    worker_hijack_root_logger=False,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    broker_connection_retry_on_startup=True, # Tenta conectar ao Redis ao iniciar
    task_publish_retry=True,                 # Se o Redis oscilar no momento do .delay(), o Celery tenta reenviar
    task_publish_retry_policy={
        'max_retries': 3,
        'interval_start': 0.2,
        'interval_step': 0.2,
        'interval_max': 1,
    },
    task_routes={
        # URGENTE — fluxos de vendas diretos
        "tasks.processar_webhook":                  {"queue": "urgente"},
        "tasks.enviar_introducao_dinamico":         {"queue": "urgente"},
        "tasks.enviar_pedido_dinamico":             {"queue": "urgente"},
        "tasks.conferir_comprovante_dinamico":      {"queue": "urgente"},
        "tasks.confirmar_pagamento_informado":      {"queue": "urgente"},
        "tasks.transcrever_audio":                  {"queue": "urgente"},
        # NORMAL — conversas e entrega
        "tasks.responder_mensagem":                 {"queue": "normal"},
        "tasks.enviar_resposta_cliente":            {"queue": "normal"},
        "tasks.enviar_confirmacao_web":             {"queue": "normal"},
        "tasks.enviar_email_entrega":               {"queue": "normal"},
        "tasks.enviar_email_contribuicao_entrega":  {"queue": "normal"},
        "tasks.lembretes_contribuicao":             {"queue": "normal"},
        "tasks.reenviar_email_estante":             {"queue": "normal"},
        "tasks.followup_interesse_dinamico":             {"queue": "normal"},
        "tasks.processar_evento_conta_whatsapp":         {"queue": "normal"},
        # BAIXA — background/agendados
        "tasks.followup_pagamento_dinamico":             {"queue": "baixa"},
        "tasks.followup_pagamento_web":                  {"queue": "baixa"},
        "tasks.processar_uploads_google_ads":            {"queue": "baixa"},
        "tasks.processar_uploads_google_sheets":         {"queue": "baixa"},
        "tasks.processar_pagamentos_pix":                {"queue": "baixa"},
        "tasks.processar_pagamentos_pix_fechamento":     {"queue": "baixa"},
        "tasks.verificar_pagamentos_pendentes":          {"queue": "baixa"},
        "tasks.verificar_cartao_pendente":               {"queue": "baixa"},
        "tasks.reconciliar_pix_pendentes_web":           {"queue": "baixa"},
        "tasks.processar_orcamento_sheets":              {"queue": "baixa"},
        "tasks.processar_conversoes_meta":               {"queue": "baixa"},
        "tasks.processar_orcamento_meta":                {"queue": "baixa"},
        "tasks.verificar_qualidade_whatsapp":            {"queue": "baixa"},
        "tasks.verificar_status_wpp_web":                {"queue": "baixa"},
        "tasks.verificar_qualidade_whatsapp_produto":     {"queue": "normal"},
        "tasks.verificar_emails_clientes":               {"queue": "baixa"},
        "tasks.coletar_custo_whatsapp":                  {"queue": "baixa"},
        "tasks.apps_rotina_diaria":                      {"queue": "baixa"},
        "tasks.apps_reconciliar_licencas":               {"queue": "baixa"},
        "tasks.verificar_certificados_ssl":              {"queue": "baixa"},
        # NF-e — tudo na fila 'normal' (orquestrador, emissão individual e relatório)
        "tasks.emitir_nfe":                              {"queue": "normal"},
        "tasks.emitir_nfe_cartao":                       {"queue": "normal"},
        "tasks.emitir_nfe_diaria_lbe":                   {"queue": "normal"},
        "tasks.finalizar_execucao_nfe_diaria":           {"queue": "normal"},
        # Produto Música: a letra na urgente (a cliente espera na tela); o videoclipe na baixa (pesado)
        "musica.escrever_letra":                         {"queue": "urgente"},
        "musica.consultar":                              {"queue": "normal"},
        "musica.enviar_presentes":                       {"queue": "normal"},
        "musica.whatsapp_comprador":                     {"queue": "normal"},
        "musica.whatsapp_clipe":                         {"queue": "normal"},
        "musica.reler_status_whatsapp":                  {"queue": "normal"},
        "musica.manutencao":                             {"queue": "normal"},
        "musica.lembretes":                              {"queue": "normal"},
        "musica.fazer_video":                            {"queue": "baixa"},
        "musica.fazer_clipe":                            {"queue": "baixa"},
        "musica.limpeza":                                {"queue": "baixa"},
        # SMS (docs/SMS.md)
        "sms.enviar":                                    {"queue": "normal"},
        "sms.limpeza":                                   {"queue": "baixa"},
        "sms.manutencao":                                {"queue": "baixa"},
        "hotmart.conciliar":                             {"queue": "baixa"},
    },
)
