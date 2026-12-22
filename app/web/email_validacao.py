"""
Validação forte de e-mail para o checkout web — bloqueia formatos malformados e
domínios que são claramente uma versão "quebrada" de um domínio comum (ex:
gmail.comm, hotmail.comn, gmail.compraiagrande — casos reais de bounce por
digitação identificados na análise dos e-mails de entrega que não chegaram).

O lado do navegador é static/js/email-validacao.js (o mesmo arquivo para todas as telas com e-mail); o teste
tests/web/test_email_validacao_js.py confere que a lista de domínios é a mesma nos dois.

Usado por web/checkout.py (gerar_pix, gerar_cartao) como segunda barreira,
independente da validação do JS (defesa contra bypass client-side), e por
scripts/auditar_emails_invalidos.py para varrer pedidos existentes.

Também confirma via DNS (MX, com fallback pra A) que o domínio existe de fato —
pega domínios inventados/digitados errado que não são parecidos com nenhum dos
provedores da lista (ex: "lneditor.com.br.cc", que não bate com nada acima mas
não tem NENHUM registro DNS — bounce garantido). Isso só roda no servidor (o
JS do checkout não tem como consultar DNS do navegador), então só aparece pro
cliente depois que ele clica em "Finalizar compra", não em tempo real.
"""
import logging
import re

import dns.resolver

logger = logging.getLogger(__name__)

_resolver = dns.resolver.Resolver()
# timeout = tempo máx. por tentativa; lifetime = orçamento total da chamada resolve() (com
# retries). Mantidos baixos de propósito: essa consulta roda dentro da requisição HTTP do
# checkout, num app com poucos workers síncronos (ver Dockerfile) que também atende o webhook
# do WhatsApp — um valor alto aqui vira uma forma fácil de travar o pool inteiro (bastam
# algumas requisições simultâneas pra domínios com DNS que não responde). Pior caso agora:
# ~1.5s (MX) + ~1.5s (fallback A) = 3s por requisição, não 6s.
_resolver.timeout = 1.0
_resolver.lifetime = 1.5

DOMINIOS_COMUNS = [
    'gmail.com', 'hotmail.com', 'outlook.com', 'hotmail.com.br', 'outlook.com.br',
    'yahoo.com.br', 'yahoo.com', 'icloud.com', 'bol.com.br', 'uol.com.br',
    'terra.com.br', 'ig.com.br', 'live.com', 'msn.com', 'oi.com.br',
    'globo.com', 'globo.com.br',
    # México: sem eles, "yahoo.com.mx" seria barrado por "começar com" yahoo.com
    'yahoo.com.mx', 'live.com.mx', 'hotmail.es', 'prodigy.net.mx',
]

# Provedores que têm versão por país (hotmail.com.ar, outlook.com.mx, yahoo.com.ar...): "<provedor>.<país>" não é
# sobra de digitação — só com os PAISES abaixo (um ".bt" ou ".vr" é erro do ".br" e continua barrado). O Gmail não
# tem — "gmail.com.br" continua barrado (voltou 6 vezes em 60 dias).
PROVEDORES_COM_PAIS = ['hotmail.com', 'outlook.com', 'yahoo.com', 'live.com', 'msn.com']
PAISES = ['ar', 'mx', 'co', 'cl', 'pe', 've', 'uy', 'py', 'ec', 'bo', 'pt', 'es']
# Aceitos, mas nunca sugeridos ("hotmail.cs" é erro de hotmail.com, não de hotmail.es).
SEM_DICA = ['hotmail.es']

_REGEX_ESTRUTURAL = re.compile(
    r'^[a-zA-Z0-9._%+-]+@(?:[a-zA-Z0-9_](?:[a-zA-Z0-9_-]{0,61}[a-zA-Z0-9_])?\.)+[a-zA-Z]{2,24}$'
)


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    anterior = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        atual = [i] + [0] * len(b)
        for j, cb in enumerate(b, start=1):
            custo = 0 if ca == cb else 1
            atual[j] = min(anterior[j] + 1, atual[j - 1] + 1, anterior[j - 1] + custo)
        anterior = atual
    return anterior[-1]


