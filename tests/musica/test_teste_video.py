"""Teste A/B da página em vídeo (docs/MUSICA_VIDEO.md "Teste A/B", musica/teste_video.py, migration 129): a ordem do
sorteio, a landing /musica/ servindo a variante (Flask de verdade, banco falso) e a conta do admin pela variante
gravada no rascunho (a compra que voltou por lembrete conta para o grupo sorteado)."""
import pytest

import database
from musica import rotas, teste_video
from tests.musica.test_rotas_idiomas import cliente  # noqa: F401  (fixture)

CHROME = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile Safari/604.1'


def _decidir(**k):
    base = dict(percentual=50, forcado=None, cookie=None, do_pedido=None, campanha=True, convite=False, robo=False,
                sorteio=lambda: 0.1)
    return teste_video.decidir(**{**base, **k})


# --- ordem do sorteio --------------------------------------------------------------------------------------------

def test_visita_de_anuncio_e_sorteada_e_grava_no_pedido_e_no_cookie():
    assert _decidir() == {'mostrar': 'video', 'gravar': 'video', 'cookie': 'video'}
    assert _decidir(sorteio=lambda: 0.9) == {'mostrar': 'atual', 'gravar': 'atual', 'cookie': 'atual'}


@pytest.mark.parametrize('extra', [dict(campanha=False), dict(convite=True), dict(percentual=0)])
def test_fora_do_teste_ve_a_atual_e_nada_e_gravado(extra):
    assert _decidir(**extra) == {'mostrar': 'atual', 'gravar': None, 'cookie': None}


def test_robo_e_sorteado_como_gente_mas_fica_fora_da_conta():
    """Robô sempre na atual seria cloaking (o revisor do Google Ads veria outra página): sorteia, sem gravar."""
    assert _decidir(robo=True) == {'mostrar': 'video', 'gravar': None, 'cookie': None}
    assert _decidir(robo=True, sorteio=lambda: 0.9) == {'mostrar': 'atual', 'gravar': None, 'cookie': None}
    assert _decidir(robo=True, cookie='video', do_pedido='video', sorteio=lambda: 0.9)['gravar'] is None


def test_recompra_fica_fora_mesmo_com_o_cookie_do_sorteio():
    assert _decidir(convite=True, cookie='video') == {'mostrar': 'atual', 'gravar': None, 'cookie': None}


def test_qa_forca_e_marca_fora_do_resultado_mesmo_com_o_teste_desligado():
    assert _decidir(percentual=0, forcado='video') == {'mostrar': 'video', 'gravar': 'video-forcado',
                                                       'cookie': 'video-forcado'}
    assert _decidir(percentual=0, cookie='atual-forcado') == {'mostrar': 'atual', 'gravar': 'atual-forcado',
                                                              'cookie': None}


def test_desligar_vale_ate_para_quem_ja_foi_sorteada():
    assert _decidir(percentual=0, cookie='video', do_pedido='video')['mostrar'] == 'atual'


def test_variante_do_pedido_vence_o_cookie_e_o_sorteio():
    assert _decidir(do_pedido='atual', cookie='video') == {'mostrar': 'atual', 'gravar': None, 'cookie': None}
    # sem cookie (outro aparelho com o mesmo rascunho): devolve o cookie do grupo
    assert _decidir(do_pedido='atual') == {'mostrar': 'atual', 'gravar': None, 'cookie': 'atual'}


def test_cookie_segura_o_grupo_mesmo_sem_anuncio_e_grava_no_rascunho_novo():
    assert _decidir(cookie='video', campanha=False, sorteio=lambda: 0.9) == {'mostrar': 'video', 'gravar': 'video',
                                                                           'cookie': None}


def test_cookie_estranho_e_ignorado():
    assert _decidir(cookie='hack', sorteio=lambda: 0.9)['mostrar'] == 'atual'


# --- a landing /musica/ -------------------------------------------------------------------------------------------

@pytest.fixture
def banco(monkeypatch):
    """Rascunho 77, variante gravada em memória; percentual do teste ajustável."""
    estado = {'percentual': 50, 'variante': None, 'gravadas': []}
    monkeypatch.setattr(rotas, '_rascunho_do_funil', lambda: 77)
    monkeypatch.setattr(rotas, '_teste_ligado_pct', lambda: estado['percentual'])
    monkeypatch.setattr(database, 'get_variante_landing', lambda pid: estado['variante'])

    def gravar(pid, variante):
        estado['gravadas'].append(variante)
        if estado['variante'] is None or variante.endswith('-forcado'):
            estado['variante'] = variante
    monkeypatch.setattr(database, 'gravar_variante_landing', gravar)
    return estado


