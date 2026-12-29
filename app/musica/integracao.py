"""O que o resto do sistema (checkout, tasks, e-mail de entrega, Estante 2) usa da Música.
Fachada fina sobre os casos de uso: quem está fora do módulo não conhece portas nem adaptadores."""

import re

from musica import casos_de_uso
from musica.casos_de_uso import Recusa
from musica.dominio import regras
from musica.dominio.recursos import plano_vende_musica
from musica.fabrica import servicos

__all__ = ['Recusa', 'plano_vende_musica', 'conferir_para_checkout', 'vincular_ao_pedido', 'liberar_do_pedido',
           'musica_do_pedido_pago', 'email_de_entrega', 'presente_devolvido', 'token_do_pedido', 'dados_para_checkout',
           'webhook_whatsapp', 'produto_vende_musica', 'produto_da_musica', 'contexto_atendimento',
           'ficha_atendimento', 'ficha_em_texto']


def conferir_para_checkout(token: str, produto_id: int, plano: dict | None = None) -> None:
    """Recusa (com a mensagem para a tela) se a música do link não pode ser comprada neste produto. O nosso
    checkout (/pay, em reais) só vende música do Brasil: a de outro idioma é vendida pela Hotmart (um link montado à
    mão não pode cobrar em reais quem está no México). Plano complemento (o clipe comprado depois): a música tem de
    estar comprada e sem clipe."""
    from musica.dominio.recursos import plano_vende_complemento
    if plano_vende_complemento(plano):
        musica = casos_de_uso.musica_para_complemento(servicos(), token, produto_id)
    else:
        musica = casos_de_uso.musica_para_checkout(servicos(), token, produto_id)
    from musica import idiomas
    if idiomas.valido(musica.get('idioma')) != idiomas.IDIOMA_PADRAO:
        raise Recusa('Esta música não é vendida neste checkout. Volte para a página da prévia.')


def caminho_da_previa(token: str) -> str:
    """/<prefixo do idioma da música>/p/<token> (Brasil: /musica/p/...; México: /mx/cancion/p/...)."""
    from musica import idiomas
    try:
        musica = servicos().repositorio.por_token(token)
    except Exception:   # é o caminho de erro do checkout: nunca vira 500 (cai no do Brasil, como antes)
        musica = None
    return f"{idiomas.cfg((musica or {}).get('idioma'))['prefixo']}/p/{token}"


def vincular_ao_pedido(token: str, pedido_id: int, produto_id: int, whatsapp: str | None = None, ddi: str = '55',
                       plano: dict | None = None) -> None:
    from musica.dominio.recursos import plano_vende_complemento
    if plano_vende_complemento(plano):
        casos_de_uso.vincular_complemento(servicos(), token, pedido_id, produto_id)
        return
    casos_de_uso.vincular_ao_pedido(servicos(), token, pedido_id, produto_id, whatsapp, ddi)


def liberar_do_pedido(pedido_id: int) -> bool:
    return casos_de_uso.liberar_do_pedido(servicos(), pedido_id)


