"""
Leitor da caixa de atendimento (a cada 10min via Celery beat, ver tasks.verificar_emails_clientes).

Para cada e-mail novo na caixa de entrada:
  1. ruído (bounce, autoresponder, newsletter, Google/bancos) → marcador Ruído e arquivado
  2. triagem: vendas x administrativo e a categoria (agente_triagem_email; atalhos sem IA para
     e-mail em branco na chave PIX e agradecimento curto)
  3. vínculo com o pedido (fluxos/email_vinculo: thread, nº do pedido, e-mail, telefone, CPF,
     comprovante, nome)
  4. decisão e resposta pronta (fluxos/email_respostas) → fila global do admin
     (/admin/atendimento-email), registrada em emails_atendimento
  5. marcadores do Gmail espelhando o estado; envio automático só para os tipos liberados em
     EMAIL_ATENDIMENTO_AUTO_TIPOS (fase 1: nenhum — tudo passa por 1 clique no admin)

O leitor não depende mais de "não lido": o que já foi processado recebe o marcador
Sistema/Processado (antes, um e-mail aberto no Gmail antes do robô sumia da fila). Fora de
produção só lê uma caixa de teste explícita (ver _gmail_labels.caixa_atendimento).
"""

import os
import re
import base64
import logging
import time
import html as _html_entities  # nome diferente da variável local `html` (corpo HTML da mensagem)
from datetime import datetime
from pathlib import Path
from email.utils import parseaddr

from werkzeug.utils import secure_filename

from fluxos import _gmail_labels as _labels

logger = logging.getLogger(__name__)

_PREFIXOS_BOUNCE = ('mailer-daemon@', 'postmaster@', 'noreply@', 'no-reply@', 'donotreply@')
# Remetentes automáticos: o endereço COMEÇA com a marca, em inglês ou português (ex:
# nao-responder-serem@ da prefeitura, no_reply.notas@…) — no meio pode ser nome de cliente
_REGEX_NAO_RESPONDA = re.compile(
    r'(?:^|[<\s"\'])(?:no[-_.]?reply|do[-_.]?not[-_.]?reply|n[aã]o[-_.]?respond)[^@\s]*@', re.IGNORECASE)
_TAMANHO_MAX_MB = 25
# Base = /app (raiz do volume montado em ./storage:/app/storage — mesma pasta persistente que
# whatsapp_upload.py usa pra comprovantes). Diferente de Path(__file__).parent, que seria
# /app/fluxos e NÃO está no volume — qualquer rebuild da imagem apagaria os anexos recebidos,
# mesmo com a linha continuando no banco (bug real, pego em teste).
_BASE_APP = Path(__file__).parent.parent
_STORAGE_ANEXOS = _BASE_APP / 'storage' / 'email_anexos'


def resolver_caminho_anexo(caminho_relativo: str) -> Path | None:
    """Resolve o caminho absoluto de um anexo salvo por este módulo, validando que fica dentro
    do diretório de storage esperado (defesa contra path traversal). Usado pela rota do admin
    que serve o download do anexo."""
    candidato = (_BASE_APP / caminho_relativo).resolve()
    base = _STORAGE_ANEXOS.resolve()
    if candidato != base and base not in candidato.parents:
        return None
    return candidato if candidato.is_file() else None


def _e_bounce_ou_autoresponder(remetente_header: str, headers: dict) -> bool:
    remetente_lower = (remetente_header or '').lower()
    if any(prefixo in remetente_lower for prefixo in _PREFIXOS_BOUNCE) or _REGEX_NAO_RESPONDA.search(remetente_lower):
        return True
    auto_submitted = (headers.get('auto-submitted') or 'no').lower()
    return auto_submitted != 'no'


_REGEX_RECUSADO = re.compile(r'^(?:final|original)-recipient:\s*rfc822;\s*<?([^\s<>;]+@[^\s<>;]+)>?',
                             re.IGNORECASE | re.MULTILINE)


def _destinatarios_recusados(full: dict, headers: dict) -> list | None:
    """Endereços que uma devolução (DSN) diz que recusaram a mensagem: o cabeçalho X-Failed-Recipients (Gmail) e os
    campos Final-/Original-Recipient do relatório (message/delivery-status), olhando o Action de cada destinatário.
    Não o texto solto: a devolução cita os cabeçalhos originais (To e Cc), e o Cc é de quem comprou.
    None = só aviso de ATRASO (Action: delayed): a mensagem ainda vai ser entregue, não é devolução."""
    falhas = {e.strip().lower() for e in (headers.get('x-failed-recipients') or '').split(',') if '@' in e}
    adiados = set()

    def _walk(parte):
        if (parte.get('mimeType') or '').startswith(('message/delivery-status', 'text/')):
            dados = (parte.get('body') or {}).get('data')
            if dados:
                texto = _decodificar_b64url(dados).decode('utf-8', 'replace')
                for bloco in re.split(r'\r?\n[ \t]*\r?\n', texto):   # um bloco por destinatário no relatório
                    recipiente = _REGEX_RECUSADO.search(bloco)
                    if not recipiente:
                        continue
                    acao = re.search(r'^action:\s*(\w+)', bloco, re.IGNORECASE | re.MULTILINE)
                    if acao and acao.group(1).lower() != 'failed':
                        adiados.add(recipiente.group(1).lower())   # delayed / delivered / relayed / expanded
                    else:
                        falhas.add(recipiente.group(1).lower())
        for sub in parte.get('parts') or []:
            _walk(sub)
    _walk(full.get('payload') or {})
    if not falhas and adiados:
        return None
    return sorted(falhas)


def _decodificar_b64url(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + '==')


