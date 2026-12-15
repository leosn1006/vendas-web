"""Endereços das páginas da Música (para e-mails, QR code e tarefas, que rodam sem requisição). O prefixo é o do
idioma da música (musica/idiomas.py: /musica, /mx/cancion)."""
from musica import config, idiomas


def base(dominio: str | None) -> str:
    if config.URL_PUBLICA:
        return config.URL_PUBLICA
    if not dominio:
        return ''
    # O dev (localhost) não tem https: o link do e-mail/SMS de teste não abriria.
    local = dominio.split(':')[0] in ('localhost', '127.0.0.1')
    return f"{'http' if local else 'https'}://{dominio}"


def _prefixo(musica: dict) -> str:
    """O prefixo do idioma da música (/musica, /mx/cancion)."""
    return idiomas.cfg(musica.get('idioma'))['prefixo']


def previa(musica: dict) -> str:
    """Prévia (antes de pagar): o funil da música."""
    return f"{base(musica.get('dominio'))}{_prefixo(musica)}/p/{musica['token']}"


def checkout(musica: dict) -> str:
    """Checkout da música, reabrindo o pedido com o PIX ainda válido (se houver), montado por web.links.link_checkout
    (CLAUDE.md). Vai só para a própria cliente (lembrete), então pode levar o token."""
    from web.links import link_checkout
    plano = {'slug': musica['pedido_aberto_plano'], 'padrao': False} if musica.get('pedido_aberto_plano') else None
    return base(musica.get('dominio')) + link_checkout(musica['produto_id'], plano, pedido=musica.get('pedido_aberto_id'),
                                                       musica=musica['token'])


def sem_lembretes(musica: dict) -> str:
    """Link do rodapé dos lembretes: "não quero mais receber"."""
    return f"{base(musica.get('dominio'))}{_prefixo(musica)}/p/{musica['token']}/sem-lembretes"


def presente(musica: dict) -> str:
    """Página do presente (QR code e e-mail para quem recebe): só a música, sem dados de quem comprou."""
    return f"{base(musica.get('dominio'))}{_prefixo(musica)}/m/{musica['token']}"


def compra(guid: str, dominio: str | None, idioma: str | None = None) -> str:
    """Área de quem comprou (pelo guid do pedido pago): fotos do videoclipe, QR, entrega por e-mail. O prefixo é o do
    idioma da música (a página responde por qualquer prefixo, mas o link sai no idioma dela)."""
    return f"{base(dominio)}{_prefixo({'idioma': idioma})}/compra/{guid}"


def outra_musica(dominio: str | None, idioma: str | None, origem: str) -> str:
    """O convite para fazer outra música (docs/MUSICA.md "Recompra e indicação"): a landing do idioma com ?origem=,
    sem nenhum parâmetro de anúncio (o GCLID da compra antiga não viaja)."""
    return f"{base(dominio)}{_prefixo({'idioma': idioma})}/?origem={origem}"


def webhook(nome_gerador: str) -> str | None:
    return f'{config.URL_PUBLICA}/musica/webhook/{nome_gerador}' if config.URL_PUBLICA else None