def musica_do_pedido_pago(pedido: dict, exigir_liberada: bool = True) -> dict | None:
    """Para o e-mail de entrega e a Estante 2: {titulo, para, caminho} da música liberada por este pedido
    (caminho relativo da área da compra; quem chama põe o endereço do site na frente, se precisar).
    `exigir_liberada=False` (e-mail de entrega, que só sai uma vez): devolve a música do pedido mesmo que a
    liberação ainda não tenha rodado — a área da compra libera na hora ou mostra "sendo liberada"."""
    s = servicos()
    musica = s.repositorio.do_pedido(pedido['id'])
    if not musica or (exigir_liberada and not musica['liberada_em']):
        return None
    from musica import idiomas
    from musica.dominio.regras import para_quem
    idioma = idiomas.valido(musica.get('idioma'))
    if idioma == idiomas.IDIOMA_PADRAO:
        from musica.dominio.recursos import ANIMACAO, MUSICA
        recursos = s.repositorio.recursos_do_pedido(pedido['id'])
        return {'titulo': musica['titulo'] or 'Sua música', 'para': para_quem(musica['respostas']),
                'caminho': f"/musica/compra/{pedido['guid']}", 'idioma': idioma,
                # pedido do botão "transformar em clipe": o e-mail de entrega fala do clipe, não da música
                'so_clipe': ANIMACAO in recursos and MUSICA not in recursos}
    # Fora do Brasil: o caminho no prefixo do idioma e os textos dele (o e-mail de entrega é o de email_de_entrega)
    return {'titulo': musica['titulo'] or idiomas.texto(idioma, 'emails.sua_musica'),
            'para': para_quem(musica['respostas'], idiomas.texto(idioma, 'geral.sem_nome')),
            'caminho': f"{idiomas.cfg(idioma)['prefixo']}/compra/{pedido['guid']}", 'idioma': idioma}


def bloco_video_da_entrega(pedido_id: int, link_compra: str, idioma: str | None = None) -> str:
    """Para o e-mail de entrega: o bloco "seu videoclipe: falta você escolher as fotos" (com o botão para o vídeo da
    área da compra), se o pedido tem o videoclipe — ou o do clipe animado, se tem o clipe; '' se nenhum. Falha aqui
    nunca derruba a entrega."""
    try:
        from musica import mensagens
        from musica.dominio.recursos import ANIMACAO, VIDEOCLIPE
        s = servicos()
        recursos = s.repositorio.recursos_do_pedido(pedido_id)
        if ANIMACAO in recursos:
            musica = s.repositorio.do_pedido(pedido_id)
            if musica and musica.get('clipe_status') in ('pronto', 'fazendo'):
                return ''   # reenvio do e-mail depois de ela já ter feito o clipe
            video = None
            if musica:
                from urllib.parse import urlsplit
                video = casos_de_uso.link_do_video_clipe(s, musica, link_compra, urlsplit(link_compra).netloc,
                                                         'entrega')
            return mensagens.bloco_clipe_entrega(f'{link_compra}#clipe', idioma, video=video)
        if VIDEOCLIPE not in recursos:
            return ''
        musica = s.repositorio.do_pedido(pedido_id)
        if musica and musica.get('video_status') in ('pronto', 'fazendo'):
            return ''   # reenvio do e-mail depois de ela já ter feito o vídeo
        return mensagens.bloco_video_entrega(f'{link_compra}#video', s.video.max_fotos, idioma)
    except Exception:
        import logging
        logging.getLogger(__name__).exception(f'[MUSICA] Bloco do vídeo do e-mail de entrega #{pedido_id} falhou')
        return ''


def bloco_outra_musica_da_entrega(pedido_id: int, idioma: str | None = None, margem: str = '28px 0 0') -> str:
    """Para o e-mail de entrega: o P.S. "faça uma para outra pessoa" (docs/MUSICA.md "Recompra e indicação"), com o
    link marcado `email-entrega`; '' sem música. Falha aqui nunca derruba a entrega."""
    try:
        from musica import mensagens
        s = servicos()
        musica = s.repositorio.do_pedido(pedido_id)
        if not musica:
            return ''
        pedido = s.repositorio.pedido_pago(pedido_id) or {}
        link = casos_de_uso.link_outra_musica(s, musica, 'email-entrega', pedido.get('dns_origem'))['endereco']
        return mensagens.outra_musica(link, idioma or musica.get('idioma'), margem)
    except Exception:
        import logging
        logging.getLogger(__name__).exception(f'[MUSICA] Convite do e-mail de entrega #{pedido_id} falhou')
        return ''


