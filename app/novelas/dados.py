"""Consultas das novelas (docs/NOVELAS.md). Tabelas da migration 121: novelas, novela_capitulos, novela_eventos."""
import secrets

from database import db

ESTADO_NOVELA_ASSISTINDO = 1012
ESTADOS_PAGOS = (0, 1000)

EVENTOS = ('clicou', 'comecou', 'terminou', 'viu_oferta', 'quer_comprar', 'checkout')


def novela_por_slug(slug: str) -> dict | None:
    """A novela ativa do endereço, com o produto e o plano que a vendem (o plano ativo em que ela é item principal;
    o padrão primeiro). Sem produto à venda no site = None (a página responde 404)."""
    return db.execute_query(
        """SELECT n.*, pp.produto_id, pp.id AS plano_id, pp.slug AS plano_slug, pp.padrao AS plano_padrao,
                  pp.preco_promocional AS preco, pp.imagem_pequena AS capa, pp.imagem_grande AS banner
           FROM novelas n
           JOIN plano_entregaveis pe ON pe.entregavel_id = n.entregavel_id AND pe.papel = 'principal'
           JOIN produto_planos pp ON pp.id = pe.plano_id AND pp.ativo = 1
           JOIN produtos p ON p.id = pp.produto_id AND p.ativo = 1 AND p.disponivel_web = 1
           WHERE n.slug = %s AND n.ativa = 1
           ORDER BY pp.padrao DESC, pp.id
           LIMIT 1""", (slug,), fetch_one=True)


def novela_do_pedido(pedido_id: int) -> dict | None:
    """A novela que os itens deste pedido entregam (pedido_itens → plano_entregaveis → novelas)."""
    return db.execute_query(
        """SELECT n.*, e.imagem_pequena AS capa
           FROM pedido_itens pi
           JOIN plano_entregaveis pe ON pe.id = pi.ebook_produto_id
           JOIN novelas n ON n.entregavel_id = pe.entregavel_id
           JOIN entregaveis e ON e.id = n.entregavel_id
           WHERE pi.pedido_id = %s
           ORDER BY pi.id LIMIT 1""", (pedido_id,), fetch_one=True)


def pedidos_pagos_com_novela(pedido_ids: list, novela_id: int) -> list:
    """Dos pedidos dados, os pagos que têm a novela entre os itens (id, guid)."""
    if not pedido_ids:
        return []
    marcas = ','.join(['%s'] * len(pedido_ids))
    return db.execute_query(
        f"""SELECT DISTINCT p.id, p.guid
            FROM pedidos p
            JOIN pedido_itens pi ON pi.pedido_id = p.id
            JOIN plano_entregaveis pe ON pe.id = pi.ebook_produto_id
            JOIN novelas n ON n.entregavel_id = pe.entregavel_id
            WHERE p.id IN ({marcas}) AND p.estado_id IN (0, 1000) AND n.id = %s""",
        (*pedido_ids, novela_id), fetch_all=True) or []


def capitulos(novela_id: int) -> list:
    return db.execute_query(
        "SELECT numero, titulo, arquivo, legenda, duracao_s FROM novela_capitulos WHERE novela_id = %s ORDER BY numero",
        (novela_id,), fetch_all=True) or []


def capitulo(novela_id: int, numero: int) -> dict | None:
    return db.execute_query(
        "SELECT numero, titulo, arquivo, legenda, duracao_s FROM novela_capitulos WHERE novela_id = %s AND numero = %s",
        (novela_id, numero), fetch_one=True)


