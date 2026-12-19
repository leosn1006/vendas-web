"""Novelas (docs/NOVELAS.md): o que libera cada capítulo, o vídeo pelo nginx, o pedido do clique, o funil e o
vínculo com o checkout — sem banco (as consultas de novelas.dados são trocadas por um dicionário)."""
import pytest
from flask import Flask

import database
import lead_incluir  # noqa: F401 — antes dos monkeypatch: ele faz `from database import ...` no import
from novelas import dados, integracao, publicar, regras, rotas

NOVELA = {'id': 1, 'slug': 'marmiteira', 'titulo': 'A Marmiteira', 'capitulos_gratis': 6, 'oferta_titulo': 'E agora, Maria?',
          'entregavel_id': 27, 'ativa': 1}
VENDA = {**NOVELA, 'produto_id': 23, 'plano_id': 40, 'plano_slug': 'marmiteira', 'plano_padrao': 1, 'preco': 10.90,
         'capa': 'novela-marmiteira-capa.webp', 'banner': 'novela-marmiteira-banner.webp'}
CAPS = [{'numero': n, 'titulo': None, 'arquivo': f'cap{n:02d}.mp4', 'legenda': 1, 'duracao_s': 50} for n in range(1, 16)]
UA = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148'


# ── Regras puras ─────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('numero, comprou, liberado', [
    (1, False, True), (6, False, True), (7, False, False), (15, False, False),
    (7, True, True), (15, True, True), (0, True, False),
])
def test_capitulo_liberado(numero, comprou, liberado):
    assert regras.capitulo_liberado(numero, 6, comprou) is liberado


def test_lista_do_player_nunca_leva_o_arquivo_para_a_pagina():
    lista = regras.lista_do_player(CAPS, 6, comprou=False)
    assert [c['liberado'] for c in lista] == [True] * 6 + [False] * 9
    assert all('arquivo' not in c for c in lista)
    assert lista[0]['titulo'] == 'Capítulo 1'


@pytest.mark.parametrize('estado, vinculados, comprou', [
    (1012, [], False), (1012, [{'id': 9}], True), (1000, [], True), (0, [], True),
])
def test_comprou_pela_origem(estado, vinculados, comprou):
    assert regras.comprou_pela_origem(estado, vinculados) is comprou


@pytest.mark.parametrize('evento, cap, esperado', [
    ('comecou', 3, ('comecou', 3)), ('terminou', '6', ('terminou', 6)), ('viu_oferta', 0, ('viu_oferta', 0)),
    ('comecou', 0, None), ('comecou', 16, None), ('comecou', 'x', None), ('drop table', 1, None),
])
def test_evento_valido(evento, cap, esperado):
    assert regras.evento_valido(evento, cap, dados.EVENTOS, 15) == esperado


def test_srt_vira_webvtt():
    srt = '﻿1\r\n00:00:01,500 --> 00:00:03,000\r\nTrês dias antes…\r\n\r\n2\r\n00:00:04,000 --> 00:00:06,250\r\nOi\r\nMaria\r\n'
    assert publicar.srt_para_vtt(srt) == ('WEBVTT\n\n00:00:01.500 --> 00:00:03.000\nTrês dias antes…\n\n'
                                          '00:00:04.000 --> 00:00:06.250\nOi\nMaria\n')


@pytest.mark.parametrize('nome, numero', [
    ('A Marmiteira - Capitulo 01.mp4', 1), ('A Marmiteira - Capitulo 15.mp4', 15), ('cap07.mp4', 7), ('final.mp4', None),
])
def test_numero_do_arquivo(nome, numero):
    assert publicar.numero_do_arquivo(nome) == numero