def email_de_entrega(pedido: dict, musica: dict, link: str, pedido_num: str, nome_remetente: str, cor_primaria: str,
                     cor_secundaria: str) -> tuple[str, str]:
    """O e-mail de entrega de uma música de FORA do Brasil (assunto, HTML completo), no idioma dela, com a moldura
    do produto. `musica` = o de musica_do_pedido_pago. O do Brasil continua o do sistema (entrega_pedido_email)."""
    import html
    from fluxos._email_gmail import wrapper_html
    from musica import idiomas, mensagens
    idioma = musica['idioma']
    nome = (pedido.get('contact_name') or '').split()[0] if (pedido.get('contact_name') or '').strip() else ''
    assunto, corpo = mensagens.entrega(nome, musica['titulo'], musica['para'], link, pedido_num, idioma,
                                       bloco_video=bloco_video_da_entrega(pedido['id'], link, idioma) if pedido.get('id') else '')
    if pedido.get('id'):
        corpo += bloco_outra_musica_da_entrega(pedido['id'], idioma)
    pagina = wrapper_html(titulo_header=html.escape(nome_remetente), corpo_interno_html=corpo,
                          nome_remetente=nome_remetente, cor_primaria=cor_primaria, cor_secundaria=cor_secundaria,
                          rodape=idiomas.texto(idioma, 'email.rodape', marca=html.escape(nome_remetente)),
                          lang=idiomas.cfg(idioma)['html_lang'])
    return assunto, pagina


def presente_devolvido(thread_id: str, recusados: list[str]) -> bool:
    """Para a leitura da caixa do admin@: uma devolução (mailer-daemon) que é de um presente da Música.
    `recusados` = endereços que a devolução diz que recusaram (vazio se ela não disser)."""
    return casos_de_uso.presente_devolvido(servicos(), thread_id, recusados)


def token_do_pedido(pedido_id: int) -> str | None:
    """A música já gravada neste pedido. Só para contextos em que o pedido é comprovadamente da cliente (cookie do
    próprio navegador, e-mail enviado a ela): o token dá acesso à música — nunca a partir de um id vindo da requisição."""
    musica = servicos().repositorio.do_pedido(pedido_id)
    return musica['token'] if musica else None


def checkout_aberto(token: str) -> None:
    """O checkout desta música abriu: conta para os lembretes (etapa checkout)."""
    casos_de_uso.checkout_aberto(servicos(), token)


def dados_para_checkout(token: str) -> dict:
    """O e-mail e o WhatsApp do quiz, para o checkout já abrir preenchido (quem tem o token é quem fez o quiz;
    o JS do checkout tira o 55 e põe a máscara). O nome não: o quiz pede só o primeiro nome, e o checkout precisa
    do nome completo de quem paga."""
    musica = servicos().repositorio.por_token(token)
    return {'email': musica['email'] or '', 'whatsapp': regras.celular_br(musica.get('whatsapp'))} if musica else {}


def dados_do_comprador(codigo: str, token: str) -> dict:
    """Clipe comprado depois (plano complemento): nome, e-mail e WhatsApp de quem comprou a música, só com o `compra=`
    que o botão da área da compra assina (casos_de_uso.comprador_para_checkout). {} = checkout em branco."""
    return casos_de_uso.comprador_para_checkout(servicos(), codigo, token)


def webhook_whatsapp(valor: dict) -> None:
    """Para o orquestrador: o `value` de um webhook da Meta vindo do número só de avisos da Música (status de
    entrega, toque no botão, mensagens — que são ignoradas)."""
    casos_de_uso.webhook_whatsapp(servicos(), valor)


# ─── Atendimento por e-mail (fluxos/fluxo_email_conversas; docs/ATENDIMENTO_EMAIL.md "Música") ──────────────────────

DIAS_PREVIA_ATENDIMENTO = 30   # prévia mais antiga que isto: a resposta manda o quiz (a prévia pode ter sido apagada)
COMPRA, PREVIA, PRESENTE, PEDIDO = 'compra', 'previa', 'presente', 'pedido'


def produto_vende_musica(produto_id) -> bool:
    return bool(produto_id) and servicos().repositorio.produto_vende_musica(produto_id)