_REGEX_CITACAO_TEXTO = re.compile(
    r'(?:^|\n)[ \t]*(?:'
    # Gmail/Apple: "Em qua., 26 de ago. de 2026, 21:04, Luiza — Temperos… <admin@…> escreveu:" —
    # com o nome da persona passa de 80 caracteres e o Gmail costuma quebrar em duas linhas
    r'(?:em|on)\s[^\n]{0,250}(?:\n[^\n]{0,250})?\s(?:escreveu|wrote)\s*:'
    r'|-{2,}\s*(?:mensagem original|original message)\s*-{2,}'
    r'|_{10,}'                                                          # separador do Outlook
    r'|(?:de|from):[^\n]*\n[ \t]*(?:enviad[ao]|sent|data|date)\s*:'   # cabeçalho Outlook/BOL/UOL
    r'|>'                                                               # primeira linha citada
    r')',
    re.IGNORECASE,
)


def _truncar_no_blockquote(html_str: str) -> str:
    """Corta o HTML no primeiro <blockquote> — é onde Gmail/Apple Mail/Outlook embutem o
    e-mail citado numa resposta. Sem isso, toda resposta traria o e-mail de entrega inteiro
    (com todos os botões/HTML) de volta como se fosse parte da pergunta do cliente."""
    if not html_str:
        return html_str
    m = re.search(r'<blockquote', html_str, re.IGNORECASE)
    return html_str[:m.start()] if m else html_str


def _texto_de_html(html_str: str) -> str:
    """Fallback pra clientes de e-mail que só mandam text/html, sem text/plain (comum no Apple
    Mail/webmail) — sem isso a mensagem ficava com corpo_texto vazio e a IA nunca era acionada."""
    sem_tags = re.sub(r'<[^>]+>', ' ', html_str or '')
    sem_tags = _html_entities.unescape(sem_tags)
    return re.sub(r'\s+', ' ', sem_tags).strip()


def _cortar_citacao(texto: str) -> str:
    """Corta texto plano no cabeçalho de citação ('Em ... escreveu:' / 'On ... wrote:') —
    mesma ideia do _truncar_no_blockquote, mas pra quando o texto já veio de text/plain."""
    if not texto:
        return texto
    m = _REGEX_CITACAO_TEXTO.search(texto)
    return texto[:m.start()].strip() if m else texto.strip()


_REGEX_ASSINATURA_MOBILE = re.compile(
    r'(?:^|\n)\s*(enviado (do|via) meu \w+|sent from my \w+|get outlook for \w+)\s*$',
    re.IGNORECASE,
)


def _remover_assinatura_mobile(texto: str) -> str:
    """Remove a linha de assinatura padrão de app de e-mail móvel ('Enviado do meu iPhone' etc.)
    — testado com caso real: um e-mail só com anexo e sem pergunta chega com texto = só essa
    assinatura, o que bastava pra passar no "há texto?" e acionar a IA com uma pergunta vazia."""
    if not texto:
        return texto
    return _REGEX_ASSINATURA_MOBILE.sub('', texto).strip()


def _extrair_conteudo(payload: dict) -> tuple[str, str, list]:
    """Percorre as partes MIME da mensagem: retorna (texto_plano, html, anexos).
    anexos = lista de {filename, mime_type, attachment_id, data, size}.

    Captura qualquer parte com nome de arquivo, independente de Content-Disposition. Testado
    com iPhone Mail real: ele manda foto anexada como `inline` com `<img src="cid:...">` no
    corpo — exatamente o mesmo mecanismo de um logo de assinatura embutido, sem diferença
    estrutural nenhuma entre os dois. Tentar filtrar por isso (tentativa anterior) descartava
    fotos reais de clientes; ocasionalmente listar um logo de assinatura como "anexo" é bem
    menos grave que perder um anexo de verdade."""
    texto, html, anexos = '', '', []

    def _walk(part):
        nonlocal texto, html
        mime = part.get('mimeType', '')
        filename = part.get('filename') or ''
        body = part.get('body', {}) or {}
        if filename and (body.get('attachmentId') or body.get('data')):
            anexos.append({
                'filename': filename,
                'mime_type': mime,
                'attachment_id': body.get('attachmentId'),
                'data': body.get('data'),
                'size': body.get('size', 0),
            })
            return
        if mime == 'text/plain' and body.get('data') and not texto:
            texto = _decodificar_b64url(body['data']).decode('utf-8', errors='replace')
        elif mime == 'text/html' and body.get('data') and not html:
            html = _decodificar_b64url(body['data']).decode('utf-8', errors='replace')
        for sub in part.get('parts', []) or []:
            _walk(sub)

    _walk(payload)

    html = _truncar_no_blockquote(html.strip())
    texto = texto.strip() or _texto_de_html(html)
    texto = _remover_assinatura_mobile(_cortar_citacao(texto))

    return texto, html, anexos


def _salvar_anexo(service, message_id: str, pedido_id: int, anexo: dict) -> dict | None:
    if anexo['data']:
        raw = anexo['data']
    else:
        att = service.users().messages().attachments().get(
            userId='me', messageId=message_id, id=anexo['attachment_id']).execute()
        raw = att['data']
    conteudo = _decodificar_b64url(raw)

    tamanho_mb = len(conteudo) / 1024 / 1024
    if tamanho_mb > _TAMANHO_MAX_MB:
        logger.warning(f"[EMAIL-CONVERSAS] ⚠️ Anexo '{anexo['filename']}' grande demais "
                       f"({tamanho_mb:.1f} MB > {_TAMANHO_MAX_MB} MB) — ignorado")
        return None

    agora = datetime.now()
    diretorio = _STORAGE_ANEXOS / str(agora.year) / f'{agora.month:02d}' / f'{agora.day:02d}'
    diretorio.mkdir(parents=True, exist_ok=True)

    nome_seguro = secure_filename(anexo['filename']) or 'anexo'
    nome_final = f'pedido_{pedido_id}_{int(time.time())}_{nome_seguro}'
    caminho_final = diretorio / nome_final
    with open(caminho_final, 'wb') as f:
        f.write(conteudo)

    return {
        'nome_arquivo': anexo['filename'],
        'caminho_arquivo': str(caminho_final.relative_to(_BASE_APP)),
        'mime_type': anexo['mime_type'],
        'tamanho_bytes': len(conteudo),
    }