def criar_pedido_assistindo(novela: dict, atrib: dict, plano: dict) -> dict:
    """Pedido do clique em "Assistir" (1012, fluxo 'web'), com a atribuição do anúncio e os itens do plano — nunca é
    pago (a compra é o pedido do checkout ?ref=, vinculado a este). Sem phone_number_id: o WhatsApp nunca o acha.
    Mesmas colunas do pedido da contribuição (database.criar_pedido_contribuicao). Retorna {id, guid}."""
    from database import criar_itens_pedido_web
    guid = secrets.token_urlsafe(6)
    clique = atrib.get('clique') or {}
    pedido_id = db.execute_query(
        """INSERT INTO pedidos
             (produto_id, guid, valor_pago, estado_id, fluxo_inicial, contact_name, gclid, wbraid, gbraid, fbc,
              data_ultima_atualizacao, data_contato_site, dns_origem,
              campaignid, adgroupid, creative, matchtype, device, placement, video_id)
           VALUES (%s, %s, 0.0, %s, 'web', '', %s, %s, %s, %s,
                   CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, %s,
                   %s, %s, %s, %s, %s, %s, %s)""",
        (novela['produto_id'], guid, ESTADO_NOVELA_ASSISTINDO, atrib.get('gclid') or '',
         atrib.get('wbraid') or '', atrib.get('gbraid') or '', clique.get('fbc'), atrib.get('dns_origem') or '',
         atrib.get('campaignid') or '', atrib.get('adgroupid') or '', atrib.get('creative') or '',
         atrib.get('matchtype') or '', atrib.get('device') or '', atrib.get('placement') or '',
         atrib.get('video_id') or ''))
    criar_itens_pedido_web(pedido_id, plano, float(plano['preco_promocional']))
    return {'id': pedido_id, 'guid': guid}


def atualizar_clique(pedido_id: int, atrib: dict) -> None:
    """Voltou por um anúncio novo (gclid/fbc na URL) com o pedido do aparelho: vale o último clique. Só no 1012."""
    clique = atrib.get('clique') or {}
    db.execute_query(
        """UPDATE pedidos SET gclid = %s, wbraid = %s, gbraid = %s, fbc = %s, campaignid = %s, adgroupid = %s,
                  creative = %s, matchtype = %s, device = %s, placement = %s, video_id = %s
           WHERE id = %s AND estado_id = %s""",
        (atrib.get('gclid') or '', atrib.get('wbraid') or '', atrib.get('gbraid') or '', clique.get('fbc'),
         atrib.get('campaignid') or '', atrib.get('adgroupid') or '', atrib.get('creative') or '',
         atrib.get('matchtype') or '', atrib.get('device') or '', atrib.get('placement') or '',
         atrib.get('video_id') or '', pedido_id, ESTADO_NOVELA_ASSISTINDO))


def registrar_evento(pedido_id: int, novela_id: int, evento: str, capitulo: int = 0) -> None:
    """Cada (pedido, evento, capítulo) conta uma vez — o primeiro horário fica."""
    db.execute_query(
        "INSERT IGNORE INTO novela_eventos (pedido_id, novela_id, evento, capitulo) VALUES (%s, %s, %s, %s)",
        (pedido_id, novela_id, evento, capitulo))


def gravar_capitulo(novela_id: int, numero: int, arquivo: str, legenda: bool, duracao_s: int | None,
                    tamanho_mb: float | None, titulo: str | None = None) -> None:
    db.execute_query(
        """INSERT INTO novela_capitulos (novela_id, numero, titulo, arquivo, legenda, duracao_s, tamanho_mb)
           VALUES (%s, %s, %s, %s, %s, %s, %s)
           ON DUPLICATE KEY UPDATE titulo = COALESCE(VALUES(titulo), titulo), arquivo = VALUES(arquivo),
               legenda = VALUES(legenda), duracao_s = VALUES(duracao_s), tamanho_mb = VALUES(tamanho_mb)""",
        (novela_id, numero, titulo, arquivo, int(legenda), duracao_s, tamanho_mb))


def novela_por_slug_qualquer(slug: str) -> dict | None:
    """Para o publicar: a novela mesmo inativa ou com o produto fora do site."""
    return db.execute_query("SELECT * FROM novelas WHERE slug = %s", (slug,), fetch_one=True)