_CACHE_DNS: dict = {}   # domínio → (resultado, quando): só True/False confirmados, por 1 h (None não guarda)


def _dominio_existe(dominio: str):
    """Com cache de 1 h por processo: o quiz da Música e o checkout consultam o mesmo domínio muitas vezes, e cada
    consulta segura o worker por até ~3 s."""
    import time
    guardado = _CACHE_DNS.get(dominio)
    if guardado and time.time() - guardado[1] < 3600:
        return guardado[0]
    resultado = _consultar_dns(dominio)
    if resultado is not None:
        if len(_CACHE_DNS) > 5000:
            _CACHE_DNS.clear()
        _CACHE_DNS[dominio] = (resultado, time.time())
    return resultado


def _consultar_dns(dominio: str):
    """
    Confirma via DNS (MX, com fallback pra A) se o domínio tem como receber e-mail.

    Retorna True (existe), False (confirmado que NÃO existe — NXDOMAIN, ou existe
    mas não tem nem MX nem A) ou None (não deu pra confirmar — timeout/falha de
    rede/servidor DNS instável). None é tratado como "válido" por quem chama:
    não bloqueamos uma compra real por uma instabilidade de DNS do nosso lado.
    """
    try:
        _resolver.resolve(dominio, 'MX')
        return True
    except dns.resolver.NXDOMAIN:
        return False
    except dns.resolver.NoAnswer:
        pass  # domínio existe (tem SOA) mas sem MX — tenta A antes de decidir
    except Exception as e:
        logger.warning(f'[EMAIL-VALIDACAO] Falha ao consultar MX de {dominio}: {e}')
        return None

    try:
        _resolver.resolve(dominio, 'A')
        return True
    except dns.resolver.NXDOMAIN:
        return False
    except dns.resolver.NoAnswer:
        return False  # domínio existe mas não tem nem MX nem A — não recebe e-mail
    except Exception as e:
        logger.warning(f'[EMAIL-VALIDACAO] Falha ao consultar A de {dominio}: {e}')
        return None


# Os grandes: um domínio a 1 letra deles ("gemail.com", "gmial.com") é quase sempre erro de digitação.
GRANDES = ['gmail.com', 'hotmail.com', 'outlook.com', 'hotmail.com.br', 'yahoo.com.br']


def _uma_letra(a: str, b: str) -> bool:
    """A 1 letra: uma a mais, a menos, trocada ou duas vizinhas invertidas ("gmial" = "gmail")."""
    if _levenshtein(a, b) == 1:
        return True
    if len(a) != len(b):
        return False
    dif = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    return len(dif) == 2 and dif[1] == dif[0] + 1 and a[dif[0]] == b[dif[1]] and a[dif[1]] == b[dif[0]]


def email_suspeito(email: str) -> str | None:
    """E-mail com cara de erro, mas que pode existir (por isso a tela só pede confirmação; o servidor nunca bloqueia)
    — dez/2026: "adrielerodriguesoutlook.com@gmail.com" pagou e nunca recebeu a música. Devolve o e-mail sugerido:
      1. provedor antes do @: "fulanaoutlook.com@gmail.com" / "fulana.gmail.com@gmail.com" → "fulana@outlook.com"
      2. quase um dos grandes: "fulana@gemail.com" → "fulana@gmail.com"
    Mesma regra de emailSuspeito em static/js/email-validacao.js (o teste confere os dois com a mesma tabela)."""
    e = (email or '').strip().lower()
    if '@' not in e:
        return None
    usuario, dominio = e.split('@', 1)
    provedores = sorted((d for d in DOMINIOS_COMUNS if len(usuario) > len(d) and usuario.endswith(d)), key=len,
                        reverse=True)
    if provedores:
        resto = usuario[:-len(provedores[0])].rstrip('._-')
        if resto:
            return f'{resto}@{provedores[0]}'
    if dominio not in DOMINIOS_COMUNS:
        grande = next((d for d in GRANDES if _uma_letra(dominio, d)), None)
        if grande:
            return f'{usuario}@{grande}'
    return None