def _baixar_anexo(service, message_id: str, anexo: dict) -> bytes:
    if anexo['data']:
        return _decodificar_b64url(anexo['data'])
    att = service.users().messages().attachments().get(
        userId='me', messageId=message_id, id=anexo['attachment_id']).execute()
    return _decodificar_b64url(att['data'])


# Remetentes que nunca são clientes (avisos, marketing, bancos, fornecedores de serviço)
_REGEX_REMETENTE_RUIDO = re.compile(
    r'@([\w.-]+\.)?(google\.com|googlemail\.com|youtube\.com|facebookmail\.com|hotmart\.com|'
    r'bb\.com\.br|bbclientesmpe\.com\.br|hostinger\.com|brevo\.com|cbl\.org\.br|ebanx\.com|'
    r'enotasgw\.com\.br|globalsign\.com)>?$', re.IGNORECASE)
_REGEX_AGRADECIMENTO = re.compile(
    r'^\W*(muito\s+)?(obrigad[oa]s?|obg|grat[ao]|gratidão|ok|okay|consegui( abrir)?|valeu|amém|am[eé]m|'
    r'deus (te|lhe) (abençoe|pague)|fique com deus)\W*$', re.IGNORECASE)
_CATEGORIAS_SEM_VINCULO = ('ruido', 'administrativo', 'agradecimento')
_EXTENSOES_COMPROVANTE = {'image/jpeg': '.jpg', 'image/png': '.png', 'application/pdf': '.pdf'}


def _e_ruido(remetente_email: str, headers: dict) -> bool:
    """Newsletter/marketing sempre traz List-Unsubscribe ou Precedence: bulk; cliente, nunca."""
    if headers.get('list-unsubscribe') or (headers.get('precedence') or '').lower() in ('bulk', 'list'):
        return True
    return bool(_REGEX_REMETENTE_RUIDO.search(remetente_email or ''))


def _e_da_equipe(remetente_email: str) -> bool:
    """Endereços nossos: domínio da empresa ou a lista EMAIL_ATENDIMENTO_EQUIPE (e-mails pessoais
    de quem atende, separados por vírgula)."""
    equipe = {e.strip().lower() for e in os.getenv('EMAIL_ATENDIMENTO_EQUIPE', '').split(',') if e.strip()}
    return remetente_email.endswith('@lsnlivros.com.br') or remetente_email in equipe


def _enderecos(headers: dict) -> list:
    from email.utils import getaddresses
    campos = [headers.get(h, '') for h in ('to', 'cc', 'delivered-to')]
    return sorted({e.lower() for _, e in getaddresses(campos) if '@' in e})


def _endereco_da_chave(destinatarios: list) -> str:
    """O alias para onde a cliente escreveu (ex: pudim@), não a caixa que recebe tudo."""
    from fluxos._gmail_labels import CAIXA_PRODUCAO, caixa_atendimento
    proprias = {CAIXA_PRODUCAO, caixa_atendimento()}
    return next((d for d in destinatarios if d not in proprias), destinatarios[0] if destinatarios else '')


def _palavras(texto: str) -> list:
    """As palavras do que a cliente escreveu, sem endereços de e-mail."""
    return re.findall(r'\w+', re.sub(r'\S+@\S+', ' ', (texto or '').strip()))


def _em_branco(texto: str, assunto: str, anexos: list) -> bool:
    """Nada escrito: sem anexo, corpo sem palavras e assunto sem palavras dela (o "Re: …" de um e-mail nosso não conta;
    "Errei o nome" só no assunto conta)."""
    assunto_dela = '' if re.match(r'^\s*(re|res|r|fw|fwd|enc|rv|tr|aw|wg)\s*:', assunto or '', re.IGNORECASE) else assunto
    return not anexos and not _palavras(texto) and not _palavras(assunto_dela)


def _triar(texto: str, assunto: str, destinatario: str, anexos: list, escreveu_para_chave_pix: bool,
           da_musica: bool = False, cliente_musica: bool | None = None, ficha: str = ''):
    """Atalhos sem IA para os casos mais comuns e óbvios; o resto vai para o agente. `da_musica`: o e-mail foi para a
    Música (musica@) ou a pessoa tem música/prévia com a gente. `cliente_musica` (padrão = da_musica): a dica para a
    IA de que é cliente — só com compra/prévia/presente achada; só então vai a `ficha` (ficha_em_texto)."""
    from agente_triagem_email import TriagemEmail, triar_email
    curto = (texto or '').strip()
    if not anexos and len(curto) <= 60 and _REGEX_AGRADECIMENTO.match(curto):
        return TriagemEmail(tipo='vendas', categoria='agradecimento', motivo='Agradecimento curto')
    palavras = _palavras(curto)
    if da_musica and _em_branco(texto, assunto, anexos):
        # Vazio para a Música: não é "confundiu a chave PIX" (ninguém vê o musica@ como chave) — a resposta manda o
        # link dela (compra/prévia) ou o quiz, avisando que o e-mail chegou em branco.
        return TriagemEmail(tipo='vendas', categoria='outros', motivo='E-mail vazio para a Música')
    # Chave PIX só no caso óbvio: vazio ou até 3 palavras além de endereços ("Pagamento",
    # "pudim@lsnlivros.com.br", "Fazer um pix"). "Não consigo fazer o Pix…" é dúvida de
    # pagamento (humano) — vai para a IA decidir.
    if (escreveu_para_chave_pix and not anexos and len(palavras) <= 3
            and not re.search(r'\bn[aã]o\b|consig', curto, re.IGNORECASE)):
        return TriagemEmail(tipo='vendas', categoria='chave_pix',
                            motivo='E-mail vazio/quase vazio para o endereço da chave PIX')
    cliente = da_musica if cliente_musica is None else cliente_musica
    extra = {'ficha': ficha} if cliente and ficha else {}
    return triar_email(assunto, texto, destinatario, len(anexos), da_musica=cliente, **extra)


