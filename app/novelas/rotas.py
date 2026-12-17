"""Rotas das novelas (docs/NOVELAS.md). Erros sempre como resposta 4xx (nunca abort(): o handler global vira 500).

Páginas:
  /novela/assistir/<slug>   destino do anúncio: o player com os capítulos grátis (sem pedido até tocar em Assistir)
  /novela/<guid>            o player do pedido (do clique, 1012, ou o pago — este com tudo liberado)
Vídeos (o Flask só autoriza; quem manda o arquivo é o nginx, por X-Accel-Redirect para /_novelas/):
  /novela/<slug>/gratis/<n>.mp4|.vtt   capítulo grátis (o do anúncio: sem pedido)
  /novela/<guid>/cap/<n>.mp4|.vtt      qualquer capítulo liberado para o pedido
API: POST /api/v1/novela/iniciar (cria o pedido 1012 no toque) e /api/v1/novela/evento (funil, sendBeacon).
"""
import logging
import re

from flask import Blueprint, jsonify, make_response, redirect, render_template, request

from novelas import dados, regras
from novelas.integracao import acesso, pedido_por_guid

logger = logging.getLogger(__name__)
_TAG = '[NOVELA]'
_SLUG = re.compile(r'[a-z0-9-]{1,40}')
COOKIE_DIAS = 90

bp = Blueprint('novelas', __name__, template_folder='templates')


def _cookie(slug: str) -> str:
    return f'novela_{slug}'


def _indisponivel():
    return render_template('novelas/indisponivel.html'), 404


def _plano_da_novela(novela: dict):
    from database import get_plano_venda
    return get_plano_venda(novela['produto_id'], None if novela['plano_padrao'] else novela['plano_slug'])


def _link_compra(novela_venda: dict, guid: str | None) -> str:
    from web.links import link_checkout
    plano = {'slug': novela_venda['plano_slug'], 'padrao': novela_venda['plano_padrao']}
    return link_checkout(novela_venda['produto_id'], plano, v2=True, ref=guid)


def _preco(valor) -> str:
    return f"R$ {float(valor):.2f}".replace('.', ',')


def _venda(novela: dict) -> dict | None:
    """Dados de venda (produto, plano, preço, capa) da novela, pelo slug — None se ela não está à venda."""
    return dados.novela_por_slug(novela['slug'])


def _render_player(novela: dict, venda: dict | None, guid: str | None, comprou: bool):
    caps = regras.lista_do_player(dados.capitulos(novela['id']), novela['capitulos_gratis'], comprou)
    if not caps:
        return _indisponivel()
    from database import get_config_cartao_produto
    cartao = get_config_cartao_produto(venda['produto_id']) if venda else None
    parcelas = int((cartao or {}).get('max_parcelas') or 1) if cartao and cartao.get('ativo') else 0
    resp = make_response(render_template(
        'novelas/player.html', novela=novela, capitulos=caps, guid=guid, comprou=comprou,
        bloqueados=sum(1 for c in caps if not c['liberado']),
        capa=(venda or {}).get('capa') or novela.get('capa'), preco=_preco(venda['preco']) if venda else '',
        # Sem pedido ainda (visitante), o link vai sem ?ref= e a página põe o guid assim que o pedido nasce.
        parcelas=parcelas, link_compra=_link_compra(venda, guid) if venda else '',
    ))
    resp.headers['Cache-Control'] = 'no-store'
    resp.headers['X-Robots-Tag'] = 'noindex'
    return resp


@bp.get('/novela/assistir/<slug>')
def assistir(slug):
    """Destino do anúncio. Quem já comprou neste aparelho (cookie) vai direto para o player completo."""
    if not _SLUG.fullmatch(slug or ''):
        return _indisponivel()
    venda = dados.novela_por_slug(slug)
    if not venda:
        return _indisponivel()
    pedido = pedido_por_guid(request.cookies.get(_cookie(slug)))
    novela, comprou = acesso(pedido)
    if pedido and novela and novela['id'] == venda['id'] and comprou:
        return redirect(f"/novela/{pedido['guid']}")
    return _render_player(venda, venda, None, False)