def validar_email(email: str) -> dict:
    """validar_formato_e_dominio + `sugestao_email` (e-mail suspeito, só informativo: nunca bloqueia — a confirmação
    é da tela, static/js/email-validacao.js confirmarSeSuspeito)."""
    resultado = validar_formato_e_dominio(email)
    sugerido = email_suspeito(email) if resultado['valido'] else None
    resultado['sugestao_email'] = sugerido if sugerido and sugerido != (email or '').strip().lower() else None
    return resultado


def validar_formato_e_dominio(email: str) -> dict:
    """
    Retorna {'valido': bool, 'motivo': str|None, 'sugestao': str|None}.

    'motivo' só é preenchido quando valido=False (bloqueio real):
      - 'formato': regex estrutural falhou
      - 'sobra_apos_dominio': domínio começa com um domínio comum + sobra de texto
        (ex: gmail.comm, gmail.compraiagrande) — casos de altíssima confiança de typo.
      - 'dominio_inexistente': domínio fora da lista de comuns e sem NENHUM registro
        DNS (MX/A) — confirmação de que o e-mail não tem como chegar.

    Near-miss por Levenshtein NUNCA bloqueia aqui (mesma decisão do JS: é só
    sugestão) — servidor só rejeita os casos de altíssima confiança, pra não
    travar domínios corporativos/raros legítimos.
    """
    e = (email or '').strip().lower()
    if not _REGEX_ESTRUTURAL.match(e):
        return {'valido': False, 'motivo': 'formato', 'sugestao': None}

    dominio = e.split('@', 1)[1]

    # Primeiro passa por TODOS os domínios procurando igualdade exata — só depois de
    # descartar essa hipótese é que testa "começa com" (ex: sem isso, "hotmail.com.br"
    # seria injustamente bloqueado por "começar com" a entrada "hotmail.com" da lista).
    if dominio in DOMINIOS_COMUNS:
        return {'valido': True, 'motivo': None, 'sugestao': None}
    versao_do_pais = any(dominio in (f'{d}.{p}' for p in PAISES) for d in PROVEDORES_COM_PAIS)
    # Sugestão: o conhecido a 1 letra de distância ("hotmail.com.bt" → hotmail.com.br); senão o mais longo que bate
    # ("hotmail.com.brr" → hotmail.com.br, nunca hotmail.com, que é outra caixa).
    comeca = [d for d in DOMINIOS_COMUNS if dominio.startswith(d)]
    if comeca and not versao_do_pais:
        perto = [d for d in DOMINIOS_COMUNS if d not in SEM_DICA and _levenshtein(dominio, d) == 1]
        return {'valido': False, 'motivo': 'sobra_apos_dominio', 'sugestao': perto[0] if perto else max(comeca, key=len)}

    # Domínio fora da lista dos comuns: confirma por DNS que ele existe de verdade
    # antes de aceitar — pega casos tipo "lneditor.com.br.cc" (não parece com nenhum
    # provedor conhecido, mas também não tem MX nem A — bounce garantido).
    if _dominio_existe(dominio) is False:
        return {'valido': False, 'motivo': 'dominio_inexistente', 'sugestao': None}
    if versao_do_pais:   # hotmail.com.ar não é "quase" hotmail.com.br: sem dica
        return {'valido': True, 'motivo': None, 'sugestao': None}

    melhor = None
    for d in (d for d in DOMINIOS_COMUNS if d not in SEM_DICA):
        # Limiar fixo em 2: é só sugestão (não bloqueia), então o custo de um falso positivo
        # é baixo — e 2 é o necessário pra pegar typos comuns por transposição de letra
        # adjacente (ex: "gmial.com"), que em Levenshtein "puro" custam 2 edições, não 1.
        limiar = 2
        dist = _levenshtein(dominio, d)
        if 0 < dist <= limiar and (melhor is None or dist < melhor[1]):
            melhor = (d, dist)

    return {'valido': True, 'motivo': None, 'sugestao': melhor[0] if melhor else None}