def _ler_comprovantes(service, message_id: str, anexos: list) -> list:
    """Nome do pagador lido pela IA nas imagens/PDFs anexos (até 2). Só chamado pela cascata de
    vínculo quando e-mail/telefone/CPF não resolveram — é a etapa mais cara (gpt-4o)."""
    import json as _json
    import tempfile
    from agente_valida_comprovante import validar_comprovante_com_ia
    lidos = []
    for anexo in [a for a in anexos if a['mime_type'] in _EXTENSOES_COMPROVANTE][:2]:
        try:
            conteudo = _baixar_anexo(service, message_id, anexo)
            if len(conteudo) > 10 * 1024 * 1024:
                continue
            with tempfile.NamedTemporaryFile(suffix=_EXTENSOES_COMPROVANTE[anexo['mime_type']]) as tmp:
                tmp.write(conteudo)
                tmp.flush()
                dados = _json.loads(validar_comprovante_com_ia(tmp.name) or '{}')
            if not dados.get('recusado') and dados.get('nome_pagador'):
                lidos.append(dados)
        except Exception as exc:
            logger.warning(f"[EMAIL-CONVERSAS] ⚠️ Comprovante '{anexo['filename']}' não lido: {exc}")
    return lidos


def _pode_enviar_sozinho(resposta_tipo: str, metodo_vinculo: str | None, thread_id: str,
                         remetente_email: str, confere: bool = False) -> bool:
    """Envio automático (sem o clique humano): só tipos liberados em EMAIL_ATENDIMENTO_AUTO_TIPOS,
    nunca a sugestão da IA, nunca vínculo por nome/comprovante, nunca num thread em que já
    respondemos (anti-loop) e no máximo 1 por remetente a cada 24h.
    Música: o link DELA (compra, ajuste, prévia) só sai sozinho com `confere` — a conversa, ou o e-mail do pedido/prévia
    é o de quem escreveu. E-mail, telefone ou CPF escritos no corpo também são vínculo "forte", mas podem ser de outra
    pessoa: aí vai pronto para a aprovação. O quiz (musica_quiz) não tem nada dela: sai como o pedir_dados."""
    from fluxos.email_respostas import TIPOS_MUSICA_COM_LINK_DELA
    from fluxos.email_vinculo import METODOS_FORTES
    liberados = {t.strip() for t in os.getenv('EMAIL_ATENDIMENTO_AUTO_TIPOS', '').split(',') if t.strip()}
    if resposta_tipo not in liberados or resposta_tipo in ('ia', 'musica_fora'):   # musica_fora é rascunho
        return False
    if resposta_tipo in TIPOS_MUSICA_COM_LINK_DELA:
        if not confere:
            return False
    elif resposta_tipo not in ('pedir_dados', 'chave_pix', 'musica_quiz') and metodo_vinculo not in METODOS_FORTES:
        return False
    import database as db
    if db.thread_email_ja_respondido(thread_id):
        return False
    return db.contar_respostas_automaticas_recentes(remetente_email, horas=24) == 0


def _gravar_no_pedido(service, db, pedido: dict, full: dict, headers: dict, texto: str, html: str,
                      anexos: list) -> None:
    """Mantém a tela de conversa por produto e o histórico do agente de IA (mensagens_email_pedido)
    para e-mails ligados a um pedido."""
    mensagem_id = db.salvar_mensagem_email_pedido(
        pedido_id=pedido['id'], direcao='recebida', gmail_message_id=full['id'],
        gmail_thread_id=full.get('threadId', ''), rfc_message_id=headers.get('message-id'),
        assunto=headers.get('subject', ''), remetente=headers.get('from', ''),
        destinatario=headers.get('to', ''), corpo_texto=texto, corpo_html=html,
        data_mensagem=_labels.data_do_gmail(full['internalDate']),
    )
    if mensagem_id is None:
        return
    for anexo in anexos:
        salvo = _salvar_anexo(service, full['id'], pedido['id'], anexo)
        if salvo:
            db.salvar_anexo_email_mensagem(mensagem_id, salvo['nome_arquivo'], salvo['caminho_arquivo'],
                                           salvo['mime_type'], salvo['tamanho_bytes'])


def _resposta_ia(db, pedido: dict, texto: str) -> str | None:
    """Sugestão do agente de e-mail do produto (dúvida de uso). None = agente escalou/falhou."""
    produto = db.get_produto_disponivel_web(pedido['produto_id'])
    if not produto or pedido.get('email_bloqueado') or not texto:
        return None
    from agente_resposta_email_produto import responder_cliente_email_com_historico_produto
    try:
        historico = db.buscar_historico_email_conversa(pedido['id'], limite=10)
        return responder_cliente_email_com_historico_produto(texto, historico, produto, pedido)
    except Exception as exc:
        # Ex.: produto sem prompt_vendas_email (a Música, até 04/12/2026). Sem isto a análise inteira caía e o e-mail
        # ia para a fila como "outros", sem o pedido; agora fica com o pedido, para uma pessoa responder.
        logger.warning(f"[EMAIL-CONVERSAS] ⚠️ Sugestão da IA indisponível para o pedido {pedido['id']}: {exc}")
        return None


def _contexto_musica(remetente_email, pedido, metodo, thread_id, alias_musica, destinatarios=()) -> dict | None:
    """musica.integracao.contexto_atendimento; uma falha aqui nunca derruba o atendimento (segue como e-book)."""
    try:
        from musica.integracao import contexto_atendimento
        return contexto_atendimento(remetente_email, pedido, metodo, thread_id, alias_musica, destinatarios)
    except Exception as exc:
        logger.warning(f"[EMAIL-CONVERSAS] ⚠️ Contexto da Música falhou ({remetente_email}): {exc}")
        return None