def funil(produto_id: int, data_ini, data_fim) -> dict | None:
    """Analytics Web: o funil das novelas do produto no período (pelo clique em Assistir) — a
    integracao.funil_analytics soma no total e por origem. `pedidos`: os cliques (1012) com a marca do anúncio e a
    plataforma da campanha (campanhas.plataforma); `eventos`: (pedido_id, evento) dos eventos sem capítulo;
    `capitulos`: (evento, capitulo, total) de comecou/terminou; `pagos`: compras pagas com novela e o clique de origem.
    Tudo pelo JOIN com os cliques do período (sem lista de ids na consulta)."""
    filtro = """JOIN pedidos p ON p.id = {col} AND p.produto_id = %s AND p.estado_id = %s
                AND p.data_contato_site BETWEEN %s AND %s"""
    args = (produto_id, ESTADO_NOVELA_ASSISTINDO, data_ini, data_fim)
    pedidos = db.execute_query(
        """SELECT p.id, p.gclid, p.wbraid, p.gbraid, p.fbc, p.campaignid, c.plataforma FROM pedidos p
           LEFT JOIN campanhas c ON c.produto_id = p.produto_id AND c.campaignid = p.campaignid
           WHERE p.produto_id = %s AND p.estado_id = %s AND p.data_contato_site BETWEEN %s AND %s""",
        args, fetch_all=True) or []
    if not pedidos:
        return None
    ev = filtro.format(col='e.pedido_id')
    eventos = db.execute_query(
        f"SELECT e.pedido_id, e.evento FROM novela_eventos e {ev} WHERE e.capitulo = 0", args, fetch_all=True) or []
    capitulos = db.execute_query(
        f"""SELECT e.evento, e.capitulo, COUNT(*) AS total FROM novela_eventos e {ev}
            WHERE e.capitulo > 0 GROUP BY e.evento, e.capitulo""", args, fetch_all=True) or []
    # Só pedido pago que tem uma novela nos itens (o vínculo também nasce do cross-sell de outra Estante).
    pagos = db.execute_query(
        f"""SELECT DISTINCT pv.pedido_id_origem AS origem_id, a.id, a.valor_pago
            FROM pedidos_vinculados pv {filtro.format(col='pv.pedido_id_origem')}
            JOIN pedidos a ON a.id = pv.pedido_id_adquirido AND a.estado_id IN (0, 1000)
            JOIN pedido_itens pi ON pi.pedido_id = a.id
            JOIN plano_entregaveis pe ON pe.id = pi.ebook_produto_id
            JOIN novelas n ON n.entregavel_id = pe.entregavel_id""", args, fetch_all=True) or []
    return {'pedidos': pedidos, 'eventos': eventos, 'capitulos': capitulos, 'pagos': pagos}


def vinculado(origem_id: int, pedido_id: int) -> bool:
    return bool(db.execute_query(
        "SELECT 1 FROM pedidos_vinculados WHERE pedido_id_origem = %s AND pedido_id_adquirido = %s",
        (origem_id, pedido_id), fetch_one=True))


def clique_do_pago(pedido_id: int) -> int | None:
    """O pedido do clique (1012) de onde veio este pedido pago — os capítulos que ela assiste depois de pagar contam no
    funil do clique (a Analytics olha os 1012)."""
    linha = db.execute_query(
        """SELECT pv.pedido_id_origem AS id FROM pedidos_vinculados pv
           JOIN pedidos o ON o.id = pv.pedido_id_origem AND o.estado_id = %s
           WHERE pv.pedido_id_adquirido = %s ORDER BY pv.pedido_id_origem LIMIT 1""",
        (ESTADO_NOVELA_ASSISTINDO, pedido_id), fetch_one=True)
    return linha['id'] if linha else None


def novelas_a_venda() -> list:
    """Vitrine da Estante: as novelas ativas com produto no site e plano ativo (uma linha por novela)."""
    return db.execute_query(
        """SELECT n.id, n.slug, n.titulo, n.sinopse, n.capitulos_gratis, MIN(pp.preco_promocional) AS preco,
                  MAX(e.imagem_pequena) AS capa
           FROM novelas n
           JOIN entregaveis e ON e.id = n.entregavel_id
           JOIN plano_entregaveis pe ON pe.entregavel_id = n.entregavel_id AND pe.papel = 'principal'
           JOIN produto_planos pp ON pp.id = pe.plano_id AND pp.ativo = 1 AND pp.vitrine = 1
           JOIN produtos p ON p.id = pp.produto_id AND p.ativo = 1 AND p.disponivel_web = 1
           WHERE n.ativa = 1
           GROUP BY n.id ORDER BY n.id""", fetch_all=True) or []