def produto_da_musica(idioma: str) -> dict | None:
    """O produto que vende a Música no idioma (o mesmo das páginas)."""
    return servicos().repositorio.produto_musica(idioma)


def contexto_atendimento(remetente_email: str, pedido: dict | None = None, metodo_vinculo: str | None = None,
                         thread_id: str = '', produto_do_alias: int | None = None,
                         destinatarios: list | tuple = ()) -> dict | None:
    """O e-mail que chegou na caixa é da Música? None = não (segue o atendimento dos e-books). Senão:
    {situacao: compra | previa | presente | pedido | None, produto_id, idioma, confere, caminho, dominio, para, ajuste,
     prazo, video_pendente (o clipe animado esperando as fotos, ou o videoclipe antigo), clipe_animado (é o clipe
     animado), clipe (CLIPE_*), link_bloqueado (o guid cai na regra 444 do nginx)}. `pedido`: pedido da Música sem música/prévia para mostrar (uma pessoa olha). `confere`: o
    pedido/prévia é desta pessoa sem dúvida (o e-mail do pedido/prévia é o do remetente) — só assim a resposta com o link dela pode sair sozinha. `caminho` é relativo ao site; `dominio`
    só quando é o da prévia (onde ela fez o quiz). `produto_do_alias`: o produto da Música para onde ela escreveu
    (musica@), quando a chave é da Música; None se escreveu para outro endereço. `destinatarios`: para onde ela
    escreveu — a prévia achada pelo e-mail dela só conta se escreveu para o endereço de onde saem os e-mails daquela
    música (musica@ no Brasil; o México, sem remetente próprio, sai do EMAIL_FROM). Senão pode ser cliente de e-book
    que um dia fez uma prévia."""
    s = servicos()
    repo = s.repositorio
    remetente = regras.chave_email(remetente_email)

    presente = repo.do_presente_thread(thread_id) if thread_id else None
    if presente:   # quem recebeu o presente: nunca é a compradora (sem link dela, nunca sai sozinho)
        return _contexto(PRESENTE, presente['produto_id'], presente.get('idioma'), confere=False)

    if pedido and repo.produto_vende_musica(pedido['produto_id']):
        musica = repo.do_pedido(pedido['id'])
        # Só o e-mail do pedido igual ao de quem escreveu: a conversa pode ter sido ligada ao pedido por um e-mail
        # escrito no corpo (de outra pessoa), então "thread" sozinho não basta para o link dela sair sozinho
        confere = bool(remetente) and regras.chave_email(pedido.get('email')) == remetente
        if pedido['estado_id'] == 1000 and musica:
            return _contexto_compra(s, pedido, musica, confere)
        if musica and musica['status'] == 'previa_pronta' and not musica['liberada_em']:
            return _contexto_previa(musica, confere)   # pedido não pago (checkout aberto): volta para a prévia
        # Pedido da Música sem a música ou sem a prévia (ex.: pago na Hotmart sem musica_pedidos): uma pessoa olha
        return _contexto(PEDIDO, pedido['produto_id'], (musica or {}).get('idioma'), confere=False)
    if pedido and metodo_vinculo == 'thread':
        return None   # resposta a um e-mail de e-book: é dos e-books
    if pedido and not produto_do_alias:
        return None   # pedido de e-book achado e ela não escreveu para a Música

    previa = repo.previa_recente_do_email(remetente, DIAS_PREVIA_ATENDIMENTO) if remetente else None
    if previa and _escreveu_para_a_musica(repo, previa['produto_id'], produto_do_alias, destinatarios):
        return _contexto_previa(previa, confere=True)   # achada pelo e-mail de quem escreveu, no endereço da Música
    if produto_do_alias:
        produto = repo.remetente_do_produto(produto_do_alias) or {}
        return _contexto(None, produto_do_alias, produto.get('idioma'), confere=False)
    return None