def _ficha_musica(remetente_email, pedido=None, metodo=None) -> dict | None:
    """musica.integracao.ficha_atendimento; uma falha aqui nunca derruba o atendimento (segue sem a ficha)."""
    try:
        from musica.integracao import ficha_atendimento
        return ficha_atendimento(remetente_email, pedido, metodo)
    except Exception as exc:
        logger.warning(f"[EMAIL-CONVERSAS] ⚠️ Ficha da Música falhou ({remetente_email}): {exc}")
        return None


def _ficha_texto(ficha) -> str:
    try:
        from musica.integracao import ficha_em_texto
        return ficha_em_texto(ficha)
    except Exception as exc:
        logger.warning(f"[EMAIL-CONVERSAS] ⚠️ Ficha da Música em texto falhou: {exc}")
        return ''


def _pedido_da_musica(pedido: dict) -> bool | None:
    """O pedido é da Música? None = não deu para saber (falha): quem chama manda para uma pessoa, nunca a Estante."""
    try:
        from musica.integracao import produto_vende_musica
        return produto_vende_musica(pedido['produto_id'])
    except Exception as exc:
        logger.warning(f"[EMAIL-CONVERSAS] ⚠️ Não deu para saber se o pedido {pedido.get('id')} é da Música: {exc}")
        return None


def contexto_musica_do_pedido(pedido, remetente_email, metodo, thread_id, alias_musica=None, destinatarios=()):
    """O contexto da Música para um pedido já achado; pedido da Música (ou sem como saber) cujo contexto falhou vira
    'pedido' (uma pessoa responde) — nunca cai nas respostas dos e-books. None = pedido de e-book."""
    da_musica = _pedido_da_musica(pedido)
    if da_musica is False:
        return None
    musica = _contexto_musica(remetente_email, pedido, metodo, thread_id, alias_musica, destinatarios)
    return musica or {'situacao': 'pedido', 'produto_id': pedido['produto_id'], 'idioma': None, 'confere': False,
                      'caminho': None}


def _idioma_da_musica(musica: dict, triagem) -> dict:
    """Sem compra nem prévia, o idioma é o do texto (a triagem diz): quem escreve em espanhol recebe a resposta e o
    quiz do México, do produto da Música em espanhol."""
    if musica['situacao'] or triagem.idioma != 'es' or (musica['idioma'] or '').startswith('es'):
        return {**musica, 'idioma': musica['idioma'] or 'pt-BR'}
    try:
        from musica.integracao import produto_da_musica
        produto = produto_da_musica('es-MX')
    except Exception:
        produto = None
    if not produto:
        return {**musica, 'idioma': musica['idioma'] or 'pt-BR'}   # sem o produto do México: texto e remetente juntos
    return {**musica, 'idioma': 'es-MX', 'produto_id': produto['id']}


def _processar_mensagem(service, db, message_id: str, envio_automatico: bool = True) -> None:
    from fluxos import _gmail_labels as labels
    from fluxos.fluxo_resposta_atendimento import aplicar_rotulos, enviar as enviar_resposta

    full = service.users().messages().get(userId='me', id=message_id, format='full').execute()
    headers = {h['name'].lower(): h['value'] for h in full.get('payload', {}).get('headers', [])}
    remetente_nome, remetente_email = parseaddr(headers.get('from', ''))
    remetente_email = remetente_email.lower()
    thread_id = full.get('threadId', '')
    assunto = headers.get('subject', '')
    destinatarios = _enderecos(headers)
    registro = {
        'gmail_message_id': full['id'], 'gmail_thread_id': thread_id,
        'rfc_message_id': headers.get('message-id'), 'remetente_email': remetente_email or '(sem remetente)',
        'remetente_nome': (remetente_nome or '')[:150], 'destinatario': ', '.join(destinatarios)[:255],
        'assunto': assunto[:255], 'recebido_em': _labels.data_do_gmail(full['internalDate']),
        'pedido_id': None, 'resposta_tipo': None, 'resposta_html': None,
    }

    ja_registrado = db.get_email_atendimento_por_mensagem(full['id'])
    if ja_registrado:
        # Gravado numa rodada anterior, mas os marcadores falharam: só reaplica (sem nova triagem)
        aplicar_rotulos(service, ja_registrado)
        return

    if _e_da_equipe(remetente_email):
        # Alguém da equipe respondeu por fora (ex: Gmail pessoal com cópia para a caixa): o thread
        # está respondido — não é pendência nova.
        for pendente in db.listar_emails_atendimento_pendentes_por_thread():
            if pendente['gmail_thread_id'] == thread_id:
                db.atualizar_email_atendimento(pendente['id'], estado='respondido', respondido_por=remetente_email,
                                               respondido_em=_labels.agora_sp())
                aplicar_rotulos(service, db.get_email_atendimento(pendente['id']))
        labels.aplicar(service, message_id, [labels.PROCESSADO])
        return

    if _e_bounce_ou_autoresponder(headers.get('from', ''), headers) or _e_ruido(remetente_email, headers):
        # Devolução de um presente da Música (caixa lotada de quem recebe): agenda a próxima tentativa.
        # Continua indo para o Ruído como as outras; uma falha aqui não pode travar a leitura da caixa.
        try:
            if remetente_email.startswith(('mailer-daemon@', 'postmaster@')):   # devolução, não resposta automática
                recusados = _destinatarios_recusados(full, headers)
                if recusados is not None:   # None = aviso de atraso, não devolução
                    from musica.integracao import presente_devolvido
                    presente_devolvido(thread_id, recusados)
        except Exception as exc:
            logger.warning(f"[EMAIL-CONVERSAS] ⚠️ Devolução {message_id}: checagem do presente da Música falhou: {exc}")
        registro.update(tipo='ruido', categoria='ruido', estado='sem_acao')
        db.inserir_email_atendimento(registro)
        aplicar_rotulos(service, registro)  # se falhar, a próxima rodada reaplica (ja_registrado acima)
        return

    try:
        analise = _analisar(service, db, full, message_id, registro, remetente_nome, destinatarios)
    except Exception as exc:
        # Falha antes de gravar (OpenAI fora, pedido estranho…): vai para a fila humana com o erro,
        # em vez de ficar sem 'Processado' e ser reprocessado (e cobrado) a cada 10 minutos.
        logger.error(f"[EMAIL-CONVERSAS] ❌ Análise falhou na mensagem {message_id}: {exc}")
        registro.update(tipo='vendas', categoria='outros', estado='a_responder',
                        motivo_triagem=f'Erro no processamento automático: {type(exc).__name__}: {exc}'[:255])
        analise = None

    atendimento_id = db.inserir_email_atendimento(registro)
    if atendimento_id is None:  # outra execução gravou ao mesmo tempo
        return

    # Daqui em diante o e-mail já está na fila: cada passo é independente (um marcador que falha
    # não impede o histórico do pedido nem o envio automático).
    def tentar(descricao, funcao):
        try:
            funcao()
        except Exception as exc:
            logger.warning(f"[EMAIL-CONVERSAS] ⚠️ #{atendimento_id}: {descricao} falhou: {exc}")

    tentar('marcadores', lambda: aplicar_rotulos(service, db.get_email_atendimento(atendimento_id)))
    # Só a nova pendência substitui a anterior: um "Oi"/"??" (sem ação) depois de uma pergunta
    # ainda sem resposta não pode tirar a pergunta da fila.
    if registro['estado'] in ('a_responder', 'aguardando_aprovacao'):
        for antigo_id in db.fechar_atendimentos_anteriores_do_thread(thread_id, atendimento_id):
            tentar('marcadores do anterior', lambda i=antigo_id: aplicar_rotulos(service, db.get_email_atendimento(i)))
    if not analise:
        return

    pedido, vinculo = analise['pedido'], analise['vinculo']
    if pedido:
        tentar('histórico do pedido', lambda: _gravar_no_pedido(service, db, pedido, full, headers, analise['texto'],
                                                                 analise['html'], analise['anexos']))
        if not pedido.get('gmail_thread_id') and vinculo.metodo in ('numero_pedido', 'email'):
            tentar('thread do pedido', lambda: db.definir_gmail_thread_pedido(pedido['id'], thread_id))

    logger.info(f"[EMAIL-CONVERSAS] ✅ #{atendimento_id} {registro['tipo']}/{registro['categoria']} — "
                f"pedido {registro['pedido_id'] or '-'} ({vinculo.metodo or 'sem vínculo'}), "
                f"{registro['estado']} {registro['resposta_tipo'] or ''}")

    # Só resposta pronta (aguardando_aprovacao): o rascunho para uma pessoa (a_responder, ex.: musica_fora) nunca sai
    if (envio_automatico and registro['resposta_tipo'] and registro['estado'] == 'aguardando_aprovacao'
            and _pode_enviar_sozinho(registro['resposta_tipo'], vinculo.metodo, thread_id, remetente_email,
                                     confere=analise['confere'])):
        tentar('envio automático', lambda: enviar_resposta(atendimento_id, registro['resposta_html'],
                                                           por='sistema', automatica=True))


