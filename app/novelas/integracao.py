"""O que o resto do sistema (checkout, Estante, e-mail de entrega) usa das novelas (docs/NOVELAS.md).
Nada aqui pode derrubar quem chama: erros são logados e viram "sem novela"."""
import logging
import re

from novelas import dados, regras

logger = logging.getLogger(__name__)
_TAG = '[NOVELA]'
_GUID = re.compile(r'[A-Za-z0-9_-]{4,40}')


def pedido_por_guid(guid) -> dict | None:
    from database import get_pedido_by_guid
    if not isinstance(guid, str) or not _GUID.fullmatch(guid):
        return None
    return get_pedido_by_guid(guid)


def acesso(pedido: dict | None) -> tuple:
    """(novela, comprou) do player deste pedido, ou (None, False) se ele não abre o player.
    Abre: o pedido do clique (1012) e o pedido pago com a novela nos itens. O 1012 comprou quando um pedido pago
    vinculado a ele (o do checkout ?ref=) tem a mesma novela."""
    if not pedido or pedido['estado_id'] not in (dados.ESTADO_NOVELA_ASSISTINDO, *dados.ESTADOS_PAGOS):
        return None, False
    novela = dados.novela_do_pedido(pedido['id'])
    if not novela:
        return None, False
    pagos = []
    if pedido['estado_id'] == dados.ESTADO_NOVELA_ASSISTINDO:
        from database import listar_pedidos_vinculados_pagos
        ids = [r['id'] for r in listar_pedidos_vinculados_pagos(pedido['id'])]
        pagos = dados.pedidos_pagos_com_novela(ids, novela['id'])
    return novela, regras.comprou_pela_origem(pedido['estado_id'], pagos, dados.ESTADOS_PAGOS)


def origem_do_checkout(ref_guid, produto_id: int) -> dict | None:
    """O checkout v2 veio do player (?ref=<guid> de um pedido 1012 do mesmo produto)? Devolve esse pedido."""
    try:
        pedido = pedido_por_guid(ref_guid)
        if pedido and pedido['estado_id'] == dados.ESTADO_NOVELA_ASSISTINDO and pedido['produto_id'] == produto_id:
            return pedido
    except Exception as e:
        logger.error(f'{_TAG} Erro ao resolver a origem do checkout {ref_guid}: {e}')
    return None


def ligar_checkout(origem: dict, pedido_id: int) -> None:
    """O rascunho do checkout aberto pelo player: vinculado ao pedido do clique (é por esse vínculo que o player libera
    o resto depois do pagamento), herda o clique do anúncio (só nos campos vazios) e marca o funil."""
    try:
        from database import copiar_atribuicao_pedido, gravar_vinculo_pedido
        gravar_vinculo_pedido(origem['id'], pedido_id)
        copiar_atribuicao_pedido(origem['id'], pedido_id)
        novela = dados.novela_do_pedido(origem['id'])
        if novela:
            dados.registrar_evento(origem['id'], novela['id'], 'checkout')
    except Exception as e:
        logger.error(f"{_TAG} Erro ao ligar o pedido {origem.get('id')} ao checkout {pedido_id}: {e}")


def checkout_da_origem(origem: dict, pedido_id: int) -> bool:
    """O rascunho que o cookie quer retomar já nasceu ligado a este clique da novela?"""
    try:
        return dados.vinculado(origem['id'], pedido_id)
    except Exception as e:
        logger.error(f"{_TAG} Erro ao conferir o vínculo {origem.get('id')}→{pedido_id}: {e}")
        return False


def novela_paga(pedido: dict) -> dict | None:
    """E-mail de entrega e Estante: {titulo, caminho} da novela que este pedido PAGO comprou, ou None."""
    try:
        if not pedido or pedido.get('estado_id') not in dados.ESTADOS_PAGOS:
            return None
        novela = dados.novela_do_pedido(pedido['id'])
        if novela and pedido.get('guid'):
            return {'titulo': novela['titulo'], 'caminho': f"/novela/{pedido['guid']}", 'capa': novela.get('capa')}
    except Exception as e:
        logger.error(f"{_TAG} Erro ao buscar a novela do pedido #{pedido.get('id')}: {e}")
    return None