def _escreveu_para_a_musica(repo, produto_id, produto_do_alias, destinatarios) -> bool:
    if produto_do_alias:
        return True
    import os
    produto = repo.remetente_do_produto(produto_id) or {}
    endereco = regras.chave_email(produto.get('email_remetente') or os.getenv('EMAIL_FROM', ''))
    return bool(endereco) and endereco in {regras.chave_email(d) for d in destinatarios or ()}


def _contexto(situacao, produto_id, idioma, confere, **extra) -> dict:
    from musica import idiomas
    return {'situacao': situacao, 'produto_id': produto_id, 'idioma': idiomas.valido(idioma) if idioma else None,
            'confere': confere, 'caminho': None, 'dominio': None, 'para': None, 'ajuste': None, 'prazo': None,
            'video_pendente': False, 'clipe_animado': False, 'clipe': None, 'link_bloqueado': False, **extra}


def _contexto_compra(s, pedido, musica, confere) -> dict:
    from musica import idiomas
    from musica.dominio.recursos import VIDEOCLIPE
    info = (musica_do_pedido_pago({'id': pedido['id'], 'guid': pedido['guid']}, exigir_liberada=False) or {}
            if pedido.get('guid') else {})   # sem guid não há link da área da compra: a resposta vai para uma pessoa
    idioma = idiomas.valido(musica.get('idioma'))
    ajuste = prazo = None
    if musica.get('liberada_em'):
        ajuste, _ = casos_de_uso.situacao_do_ajuste(s, musica)
        quando = regras.para_fuso(casos_de_uso.prazo_do_ajuste(musica), idiomas.cfg(idiomas.IDIOMA_PADRAO)['fuso'],
                                  idiomas.cfg(idioma)['fuso'])
        prazo = quando.strftime('%d/%m')
    # Os itens da música (não só os deste pedido): o clipe comprado depois vem em outro pedido
    recursos = s.repositorio.recursos_da_musica(musica)
    clipe = _estado_do_clipe(musica, recursos)
    video_pendente = clipe == CLIPE_ESPERANDO or (VIDEOCLIPE in recursos
                                                  and musica.get('video_status') not in ('pronto', 'fazendo'))
    return _contexto(COMPRA, pedido['produto_id'], idioma, confere, caminho=info.get('caminho'),
                     dominio=pedido.get('dns_origem') or musica.get('dominio'),   # como os outros links da compra
                     para=info.get('para'), ajuste=ajuste, prazo=prazo, video_pendente=video_pendente,
                     clipe_animado=clipe == CLIPE_ESPERANDO, clipe=clipe,
                     link_bloqueado=bool(_GUID_BLOQUEADO.search(pedido.get('guid') or '')))


def _contexto_previa(musica, confere) -> dict:
    from musica.dominio.regras import para_quem
    from musica import idiomas
    idioma = idiomas.valido(musica.get('idioma'))
    return _contexto(PREVIA, musica['produto_id'], idioma, confere,
                     caminho=f"{idiomas.cfg(idioma)['prefixo']}/p/{musica['token']}", dominio=musica.get('dominio'),
                     para=para_quem(musica['respostas'], idiomas.texto(idioma, 'geral.sem_nome')))


# ─── Ficha da cliente (atendimento por e-mail: a triagem, a decisão e a tela do admin) ─────────────────────────────
# Só com os dados de QUEM ESCREVEU (achados pelo e-mail dela): nunca e-mail, telefone ou CPF de ninguém. A versão em
# texto vai para a IA da triagem; a completa (com os links) para a decisão e para a tela do admin.

CLIPE_NAO_COMPROU, CLIPE_ESPERANDO, CLIPE_FAZENDO, CLIPE_PRONTO, CLIPE_ERRO = (
    'nao_comprou', 'esperando_fotos', 'fazendo', 'pronto', 'erro')