def _cliente_da_musica_e_vendas(triagem) -> None:
    """Quem tem compra/prévia nunca é administrativo nem ruído (a triagem de 03/12 jogou fora "quero ouvir
    completa"). Só ter escrito para o musica@ não basta: aviso da Hotmart, banco ou fornecedor segue a triagem."""
    if triagem.tipo != 'vendas' and triagem.categoria != 'agradecimento':
        triagem.motivo = f'{triagem.motivo} (cliente da Música: vendas)'
        triagem.tipo, triagem.categoria = 'vendas', 'outros'


def _analisar(service, db, full: dict, message_id: str, registro: dict, remetente_nome: str,
              destinatarios: list) -> dict:
    """Triagem + vínculo + decisão + resposta pronta. Preenche `registro` e devolve o que o resto
    do processamento usa."""
    from fluxos.email_vinculo import Vinculo, vincular
    from fluxos.email_respostas import decidir, e_atrasada, montar_resposta, primeiro_nome

    remetente_email, thread_id = registro['remetente_email'], registro['gmail_thread_id']
    assunto = next((h['value'] for h in full.get('payload', {}).get('headers', [])
                    if h['name'].lower() == 'subject'), '')
    texto, html, anexos = _extrair_conteudo(full.get('payload', {}))
    chave_pix = db.buscar_chave_pix_do_email(destinatarios)
    # musica@ é chave PIX antiga da Música, mas ninguém a vê como chave: quem escreve para ela é cliente da Música
    alias_musica = chave_pix['produto_id'] if chave_pix and chave_pix.get('vende_musica') else None
    escreveu_para_chave_pix = chave_pix is not None and not alias_musica
    # Pista de produto só de chave de produto ativo (pascoa@ foi a chave de todos os produtos do site)
    produto_da_chave = chave_pix['produto_id'] if chave_pix and chave_pix['aponta_produto'] else None
    # Antes da triagem: é da Música? (escreveu para a Música, respondeu ao presente ou tem prévia com este e-mail)
    # Escreveu para a chave PIX de um e-book: é dos e-books, mesmo que tenha prévia da Música (só um pedido da Música
    # achado no vínculo muda isso)
    musica = (None if escreveu_para_chave_pix
              else _contexto_musica(remetente_email, None, None, thread_id, alias_musica, destinatarios))
    # A ficha dela (as músicas pagas, a prévia, o Pix esperando), só com o que é do e-mail de quem escreveu
    ficha = _ficha_musica(remetente_email) if musica is not None else None
    # A dica "cliente da Música" para a IA só com compra/prévia/presente (ou algo na ficha dela): só ter escrito
    # para o musica@ não faz de um aviso da Hotmart ou de um fornecedor um cliente (o atalho do e-mail em branco vale
    # para o alias também)
    cliente_musica = bool(musica and (musica['situacao'] or (ficha and not ficha['vazia'])))
    triagem = _triar(texto, assunto, registro['destinatario'], anexos, escreveu_para_chave_pix,
                     da_musica=musica is not None, cliente_musica=cliente_musica,
                     ficha=_ficha_texto(ficha) if cliente_musica else '')
    if cliente_musica:
        _cliente_da_musica_e_vendas(triagem)
    registro.update(tipo=triagem.tipo, categoria=triagem.categoria, motivo_triagem=triagem.motivo[:255])

    if triagem.tipo == 'vendas' and triagem.categoria not in _CATEGORIAS_SEM_VINCULO:
        vinculo = vincular(remetente_email, remetente_nome, assunto, texto, thread_id,
                           produto_id=produto_da_chave, enderecos_ignorados=destinatarios,
                           ler_comprovantes=lambda: _ler_comprovantes(service, message_id, anexos),
                           recebido_em=registro['recebido_em'])
    else:
        vinculo = Vinculo()
    if vinculo.pedido:   # com o pedido, o contexto fica completo (compra, ajuste, vídeo)
        if vinculo.pedido:
            musica_do_pedido = contexto_musica_do_pedido(vinculo.pedido, remetente_email, vinculo.metodo, thread_id,
                                                         alias_musica, destinatarios)
            if musica_do_pedido:
                musica = musica_do_pedido
            elif musica:
                vinculo = Vinculo()   # escreveu para a Música, mas o pedido achado é de e-book: não é sobre ele
            # pedido de e-book e nada da Música antes: segue nos e-books (musica continua None)
        elif not escreveu_para_chave_pix:
            musica = _contexto_musica(remetente_email, None, vinculo.metodo, thread_id, alias_musica, destinatarios)
    pedido = vinculo.pedido
    produto_id = (pedido or {}).get('produto_id') or produto_da_chave
    if musica:
        # Com o pedido do vínculo: a ficha avisa (e a IA sabe) quando ele é de outro e-mail, achado por nome etc.
        ficha = _ficha_musica(remetente_email, pedido, vinculo.metodo) if (ficha is None or pedido) else ficha
        if not cliente_musica and musica.get('situacao') in ('compra', 'previa'):
            # A triagem rodou sem saber que era da Música (escreveu para o admin@, sem prévia recente): de novo, com o
            # que fazemos e a ficha — senão "quero com a minha voz" viraria o link da compra
            triagem = _triar(texto, assunto, registro['destinatario'], anexos, escreveu_para_chave_pix,
                             da_musica=True, cliente_musica=True, ficha=_ficha_texto(ficha))
            _cliente_da_musica_e_vendas(triagem)
            registro.update(tipo=triagem.tipo, categoria=triagem.categoria, motivo_triagem=triagem.motivo[:255])
        musica = _idioma_da_musica(musica, triagem)
        produto_id = musica['produto_id'] or produto_id   # a resposta sai do musica@ como "Canção de Presente"
    else:
        ficha = None   # é dos e-books: a ficha da Música não decide nada
    fora = bool(musica and getattr(triagem, 'fora_do_que_fazemos', False))
    produto = db.get_produto_by_id(produto_id) if produto_id else None

    tem_comprovante = any(a['mime_type'] in _EXTENSOES_COMPROVANTE for a in anexos)
    decisao = decidir(triagem.tipo, triagem.categoria, vinculo, produto, escreveu_para_chave_pix, tem_comprovante,
                      musica=musica, ficha=ficha, fora_do_que_fazemos=fora)
    resposta_html = None
    if decisao.resposta_tipo == 'ia':
        resposta_html = _resposta_ia(db, pedido, texto)
    elif decisao.resposta_tipo:
        try:
            resposta_html = montar_resposta(decisao.resposta_tipo, pedido, produto,
                                            primeiro_nome(remetente_nome, (pedido or {}).get('contact_name')),
                                            destinatario=_endereco_da_chave(destinatarios),
                                            atrasada=e_atrasada(registro['recebido_em']), musica=musica,
                                            vazio=_em_branco(texto, assunto, anexos),
                                            categoria=triagem.categoria, ficha=ficha)
        except ValueError as exc:
            logger.warning(f"[EMAIL-CONVERSAS] ⚠️ Resposta pronta não montada ({exc}) — vai pro humano")
    if decisao.resposta_tipo and not resposta_html:
        decisao.estado, decisao.resposta_tipo = 'a_responder', None
    if fora:   # o aviso da tela ("pediu algo que não fazemos: …") e a medição da semana
        registro.update(fora_do_que_fazemos=1, o_que_pediu=(getattr(triagem, 'o_que_pediu', '') or '')[:255] or None)

    registro.update(
        pedido_id=(pedido or {}).get('id'), produto_id=produto_id, metodo_vinculo=vinculo.metodo,
        candidatos=[{k: c.get(k) for k in ('id', 'estado_id', 'produto_id', 'email', 'contact_phone',
                                            'contact_name', 'nome_pagador', 'data_pedido')}
                    for c in vinculo.candidatos] or None,
        estado=decisao.estado, resposta_tipo=decisao.resposta_tipo, resposta_html=resposta_html,
    )
    # Texto novo (o clipe animado na área da compra) não sai sozinho enquanto não medirmos as aprovações
    texto_novo = decisao.resposta_tipo == 'musica_compra' and bool(
        musica and (musica.get('clipe_animado') or musica.get('clipe') == 'pronto'))
    return {'texto': texto, 'html': html, 'anexos': anexos, 'pedido': pedido, 'vinculo': vinculo,
            'confere': bool(musica and musica['confere']) and not texto_novo}


