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


# --- a conta do admin ----------------------------------------------------------------------------------------------

def test_admin_conta_pela_variante_do_rascunho_e_a_compra_por_lembrete_fica_no_video(monkeypatch):
    """Visita 1 (vídeo) voltou por lembrete para a página de sempre (quiz_progresso passou para musica-v2) e comprou
    a música e depois o clipe avulso: conta no Vídeo. Visita 2 (atual) parou no quiz. Visita 3 é QA."""
    respostas = {
        'q.pagina': [{'id': 1, 'variante': 'video', 'pagina': 'musica-v2', 'etapa': 30},
                     {'id': 2, 'variante': 'atual', 'pagina': 'musica-v2', 'etapa': 3},
                     {'id': 3, 'variante': 'video-forcado', 'pagina': 'musica-video', 'etapa': 1},
                     {'id': 4, 'variante': 'video', 'pagina': 'musica-video', 'etapa': 4}],
        'm.status': [{'id': 10, 'origem': 1, 'status': 'previa_pronta', 'liberada_em': '2026-12-31'}],
        'DISTINCT x.origem': [{'origem': 1, 'id': 500, 'valor_pago': 19.9, 'slug': 'musica'},
                              {'origem': 1, 'id': 501, 'valor_pago': 19.9, 'slug': 'clipe-avulso'}],
        'musica_geracoes': [{'origem': 1, 'geracoes': 2, 'creditos': 22, 'creditos_kie': 0}],
        'sms_envios': [{'origem': 1, 'partes': 3}],
    }

    def consulta(sql, params=None, **k):
        return next(v for chave, v in respostas.items() if chave in sql)
    monkeypatch.setattr(database.db, 'execute_query', consulta)
    import custos_variaveis
    monkeypatch.setattr(custos_variaveis, 'cotacao_apiframe', lambda: {'fator': 5.0})

    grupos = database.busca_teste_landing(17, '2026-12-31', '2026-12-31 23:59:59')
    assert [(g['variante'], g['teste']) for g in grupos] == [('atual', False), ('video', False), ('video', True)]
    atual, video, qa = grupos
    assert (atual['visitas'], atual['quiz'], atual['compraram'], atual['receita']) == (2 - 1, 1, 0, 0.0)
    assert video['visitas'] == 2 and video['quiz'] == 1 and video['quero_ver'] == 2 and video['play'] == 2
    assert video['terminou_quiz'] == 1 and video['previa'] == 1 and video['compraram'] == 1
    assert video['pedidos_pagos'] == 2 and video['clipe'] == 1 and video['receita'] == pytest.approx(39.8)
    assert video['geracoes'] == 2 and video['custo_gerador'] == pytest.approx(22 * 0.0099 * 5.0)
    assert video['custo_sms'] > 0
    assert video['margem_visita'] == pytest.approx((39.8 - video['custo']) / 2)
    assert qa['visitas'] == 1 and qa['compraram'] == 0