def _eh_video(r):
    return 'id="fala"' in r.get_data(as_text=True)


def test_landing_sorteada_para_o_video_serve_a_pagina_em_video_no_mesmo_endereco(cliente, banco, monkeypatch):  # noqa: F811
    monkeypatch.setattr(teste_video.random, 'random', lambda: 0.1)
    r = cliente.get('/musica/?gclid=abc', headers={'User-Agent': CHROME})
    assert r.status_code == 200 and _eh_video(r)
    assert '"musica-video"' in r.get_data(as_text=True)   # o funil do vídeo grava na página certa
    assert banco['gravadas'] == ['video']
    assert any(c.startswith('musica_ab_17=video;') for c in r.headers.getlist('Set-Cookie'))
    # volta (F5, outro dia com o mesmo rascunho): continua no vídeo, sem sortear de novo
    monkeypatch.setattr(teste_video.random, 'random', lambda: 0.9)
    assert _eh_video(cliente.get('/musica/', headers={'User-Agent': CHROME}))
    assert banco['gravadas'] == ['video']


def test_landing_sorteada_para_a_atual_e_a_de_sempre(cliente, banco, monkeypatch):  # noqa: F811
    monkeypatch.setattr(teste_video.random, 'random', lambda: 0.9)
    r = cliente.get('/musica/?gclid=abc', headers={'User-Agent': CHROME})
    assert not _eh_video(r) and 'Pra quem é a música?' in r.get_data(as_text=True)
    assert banco['gravadas'] == ['atual']


@pytest.mark.parametrize('caminho', ['/musica/', '/musica/?origem=convite&x=1'])
def test_sem_anuncio_e_convite_ficam_fora(cliente, banco, monkeypatch, caminho):  # noqa: F811
    monkeypatch.setattr(teste_video.random, 'random', lambda: 0.1)
    monkeypatch.setattr(rotas.regras, 'origem_valida', lambda o: o or None)
    assert not _eh_video(cliente.get(caminho, headers={'User-Agent': CHROME}))
    assert banco['gravadas'] == []


def test_robo_do_google_cai_no_sorteio_sem_entrar_na_conta(cliente, banco, monkeypatch):  # noqa: F811
    monkeypatch.setattr(teste_video.random, 'random', lambda: 0.1)
    r = cliente.get('/musica/?gclid=abc', headers={'User-Agent': 'AdsBot-Google (+http://www.google.com/adsbot.html)'})
    assert _eh_video(r) and banco['gravadas'] == []
    assert not any(c.startswith('musica_ab_') for c in r.headers.getlist('Set-Cookie'))


def test_teste_desligado_nem_consulta_o_pedido(cliente, banco, monkeypatch):  # noqa: F811
    banco['percentual'] = 0
    monkeypatch.setattr(database, 'get_variante_landing', lambda pid: pytest.fail('consultou o pedido'))
    cliente.set_cookie('musica_ab_17', 'video')
    assert not _eh_video(cliente.get('/musica/?gclid=abc', headers={'User-Agent': CHROME}))


def test_qa_e_v2_direto_ficam_fora_do_resultado(cliente, banco):  # noqa: F811
    banco['percentual'] = 0
    assert _eh_video(cliente.get('/musica/?ab=video', headers={'User-Agent': CHROME}))
    assert banco['gravadas'] == ['video-forcado']
    banco['gravadas'].clear()
    banco['variante'] = None   # outro rascunho, ainda sem grupo
    assert _eh_video(cliente.get('/musica/v2', headers={'User-Agent': CHROME}))
    assert banco['gravadas'] == ['video-forcado']


def test_v2_direto_nao_tira_do_grupo_quem_ja_foi_sorteada(cliente, banco):  # noqa: F811
    banco['variante'] = 'atual'
    assert _eh_video(cliente.get('/musica/v2', headers={'User-Agent': CHROME}))
    assert banco['gravadas'] == [] and banco['variante'] == 'atual'


def test_mexico_nao_entra_no_teste(cliente, banco, monkeypatch):  # noqa: F811
    monkeypatch.setattr(teste_video.random, 'random', lambda: 0.1)
    r = cliente.get('/mx/cancion/?gclid=abc&ab=video', headers={'User-Agent': CHROME})
    assert r.status_code == 200 and not _eh_video(r) and banco['gravadas'] == []