TROCA_LIVRE, TROCA_USADA, TROCA_PRAZO = 'livre', 'usada', 'prazo'
LIMITE_MUSICAS_FICHA = 10
DIAS_PIX_FICHA = 7
# A regra anti-robô do nginx derruba (444) o link cujo guid tem um destes trechos (infra/nginx/conf.d/default.conf):
# a ficha avisa "o link pode estar bloqueado" até a correção do nginx
_GUID_BLOQUEADO = re.compile(r'aws|wp-|backup|dump|config\.|credentials', re.IGNORECASE)


def _estado_do_clipe(musica, recursos) -> str:
    from musica.dominio.recursos import ANIMACAO
    if ANIMACAO not in recursos:
        return CLIPE_NAO_COMPROU
    return {None: CLIPE_ESPERANDO, 'fazendo': CLIPE_FAZENDO, 'pronto': CLIPE_PRONTO, 'erro': CLIPE_ERRO}.get(
        musica.get('clipe_status'), CLIPE_ERRO)


def _troca_do_clipe(musica) -> str | None:
    if musica.get('clipe_status') != 'pronto':
        return None
    if casos_de_uso.pode_trocar_fotos_clipe(musica):
        return TROCA_LIVRE
    return TROCA_USADA if musica.get('clipe_fotos_trocadas') else TROCA_PRAZO


def _estado_do_video(musica, recursos) -> str:
    """O videoclipe de fotos (legado, fora da vitrine): quem comprou antes do clipe animado."""
    from musica.dominio.recursos import VIDEOCLIPE
    if VIDEOCLIPE not in recursos:
        return CLIPE_NAO_COMPROU
    return {None: CLIPE_ESPERANDO, 'fazendo': CLIPE_FAZENDO, 'pronto': CLIPE_PRONTO, 'erro': CLIPE_ERRO}.get(
        musica.get('video_status'), CLIPE_ERRO)


def _base_do_site(dominio) -> str:
    """O endereço do site como nos outros e-mails da Música; sem domínio, o de APP_BASE_URL."""
    import os
    from musica import links
    return links.base(dominio) or (os.getenv('APP_BASE_URL') or '').rstrip('/')


def _fuso(data, idioma):
    from musica import idiomas
    return regras.para_fuso(data, idiomas.cfg(idiomas.IDIOMA_PADRAO)['fuso'], idiomas.cfg(idioma)['fuso'])


def _musica_da_ficha(s, musica) -> dict:
    from musica import idiomas
    idioma = idiomas.valido(musica.get('idioma'))
    recursos = s.repositorio.recursos_da_musica(musica)
    guid = musica.get('pedido_guid') or ''
    caminho = f"{idiomas.cfg(idioma)['prefixo']}/compra/{guid}" if guid else None
    base = _base_do_site(musica.get('pedido_dns') or musica.get('dominio'))
    ajuste, _ = casos_de_uso.situacao_do_ajuste(s, musica)
    prazo_troca = casos_de_uso.prazo_troca_clipe(musica)
    clipe = _estado_do_clipe(musica, recursos)
    return {
        'musica_id': musica['id'], 'pedido_id': musica.get('pedido_id'), 'idioma': idioma,
        'para': regras.para_quem(musica['respostas'], idiomas.texto(idioma, 'geral.sem_nome')),
        'titulo': musica.get('titulo') or '', 'liberada_em': musica.get('liberada_em'),
        'caminho': caminho, 'dominio': musica.get('pedido_dns') or musica.get('dominio'),
        'link': f'{base}{caminho}' if caminho and base else None,
        'link_bloqueado': bool(_GUID_BLOQUEADO.search(guid)),
        'ajuste': ajuste, 'prazo_ajuste': _fuso(casos_de_uso.prazo_do_ajuste(musica), idioma).strftime('%d/%m'),
        'clipe': clipe, 'troca_clipe': _troca_do_clipe(musica),
        'prazo_troca_clipe': _fuso(prazo_troca, idioma).strftime('%d/%m') if prazo_troca else None,
        'fotos_clipe': casos_de_uso.fotos_guardadas_clipe(s, musica) if clipe == CLIPE_ESPERANDO else 0,
        'so_uma_foto': len(casos_de_uso.papeis_do_clipe(musica)) == 1,   # "Para mim": só a foto dela
        'video': _estado_do_video(musica, recursos),
    }