# ── Rotas ────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def http(monkeypatch):
    estado = {'pedidos': {}, 'vinculos': {}, 'eventos': [], 'criados': 0, 'cliques_novos': []}

    def pedido(guid, estado_id, pid, produto_id=23):
        p = {'id': pid, 'guid': guid, 'estado_id': estado_id, 'produto_id': produto_id}
        estado['pedidos'][guid] = p
        return p

    def criar(novela, atrib, plano):
        estado['criados'] += 1
        p = pedido(f'gnov{estado["criados"]:03d}', 1012, 700 + estado['criados'])
        estado['atrib'] = atrib
        return {'id': p['id'], 'guid': p['guid']}

    por_id = lambda pid: next((p for p in estado['pedidos'].values() if p['id'] == pid), None)  # noqa: E731
    monkeypatch.setattr(dados, 'novela_por_slug', lambda slug: dict(VENDA) if slug == 'marmiteira' else None)
    monkeypatch.setattr(dados, 'novela_do_pedido', lambda pid: dict(NOVELA) if por_id(pid) else None)
    monkeypatch.setattr(dados, 'capitulos', lambda nid: CAPS)
    monkeypatch.setattr(dados, 'capitulo', lambda nid, n: next((c for c in CAPS if c['numero'] == n), None))
    monkeypatch.setattr(dados, 'criar_pedido_assistindo', criar)
    monkeypatch.setattr(dados, 'registrar_evento', lambda pid, nid, ev, cap=0: estado['eventos'].append((pid, ev, cap)))
    monkeypatch.setattr(dados, 'atualizar_clique', lambda pid, atrib: estado['cliques_novos'].append(pid))
    monkeypatch.setattr(dados, 'pedidos_pagos_com_novela',
                        lambda ids, nid: [{'id': i} for i in ids if por_id(i) and por_id(i)['estado_id'] == 1000])
    monkeypatch.setattr(dados, 'clique_do_pago',
                        lambda pid: next((o for o, ds in estado['vinculos'].items() if pid in ds), None))
    monkeypatch.setattr(database, 'get_pedido_by_guid', lambda g: estado['pedidos'].get(g))
    monkeypatch.setattr(database, 'listar_pedidos_vinculados_pagos',
                        lambda pid: [por_id(i) for i in estado['vinculos'].get(pid, []) if por_id(i)['estado_id'] == 1000])
    monkeypatch.setattr(database, 'get_plano_venda', lambda pid, slug=None: {'id': 40, 'preco_promocional': 10.90})
    monkeypatch.setattr(database, 'get_config_cartao_produto', lambda pid: {'ativo': 1, 'max_parcelas': 2})
    monkeypatch.setattr(database, 'gravar_clique_pedido', lambda *a, **k: None)

    app = Flask(__name__)
    app.register_blueprint(rotas.bp)
    c = app.test_client()
    estado['pedido'] = pedido
    return c, estado


def _post(c, url, corpo, **headers):
    return c.post(url, json=corpo, headers={'Origin': 'http://localhost', 'User-Agent': UA, **headers})


def test_capitulo_gratis_vai_pelo_nginx_e_o_pago_nao_abre_sem_pedido(http):
    c, _ = http
    r = c.get('/novela/marmiteira/gratis/6.mp4')
    assert r.status_code == 200 and r.headers['X-Accel-Redirect'] == '/_novelas/marmiteira/cap06.mp4'
    assert r.data == b''   # o arquivo nunca passa pelo Gunicorn
    assert c.get('/novela/marmiteira/gratis/7.mp4').status_code == 404
    assert c.get('/novela/marmiteira/gratis/6.vtt').headers['X-Accel-Redirect'] == '/_novelas/marmiteira/cap06.vtt'
    assert c.get('/novela/outra/gratis/1.mp4').status_code == 404


def test_pedido_do_clique_so_abre_o_pago_depois_do_vinculo_pago(http):
    c, estado = http
    estado['pedido']('gclique1', 1012, 10)
    assert c.get('/novela/gclique1/cap/6.mp4').status_code == 200
    assert c.get('/novela/gclique1/cap/7.mp4').status_code == 404
    estado['pedido']('gpago001', 1003, 11)          # o rascunho do checkout, ainda não pago
    estado['vinculos'][10] = [11]
    assert c.get('/novela/gclique1/cap/7.mp4').status_code == 404
    estado['pedidos']['gpago001']['estado_id'] = 1000   # pagou
    r = c.get('/novela/gclique1/cap/15.mp4')
    assert r.status_code == 200 and r.headers['X-Accel-Redirect'] == '/_novelas/marmiteira/cap15.mp4'
    assert c.get('/novela/gpago001/cap/15.mp4').status_code == 200   # o link do e-mail (pedido pago)