@bp.get('/novela/<guid>')
def player(guid):
    pedido = pedido_por_guid(guid)
    novela, comprou = acesso(pedido)
    if not novela:
        return _indisponivel()
    resp = _render_player(novela, _venda(novela), pedido['guid'], comprou)
    if pedido['estado_id'] == dados.ESTADO_NOVELA_ASSISTINDO:
        resp.set_cookie(_cookie(novela['slug']), pedido['guid'], max_age=COOKIE_DIAS * 86400, samesite='Lax')
    return resp


def _arquivo(novela: dict, numero: int, extensao: str):
    """X-Accel-Redirect para o nginx mandar o arquivo (com Range: o iPhone exige). O mp4 nunca passa pelo Gunicorn."""
    cap = dados.capitulo(novela['id'], numero)
    if not cap or (extensao == 'vtt' and not cap['legenda']):
        return jsonify({'erro': 'capitulo'}), 404
    nome = cap['arquivo'] if extensao == 'mp4' else re.sub(r'\.mp4$', '.vtt', cap['arquivo'])
    resp = make_response('')
    resp.headers['X-Accel-Redirect'] = f"/_novelas/{novela['slug']}/{nome}"
    resp.headers['Content-Type'] = 'video/mp4' if extensao == 'mp4' else 'text/vtt; charset=utf-8'
    return resp


@bp.get('/novela/<slug>/gratis/<int:numero>.<any(mp4, vtt):extensao>')
def video_gratis(slug, numero, extensao):
    venda = dados.novela_por_slug(slug) if _SLUG.fullmatch(slug or '') else None
    if not venda or not regras.capitulo_liberado(numero, venda['capitulos_gratis'], comprou=False):
        return jsonify({'erro': 'capitulo'}), 404
    return _arquivo(venda, numero, extensao)


@bp.get('/novela/<guid>/cap/<int:numero>.<any(mp4, vtt):extensao>')
def video_pedido(guid, numero, extensao):
    novela, comprou = acesso(pedido_por_guid(guid))
    if not novela or not regras.capitulo_liberado(numero, novela['capitulos_gratis'], comprou):
        return jsonify({'erro': 'capitulo'}), 404
    return _arquivo(novela, numero, extensao)


def _eh_robo() -> bool:
    from links_curtos import eh_robo
    ip = (request.headers.get('X-Real-IP') or request.remote_addr or '')
    return eh_robo(request.headers.get('User-Agent'), 'GET', ip)


