"""
Decisão e respostas prontas do atendimento por e-mail.

decidir() cruza a triagem (tipo/categoria) com o vínculo ao pedido e devolve o próximo estado e
o tipo de resposta. As respostas são textos fixos (sem IA): público 35+, texto simples, um botão
grande, a mesma assinatura por produto — e a chave PIX nunca sai de conta pessoal.

Tipos de resposta:
  estante_pago            pedido pago → link da Estante 2 (/pedido2/<guid>, com cross-sell)
  estante_nao_pago_wpp    WhatsApp, livro entregue, não pago → Estante 2 (livro + bônus bloqueado)
  pagina_vendas_nao_pago  site, não pago → página de vendas (a Estante de pedido web não pago só
                          mostra "Aguardando confirmação…", sem opção de pagar)
  chave_pix               escreveu para a chave PIX e não achamos pedido pago
  pedir_dados             não achamos o pedido → pede comprovante/e-mail/telefone/nome/CPF
  ia                      dúvida de uso com pedido vinculado → sugestão do agente do produto

Música (docs/ATENDIMENTO_EMAIL.md "Música"; textos em musica/conteudo/<idioma>/textos.json, "atendimento_email"):
  musica_compra           comprou → área da compra (o vídeo, se falta fazer)
  musica_ajuste           comprou e quer mudar algo, dentro do prazo → página de ajuste
  musica_previa           fez a prévia e não pagou → a prévia dela (o botão de comprar está lá)
  musica_quiz             sem compra nem prévia (quer comprar, ou e-mail em branco) → o quiz
  Com a ficha dela (musica.integracao.ficha_atendimento: só o que é do e-mail de quem escreveu):
  musica_clipe_fotos      uma música paga, com o clipe animado esperando as fotos → o clipe e os 3 passos
  musica_clipe_trocar     o clipe saiu errado (ou quer trocar as fotos) e a troca grátis está livre → como trocar
  musica_varias           mais de uma música paga → uma linha por música, com o link e o estado do clipe
  musica_whatsapp         quer a música no WhatsApp → mandar o link ou o arquivo baixado
  musica_fora             pediu algo que não fazemos → RASCUNHO para uma pessoa (estado a_responder)
  Nenhum destes sai sozinho: nenhum está em EMAIL_ATENDIMENTO_AUTO_TIPOS (docs/ATENDIMENTO_EMAIL.md "Música").
"""

import html
import os
from dataclasses import dataclass
from datetime import timedelta

import database as db
from fluxos.email_vinculo import Vinculo

CATEGORIAS_ESTANTE = {'acesso_estante', 'pagou_e_cobrado', 'chave_pix'}
CATEGORIAS_HUMANO = {'pagamento', 'reclamacao'}
CATEGORIAS_IA = {'duvida_uso', 'quer_comprar', 'outros'}

# Depois de enviada, estas respostas esperam a cliente mandar dados; as outras encerram.
TIPOS_AGUARDAM_CLIENTE = {'pedir_dados', 'chave_pix'}

# Música: respostas com o link da compra/prévia DELA (só saem sozinhas se o pedido/prévia é dela sem dúvida)
TIPOS_MUSICA_DA_FICHA = {'musica_clipe_fotos', 'musica_clipe_trocar', 'musica_varias', 'musica_whatsapp', 'musica_fora'}
TIPOS_MUSICA_COM_LINK_DELA = {'musica_compra', 'musica_ajuste', 'musica_previa'} | TIPOS_MUSICA_DA_FICHA
TIPOS_MUSICA = TIPOS_MUSICA_COM_LINK_DELA | {'musica_quiz'}
_PODE_AJUSTAR = ('pode', 'andamento')   # musica.casos_de_uso.PODE / ANDAMENTO
# A ficha: os estados do clipe animado e da troca de fotos (musica.integracao CLIPE_* / TROCA_*)
_CLIPE_ESPERANDO, _CLIPE_PRONTO, _TROCA_LIVRE = 'esperando_fotos', 'pronto', 'livre'
# Sobre a compra (não é comprar outra, pagar nem reclamar): a ficha pode responder com o clipe ou as várias músicas
# ("já paguei" e a chave Pix ficam de fora: pode ser de um pedido novo, ainda esperando o Pix)
_CATEGORIAS_DA_COMPRA = {'acesso_estante', 'duvida_uso', 'outros', 'clipe_fotos', 'clipe_problema'}
MAX_MUSICAS_VARIAS = 8   # mais que isso: uma pessoa responde (uma lista longa confunde)