@pytest.mark.parametrize('estado_id', [1, 3, 1003, 1008, 1009])
def test_pedido_de_outro_tipo_nao_abre_o_player(http, estado_id):
    c, estado = http
    estado['pedido']('goutro01', estado_id, 20)
    assert c.get('/novela/goutro01/cap/1.mp4').status_code == 404
    assert c.get('/novela/goutro01').status_code == 404


def test_player_mostra_os_cadeados_e_o_link_do_checkout_com_o_pedido(http):
    c, estado = http
    estado['pedido']('gclique1', 1012, 10)
    html = c.get('/novela/gclique1').get_data(as_text=True)
    assert html.count('class="cap trancado"') == 9 and html.count('class="cap"') == 6
    assert '/pay2/23?ref=gclique1' in html
    assert 'cartão em até 2x' in html and 'R$ 10,90' in html
    # A oferta vende o final, não a quantidade (16 a 18/12: a conta "R$ 1 por capítulo" afastava): sem "mais N
    # capítulos"; o subtítulo é por novela, com padrão.
    assert 'Descubra como essa história termina' in html and 'capítulos finais' not in html
    assert 'Assista o final' not in html and '9 capítulos' not in html


def test_subtitulo_da_oferta_vem_da_novela(http, monkeypatch):
    c, estado = http
    estado['pedido']('gclique1', 1012, 10)
    monkeypatch.setitem(NOVELA, 'oferta_subtitulo', 'Ela vai descobrir tudo')
    html = c.get('/novela/gclique1').get_data(as_text=True)
    assert 'Ela vai descobrir tudo' in html and 'Descubra como essa história termina' not in html


def test_destino_do_anuncio_nao_cria_pedido_ao_abrir(http):
    c, estado = http
    r = c.get('/novela/assistir/marmiteira?gclid=abc')
    assert r.status_code == 200 and estado['criados'] == 0
    assert '"/pay2/23"' in r.get_data(as_text=True)   # sem pedido ainda: a página põe o ?ref= depois
    assert c.get('/novela/assistir/nao-existe').status_code == 404


def test_iniciar_cria_o_pedido_com_a_atribuicao_e_grava_o_cookie(http):
    c, estado = http
    r = _post(c, '/api/v1/novela/iniciar', {'slug': 'marmiteira', 'gclid': 'g123', 'url': 'http://localhost/x'})
    assert r.status_code == 200 and r.json['guid'] == 'gnov001' and r.json['comprou'] is False
    assert estado['atrib']['gclid'] == 'g123'
    assert ('novela_marmiteira=gnov001' in r.headers['Set-Cookie'])
    assert (701, 'clicou', 0) in estado['eventos']


def test_iniciar_de_novo_reaproveita_o_pedido_e_o_anuncio_novo_vale(http):
    c, estado = http
    _post(c, '/api/v1/novela/iniciar', {'slug': 'marmiteira'})
    r = _post(c, '/api/v1/novela/iniciar', {'slug': 'marmiteira', 'guid': 'gnov001', 'gclid': 'novo'})
    assert r.json['guid'] == 'gnov001' and estado['criados'] == 1
    assert estado['cliques_novos'] == [701]


def test_iniciar_sem_origem_ou_de_robo_nao_cria_pedido(http):
    c, estado = http
    assert c.post('/api/v1/novela/iniciar', json={'slug': 'marmiteira'}).status_code == 400
    r = _post(c, '/api/v1/novela/iniciar', {'slug': 'marmiteira'}, **{'User-Agent': 'Googlebot/2.1'})
    assert r.json['guid'] is None and estado['criados'] == 0