def test_erro_no_banco_do_teste_mostra_a_landing_de_sempre(cliente, monkeypatch):  # noqa: F811
    def quebra(*a, **k):
        raise RuntimeError('banco fora')
    monkeypatch.setattr(database, 'get_teste_landing', quebra)
    r = cliente.get('/musica/?gclid=abc', headers={'User-Agent': CHROME})
    assert r.status_code == 200 and not _eh_video(r)


META = '/musica/?utm_source=meta&gad_campaignid=120231&fbclid=IwAR0abc'


@pytest.mark.parametrize('caminho', [META, '/musica/?utm_source=meta&gad_campaignid=120231'])
def test_visita_da_meta_e_sorteada_e_usa_o_mesmo_rascunho(cliente, banco, monkeypatch, caminho):  # noqa: F811
    """A Meta entrou no teste em 01/2027 (com ou sem fbclid, como meta_clique.clique_meta). O vídeo usa o rascunho da
    chegada (o que guarda a campanha e o fbc), então a venda continua indo para a API de Conversões da Meta."""
    monkeypatch.setattr(teste_video.random, 'random', lambda: 0.1)
    r = cliente.get(caminho, headers={'User-Agent': CHROME})
    assert _eh_video(r) and banco['gravadas'] == ['video']
    assert any(c.startswith('pedido_web_17=77;') for c in r.headers.getlist('Set-Cookie'))


@pytest.mark.parametrize('caminho', ['/musica/?utm_source=meta', '/musica/?utm_source=meta&gad_campaignid=abc',
                                     '/musica/?fbclid=IwAR0abc'])
def test_meta_sem_campanha_valida_fica_fora(cliente, banco, monkeypatch, caminho):  # noqa: F811
    monkeypatch.setattr(teste_video.random, 'random', lambda: 0.1)
    assert not _eh_video(cliente.get(caminho, headers={'User-Agent': CHROME}))
    assert banco['gravadas'] == []


@pytest.mark.parametrize('cabecalho', [{'Sec-Purpose': 'prefetch'}, {'Sec-Purpose': 'prefetch;prerender'},
                                       {'Purpose': 'prefetch'}, {'X-Purpose': 'preview'}])
def test_pre_carregamento_do_app_cai_no_sorteio_sem_entrar_na_conta(cliente, banco, monkeypatch, cabecalho):  # noqa: F811
    """O app do Instagram/Facebook pode abrir a página antes do clique: não é visita (nunca daria o play)."""
    monkeypatch.setattr(teste_video.random, 'random', lambda: 0.1)
    r = cliente.get(META, headers={'User-Agent': CHROME, **cabecalho})
    assert _eh_video(r) and banco['gravadas'] == []


def test_robo_da_meta_cai_no_sorteio_sem_entrar_na_conta(cliente, banco, monkeypatch):  # noqa: F811
    """O revisor de anúncios da Meta vê o que as pessoas veem (nada de cloaking), sem virar visita."""
    monkeypatch.setattr(teste_video.random, 'random', lambda: 0.1)
    r = cliente.get(META, headers={'User-Agent': 'facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)'})
    assert _eh_video(r) and banco['gravadas'] == []
    assert not any(c.startswith('musica_ab_') for c in r.headers.getlist('Set-Cookie'))


# --- a conta do admin ----------------------------------------------------------------------------------------------