def _entregue_whatsapp(pedido: dict) -> bool:
    """Mesma regra de acesso da Estante para pedido do WhatsApp (livro já entregue)."""
    from web.checkout import _produto_ja_entregue_whatsapp
    return _produto_ja_entregue_whatsapp(pedido)


@dataclass
class Decisao:
    estado: str
    resposta_tipo: str | None = None


def decidir(tipo: str, categoria: str, vinculo: Vinculo, produto: dict | None,
            escreveu_para_chave_pix: bool, tem_comprovante: bool = False, musica: dict | None = None,
            ficha: dict | None = None, fora_do_que_fazemos: bool = False) -> Decisao:
    """tem_comprovante: o e-mail trouxe imagem/PDF anexado. Com pedido não pago, é quase sempre
    o comprovante — responder "faça o Pix e mande o comprovante" seria errado; vai para o humano
    conferir o pagamento. `musica`: o contexto da Música (musica.integracao.contexto_atendimento) quando o e-mail é
    dela — nunca recebe as respostas dos e-books (Estante, chave PIX, agente de IA). `ficha` (Música): a situação
    inteira de quem escreveu (musica.integracao.ficha_atendimento); `fora_do_que_fazemos`: a triagem viu um pedido
    que não fazemos."""
    if tipo == 'ruido' or categoria in ('ruido', 'agradecimento'):
        return Decisao('sem_acao')
    if tipo == 'administrativo' or categoria in CATEGORIAS_HUMANO:
        return Decisao('a_responder')
    if musica is not None:
        return _decidir_musica(categoria, musica, tem_comprovante, ficha, fora_do_que_fazemos)
    if not vinculo.pedido and vinculo.candidatos:
        return Decisao('a_responder')  # nome ambíguo: humano escolhe entre os candidatos

    if categoria in CATEGORIAS_ESTANTE:
        pedido = vinculo.pedido
        if not pedido:
            if categoria == 'chave_pix' or escreveu_para_chave_pix:
                return Decisao('aguardando_aprovacao', 'chave_pix')
            return Decisao('aguardando_aprovacao', 'pedir_dados')
        if vinculo.pago:
            return Decisao('aguardando_aprovacao', 'estante_pago')
        if tem_comprovante:
            return Decisao('a_responder')
        if pedido['estado_id'] < 1000:
            if _entregue_whatsapp(pedido):
                return Decisao('aguardando_aprovacao', 'estante_nao_pago_wpp')
            return Decisao('a_responder')
        if (produto or {}).get('url_pagina_vendas'):
            return Decisao('aguardando_aprovacao', 'pagina_vendas_nao_pago')
        return Decisao('a_responder')

    if categoria in CATEGORIAS_IA and vinculo.pedido and produto:
        return Decisao('aguardando_aprovacao', 'ia')
    return Decisao('a_responder')