def test_quem_ja_comprou_neste_aparelho_vai_direto_para_o_player(http):
    c, estado = http
    estado['pedido']('gclique1', 1012, 10)
    estado['pedido']('gpago001', 1000, 11)
    estado['vinculos'][10] = [11]
    c.set_cookie('novela_marmiteira', 'gclique1')
    r = c.get('/novela/assistir/marmiteira')
    assert r.status_code == 302 and r.headers['Location'].endswith('/novela/gclique1')


def test_evento_da_pagina_nao_grava_os_marcos_do_servidor(http):
    c, estado = http
    estado['pedido']('gclique1', 1012, 10)
    for ev, cap in [('comecou', 1), ('clicou', 0), ('checkout', 0), ('terminou', 99), ('viu_oferta', 0)]:
        assert c.post('/api/v1/novela/evento', json={'guid': 'gclique1', 'evento': ev, 'capitulo': cap}).status_code == 204
    assert estado['eventos'] == [(10, 'comecou', 1), (10, 'viu_oferta', 0)]


# ── Integração com o checkout e a Analytics ──────────────────────────────────────────────

def test_origem_do_checkout_so_aceita_o_pedido_do_clique_do_mesmo_produto(http):
    _, estado = http
    estado['pedido']('gclique1', 1012, 10)
    estado['pedido']('goutro01', 1012, 12, produto_id=11)
    estado['pedido']('gpago001', 1000, 11)
    assert integracao.origem_do_checkout('gclique1', 23)['id'] == 10
    assert integracao.origem_do_checkout('goutro01', 23) is None
    assert integracao.origem_do_checkout('gpago001', 23) is None
    assert integracao.origem_do_checkout("x' OR 1=1", 23) is None


def test_ligar_checkout_vincula_herda_o_clique_e_marca_o_funil(http, monkeypatch):
    _, estado = http
    feitos = []
    monkeypatch.setattr(database, 'gravar_vinculo_pedido', lambda o, d: feitos.append(('vinculo', o, d)))
    monkeypatch.setattr(database, 'copiar_atribuicao_pedido', lambda o, d: feitos.append(('atrib', o, d)))
    origem = estado['pedido']('gclique1', 1012, 10)
    integracao.ligar_checkout(origem, 55)
    assert feitos == [('vinculo', 10, 55), ('atrib', 10, 55)]
    assert (10, 'checkout', 0) in estado['eventos']


def test_novela_paga_so_para_pedido_pago(http):
    _, estado = http
    assert integracao.novela_paga(estado['pedido']('gpago001', 1000, 11))['caminho'] == '/novela/gpago001'
    assert integracao.novela_paga(estado['pedido']('gclique1', 1012, 10)) is None


def _ev(pid, evento):
    return {'pedido_id': pid, 'evento': evento}


def test_funil_analytics_total_retencao_e_origens(monkeypatch):
    pedidos = [{'id': 1, 'gclid': 'g1'}, {'id': 2, 'wbraid': 'w2'}, {'id': 3, 'fbc': 'fb.1', 'campaignid': '9'},
               {'id': 4}, {'id': 5}, {'id': 6, 'campaignid': '9', 'plataforma': 'meta'},   # 6: Meta sem fbclid
               {'id': 7, 'gclid': 'g7'}]   # 7: nasceu na Estante e voltou por um anúncio — vale o anúncio
    eventos = [_ev(1, 'viu_oferta'), _ev(2, 'viu_oferta'), _ev(4, 'viu_oferta'), _ev(4, 'quer_comprar'),
               _ev(4, 'checkout'), _ev(4, 'estante'), _ev(5, 'checkout'), _ev(7, 'estante')]
    capitulos = [{'evento': 'comecou', 'capitulo': 1, 'total': 2}, {'evento': 'terminou', 'capitulo': 1, 'total': 1},
                 {'evento': 'terminou', 'capitulo': 5, 'total': 1}]
    # A compra 90 está vinculada a dois cliques: conta uma vez, no primeiro.
    pagos = [{'origem_id': 4, 'id': 90, 'valor_pago': 10.90}, {'origem_id': 5, 'id': 90, 'valor_pago': 10.90}]
    monkeypatch.setattr(dados, 'funil', lambda *a: {'pedidos': pedidos, 'eventos': eventos, 'capitulos': capitulos,
                                                     'pagos': pagos})
    f = integracao.funil_analytics(23, None, None)
    assert f['cliques'] == 7 and f['viu_oferta'] == 3 and f['checkout'] == 2 and f['pagos'] == 1
    assert f['receita_por_clique'] == pytest.approx(10.90 / 7)
    assert f['capitulos'] == [{'numero': 1, 'comecou': 2, 'terminou': 1}, {'numero': 5, 'comecou': 0, 'terminou': 1}]
    por = {o['origem']: o for o in f['origens']}
    assert [o['origem'] for o in f['origens']] == ['estante', 'google', 'meta', 'sem_marca']
    assert por['estante']['cliques'] == 1 and por['estante']['pagos'] == 1 and por['estante']['receita'] == 10.90
    assert por['google']['cliques'] == 3 and por['google']['viu_oferta'] == 2 and por['google']['pagos'] == 0
    assert por['meta']['cliques'] == 2 and por['sem_marca']['checkout'] == 1 and por['sem_marca']['pagos'] == 0