def _conferir_respondidos_no_gmail(service, db) -> None:
    """Pendência respondida direto no Gmail (sem passar pelo admin) sai da fila."""
    from fluxos.fluxo_resposta_atendimento import aplicar_rotulos
    pendentes = db.listar_emails_atendimento_pendentes_por_thread()
    for thread_id in {p['gmail_thread_id'] for p in pendentes}:
        try:
            thread = service.users().threads().get(userId='me', id=thread_id, format='minimal').execute()
        except Exception as exc:
            logger.warning(f"[EMAIL-CONVERSAS] ⚠️ Thread {thread_id} não lido: {exc}")
            continue
        enviados = [int(m['internalDate']) / 1000 for m in thread.get('messages', [])
                    if 'SENT' in m.get('labelIds', [])]  # segundos desde 1970 (UTC)
        for pendente in (p for p in pendentes if p['gmail_thread_id'] == thread_id):
            if any(e > _labels.epoch_de_data_sp(pendente['recebido_em']) for e in enviados):
                db.atualizar_email_atendimento(pendente['id'], estado='respondido', respondido_por='gmail',
                                               respondido_em=_labels.agora_sp())
                aplicar_rotulos(service, db.get_email_atendimento(pendente['id']))


def executar(janela_dias: int = 3, maximo: int = 50, envio_automatico: bool = True) -> int:
    """Processa os e-mails novos da caixa. Devolve quantos processou.

    janela_dias — só e-mails dos últimos N dias: a caixa tem meses de mensagens antigas sem o
    marcador Processado, que não devem virar respostas atrasadas nem centenas de triagens. O
    Celery usa o padrão (3); a janela maior é para a carga única da fila
    (scripts/organizar_caixa_email_antiga.py --aplicar), que desliga o envio automático: e-mail
    antigo sempre passa pela aprovação no admin.
    """
    import database as db
    from fluxos import _gmail_labels as labels

    caixa = labels.caixa_atendimento()
    if not caixa:
        logger.info("[EMAIL-CONVERSAS] ⏭ Fora de produção sem EMAIL_ATENDIMENTO_CAIXA (caixa de teste) — "
                    "não lê a caixa real")
        return 0
    service = labels.servico(caixa)

    _conferir_respondidos_no_gmail(service, db)

    consulta = (f"in:inbox -in:sent newer_than:{janela_dias}d "
                f"-label:{labels.PROCESSADO.lower().replace('/', '-')}")
    ids, pagina = [], None
    while len(ids) < maximo:
        resp = service.users().messages().list(userId='me', q=consulta, pageToken=pagina,
                                               maxResults=min(500, maximo - len(ids))).execute()
        ids += [m['id'] for m in resp.get('messages', [])]
        pagina = resp.get('nextPageToken')
        if not pagina:
            break
    logger.info(f"[EMAIL-CONVERSAS] 📬 {len(ids)} mensagem(ns) nova(s) em {caixa} (últimos {janela_dias} dias)")
    # O Gmail lista do mais novo para o mais antigo: invertida, a lista fica na ordem de chegada
    processar_mensagens(service, list(reversed(ids)), envio_automatico=envio_automatico)
    return len(ids)