def novelas_da_estante(pedido: dict) -> list:
    """Estante 2: as novelas pagas deste pedido e dos pedidos pagos vinculados a ele, uma vez cada."""
    try:
        from database import listar_pedidos_vinculados_pagos
        candidatos = [pedido] + [{**r, 'estado_id': 1000} for r in listar_pedidos_vinculados_pagos(pedido['id'])]
        vistas, cards = set(), []
        for p in candidatos:
            n = novela_paga(p)
            if n and n['titulo'] not in vistas:
                vistas.add(n['titulo'])
                cards.append(n)
        return cards
    except Exception as e:
        logger.error(f"{_TAG} Erro ao listar as novelas da Estante do pedido #{pedido.get('id')}: {e}")
        return []


def funil_analytics(produto_id: int, data_ini, data_fim) -> dict | None:
    """Analytics Web do produto: o funil das novelas dos cliques do período (pedidos 1012 por data do clique).
    `capitulos`: por capítulo, quantos começaram e quantos terminaram — a retenção, que mostra para a produção onde a
    história perde gente. `origens`: o mesmo funil por origem do clique (Estante, Google, Meta, sem marca).
    None = produto sem novela ou sem clique no período."""
    try:
        f = dados.funil(produto_id, data_ini, data_fim)
        if not f:
            return None
        return resumir_funil(f['pedidos'], f['eventos'], f['capitulos'], f['pagos'])
    except Exception as e:
        logger.error(f'{_TAG} Erro no funil da Analytics Web do produto #{produto_id}: {e}')
        return None


def _etapas(ids: set, por_evento: dict, pagos: dict) -> dict:
    """Cliques → oferta → "Quero ver o final" → checkout → pagos e receita, para um grupo de pedidos do clique.
    `por_evento`: evento → pedidos que o tiveram (cada pedido conta uma vez)."""
    def conta(ev):
        return len(por_evento.get(ev, set()) & ids)
    meus = {pid: valor for pid, (origem, valor) in pagos.items() if origem in ids}
    receita = float(sum(meus.values()))
    return {'cliques': len(ids), 'viu_oferta': conta('viu_oferta'), 'quer_comprar': conta('quer_comprar'),
            'checkout': conta('checkout'), 'pagos': len(meus), 'receita': receita,
            'receita_por_clique': receita / len(ids) if ids else 0.0}


def resumir_funil(pedidos: list, eventos: list, capitulos: list, pagos: list) -> dict:
    """Soma o funil (dados.funil): o total, a retenção por capítulo e o funil por origem. Cada compra conta uma vez,
    no primeiro clique vinculado a ela entre os cliques do período."""
    pago_por_id = {}
    for p in sorted(pagos, key=lambda x: x['origem_id']):
        pago_por_id.setdefault(p['id'], (p['origem_id'], float(p['valor_pago'] or 0)))
    por_evento = {}
    for e in eventos:
        por_evento.setdefault(e['evento'], set()).add(e['pedido_id'])
    todos = {p['id'] for p in pedidos}
    resumo = _etapas(todos, por_evento, pago_por_id)
    cont = {(c['evento'], int(c['capitulo'])): int(c['total']) for c in capitulos
            if c['evento'] in ('comecou', 'terminou')}
    numeros = sorted({n for (_, n) in cont})
    resumo['capitulos'] = [{'numero': n, 'comecou': cont.get(('comecou', n), 0),
                            'terminou': cont.get(('terminou', n), 0)} for n in numeros]
    estante = por_evento.get('estante', set())
    grupos = {}
    for p in pedidos:
        grupos.setdefault(regras.origem_do_clique(p, p['id'] in estante), set()).add(p['id'])
    resumo['origens'] = [{'origem': chave, 'nome': nome, **_etapas(grupos[chave], por_evento, pago_por_id)}
                         for chave, nome in regras.ORIGENS.items() if chave in grupos]
    return resumo


def novelas_para_oferecer(minhas: list) -> list:
    """Cross-sell da Estante 2: as novelas à venda que ela ainda não comprou. O card leva aos capítulos grátis
    (/novela/assistir/<slug>?de=estante), não ao checkout: quem vende a novela é a própria história."""
    try:
        tem = {n['titulo'] for n in minhas}
        return [{**n, 'href': f"/novela/assistir/{n['slug']}?de=estante"}
                for n in dados.novelas_a_venda() if n['titulo'] not in tem]
    except Exception as e:
        logger.error(f'{_TAG} Erro ao listar as novelas para a Estante: {e}')
        return []