def video_clipe_atendimento(musica_id: int, link_compra: str, dominio: str | None, origem: str) -> str:
    """Para as respostas do atendimento sobre as fotos do clipe (fluxos/email_respostas.py): a capa com ▶ do vídeo de
    como fazer, com o link curto marcado `video-como-clipe-<origem>`. '' se o idioma não tem o vídeo; uma falha aqui
    nunca derruba a resposta. O link nasce quando a resposta é montada (a que for descartada fica sem clique)."""
    try:
        s = servicos()
        musica = s.repositorio.por_id(musica_id)
        if not musica:
            return ''
        from musica import mensagens
        video = casos_de_uso.link_do_video_clipe(s, musica, link_compra, dominio, origem)
        return mensagens.video_clipe(video, musica.get('idioma'))
    except Exception:
        import logging
        logging.getLogger(__name__).exception(f'[MUSICA] Vídeo do clipe na resposta do atendimento #{musica_id} falhou')
        return ''


def ficha_atendimento(remetente_email: str, pedido: dict | None = None, metodo_vinculo: str | None = None) -> dict:
    """A situação inteira de quem escreveu, só com o que é dela (achado pelo e-mail de quem escreveu):
    {musicas: [as pagas, a mais recente primeiro, com o link da área da compra, o ajuste e o clipe], previa: a prévia
    recente não paga (ou None), aguardando_pix: [pedidos esperando o Pix], pedido_de_outro: o pedido vinculado ao
    atendimento quando ele NÃO é do e-mail de quem escreveu (vínculo por nome, por e-mail escrito no corpo…: uma
    pessoa confere; nunca entra nas músicas nem dá link)}. `vazia` = nada da Música para este e-mail."""
    from musica import idiomas
    s = servicos()
    repo = s.repositorio
    email = regras.chave_email(remetente_email)
    pagas = repo.musicas_pagas_do_email(email, LIMITE_MUSICAS_FICHA) if email else []
    musicas = [_musica_da_ficha(s, m) for m in pagas]
    previa = repo.previa_recente_do_email(email, DIAS_PREVIA_ATENDIMENTO) if email else None
    if previa:
        idioma = idiomas.valido(previa.get('idioma'))
        caminho = f"{idiomas.cfg(idioma)['prefixo']}/p/{previa['token']}"
        base = _base_do_site(previa.get('dominio'))
        previa = {'para': regras.para_quem(previa['respostas'], idiomas.texto(idioma, 'geral.sem_nome')),
                  'criado_em': previa.get('criado_em'), 'link': f'{base}{caminho}' if base else None}
    pix = [{'pedido_id': p['id'], 'data_pedido': p.get('data_pedido'),
            'para': regras.para_quem(p.get('respostas'),
                                     idiomas.texto(idiomas.valido(p.get('idioma')), 'geral.sem_nome'))}
           for p in (repo.pedidos_aguardando_pix_do_email(email, DIAS_PIX_FICHA) if email else [])]
    pedido_de_outro = None
    if (pedido and regras.chave_email(pedido.get('email')) != email
            and repo.produto_vende_musica(pedido.get('produto_id'))):   # pedido de e-book não é assunto da ficha
        da_lista = repo.do_pedido(pedido['id'])
        if not (da_lista and da_lista['id'] in {m['musica_id'] for m in musicas}):   # quiz dela, pago por outro e-mail
            pedido_de_outro = {'pedido_id': pedido['id'], 'metodo': metodo_vinculo,
                               'pago': pedido.get('estado_id') == 1000}
    return {'musicas': musicas, 'previa': previa, 'aguardando_pix': pix, 'pedido_de_outro': pedido_de_outro,
            'vazia': not (musicas or previa or pix or pedido_de_outro)}