def _decidir_musica(categoria: str, musica: dict, tem_comprovante: bool, ficha: dict | None = None,
                    fora: bool = False) -> Decisao:
    """Compra → área da compra (ou o ajuste); prévia → a prévia; nada → o quiz. Quem recebeu o presente, anexo
    (comprovante ou a foto do clipe), "já paguei" sem compra achada e pedido de ajuste sem compra ficam com uma pessoa.
    Antes, a ficha dela: pedido que não fazemos (rascunho para uma pessoa), várias músicas, o clipe e o WhatsApp."""
    situacao = musica.get('situacao')
    if situacao in ('presente', 'pedido') or tem_comprovante:
        return Decisao('a_responder')
    if fora:   # rascunho "isso não conseguimos; o que dá é…": uma pessoa revisa, nunca sai sozinho
        if situacao == 'compra' and musica.get('caminho') and not musica.get('link_bloqueado'):
            return Decisao('a_responder', 'musica_fora')
        return Decisao('a_responder')
    # O pedido vinculado é de outro e-mail (escolhido à mão, por nome...): a resposta é sobre ele, não as músicas dela
    pela_ficha = None if (ficha or {}).get('pedido_de_outro') else _decidir_pela_ficha(
        categoria, (ficha or {}).get('musicas') or [], bool((ficha or {}).get('aguardando_pix')))
    if pela_ficha:
        return pela_ficha
    if situacao == 'compra' and (not musica.get('caminho') or musica.get('link_bloqueado')):
        return Decisao('a_responder')   # pagou, mas sem o link da área da compra: nunca o quiz para quem já comprou
    if situacao == 'compra':
        if categoria == 'ajuste_musica':
            return (Decisao('aguardando_aprovacao', 'musica_ajuste') if musica.get('ajuste') in _PODE_AJUSTAR
                    else Decisao('a_responder'))   # fora do prazo, já usou ou a equipe já está refazendo
        if categoria in ('clipe_fotos', 'clipe_problema'):
            return Decisao('a_responder')   # o clipe sem a ficha dela (pedido de outro e-mail): uma pessoa olha
        if categoria == 'audio_whatsapp':
            return Decisao('aguardando_aprovacao', 'musica_whatsapp')
        return Decisao('aguardando_aprovacao', 'musica_compra')
    if situacao == 'previa' and musica.get('caminho'):
        if categoria in ('quer_comprar', 'outros', 'duvida_uso', 'chave_pix'):
            return Decisao('aguardando_aprovacao', 'musica_previa')
        return Decisao('a_responder')   # "já paguei", "não abre", ajuste: uma pessoa confere
    if categoria in ('quer_comprar', 'outros', 'chave_pix'):
        return Decisao('aguardando_aprovacao', 'musica_quiz')
    return Decisao('a_responder')


def _decidir_pela_ficha(categoria: str, pagas: list, pix_esperando: bool = False) -> Decisao | None:
    """As músicas pagas DELA (o e-mail de quem escreveu). None = a ficha não decide (segue a regra de sempre).
    Com um pedido esperando o Pix, "não recebi" pode ser dele: uma pessoa confere."""
    if not pagas:
        return None
    if pix_esperando and categoria in _CATEGORIAS_DA_COMPRA:
        return Decisao('a_responder')
    if len(pagas) > 1:
        if categoria not in _CATEGORIAS_DA_COMPRA:
            return None if categoria == 'quer_comprar' else Decisao('a_responder')   # ajuste, clipe: de qual música?
        if (categoria == 'clipe_problema' or len(pagas) > MAX_MUSICAS_VARIAS
                or len({m.get('idioma') for m in pagas}) > 1   # Brasil e México juntos: em qual idioma?
                or any(not m.get('link') or m.get('link_bloqueado') for m in pagas)):
            return Decisao('a_responder')
        return Decisao('aguardando_aprovacao', 'musica_varias')
    m = pagas[0]
    sem_link = not m.get('link') or m.get('link_bloqueado')
    if categoria in _CATEGORIAS_DA_COMPRA and m.get('clipe') == _CLIPE_ESPERANDO:
        return Decisao('a_responder') if sem_link else Decisao('aguardando_aprovacao', 'musica_clipe_fotos')
    if categoria in ('clipe_fotos', 'clipe_problema'):
        if m.get('clipe') == _CLIPE_PRONTO and m.get('troca_clipe') == _TROCA_LIVRE and not sem_link:
            return Decisao('aguardando_aprovacao', 'musica_clipe_trocar')
        return Decisao('a_responder')   # troca usada ou fora do prazo, erro, sem clipe: uma pessoa decide
    if categoria == 'audio_whatsapp':
        return Decisao('a_responder') if sem_link else Decisao('aguardando_aprovacao', 'musica_whatsapp')
    return None


# ─── Links ───────────────────────────────────────────────────────────────────

