"""Link curto do sistema: /m/<codigo> → o endereço completo (docs/SMS.md "Link curto").

Nasceu para o SMS (160 caracteres não comportam o link da prévia ou do checkout), mas serve qualquer canal. Cada
acesso fica registrado (links_curtos_acessos), existente ou não, para avaliarmos com dados o risco de alguém chutar
códigos: não há bloqueio por IP porque as operadoras põem milhares de clientes atrás do mesmo IP (CGNAT).
"""
import ipaddress
import logging
import re
import secrets

from flask import Blueprint, redirect, request

logger = logging.getLogger(__name__)

# 57 símbolos (sem 0 O 1 l I, que se confundem ao ler ou digitar) × 7 posições ≈ 1,9 trilhão de códigos.
ALFABETO = 'abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'
TAMANHO = 7
# O nginx derruba (444) qualquer URL que contenha estes trechos (filtro anti-robô em infra/nginx/conf.d): o código
# nunca pode formá-los, em maiúscula ou minúscula.
_PROIBIDOS = re.compile(r'aws|dump|wp-|backup|config', re.IGNORECASE)
_CODIGO_VALIDO = re.compile(r'^[A-Za-z0-9]{4,16}$')
# Acesso nos primeiros segundos depois de o link nascer é verificador de e-mail/antivírus (o SMS nem chegou à
# operadora): não conta como clique, mesmo com cara de navegador.
CLIQUE_MINIMO_SEGUNDOS = 10

# Quem "clica" sem ser gente: pré-visualização de link (WhatsApp, iMessage = facebookexternalhit, Telegram...),
# verificadores de e-mail/antivírus e clientes HTTP. Não contam como clique (o acesso fica registrado como robô).
_ROBOS = ('bot', 'crawler', 'spider', 'preview', 'facebookexternalhit', 'whatsapp', 'curl', 'wget', 'python',
          'httpclient', 'go-http', 'okhttp', 'java/', 'headless', 'proofpoint', 'barracuda', 'mimecast', 'scanner',
          'antispam')
# O Google (app Mensagens do Android) abre todo link de SMS, de segundos a horas depois da entrega, com um Chrome de
# servidor Linux ("X11; Linux x86_64") das redes dele (dez/2026: 3401 de 5870 SMS "clicados", 279 por gente; migration
# 116). Só o UA não basta: tablet Android e o "site para computador" do Chrome mandam o mesmo — por isso, UA E rede.
_UA_SERVIDOR_GOOGLE = 'x11; linux x86_64'
# IPv4: as mesmas da migration 116 (teste confere); IPv6 só aqui (o nginx hoje só escuta IPv4).
REDES_GOOGLE = tuple(ipaddress.ip_network(r) for r in (
    '66.249.64.0/19', '66.102.0.0/20', '64.233.160.0/19', '74.125.0.0/16', '192.178.0.0/15', '209.85.128.0/17',
    '72.14.192.0/18', '216.239.32.0/19', '2001:4860::/32', '2404:6800::/32'))

bp = Blueprint('links_curtos', __name__)


def gerar_codigo() -> str:
    while True:
        codigo = ''.join(secrets.choice(ALFABETO) for _ in range(TAMANHO))
        if not _PROIBIDOS.search(codigo):
            return codigo


def _rede_google(ip: str | None) -> bool:
    try:
        endereco = ipaddress.ip_address((ip or '').strip())
    except ValueError:
        return False
    endereco = getattr(endereco, 'ipv4_mapped', None) or endereco   # ::ffff:66.249.66.1
    return any(endereco in rede for rede in REDES_GOOGLE)


def eh_robo(user_agent: str | None, metodo: str = 'GET', ip: str | None = None) -> bool:
    ua = (user_agent or '').lower()
    return (metodo != 'GET' or not ua or any(marca in ua for marca in _ROBOS)
            or (_UA_SERVIDOR_GOOGLE in ua and _rede_google(ip)))