TEXTO_AJUSTE = {casos_de_uso.PODE: 'pode ajustar (grátis, uma vez) até {prazo}',
                 casos_de_uso.ANDAMENTO: 'começou o ajuste e não terminou',
                 casos_de_uso.EQUIPE: 'a equipe está refazendo', casos_de_uso.USADO: 'já usou o ajuste',
                 casos_de_uso.PRAZO: 'o prazo do ajuste acabou'}
TEXTO_CLIPE = {CLIPE_NAO_COMPROU: 'não comprou', CLIPE_ESPERANDO: 'comprou e está esperando as fotos dela',
                CLIPE_FAZENDO: 'sendo feito agora', CLIPE_PRONTO: 'pronto', CLIPE_ERRO: 'deu erro'}
TEXTO_TROCA = {TROCA_LIVRE: 'pode trocar as fotos uma vez até {prazo}', TROCA_USADA: 'a troca de fotos já foi usada',
                TROCA_PRAZO: 'o prazo da troca de fotos acabou'}


def _nome(texto) -> str:
    """Um nome que ela escreveu no quiz, para a IA: curto, numa linha e entre aspas (é texto dela, não do sistema)."""
    limpo = ' '.join(str(texto or '').replace('"', "'").split())
    return f'"{limpo[:40]}"'


def _quando(data) -> str:
    return data.strftime('%d/%m') if data else '?'


def ficha_em_texto(ficha: dict | None) -> str:
    """A ficha em poucas linhas para a IA da triagem, cada item com o estado de pagamento escrito por extenso (PAGA /
    NÃO PAGA) e a data, para ela ligar "paguei e não chegou" ao pedido certo. Sem links, sem e-mail, sem números de
    pedido."""
    if not ficha:
        return ''
    musicas = ficha.get('musicas') or []
    pix = ficha.get('aguardando_pix') or []
    previa = ficha.get('previa')
    resumo = [f'{len(musicas)} música(s) PAGA(S)' if musicas else 'nenhuma música paga']
    if pix:
        resumo.append(f'{len(pix)} pedido(s) NÃO PAGO(S), esperando o Pix')
    if previa:
        resumo.append('1 prévia NÃO PAGA (ouviu o trecho e não comprou)')
    linhas = ['Resumo deste e-mail: ' + '; '.join(resumo) + '.']
    for n, m in enumerate(musicas, 1):
        partes = [f"{n}) PAGA em {_quando(m.get('liberada_em'))}, para {_nome(m['para'])}",
                  'ajuste: ' + TEXTO_AJUSTE.get(m['ajuste'], m['ajuste'] or '-').format(prazo=m['prazo_ajuste'])]
        clipe = 'clipe animado: ' + TEXTO_CLIPE[m['clipe']]
        if m['troca_clipe']:
            clipe += ', ' + TEXTO_TROCA[m['troca_clipe']].format(prazo=m['prazo_troca_clipe'])
        partes.append(clipe)
        if m['video'] != CLIPE_NAO_COMPROU:
            partes.append('videoclipe de fotos: ' + TEXTO_CLIPE[m['video']])
        linhas.append('; '.join(partes))
    for p in pix:
        linhas.append(f"- NÃO PAGO: pedido de {_quando(p.get('data_pedido'))} esperando o Pix (o pagamento ainda não "
                      f"foi confirmado), música para {_nome(p['para'])}")
    if previa:
        linhas.append(f"- NÃO PAGA: prévia de {_quando(previa.get('criado_em'))}, para {_nome(previa['para'])} "
                      "(sem pedido pago)")
    outro = ficha.get('pedido_de_outro')
    if outro:
        por = f"por {outro['metodo']} " if outro.get('metodo') else ''
        linhas.append(f"- Compra ligada a esta conversa {por}com OUTRO e-mail: "
                      f"{'PAGA' if outro.get('pago') else 'NÃO PAGA'} (pode ser dela)")
    return '\n'.join(linhas)