def _dominio(pedido: dict | None) -> str:
    """Domínio de onde a cliente veio (dns_origem), senão o de APP_BASE_URL — o mesmo critério do
    link da Estante no WhatsApp (whatsapp.montar_link_estante), sem depender do número."""
    from whatsapp import _HOSTNAME_RE, _host_da_base_url
    dominio = ((pedido or {}).get('dns_origem') or '').split(':')[0].strip().lower()
    if not _HOSTNAME_RE.match(dominio):
        dominio = _host_da_base_url(os.getenv('APP_BASE_URL', ''))
    if not _HOSTNAME_RE.match(dominio):
        raise ValueError(f"[EMAIL-RESPOSTAS] Sem domínio válido para o pedido {(pedido or {}).get('id')}")
    return dominio


def link_estante2(pedido: dict) -> str:
    return f"https://{_dominio(pedido)}/pedido2/{db.garantir_guid_pedido(pedido['id'])}"


def link_pagina_vendas(pedido: dict, produto: dict) -> str:
    url = (produto.get('url_pagina_vendas') or '').strip()
    return url if url.startswith('http') else f"https://{_dominio(pedido)}/{url.lstrip('/')}"


# ─── Textos ──────────────────────────────────────────────────────────────────

def assinatura(produto: dict | None) -> str:
    return (produto or {}).get('email_nome_remetente') or 'Equipe LBE Livros'


def primeiro_nome(*nomes: str) -> str:
    for nome in nomes:
        palavra = (nome or '').strip().split(' ')[0]
        if palavra and '@' not in palavra and not any(c.isdigit() for c in palavra):
            return palavra.capitalize()
    return ''


def _botao(link: str, texto: str, cor: str = '#2d6a1f') -> str:
    return (f'<p style="text-align:center; margin:28px 0;"><a href="{html.escape(link)}" '
            f'style="background:{cor}; color:#ffffff; text-decoration:none; font-size:20px; '
            f'font-weight:bold; padding:16px 32px; border-radius:10px; display:inline-block;">{texto}</a></p>')


def _copiar_link(link: str) -> str:
    return (f'<p style="font-size:14px; color:#666;">Se o botão não funcionar, copie e cole este link '
            f'no navegador:<br>{html.escape(link)}</p>')


_DICAS_ESTANTE = (
    '<p><strong>Duas dicas:</strong></p><ul>'
    '<li>Os livros têm muitas fotos, então podem demorar alguns segundos para abrir. É só aguardar.</li>'
    '<li>Para guardar no celular, abra o livro e toque em <strong>Baixar</strong>, '
    'no canto de cima, à direita.</li></ul>'
)

_PEDIR_DADOS = (
    '<p>Para encontrar rapidinho, responda este e-mail com <strong>uma</strong> destas informações:</p><ul>'
    '<li>a foto (print) do comprovante de pagamento;</li>'
    '<li>o e-mail ou o telefone (WhatsApp) que você usou na compra;</li>'
    '<li>o nome completo ou o CPF de quem fez o pagamento.</li></ul>'
)


# A partir daqui a resposta começa pedindo desculpas pela demora
DIAS_PARA_DESCULPAS = 3


def e_atrasada(recebido_em) -> bool:
    from fluxos._gmail_labels import agora_sp
    return bool(recebido_em) and agora_sp() - recebido_em > timedelta(days=DIAS_PARA_DESCULPAS)


