"""Telas e mídia do Ferro e Fé (/app/ferroefe/). Ver docs/FERROEFE.md.

- `/`            o app inteiro (início, busca, treino, favoritas, player com letra), montado no navegador a
                 partir da lista de músicas que vai na página (sem as letras).
- `/letra/<k>.json`, `/audio/<k>.mp3`   só com sessão e licença ativa (status_midia: 60 s em memória, sem
                 escrita no banco). O mp3 sai pelo nginx (X-Accel-Redirect /_ferroefe/), com Range — o iPhone
                 exige — e sem ocupar o Gunicorn.
- `/amostra/<k>.mp3`   as 3 músicas grátis da landing, sem login.
- `/sessao`      para o player saber, num erro de áudio, se a sessão caiu (401) ou a licença venceu (403).

URLs de mídia levam `?v=<data do mp3>` e vão com cache de 30 dias no aparelho: música repetida não baixa de novo.
"""
import datetime

from flask import Blueprint, g, jsonify, make_response, render_template

from apps._nucleo import auth, datas, licenca as lic
from apps.ferroefe import conteudo
from apps.ferroefe.config import CONFIG

bp = Blueprint('app_ferroefe', __name__, url_prefix=CONFIG.prefixo, template_folder='../templates')

P = CONFIG.prefixo
CACHE_MIDIA = 'private, max-age=2592000'   # 30 dias, só no aparelho (nunca em cache compartilhado)


def _sem_cache(resp):
    resp.headers['Cache-Control'] = 'no-store'
    return resp


def _planos_a_venda() -> list[dict]:
    """Planos do app à venda no site (de vitrine, não renovação), do mais barato ao mais caro."""
    from database import listar_planos_com_app
    return [p for p in listar_planos_com_app(CONFIG.slug, renovacao=False, so_venda_web=True) if p['vitrine']]


def link_compra() -> str | None:
    """Checkout do plano do app (o primeiro à venda). Comprar de novo soma 365 dias à licença, então serve
    também de renovação enquanto não houver plano de renovação próprio."""
    from web.links import link_checkout
    planos = _planos_a_venda()
    return link_checkout(planos[0]['produto_id'], planos[0]) if planos else None


def _link_renovacao() -> str | None:
    from database import listar_planos_com_app
    from web.links import link_checkout
    produto_id = lic.produto_de_origem(g.cliente['id'], CONFIG.slug)
    if produto_id:
        renov = listar_planos_com_app(CONFIG.slug, renovacao=True, so_venda_web=True, produto_id=produto_id)
        if renov:
            return link_checkout(renov[0]['produto_id'], renov[0])
    return link_compra()


@bp.get('/')
@auth.pagina(CONFIG)
def inicio():
    if not g.ativa:
        try:
            renovar = _link_renovacao()
        except Exception:
            renovar = None
        return _sem_cache(make_response(render_template(
            'apps/ferroefe/vencido.html', app=CONFIG, cliente=g.cliente, renovar=renovar,
            expira_em=g.licenca['expira_em'], fmt_data=_data_br)))
    musicas = conteudo.musicas()
    if not musicas:   # musicas.json faltando ou com erro: o JS do app não abre sem músicas (ficaria tela preta)
        return _sem_cache(make_response(render_template('apps/ferroefe/indisponivel.html', app=CONFIG), 503))
    return _sem_cache(make_response(render_template(
        'apps/ferroefe/inicio.html', app=CONFIG, cliente=g.cliente,
        expira_em=_data_br(g.licenca['expira_em']), dias=lic.dias_restantes(g.licenca),
        dados={'musicas': musicas, 'palavras': conteudo.palavras(), 'prefixo': P})))


@bp.get('/acesso')
@auth.pagina(CONFIG)
def acesso():
    """Botão "Renovar meu acesso" do aviso de vencimento (núcleo): leva ao checkout da renovação."""
    from flask import redirect
    try:
        destino = _link_renovacao()
    except Exception:
        destino = None
    return _sem_cache(redirect(destino or f'{P}/'))


def _data_br(valor) -> str:
    d = datas.como_data(valor)
    return d.strftime('%d/%m/%Y') if isinstance(d, datetime.date) else ''


def _x_accel(k: str):
    resp = make_response('')
    resp.headers['X-Accel-Redirect'] = f'/_ferroefe/audio/{k}.mp3'
    resp.headers['Content-Type'] = 'audio/mpeg'
    return resp


@bp.get('/audio/<k>.mp3')
def audio(k):
    status = auth.status_midia(CONFIG.slug)
    if status != 200:
        return jsonify(ok=False), status
    if not conteudo.musica(k):
        return jsonify(ok=False), 404
    return _x_accel(k)


@bp.get('/amostra/<k>.mp3')
def amostra(k):
    if k not in conteudo.AMOSTRAS or not conteudo.musica(k):
        return jsonify(ok=False), 404
    return _x_accel(k)


@bp.get('/letra/<k>.json')
def letra(k):
    status = auth.status_midia(CONFIG.slug)
    if status != 200:
        return jsonify(ok=False), status
    if not conteudo.musica(k):
        return jsonify(ok=False), 404
    resp = jsonify(conteudo.letra(k))
    resp.headers['Cache-Control'] = CACHE_MIDIA
    return resp


@bp.get('/sessao')
def sessao():
    status = auth.status_midia(CONFIG.slug)
    return _sem_cache(make_response(jsonify(ok=status == 200), status))