def test_admin_conta_pela_variante_do_rascunho_e_a_compra_por_lembrete_fica_no_video(monkeypatch):
    """Visita 1 (vídeo) voltou por lembrete para a página de sempre (quiz_progresso passou para musica-v2) e comprou
    a música e depois o clipe avulso: conta no Vídeo. Visita 2 (atual) parou no quiz. Visita 3 é QA."""
    respostas = {
        'q.pagina': [{'id': 1, 'variante': 'video', 'pagina': 'musica-v2', 'etapa': 30, 'gclid': 'g1'},
                     {'id': 2, 'variante': 'atual', 'pagina': 'musica-v2', 'etapa': 3, 'gclid': 'g2'},
                     {'id': 3, 'variante': 'video-forcado', 'pagina': 'musica-video', 'etapa': 1},
                     {'id': 4, 'variante': 'video', 'pagina': 'musica-video', 'etapa': 4, 'gclid': 'g4'}],
        'm.status': [{'id': 10, 'origem': 1, 'status': 'previa_pronta', 'liberada_em': '2026-12-31'}],
        'DISTINCT x.origem': [{'origem': 1, 'id': 500, 'valor_pago': 19.9, 'slug': 'musica'},
                              {'origem': 1, 'id': 501, 'valor_pago': 19.9, 'slug': 'clipe-avulso'}],
        'musica_geracoes': [{'origem': 1, 'geracoes': 2, 'creditos': 22, 'creditos_kie': 0}],
        'sms_envios': [{'origem': 1, 'partes': 3}],
        'GROUP BY o.campaignid': [], 'orcamento_campanha': [],
    }

    def consulta(sql, params=None, **k):
        return next(v for chave, v in respostas.items() if chave in sql)
    monkeypatch.setattr(database.db, 'execute_query', consulta)
    import custos_variaveis
    monkeypatch.setattr(custos_variaveis, 'cotacao_apiframe', lambda: {'fator': 5.0})

    grupos = database.busca_teste_landing(17, '2026-12-31', '2026-12-31 23:59:59')
    assert [(g['variante'], g['teste'], g['canal']) for g in grupos] == [
        ('atual', False, 'todos'), ('video', False, 'todos'), ('atual', False, 'google'), ('video', False, 'google'),
        ('video', True, 'todos')]
    atual, video, atual_google, video_google, qa = grupos
    assert {k: video[k] for k in ('visitas', 'compraram', 'receita')} == \
        {k: video_google[k] for k in ('visitas', 'compraram', 'receita')}
    assert (atual['visitas'], atual['quiz'], atual['compraram'], atual['receita']) == (2 - 1, 1, 0, 0.0)
    assert video['visitas'] == 2 and video['quiz'] == 1 and video['quero_ver'] == 2 and video['play'] == 2
    assert video['terminou_quiz'] == 1 and video['previa'] == 1 and video['compraram'] == 1
    assert video['pedidos_pagos'] == 2 and video['clipe'] == 1 and video['receita'] == pytest.approx(39.8)
    assert video['geracoes'] == 2 and video['custo_gerador'] == pytest.approx(22 * 0.0099 * 5.0)
    assert video['custo_sms'] > 0
    assert video['margem_visita'] == pytest.approx((39.8 - video['custo']) / 2)
    assert qa['visitas'] == 1 and qa['compraram'] == 0