def montar_resposta(resposta_tipo: str, pedido: dict | None, produto: dict | None,
                    nome_cliente: str, destinatario: str = '', atrasada: bool = False, musica: dict | None = None,
                    vazio: bool = False, categoria: str = '', ficha: dict | None = None) -> str:
    """Corpo interno (HTML) da resposta — a moldura da marca é aplicada no envio."""
    if resposta_tipo in TIPOS_MUSICA:
        return montar_resposta_musica(resposta_tipo, musica or {}, pedido, produto, nome_cliente, atrasada, vazio,
                                      categoria, ficha)
    nome = html.escape(nome_cliente)
    ola = f'<p>Olá{", " + nome if nome else ""}! Tudo bem?</p>'
    if atrasada:
        ola += '<p>Desculpe a demora para responder.</p>'
    fim = f'<p>Com carinho,<br>{html.escape(assinatura(produto))}</p>'
    nome_produto = html.escape((produto or {}).get('nome') or 'seu livro')
    num = f"#{pedido['id']:04d}" if pedido else ''
    cor = (produto or {}).get('email_cor_primaria') or '#2d6a1f'
    duvidas = f'<p>Ficou alguma dúvida? É só responder este e-mail informando o pedido <strong>{num}</strong>.</p>'

    if resposta_tipo == 'estante_pago':
        link = link_estante2(pedido)
        corpo = (f'<p>Encontrei o seu pedido <strong>{num}</strong> ({nome_produto}) e está tudo certo com ele. 💛</p>'
                 '<p>Seus livros ficam guardados na sua <strong>Estante</strong>. É só tocar no botão:</p>'
                 f'{_botao(link, "Abrir minha Estante", cor)}{_DICAS_ESTANTE}{_copiar_link(link)}{duvidas}')
    elif resposta_tipo == 'estante_nao_pago_wpp':
        link = link_estante2(pedido)
        corpo = (f'<p>Encontrei o seu pedido <strong>{num}</strong> ({nome_produto}). O seu livro está na sua '
                 '<strong>Estante</strong>:</p>'
                 f'{_botao(link, "Abrir minha Estante", cor)}'
                 '<p>Para liberar também os <strong>bônus</strong>, falta só confirmar o pagamento: faça o Pix '
                 'pela chave que enviamos no WhatsApp e mande o comprovante na mesma conversa. Se preferir, '
                 'responda este e-mail com a foto do comprovante.</p>'
                 f'{_DICAS_ESTANTE}{_copiar_link(link)}{duvidas}')
    elif resposta_tipo == 'pagina_vendas_nao_pago':
        link = link_pagina_vendas(pedido, produto)
        corpo = (f'<p>Encontrei o seu pedido <strong>{num}</strong> ({nome_produto}), mas o pagamento ainda '
                 'não foi concluído — por isso os livros ainda não aparecem na sua Estante.</p>'
                 '<p>Para finalizar (Pix ou cartão), é só tocar no botão:</p>'
                 f'{_botao(link, "Finalizar minha compra", cor)}'
                 '<p><strong>Já pagou?</strong> Responda este e-mail com a foto do comprovante que a gente '
                 'confere e libera seus livros.</p>'
                 f'{_copiar_link(link)}{duvidas}')
    elif resposta_tipo == 'chave_pix':
        corpo = (f'<p>Recebemos o seu e-mail em <strong>{html.escape(destinatario)}</strong>. Esse endereço é '
                 'a nossa <strong>chave Pix</strong>: ele serve para fazer o pagamento no aplicativo do seu '
                 'banco (opção <strong>Pix → Pagar com chave</strong>). Não precisa mandar e-mail para ele. 😊</p>'
                 '<p><strong>Já fez o pagamento?</strong> Mande o comprovante no WhatsApp onde você recebeu o '
                 'livro, ou responda este e-mail com a foto dele, que a gente confere e libera tudo.</p>'
                 f'{_PEDIR_DADOS}')
    elif resposta_tipo == 'pedir_dados':
        corpo = ('<p>Queremos te ajudar, mas ainda não encontramos o seu pedido com este e-mail.</p>'
                 f'{_PEDIR_DADOS}<p>Assim que encontrarmos, te mandamos o link para acessar seus livros.</p>')
    else:
        raise ValueError(f'Tipo de resposta sem modelo fixo: {resposta_tipo}')
    return f'{ola}{corpo}{fim}'


# ─── Música ──────────────────────────────────────────────────────────────────

def _base_musica(musica: dict, pedido: dict | None) -> str:
    """O endereço do site como nos outros e-mails da Música (musica/links.base: MUSICA_URL_PUBLICA, senão o domínio
    onde ela comprou/fez o quiz); sem domínio, o do pedido ou o de APP_BASE_URL."""
    from musica import links
    return links.base(musica.get('dominio') or _dominio(pedido))


def _link_musica(musica: dict, pedido: dict | None, ancora: str = '') -> str:
    return f"{_base_musica(musica, pedido)}{musica['caminho']}{ancora}"


def _link_quiz(musica: dict, pedido: dict | None) -> str:
    from musica import idiomas
    return f"{_base_musica(musica, pedido)}{idiomas.cfg(musica.get('idioma'))['prefixo']}/"