@bp.post('/api/v1/novela/iniciar')
def iniciar():
    """Tocou em Assistir: o pedido do clique (1012) com a atribuição do anúncio — o vídeo já começou a tocar pelo
    endereço grátis; isto só registra. O guid que o aparelho guardou é reaproveitado (o mesmo pedido, e um clique de
    anúncio novo vale o último). Robô e POST de outro site não criam pedido."""
    from apps._nucleo.auth import origem_confiavel
    body = request.get_json(force=True, silent=True)
    if not isinstance(body, dict) or not origem_confiavel():
        return jsonify({'erro': 'origem'}), 400
    slug = str(body.get('slug') or '')
    venda = dados.novela_por_slug(slug) if _SLUG.fullmatch(slug) else None
    if not venda:
        return jsonify({'erro': 'novela'}), 404
    if _eh_robo():
        return jsonify({'guid': None}), 200
    from lead_incluir import atribuicao_do_clique
    atrib = atribuicao_do_clique(body)
    existente = pedido_por_guid(body.get('guid'))
    novela_existente, comprou = acesso(existente)
    if existente and novela_existente and novela_existente['id'] == venda['id']:
        if existente['estado_id'] == dados.ESTADO_NOVELA_ASSISTINDO and (
                atrib.get('gclid') or atrib.get('wbraid') or atrib.get('gbraid') or atrib.get('clique')):
            try:
                dados.atualizar_clique(existente['id'], atrib)
            except Exception as e:
                logger.error(f"{_TAG} Erro ao atualizar o clique do pedido #{existente['id']}: {e}")
        return _resposta_guid(existente['guid'], slug, comprou)
    plano = _plano_da_novela(venda)
    if not plano:
        return jsonify({'erro': 'novela'}), 404
    try:
        pedido = dados.criar_pedido_assistindo(venda, atrib, plano)
        dados.registrar_evento(pedido['id'], venda['id'], 'clicou')
        _marcar_estante(pedido['id'], venda['id'], atrib)
        try:
            from database import gravar_clique_pedido
            from meta_clique import ip_e_navegador, registrar_campanha_meta
            ip, navegador = ip_e_navegador(request)
            gravar_clique_pedido(pedido['id'], ip=ip, navegador=navegador,
                                 fbc=atrib['clique']['fbc'] if atrib['clique'] else None)
            if atrib['clique']:
                registrar_campanha_meta(venda['produto_id'], atrib['clique']['campaignid'], venda_web=False)
        except Exception as e:
            logger.error(f"{_TAG} Erro ao gravar o clique do pedido #{pedido['id']}: {e}")
        logger.info(f"{_TAG} Pedido #{pedido['id']} criado ({slug})")
        return _resposta_guid(pedido['guid'], slug, False)
    except Exception as e:
        logger.exception(f'{_TAG} Erro ao iniciar a novela {slug}: {e}')
        return jsonify({'erro': 'interno'}), 500


def _marcar_estante(pedido_id: int, novela_id: int, atrib: dict) -> None:
    """Chegou pela vitrine da Estante 2 (?de=estante): evento 'estante', só do servidor (fora de dados.EVENTOS) —
    o funil da Analytics Web separa a Estante dos anúncios. Só no pedido que nasce agora: o que o aparelho já tinha
    fica com a origem do primeiro clique (não muda relatório de dias já vistos nem tira a venda do anúncio)."""
    if not regras.veio_da_estante(atrib.get('url')):
        return
    try:
        dados.registrar_evento(pedido_id, novela_id, 'estante')
    except Exception as e:
        logger.error(f"{_TAG} Erro ao marcar a Estante no pedido #{pedido_id}: {e}")


def _resposta_guid(guid: str, slug: str, comprou: bool):
    resp = jsonify({'guid': guid, 'comprou': comprou, 'player': f'/novela/{guid}'})
    resp.set_cookie(_cookie(slug), guid, max_age=COOKIE_DIAS * 86400, samesite='Lax')
    return resp


@bp.post('/api/v1/novela/evento')
def evento():
    """Marco do funil vindo do player (sendBeacon). Sempre 204: nunca atrapalha quem está assistindo."""
    body = request.get_json(force=True, silent=True)
    if not isinstance(body, dict):
        return '', 204
    try:
        pedido = pedido_por_guid(body.get('guid'))
        novela, _ = acesso(pedido)
        if not novela:
            return '', 204
        total = len(dados.capitulos(novela['id']))
        valido = regras.evento_valido(body.get('evento'), body.get('capitulo'), dados.EVENTOS, total)
        if valido and valido[0] not in ('clicou', 'checkout'):   # esses dois só o servidor grava
            # Depois de pagar ela assiste pelo pedido pago: o evento conta no pedido do clique (é ele que a
            # Analytics acompanha); compra sem clique (ex.: e-mail antigo) fica no próprio pedido.
            pedido_id = pedido['id']
            if pedido['estado_id'] != dados.ESTADO_NOVELA_ASSISTINDO:
                pedido_id = dados.clique_do_pago(pedido['id']) or pedido_id
            dados.registrar_evento(pedido_id, novela['id'], *valido)
    except Exception as e:
        logger.error(f'{_TAG} Erro ao gravar o evento {body.get("evento")}: {e}')
    return '', 204