@pytest.mark.parametrize('url,esperado', [
    ('https://lsnlivros.com.br/novela/assistir/marmiteira?de=estante', True),
    ('https://lsnlivros.com.br/novela/assistir/marmiteira?cap=2&de=estante&gclid=x', True),
    ('https://lsnlivros.com.br/novela/assistir/marmiteira?gclid=x', False),
    ('', False), (None, False),
])
def test_veio_da_estante(url, esperado):
    assert regras.veio_da_estante(url) is esperado


def test_estante_marca_so_o_pedido_que_nasce_por_ela(http):
    c, estado = http
    _post(c, '/api/v1/novela/iniciar', {'slug': 'marmiteira', 'url': 'http://localhost/novela/assistir/marmiteira?de=estante'})
    assert (701, 'estante', 0) in estado['eventos']
    _post(c, '/api/v1/novela/iniciar', {'slug': 'marmiteira', 'gclid': 'g', 'url': 'http://localhost/novela/assistir/marmiteira'})
    # o clique do anúncio que volta pela Estante continua do anúncio
    _post(c, '/api/v1/novela/iniciar', {'slug': 'marmiteira', 'guid': 'gnov002',
                                        'url': 'http://localhost/novela/assistir/marmiteira?de=estante'})
    assert (702, 'estante', 0) not in estado['eventos'] and estado['criados'] == 2


def test_estante_nao_vem_do_navegador(http):
    c, estado = http
    estado['pedido']('gclique1', 1012, 10)
    c.post('/api/v1/novela/evento', json={'guid': 'gclique1', 'evento': 'estante', 'capitulo': 0})
    assert estado['eventos'] == []


def test_capitulo_visto_depois_de_pagar_conta_no_pedido_do_clique(http):
    c, estado = http
    estado['pedido']('gclique1', 1012, 10)
    estado['pedido']('gpago001', 1000, 11)
    estado['vinculos'][10] = [11]
    estado['pedido']('gsemclq1', 1000, 12)   # compra sem o clique (ex.: link antigo): fica no próprio pedido
    c.post('/api/v1/novela/evento', json={'guid': 'gpago001', 'evento': 'terminou', 'capitulo': 9})
    c.post('/api/v1/novela/evento', json={'guid': 'gsemclq1', 'evento': 'terminou', 'capitulo': 9})
    assert estado['eventos'] == [(10, 'terminou', 9), (12, 'terminou', 9)]


def test_vitrine_da_estante_tira_a_novela_que_ela_ja_tem(monkeypatch):
    monkeypatch.setattr(dados, 'novelas_a_venda', lambda: [
        {'id': 1, 'slug': 'marmiteira', 'titulo': 'A Marmiteira', 'capitulos_gratis': 5},
        {'id': 2, 'slug': 'outra', 'titulo': 'Outra', 'capitulos_gratis': 4}])
    cards = integracao.novelas_para_oferecer([{'titulo': 'A Marmiteira'}])
    assert [c['href'] for c in cards] == ['/novela/assistir/outra?de=estante']