def _botao_pequeno(link: str, texto: str, cor: str) -> str:
    return (f'<a href="{html.escape(link)}" style="background:{cor}; color:#ffffff; text-decoration:none; '
            f'font-size:17px; font-weight:bold; padding:10px 22px; border-radius:8px; display:inline-block; '
            f'margin-top:6px;">{texto}</a>')


def _video_clipe(m: dict, origem: str) -> str:
    """O vídeo de como fazer o clipe (capa com ▶ e link curto marcado) para uma música da ficha; '' sem vídeo."""
    from urllib.parse import urlsplit
    from musica.integracao import video_clipe_atendimento
    return video_clipe_atendimento(m['musica_id'], m['link'], m.get('dominio') or urlsplit(m['link']).netloc, origem)


def _da_ficha(ficha: dict | None) -> list:
    musicas = (ficha or {}).get('musicas') or []
    if not musicas or any(not m.get('link') or m.get('link_bloqueado') for m in musicas):
        raise ValueError('Ficha sem o link de alguma música')
    return musicas


def montar_resposta_musica(resposta_tipo: str, musica: dict, pedido: dict | None, produto: dict | None,
                           nome_cliente: str, atrasada: bool = False, vazio: bool = False, categoria: str = '',
                           ficha: dict | None = None) -> str:
    """A resposta da Música no idioma dela, com os textos de musica/conteudo/<idioma>/textos.json
    ("atendimento_email") — nunca o texto dos e-books (Estante, livros, chave PIX). Os tipos da ficha
    (TIPOS_MUSICA_DA_FICHA, menos musica_fora) usam os links que a ficha já montou, das músicas do e-mail dela."""
    from musica import idiomas
    # O WhatsApp usa a música da ficha só quando foi a ficha que decidiu (o pedido vinculado é dela); com pedido de
    # outro e-mail, é o link do pedido vinculado
    da_ficha = (resposta_tipo in ('musica_clipe_fotos', 'musica_clipe_trocar', 'musica_varias')
                or (resposta_tipo == 'musica_whatsapp' and (ficha or {}).get('musicas')
                    and not (ficha or {}).get('pedido_de_outro')))
    pagas = _da_ficha(ficha) if da_ficha else []
    idioma = idiomas.valido(pagas[0]['idioma'] if pagas else musica.get('idioma'))

    def t(chave, **valores):
        return idiomas.texto(idioma, f'atendimento_email.{chave}', **valores)

    cor = (produto or {}).get('email_cor_primaria') or '#2d6a1f'
    nome = html.escape(nome_cliente or '')
    partes = [f"<p>{t('ola', nome=nome) if nome else t('ola_sem_nome')}</p>"]
    if atrasada:
        partes.append(f"<p>{t('demora')}</p>")
    if vazio:
        partes.append(f"<p>{t('em_branco')}</p>")
    para = html.escape((pagas[0]['para'] if pagas else musica.get('para')) or t('alguem'))

    if resposta_tipo in ('musica_compra', 'musica_ajuste', 'musica_previa', 'musica_fora') or (
            resposta_tipo == 'musica_whatsapp' and not pagas):
        if not musica.get('caminho'):
            raise ValueError('Música sem o caminho da compra/prévia')
    if resposta_tipo == 'musica_compra':
        link = _link_musica(musica, pedido)
        partes += [f"<p>{t('compra', para=para)}</p>", _botao(link, t('compra_botao'), cor)]
        if musica.get('clipe_animado'):   # o clipe animado esperando as fotos dela
            partes += [f"<p>{t('compra_clipe')}</p>",
                       _botao(_link_musica(musica, pedido, '#clipe'), t('compra_clipe_botao'), cor)]
        elif musica.get('video_pendente'):   # o videoclipe de fotos (o antigo)
            partes += [f"<p>{t('compra_video')}</p>", _botao(_link_musica(musica, pedido, '#video'), t('compra_video_botao'), cor)]
        elif musica.get('clipe') == _CLIPE_PRONTO:
            partes.append(f"<p>{t('compra_clipe_pronto')}</p>")
        if categoria == 'quer_comprar':
            outra = _link_quiz(musica, pedido)
            partes.append(f"<p>{t('compra_outra', link=html.escape(outra))}</p>")
    elif resposta_tipo == 'musica_ajuste':
        link = _link_musica(musica, pedido, '/ajustar')
        if musica.get('ajuste') == 'andamento':
            partes += [f"<p>{t('ajuste_continuar')}</p>", _botao(link, t('ajuste_continuar_botao'), cor)]
        else:
            partes += [f"<p>{t('ajuste')}</p>", _botao(link, t('ajuste_botao'), cor),
                       f"<p>{t('ajuste_uma_vez', prazo=html.escape(musica.get('prazo') or ''))}</p>"]
    elif resposta_tipo == 'musica_fora':
        partes.append(f"<p>{t('fora')}</p>")
        if musica.get('ajuste') in _PODE_AJUSTAR:
            link = _link_musica(musica, pedido, '/ajustar')
            partes += [f"<p>{t('fora_o_que_da', prazo=html.escape(musica.get('prazo') or ''))}</p>",
                       _botao(link, t('ajuste_botao'), cor)]
        else:
            link = _link_musica(musica, pedido)
            partes += [f"<p>{t('fora_sem_ajuste')}</p>", _botao(link, t('compra_botao'), cor)]
    elif resposta_tipo == 'musica_previa':
        link = _link_musica(musica, pedido)
        partes += [f"<p>{t('previa', para=para)}</p>", _botao(link, t('previa_botao'), cor),
                   f"<p>{t('previa_pagar')}</p>"]
    elif resposta_tipo == 'musica_quiz':
        link = _link_quiz(musica, pedido)
        partes += [f"<p>{t('quiz')}</p>", _botao(link, t('quiz_botao'), cor)]
    elif resposta_tipo == 'musica_clipe_fotos':
        link = f"{pagas[0]['link']}#clipe"
        partes += [f"<p>{t('clipe_fotos', para=para)}</p>",
                   f"<p>{idiomas.texto(idioma, 'emails.clipe_passos')}</p>",
                   _video_clipe(pagas[0], 'atend-fotos'), _botao(link, t('clipe_fotos_botao'), cor)]
    elif resposta_tipo == 'musica_clipe_trocar':
        m = pagas[0]
        link = f"{m['link']}#clipe"
        papeis = t('clipe_trocar_papeis_mim') if m.get('so_uma_foto') else t('clipe_trocar_papeis', para=para)
        partes += [f"<p>{t('clipe_trocar', para=para, prazo=html.escape(m.get('prazo_troca_clipe') or ''))}</p>",
                   f'<p>{papeis}</p>', f"<p>{t('clipe_trocar_fim')}</p>", _video_clipe(m, 'atend-trocar'),
                   _botao(link, t('clipe_trocar_botao'), cor)]
    elif resposta_tipo == 'musica_varias':
        link = None   # um link por música: sem o "copie e cole" (seria uma lista de endereços)
        partes.append(f"<p>{t('varias')}</p>")
        estados = {'esperando_fotos': 'varias_clipe_esperando', 'fazendo': 'varias_clipe_fazendo',
                   'pronto': 'varias_clipe_pronto', 'erro': 'varias_clipe_erro'}
        for m in pagas:
            linha = f"<strong>{t('varias_linha', para=html.escape(m['para'] or t('alguem')))}</strong>"
            if m.get('clipe') in estados:
                linha += f" ({t(estados[m['clipe']])})"
            botao = _botao_pequeno(m['link'], t('varias_abrir'), cor)
            partes.append(f'<p style="margin:18px 0;">{linha}<br>{botao}</p>')
    elif resposta_tipo == 'musica_whatsapp':
        link = pagas[0]['link'] if pagas else _link_musica(musica, pedido)
        partes += [f"<p>{t('whatsapp', para=para)}</p>", f"<p>{t('whatsapp_passos')}</p>",
                   _botao(link, t('compra_botao'), cor)]
    else:
        raise ValueError(f'Tipo de resposta da Música sem modelo: {resposta_tipo}')
    if link:
        partes.append(f"<p style=\"font-size:14px; color:#666;\">{t('copiar')}<br>{html.escape(link)}</p>")
    partes += [f"<p>{t('duvidas')}</p>",
               f"<p>{t('fim')}<br>{html.escape(assinatura(produto))}</p>"]
    return ''.join(partes)