def test_admin_separa_google_e_meta_e_calcula_o_lucro_com_o_anuncio(monkeypatch):
    """Google e Meta em linhas próprias (o canal sai do rascunho, não do cadastro: 'meta' pelo fbc ou pela campanha
    cadastrada como meta; o rascunho grava '' e não NULL no gclid). Anúncio da visita = investimento do dia da
    campanha ÷ todas as visitas dela no dia; campanha sem investimento no dia vira aviso, não custo zero."""
    respostas = {
        'q.pagina': [
            {'id': 1, 'variante': 'atual', 'pagina': 'musica-v2', 'etapa': 30, 'gclid': 'g1', 'campaignid': 'G',
             'dia': '2027-01-02'},
            {'id': 2, 'variante': 'video', 'pagina': 'musica-video', 'etapa': 4, 'gclid': '', 'fbc': 'fb.1.1.x',
             'campaignid': 'M', 'dia': '2027-01-02'},
            {'id': 3, 'variante': 'atual', 'pagina': 'musica-v2', 'etapa': 1, 'gclid': '', 'fbc': None,
             'campaignid': 'M2', 'plataforma': 'meta', 'dia': '2027-01-02'},
            {'id': 4, 'variante': 'video', 'pagina': 'musica-video', 'etapa': 1, 'gclid': 'g4', 'campaignid': 'SEM',
             'dia': '2027-01-02'},
            # voltou pelo cookie do sorteio, sem clique: sem anúncio a cobrar e fora do aviso "sem custo"
            {'id': 5, 'variante': 'video', 'pagina': 'musica-video', 'etapa': 1, 'gclid': '', 'campaignid': '',
             'dia': '2027-01-02'}],
        'm.status': [{'id': 10, 'origem': 1, 'status': 'previa_pronta', 'liberada_em': '2027-01-02'}],
        'DISTINCT x.origem': [{'origem': 1, 'id': 500, 'valor_pago': 100.0, 'slug': 'musica'}],
        'musica_geracoes': [],
        'sms_envios': [],
        'GROUP BY o.campaignid': [{'campaignid': 'G', 'dia': '2027-01-02', 'n': 4},
                                  {'campaignid': 'M', 'dia': '2027-01-02', 'n': 2},
                                  {'campaignid': 'M2', 'dia': '2027-01-02', 'n': 5},
                                  {'campaignid': 'SEM', 'dia': '2027-01-02', 'n': 3}],
        'orcamento_campanha': [{'campaignid': 'G', 'data': '2027-01-02', 'valor_investido': 20.0},
                               {'campaignid': 'M', 'data': '2027-01-02', 'valor_investido': 3.0},
                               {'campaignid': 'M2', 'data': '2027-01-02', 'valor_investido': 10.0}],
    }

    sqls = []

    def consulta(sql, params=None, **k):
        sqls.append(sql)
        return next(v for chave, v in respostas.items() if chave in sql)
    monkeypatch.setattr(database.db, 'execute_query', consulta)

    grupos = {(g['canal'], g['variante']): g for g in database.busca_teste_landing(17, '2027-01-02', '2027-01-02 23:59:59',
                                                                                   taxa_imposto=10)}
    assert set(grupos) == {('todos', 'atual'), ('todos', 'video'), ('google', 'atual'), ('google', 'video'),
                           ('meta', 'atual'), ('meta', 'video'), ('outro', 'video')}
    g_atual = grupos[('google', 'atual')]
    assert g_atual['custo_anuncio'] == pytest.approx(5.0)            # 20 ÷ 4 visitas da campanha no dia
    assert g_atual['lucro'] == pytest.approx(100.0 - 5.0 - 10.0)     # receita − anúncio − imposto de 10%
    assert g_atual['lucro_visita'] == pytest.approx(85.0)
    assert grupos[('meta', 'video')]['custo_anuncio'] == pytest.approx(1.5)   # pelo fbc
    assert grupos[('meta', 'atual')]['custo_anuncio'] == pytest.approx(2.0)   # pelo cadastro (sem fbc)
    sem = grupos[('google', 'video')]
    assert sem['visitas_sem_custo'] == 1 and sem['custo_anuncio'] == 0.0
    volta = grupos[('outro', 'video')]
    assert volta['visitas_sem_custo'] == 0 and volta['visitas_sem_campanha'] == 1 and volta['custo_anuncio'] == 0.0
    assert grupos[('todos', 'video')]['visitas_sem_custo'] == 1
    # o divisor do anúncio só conta visitas sorteadas (robô e pedido do checkout também têm a campanha)
    divisor = next(q for q in sqls if 'GROUP BY o.campaignid' in q)
    assert 'variante_landing IS NOT NULL' in divisor and "NOT LIKE '%%-forcado'" in divisor
    todos = grupos[('todos', 'atual')]
    assert todos['visitas'] == 2 and todos['custo_anuncio'] == pytest.approx(7.0) and todos['receita'] == 100.0


