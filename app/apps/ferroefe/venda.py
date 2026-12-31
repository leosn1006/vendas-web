"""Página de vendas do Ferro e Fé (/ferroefe), a parte "venda" do site do Bruno.

Nada fixo por produto: o produto, o preço e o link do checkout saem do plano à venda que tem o app como item
(admin → Planos e entregáveis). Sem plano cadastrado, a página abre sem o botão de compra (e sem funil).
A visita entra no funil do site como as outras landings (rascunho 1004 + cookie pedido_web_<produto>), e o
checkout v1 (/pay/<produto>?plano=) leva o clique do anúncio até a venda.
"""
import logging
import unicodedata

from flask import make_response, render_template, request

import config
from apps._nucleo.urls import base_absoluta, url_absoluta
from apps.ferroefe import conteudo
from apps.ferroefe.config import CONFIG

logger = logging.getLogger(__name__)

# Estilos da vitrine: (nome, frase, capa). Os mesmos do app (EST no JS do Bruno), com "Épico de guerra".
ESTILOS = [
    ('Trap e rap', 'A batida mais pedida para a carga', 'boxe'),
    ('Eletrônico', 'Batida acelerada para o cardio', 'neon'),
    ('Louvor animado', 'Para adorar e suar junto', 'maos'),
    ('Rock', 'Guitarra pesada e refrão forte', 'barra'),
    ('Épico de guerra', 'Tambor de guerra e coral', 'leao2'),
]
# Capas das amostras (as músicas dos anúncios no ar; no app, Cadeia Quebrada também usa 'fumaca'). Amostra nova sem
# capa aqui fica com a capa do estilo dela: trocar conteudo.AMOSTRAS basta para a página continuar inteira.
_CAPA_AMOSTRA = {'mil-cairao': 'culto', 'quem-contra-nos': 'fumaca', 'cadeia-quebrada': 'boxe'}
_CAPA_ESTILO = {nome: capa for nome, _, capa in ESTILOS}


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode().lower()


def _trecho(k: str, titulo: str) -> list[str]:
    """3 linhas da letra para o celular desenhado: a 1ª linha com o nome da música (o refrão) e as 2 seguintes;
    sem ela, as 3 primeiras."""
    linhas = [l[1] for l in conteudo.letra(k) if len(l) > 1 and l[1]]
    nome = _sem_acento(titulo)
    i = next((j for j, l in enumerate(linhas) if nome and nome in _sem_acento(l)), 0)
    return linhas[i:i + 3] if len(linhas) >= i + 3 else linhas[:3]


def _destaque(amostras: list[dict]) -> dict | None:
    """A amostra da seção "Toda letra nasce de um versículo": a primeira que tem versículo no palavras.json."""
    versiculos = {p.get('t'): p for p in conteudo.palavras() if isinstance(p, dict)}
    for m in amostras:
        p = versiculos.get(m['t'])
        if p and p.get('v'):
            return {**m, 'versiculo': p['v'], 'trecho': _trecho(m['k'], m['t'])}
    return None


def _preco_br(valor) -> str:
    v = float(valor or 0)
    return f'R$ {v:.0f}' if v == int(v) else f'R$ {v:.2f}'.replace('.', ',')


def _plano():
    from database import listar_planos_com_app
    from web.links import link_checkout
    planos = [p for p in listar_planos_com_app(CONFIG.slug, renovacao=False, so_venda_web=True) if p['vitrine']]
    if not planos:
        return None
    p = planos[0]
    return {'produto_id': p['produto_id'], 'preco': _preco_br(p['preco_promocional']),
            'href': link_checkout(p['produto_id'], p)}


def _link_entrar() -> str:
    """A landing abre em qualquer domínio nosso, mas a sessão fica no domínio do app (o mesmo da volta do checkout
    e dos e-mails): entrar pelo domínio da landing criaria uma 2ª sessão no mesmo celular, que ocupa uma das 2 vagas.
    Mesma regra do abrir_app_da_estante (no dev fica no host local)."""
    if (CONFIG.dominio or config.EH_PRODUCAO) and base_absoluta(CONFIG):
        return url_absoluta(CONFIG, '/entrar')
    return f'{CONFIG.prefixo}/entrar'


def landing():
    try:
        plano = _plano()
    except Exception as e:
        logger.error(f"[FERROEFE] Erro ao buscar o plano à venda: {e}")
        plano = None
    musicas = conteudo.musicas()
    contagem = {}
    for m in musicas:
        contagem[m['e']] = contagem.get(m['e'], 0) + 1
    estilos = [{'nome': n, 'frase': f, 'capa': c, 'total': contagem.get(n, 0)} for n, f, c in ESTILOS]
    amostras = [{**m, 'capa': _CAPA_AMOSTRA.get(m['k']) or _CAPA_ESTILO.get(m['e'], 'boxe')} for m in conteudo.amostras()]

    pedido_id = None
    if plano:
        try:
            from web.checkout import rastrear_visita_funil
            pedido_id = rastrear_visita_funil(request, plano['produto_id'], estado_novo=1004)
        except Exception as e:
            logger.error(f"[FERROEFE] Erro ao registrar a visita no funil: {e}")

    resp = make_response(render_template(
        'ferroefe.html', app=CONFIG, plano=plano, estilos=estilos, amostras=amostras, destaque=_destaque(amostras),
        total_musicas=len(musicas) or 100, link_entrar=_link_entrar()))
    if pedido_id:
        from web.checkout import COOKIE_MAX_AGE_FUNIL
        resp.set_cookie(f"pedido_web_{plano['produto_id']}", str(pedido_id), max_age=COOKIE_MAX_AGE_FUNIL)
    if not CONFIG.publico:
        resp.headers['X-Robots-Tag'] = 'noindex, nofollow'
    return resp
