"""Regras das novelas sem banco nem Flask (docs/NOVELAS.md) — testadas em tests/test_novelas.py."""


def capitulo_liberado(numero: int, capitulos_gratis: int, comprou: bool) -> bool:
    """Os primeiros `capitulos_gratis` são de todos; o resto só para quem comprou."""
    return numero >= 1 and (comprou or numero <= capitulos_gratis)


def lista_do_player(capitulos: list, capitulos_gratis: int, comprou: bool) -> list:
    """A lista de capítulos do player: número, título, duração e se está liberado (o arquivo nunca vai para a página)."""
    return [{'numero': c['numero'], 'titulo': c.get('titulo') or f"Capítulo {c['numero']}",
             'duracao_s': c.get('duracao_s'), 'legenda': bool(c.get('legenda')),
             'liberado': capitulo_liberado(c['numero'], capitulos_gratis, comprou)}
            for c in capitulos]


def comprou_pela_origem(estado_id: int, pagos_vinculados_com_novela: list, estados_pagos=(0, 1000),
                        pedido_tem_novela: bool = True) -> bool:
    """O pedido do player comprou a novela: ele mesmo pago (o pedido do checkout) ou, no pedido do clique (1012), um
    pedido pago vinculado a ele (checkout ?ref=) com a mesma novela."""
    if estado_id in estados_pagos:
        return pedido_tem_novela
    return bool(pagos_vinculados_com_novela)


def evento_valido(evento, capitulo, eventos_validos, total_capitulos: int) -> tuple | None:
    """(evento, capitulo) do sendBeacon, ou None se não serve. Capítulo 0 = evento sem capítulo."""
    if evento not in eventos_validos:
        return None
    try:
        capitulo = int(capitulo or 0)
    except (TypeError, ValueError):
        return None
    if not 0 <= capitulo <= max(total_capitulos, 0):
        return None
    if evento in ('comecou', 'terminou') and capitulo == 0:
        return None
    return evento, capitulo


ORIGENS = {'estante': 'Estante (cross-sell)', 'google': 'Google Ads', 'meta': 'Meta',
           'sem_marca': 'Sem marca (link direto, testes)'}


def veio_da_estante(url) -> bool:
    """O card da vitrine da Estante 2 leva a /novela/assistir/<slug>?de=estante (integracao.novelas_para_oferecer)."""
    from urllib.parse import parse_qs, urlparse
    try:
        return 'estante' in parse_qs(urlparse(url or '').query).get('de', [])
    except ValueError:
        return False


def origem_do_clique(pedido: dict, passou_pela_estante: bool) -> str:
    """De onde veio o clique em Assistir (chave de ORIGENS), pela mesma regra da conversão: a marca de anúncio que o
    pedido tem agora (um anúncio novo no mesmo aparelho vale o último — dados.atualizar_clique). A Estante só conta
    quando o pedido não tem anúncio: ela marca apenas o pedido que nasce por ela (rotas._marcar_estante), e se depois
    a pessoa volta por um anúncio, a venda vai para o anúncio — como no Google/Meta.
    Meta antes do Google porque o clique da Meta também grava a campanha — e o fbc pode faltar (fbclid ausente ou
    inválido), então vale também a plataforma da campanha; iPhone vem do Google com wbraid/gbraid e sem gclid."""
    if pedido.get('fbc') or pedido.get('plataforma') == 'meta':
        return 'meta'
    if any(pedido.get(k) for k in ('gclid', 'wbraid', 'gbraid', 'campaignid')):
        return 'google'
    if passou_pela_estante:
        return 'estante'
    return 'sem_marca'