def _ip() -> str:
    return (request.headers.get('X-Real-IP') or request.remote_addr or '')[:45]   # nginx manda X-Real-IP


def criar(url_destino: str, origem: str, ref_tipo: str | None = None, ref_id: int | None = None,
          expira_em=None, marca: str | None = None) -> dict:
    """Grava um link novo; devolve {'id', 'codigo'}. Colisão de código (quase impossível) sorteia de novo. `marca`:
    o que este link mede (ex.: o lembrete 'email-previa-1' — docs/MUSICA.md "De onde veio a compra")."""
    from database import db
    for _ in range(5):
        codigo = gerar_codigo()
        try:
            link_id = db.execute_query(
                "INSERT INTO links_curtos (codigo, url_destino, origem, ref_tipo, ref_id, expira_em, marca) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (codigo, url_destino, origem, ref_tipo, ref_id, expira_em, marca))
            return {'id': link_id, 'codigo': codigo}
        except Exception as e:
            if 'Duplicate' not in str(e):
                raise
    raise RuntimeError('Não consegui gerar um código curto único')


def endereco(dominio_base: str, codigo: str) -> str:
    """Como o link vai no texto: COM o protocolo (https:// em produção). Sem ele, nem todo celular transforma o texto
    em link clicável (teste de 14/11/2026). Domínio sem protocolo ganha https://."""
    base = (dominio_base or '').strip().rstrip('/')
    if not re.sub(r'^https?:/*', '', base).strip('/'):
        raise ValueError('link curto sem domínio')   # sairia "https:///m/..." (sms.servico já barra antes)
    if not re.match(r'^https?://', base):
        base = f'https://{base}'
    return f'{base}/m/{codigo}'


def _registrar(codigo, link, robo):
    from database import db
    ip = _ip()
    db.execute_query("INSERT INTO links_curtos_acessos (codigo_tentado, link_id, ip, user_agent, robo) "
                     "VALUES (%s, %s, %s, %s, %s)",
                     (codigo[:40], link['id'] if link else None, ip or None,
                      (request.headers.get('User-Agent') or '')[:300] or None, int(robo)))
    if link and not robo:
        db.execute_query("UPDATE links_curtos SET cliques_humanos = cliques_humanos + 1, "
                         "primeiro_clique_em = COALESCE(primeiro_clique_em, NOW()), ultimo_clique_em = NOW() "
                         "WHERE id = %s", (link['id'],))


def apagar(link_id: int) -> None:
    """Link criado para uma mensagem que não saiu (o Gmail recusou): não pode contar como envio."""
    from database import db
    db.execute_query("DELETE FROM links_curtos WHERE id = %s AND cliques_humanos = 0", (link_id,))


@bp.route('/m/<codigo>', methods=['GET', 'HEAD'])
def abrir(codigo):
    from database import db
    link = None
    try:
        if _CODIGO_VALIDO.match(codigo):
            link = db.execute_query("SELECT id, url_destino, criado_em > NOW() - INTERVAL %s SECOND AS recem_criado "
                                    "FROM links_curtos WHERE codigo = %s AND (expira_em IS NULL OR expira_em > NOW())",
                                    (CLIQUE_MINIMO_SEGUNDOS, codigo), fetch_one=True)
        robo = (eh_robo(request.headers.get('User-Agent'), request.method, _ip())
                or bool(link and link.get('recem_criado')))
        _registrar(codigo, link, robo)
    except Exception:
        logger.exception(f'[LINK CURTO] Falha ao abrir /m/{codigo[:40]}')
    # Inexistente ou expirado: a página inicial do domínio, em vez de um 404 seco.
    return redirect(link['url_destino'] if link else '/', code=302)


def limpar_acessos(dias: int = 90) -> int:
    """IP é dado pessoal: apaga os acessos com mais de `dias` (chamado pela limpeza diária)."""
    from database import db
    return db.execute_query("DELETE FROM links_curtos_acessos WHERE criado_em < NOW() - INTERVAL %s DAY", (dias,),
                            return_rowcount=True) or 0