def test_dia_em_que_o_canal_ou_o_teste_entrou_fica_sem_anuncio(monkeypatch):
    """01/01/2027: a Meta entrou às 23h41 e o gasto do dia inteiro (R$ 399) caiu sobre as 2 visitas sorteadas. No dia
    em que o canal (teste_video.CANAL_ENTROU_EM) ou o teste (teste_landing.inicio) entrou, as visitas ficam "em dia
    parcial", sem anúncio; do dia seguinte em diante, custo normal."""
    import datetime as dt
    respostas = {
        'q.pagina': [
            {'id': 1, 'variante': 'video', 'pagina': 'musica-video', 'etapa': 1, 'gclid': '', 'fbc': 'fb.1.1.a',
             'campaignid': 'M', 'dia': dt.date(2027, 1, 1)},
            {'id': 2, 'variante': 'video', 'pagina': 'musica-video', 'etapa': 1, 'gclid': '', 'fbc': 'fb.1.1.b',
             'campaignid': 'M', 'dia': dt.date(2027, 1, 2)},
            {'id': 3, 'variante': 'atual', 'pagina': 'musica-v2', 'etapa': 1, 'gclid': 'g', 'campaignid': 'G',
             'dia': dt.date(2027, 1, 5)},
            {'id': 4, 'variante': 'atual', 'pagina': 'musica-v2', 'etapa': 1, 'gclid': 'g', 'campaignid': 'G',
             'dia': dt.date(2027, 1, 6)}],
        'm.status': [], 'DISTINCT x.origem': [], 'musica_geracoes': [], 'sms_envios': [],
        'GROUP BY o.campaignid': [{'campaignid': 'M', 'dia': dt.date(2027, 1, 1), 'n': 1},
                                  {'campaignid': 'M', 'dia': dt.date(2027, 1, 2), 'n': 1},
                                  {'campaignid': 'G', 'dia': dt.date(2027, 1, 5), 'n': 1},
                                  {'campaignid': 'G', 'dia': dt.date(2027, 1, 6), 'n': 1}],
        'orcamento_campanha': [{'campaignid': 'M', 'data': dt.date(2027, 1, 1), 'valor_investido': 399.0},
                               {'campaignid': 'M', 'data': dt.date(2027, 1, 2), 'valor_investido': 0.6},
                               {'campaignid': 'G', 'data': dt.date(2027, 1, 5), 'valor_investido': 300.0},
                               {'campaignid': 'G', 'data': dt.date(2027, 1, 6), 'valor_investido': 0.5}],
    }
    monkeypatch.setattr(database.db, 'execute_query',
                        lambda sql, params=None, **k: next(v for c, v in respostas.items() if c in sql))
    # o teste foi desligado e religado em 05/01 às 15h: 05/01 é parcial para todos os canais
    grupos = {(g['canal'], g['variante']): g for g in database.busca_teste_landing(
        17, '2027-01-01', '2027-01-06 23:59:59', inicio_teste=dt.datetime(2027, 1, 5, 15, 0))}
    meta = grupos[('meta', 'video')]
    assert meta['visitas'] == 2 and meta['visitas_dia_parcial'] == 1 and meta['custo_anuncio'] == pytest.approx(0.6)
    google = grupos[('google', 'atual')]
    assert google['visitas_dia_parcial'] == 1 and google['custo_anuncio'] == pytest.approx(0.5)
    assert google['visitas_sem_custo'] == 0


def test_visita_da_meta_sem_fbc_tambem_fica_em_dia_parcial(monkeypatch):
    """No dia em que a Meta entrou, a visita da campanha M sem fbc (canal 'outro') não pode ficar com o gasto do dia."""
    import datetime as dt
    d = dt.date(2027, 1, 1)
    respostas = {
        'q.pagina': [
            {'id': 1, 'variante': 'video', 'pagina': 'musica-video', 'etapa': 1, 'gclid': '', 'fbc': 'fb.1.1.a',
             'campaignid': 'M', 'dia': d},
            {'id': 2, 'variante': 'video', 'pagina': 'musica-video', 'etapa': 1, 'gclid': '', 'fbc': None,
             'campaignid': 'M', 'dia': d}],
        'm.status': [], 'DISTINCT x.origem': [], 'musica_geracoes': [], 'sms_envios': [],
        'GROUP BY o.campaignid': [{'campaignid': 'M', 'dia': d, 'n': 2}],
        'orcamento_campanha': [{'campaignid': 'M', 'data': d, 'valor_investido': 399.0}],
    }
    monkeypatch.setattr(database.db, 'execute_query',
                        lambda sql, params=None, **k: next(v for c, v in respostas.items() if c in sql))
    grupos = {(g['canal'], g['variante']): g for g in database.busca_teste_landing(17, '2027-01-01', '2027-01-01 23:59:59')}
    assert grupos[('outro', 'video')]['visitas_dia_parcial'] == 1
    assert grupos[('todos', 'video')]['custo_anuncio'] == 0.0


def test_dia_inteiro_de_teste():
    import datetime as dt
    entrou = dt.datetime(2026, 12, 31, 19, 57)
    assert not database._dia_inteiro_de_teste('google', dt.date(2026, 12, 31), entrou)
    assert database._dia_inteiro_de_teste('google', dt.date(2027, 1, 1), entrou)
    assert not database._dia_inteiro_de_teste('meta', dt.date(2027, 1, 1), entrou)   # a Meta entrou às 23h41
    assert database._dia_inteiro_de_teste('meta', '2027-01-02', entrou)
    assert database._dia_inteiro_de_teste('outro', dt.date(2027, 1, 1), None)
    # religado em 06/01: 31/12 (começo do teste) continua parcial, 01/01 a 05/01 inteiros, 06/01 parcial
    religado = dt.datetime(2027, 1, 6, 10, 0)
    assert not database._dia_inteiro_de_teste('google', dt.date(2026, 12, 31), religado)
    assert database._dia_inteiro_de_teste('google', dt.date(2027, 1, 3), religado)
    assert not database._dia_inteiro_de_teste('google', dt.date(2027, 1, 6), religado)