def processar_mensagens(service, ids_em_ordem_de_chegada: list, envio_automatico: bool = True) -> list:
    """Processa as mensagens na ordem em que chegaram: a mais nova de um thread é a última
    gravada — é ela que fica na fila (a gravação de uma pendência fecha as anteriores do thread).
    Usada pelo leitor e pela carga única do script da caixa antiga (que passa os ids exatos).
    Devolve os ids que falharam (ficam sem Processado; a próxima rodada tenta de novo)."""
    import database as db
    falhas = []
    for message_id in ids_em_ordem_de_chegada:
        try:
            _processar_mensagem(service, db, message_id, envio_automatico=envio_automatico)
        except Exception as exc:
            falhas.append(message_id)
            logger.error(f"[EMAIL-CONVERSAS] ❌ Erro ao processar mensagem {message_id}: {exc}")
    return falhas


# ─── Leitura sob demanda para a tela do admin (o corpo não é copiado para o banco) ───

def ler_thread(thread_id: str) -> list:
    """Mensagens do thread direto do Gmail, mais antiga primeiro: remetente, data, texto (já sem
    citação), html bruto (a view sanitiza), anexos e se foi enviada por nós."""
    from fluxos import _gmail_labels as labels
    caixa = labels.caixa_atendimento()
    if not caixa:
        return []
    service = labels.servico(caixa)
    thread = service.users().threads().get(userId='me', id=thread_id, format='full').execute()
    mensagens = []
    for m in thread.get('messages', []):
        headers = {h['name'].lower(): h['value'] for h in m.get('payload', {}).get('headers', [])}
        texto, html, anexos = _extrair_conteudo(m.get('payload', {}))
        mensagens.append({
            'id': m['id'],
            'de': headers.get('from', ''),
            'data': _labels.data_do_gmail(m['internalDate']),
            'enviada': 'SENT' in m.get('labelIds', []),
            'texto': texto,
            'html': html,
            # Identificado pela posição: o attachmentId do Gmail muda a cada leitura da mensagem
            'anexos': [{'indice': i, 'filename': a['filename'], 'mime_type': a['mime_type'], 'size': a['size']}
                       for i, a in enumerate(anexos)],
        })
    return mensagens


def baixar_anexo(thread_id: str, message_id: str, indice: int) -> tuple[bytes, str, str] | None:
    """(conteúdo, nome do arquivo, mime) de um anexo — para o download no admin. Só de mensagens
    do thread informado (o do atendimento), pra URL não servir anexo de outra conversa da caixa."""
    from fluxos import _gmail_labels as labels
    caixa = labels.caixa_atendimento()
    if not caixa:
        return None
    service = labels.servico(caixa)
    full = service.users().messages().get(userId='me', id=message_id, format='full').execute()
    if full.get('threadId') != thread_id:
        return None
    _, _, anexos = _extrair_conteudo(full.get('payload', {}))
    if not 0 <= indice < len(anexos):
        return None
    anexo = anexos[indice]
    return _baixar_anexo(service, message_id, anexo), anexo['filename'], anexo['mime_type']
