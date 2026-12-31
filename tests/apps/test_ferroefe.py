"""Ferro e Fé (/app/ferroefe/): limite de aparelhos, token sem trecho bloqueado pelo nginx, mídia protegida
(X-Accel-Redirect, cache de 60 s da autorização), conteúdo lido de storage e aviso de sessão derrubada."""
import datetime
import json
import os

import pytest
from flask import Flask

import apps
from apps._nucleo import auth, licenca as lic
from apps.ferroefe import conteudo

HOJE = datetime.date(2026, 12, 30)
AGORA = datetime.datetime(2026, 12, 30, 10, 0)


# ---------------------------------------------------------------- limite de aparelhos

class BancoSessoes:
    """apps_sessoes em memória: lista de dicts {token_hash, cliente_id, expira_em, criado_em}."""
    def __init__(self, sessoes=()):
        self.sessoes = [dict(s) for s in sessoes]
        self._ultimo = []

    def get_cursor(self):
        banco = self

        class C:
            def __enter__(s):
                return s

            def __exit__(s, *a):
                return False

            def execute(s, sql, params=()):
                if sql.startswith('INSERT INTO apps_sessoes'):
                    banco.sessoes.append({'token_hash': params[0], 'cliente_id': params[1], 'expira_em': params[2],
                                          'criado_em': AGORA})
                elif sql.startswith('SELECT token_hash FROM apps_sessoes'):
                    cid, novo, agora = params
                    linhas = [x for x in banco.sessoes
                              if x['cliente_id'] == cid and x['token_hash'] != novo and x['expira_em'] > agora]
                    banco._ultimo = sorted(linhas, key=lambda x: x['criado_em'], reverse=True)
                elif sql.startswith('DELETE FROM apps_sessoes WHERE cliente_id'):
                    cid, agora = params
                    banco.sessoes = [x for x in banco.sessoes if not (x['cliente_id'] == cid and x['expira_em'] <= agora)]
                elif sql.startswith('DELETE FROM apps_sessoes WHERE token_hash IN'):
                    banco.sessoes = [x for x in banco.sessoes if x['token_hash'] not in params]
                else:
                    raise AssertionError(sql)

            def fetchall(s):
                return banco._ultimo
        return C()


def _sessao(nome, cid=7, minutos_atras=0, vencida=False):
    return {'token_hash': nome, 'cliente_id': cid,
            'expira_em': AGORA + datetime.timedelta(days=-1 if vencida else 30),
            'criado_em': AGORA - datetime.timedelta(minutes=minutos_atras)}


@pytest.fixture
def sessoes(monkeypatch):
    def fazer(lista):
        b = BancoSessoes(lista)
        monkeypatch.setattr(auth, 'db', b)
        monkeypatch.setattr(auth.datas, 'agora', lambda: AGORA)
        return b
    return fazer


def test_terceira_entrada_derruba_a_mais_antiga(sessoes):
    b = sessoes([_sessao('antiga', minutos_atras=60), _sessao('media', minutos_atras=10)])
    auth.criar_sessao(7, manter=2)
    nomes = {s['token_hash'] for s in b.sessoes}
    assert 'antiga' not in nomes and 'media' in nomes and len(nomes) == 2


def test_sessao_vencida_nao_ocupa_vaga(sessoes):
    b = sessoes([_sessao('vencida', minutos_atras=1, vencida=True), _sessao('celular', minutos_atras=60)])
    auth.criar_sessao(7, manter=2)
    nomes = {s['token_hash'] for s in b.sessoes}
    assert 'celular' in nomes and 'vencida' not in nomes and len(nomes) == 2


def test_nova_sessao_nunca_e_apagada_mesmo_no_mesmo_segundo(sessoes):
    b = sessoes([_sessao('outra', minutos_atras=0)])
    auth.criar_sessao(7, manter=1)
    assert len(b.sessoes) == 1 and b.sessoes[0]['token_hash'] != 'outra'


def test_sem_limite_nao_apaga_nada_e_nao_mexe_em_outra_cliente(sessoes):
    b = sessoes([_sessao('a', minutos_atras=3), _sessao('b', minutos_atras=2), _sessao('x', cid=8, minutos_atras=9)])
    auth.criar_sessao(7)
    assert len(b.sessoes) == 4
    auth.criar_sessao(7, manter=2)
    assert any(s['token_hash'] == 'x' for s in b.sessoes)


@pytest.mark.parametrize('licencas, esperado', [
    (['fatia', 'ferroefe'], 2),      # entrar pelo Fatia não escapa do limite do Ferro e Fé
    (['ferroefe'], 2),
    (['fatia'], None),
    ([], None),
    (['app-que-saiu', 'fatia'], None),
])
def test_limite_vem_das_licencas_da_cliente(monkeypatch, licencas, esperado):
    monkeypatch.setattr(lic, 'listar_licencas_do_cliente', lambda cid: [{'app_slug': s} for s in licencas])
    assert auth.limite_sessoes(7) == esperado


def test_token_de_url_sem_trecho_que_o_nginx_bloqueia(monkeypatch):
    sorteios = iter(['abcAWSxyz', 'ab-wp-cd', 'xyz_Dump1', 'limpo-123'])
    monkeypatch.setattr(auth.secrets, 'token_urlsafe', lambda n: next(sorteios))
    assert auth.token_para_url() == 'limpo-123'


# ---------------------------------------------------------------- conteúdo (storage)

@pytest.fixture
def pasta(tmp_path, monkeypatch):
    (tmp_path / 'audio').mkdir()
    musicas = {
        'raw': [{'e': 'Épico viking', 't': 'Trezentos', 'r': 'Juízes 7', 'm': 'P', 'f': '', 'k': 'trezentos', 'd': 150},
                {'e': 'Rock', 't': 'Inabalável', 'r': 'Salmo 62:6', 'm': 'P', 'f': '', 'k': 'inabalavel', 'd': 180},
                {'e': 'Rock', 't': 'Ruim', 'r': '', 'm': 'P', 'f': '', 'k': '../etc/passwd', 'd': 1}],
        'sinc': {'inabalavel': [[1.5, 'Já contaram minha queda']]},
    }
    (tmp_path / 'musicas.json').write_text(json.dumps(musicas), encoding='utf-8')
    (tmp_path / 'palavras.json').write_text(json.dumps([{'t': 'Inabalável', 'r': 'Salmo 62:6', 'v': '...'}]), encoding='utf-8')
    for k in ('trezentos', 'inabalavel'):
        (tmp_path / 'audio' / f'{k}.mp3').write_bytes(b'ID3')
    os.utime(tmp_path / 'audio' / 'inabalavel.mp3', (1_800_000_000, 1_800_000_000))
    monkeypatch.setattr(conteudo, 'PASTA', tmp_path)
    monkeypatch.setattr(conteudo, 'AMOSTRAS', ('inabalavel',))   # as de verdade mudam com os anúncios
    conteudo._carregar.cache_clear()
    yield tmp_path
    conteudo._carregar.cache_clear()


def test_conteudo_renomeia_estilo_e_descarta_nome_invalido(pasta):
    ms = conteudo.musicas()
    assert [m['k'] for m in ms] == ['trezentos', 'inabalavel']
    assert ms[0]['e'] == 'Épico de guerra'
    assert 'sinc' not in ms[0] and conteudo.letra('inabalavel') == [[1.5, 'Já contaram minha queda']]
    assert conteudo.musica('inabalavel')['ver'] == 1_800_000_000
    assert [m['k'] for m in conteudo.amostras()] == ['inabalavel']


def test_conteudo_relido_quando_o_arquivo_muda(pasta):
    assert len(conteudo.musicas()) == 2
    dados = json.loads((pasta / 'musicas.json').read_text(encoding='utf-8'))
    dados['raw'] = dados['raw'][:1]
    (pasta / 'musicas.json').write_text(json.dumps(dados), encoding='utf-8')
    os.utime(pasta / 'musicas.json', (1_900_000_000, 1_900_000_000))
    assert len(conteudo.musicas()) == 1


def test_versao_da_letra_muda_com_a_letra(pasta):
    antes = conteudo.musica('inabalavel')['vl']
    assert conteudo.musica('trezentos')['vl'] != antes   # sem letra também tem versão
    dados = json.loads((pasta / 'musicas.json').read_text(encoding='utf-8'))
    dados['sinc']['inabalavel'] = [[1.5, 'Já contaram minha queda, corrigida']]
    (pasta / 'musicas.json').write_text(json.dumps(dados), encoding='utf-8')
    os.utime(pasta / 'musicas.json', (1_900_000_000, 1_900_000_000))
    assert conteudo.musica('inabalavel')['vl'] != antes
    assert conteudo.musica('inabalavel')['ver'] == 1_800_000_000   # o áudio não mudou


def test_mp3_trocado_sem_mexer_no_json_aparece_no_minuto_seguinte(pasta, monkeypatch):
    relogio = [1_000_000.0]
    monkeypatch.setattr(conteudo.time, 'time', lambda: relogio[0])
    assert conteudo.musica('inabalavel')['ver'] == 1_800_000_000
    os.utime(pasta / 'audio' / 'inabalavel.mp3', (1_850_000_000, 1_850_000_000))
    assert conteudo.musica('inabalavel')['ver'] == 1_800_000_000   # mesmo minuto: cache
    relogio[0] += 60
    assert conteudo.musica('inabalavel')['ver'] == 1_850_000_000


def test_sem_pasta_nao_derruba(tmp_path, monkeypatch):
    monkeypatch.setattr(conteudo, 'PASTA', tmp_path / 'nao-existe')
    conteudo._carregar.cache_clear()
    assert conteudo.musicas() == [] and conteudo.letra('x') == []
    conteudo._carregar.cache_clear()


# ---------------------------------------------------------------- rotas

@pytest.fixture
def cliente_http(monkeypatch, pasta):
    estado = {'cliente': None, 'licenca': None, 'consultas': 0}

    def da_sessao(token):
        estado['consultas'] += 1
        return estado['cliente'] if token else None
    monkeypatch.setattr(auth, 'cliente_da_sessao', da_sessao)
    monkeypatch.setattr(lic, 'buscar_licenca', lambda cid, slug: estado['licenca'] if slug == 'ferroefe' else None)
    monkeypatch.setattr(lic, 'registrar_acesso', lambda cid, slug: None)
    monkeypatch.setattr(lic, 'produto_de_origem', lambda cid, slug: None)
    monkeypatch.setattr(lic.datas, 'hoje', lambda: HOJE)
    import apps.ferroefe.rotas as rotas
    monkeypatch.setattr(rotas, 'link_compra', lambda: '/pay/99?plano=anual')
    auth._CACHE_MIDIA.clear()
    flask_app = Flask(__name__)
    apps.registrar(flask_app)
    c = flask_app.test_client()
    c.set_cookie(auth.COOKIE, 'token-teste', path='/app/')
    yield c, estado
    auth._CACHE_MIDIA.clear()


def _logar(estado, expira):
    estado['cliente'] = {'id': 1, 'email': 'maria@ex.com', 'nome': 'Maria'}
    estado['licenca'] = {'id': 1, 'cliente_id': 1, 'app_slug': 'ferroefe', 'expira_em': expira, 'ultimo_acesso_em': None}


def test_audio_sem_sessao_e_401_sem_redirect(cliente_http):
    c, _ = cliente_http
    r = c.get('/app/ferroefe/audio/inabalavel.mp3')
    assert r.status_code == 401 and 'X-Accel-Redirect' not in r.headers


def test_audio_com_licenca_ativa_sai_pelo_nginx(cliente_http):
    c, estado = cliente_http
    _logar(estado, HOJE)
    r = c.get('/app/ferroefe/audio/inabalavel.mp3?v=1')
    assert r.status_code == 200 and r.headers['X-Accel-Redirect'] == '/_ferroefe/audio/inabalavel.mp3'
    assert r.headers['Content-Type'] == 'audio/mpeg' and r.data == b''


def test_audio_com_licenca_vencida_e_403(cliente_http):
    c, estado = cliente_http
    _logar(estado, HOJE - datetime.timedelta(days=1))
    assert c.get('/app/ferroefe/audio/inabalavel.mp3').status_code == 403
    assert c.get('/app/ferroefe/letra/inabalavel.json').status_code == 403


def test_musica_que_nao_existe_e_404(cliente_http):
    c, estado = cliente_http
    _logar(estado, HOJE)
    assert c.get('/app/ferroefe/audio/nao-existe.mp3').status_code == 404


def test_autorizacao_da_midia_fica_60s_em_memoria(cliente_http):
    c, estado = cliente_http
    _logar(estado, HOJE)
    for _ in range(5):   # o player pede vários pedaços (Range) do mesmo arquivo
        assert c.get('/app/ferroefe/audio/inabalavel.mp3').status_code == 200
    assert estado['consultas'] == 1


def test_letra_com_cache_longo_no_aparelho(cliente_http):
    c, estado = cliente_http
    _logar(estado, HOJE)
    r = c.get('/app/ferroefe/letra/inabalavel.json?v=1800000000')
    assert r.get_json() == [[1.5, 'Já contaram minha queda']]
    assert r.headers['Cache-Control'] == 'private, max-age=2592000'


def test_amostra_so_das_tres_gratis(cliente_http):
    c, _ = cliente_http   # sem sessão
    assert c.get('/app/ferroefe/amostra/inabalavel.mp3').headers['X-Accel-Redirect'] == '/_ferroefe/audio/inabalavel.mp3'
    assert c.get('/app/ferroefe/amostra/trezentos.mp3').status_code == 404


def test_inicio_manda_lista_sem_letras_e_validade(cliente_http):
    c, estado = cliente_http
    _logar(estado, HOJE + datetime.timedelta(days=365))
    r = c.get('/app/ferroefe/')
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and r.headers['Cache-Control'] == 'no-store'
    assert 'Trezentos' in html and 'Já contaram minha queda' not in html
    assert '"30/12/2027"' in html and 'viking' not in html


def test_inicio_com_licenca_vencida_mostra_renovacao(cliente_http):
    c, estado = cliente_http
    _logar(estado, HOJE - datetime.timedelta(days=1))
    html = c.get('/app/ferroefe/').get_data(as_text=True)
    assert 'Seu acesso venceu' in html and '29/12/2026' in html and '/pay/99?plano=anual' in html


def test_entrar_avisa_quando_a_sessao_foi_derrubada(cliente_http):
    c, _ = cliente_http   # cookie presente, sessão não existe mais
    html = c.get('/app/ferroefe/entrar').get_data(as_text=True)
    assert 'aberta em outro aparelho' in html


def test_aviso_vale_em_qualquer_app(cliente_http):
    # A sessão é da cliente: uma entrada no Ferro e Fé derruba também a tela do Fatia dela.
    c, _ = cliente_http
    assert 'aberta em outro aparelho' in c.get('/app/fatia/entrar').get_data(as_text=True)


def test_sem_cookie_nao_mostra_o_aviso(cliente_http):
    c, _ = cliente_http
    c.delete_cookie(auth.COOKIE, path='/app/')
    assert 'aberta em outro aparelho' not in c.get('/app/ferroefe/entrar').get_data(as_text=True)


def test_licenca_negada_nao_fica_guardada(cliente_http):
    # Quem acabou de renovar (ou entrar de novo) toca na hora, sem esperar o minuto do cache.
    c, estado = cliente_http
    _logar(estado, HOJE - datetime.timedelta(days=1))
    assert c.get('/app/ferroefe/audio/inabalavel.mp3').status_code == 403
    estado['licenca']['expira_em'] = HOJE + datetime.timedelta(days=365)
    assert c.get('/app/ferroefe/audio/inabalavel.mp3').status_code == 200


def test_sessao_ausente_nao_fica_guardada(cliente_http):
    c, estado = cliente_http
    assert c.get('/app/ferroefe/audio/inabalavel.mp3').status_code == 401
    _logar(estado, HOJE)
    assert c.get('/app/ferroefe/audio/inabalavel.mp3').status_code == 200


# ---------------------------------------------------------------- entrada sem código (Estante / checkout)

@pytest.fixture
def estante(cliente_http, monkeypatch):
    import web.checkout
    c, estado = cliente_http
    estado.update(recente=True, limite=2, links=0)
    monkeypatch.setattr(web.checkout, 'resolver_pedido_por_guid',
                        lambda guid: ({'id': 50, 'estado_id': 1001, 'email': 'maria@ex.com'}, None, None))
    monkeypatch.setattr(lic, 'liberar_licencas_do_pedido', lambda pid: None)
    monkeypatch.setattr(lic, 'buscar_cliente_por_email', lambda e: {'id': 1, 'email': e})
    monkeypatch.setattr(lic, 'buscar_licenca', lambda cid, slug: {'id': 1, 'expira_em': HOJE})
    monkeypatch.setattr(lic, 'pedido_criou_a_conta', lambda cid, pid, slug: True)
    monkeypatch.setattr(auth, 'limite_sessoes', lambda cid: estado['limite'])
    monkeypatch.setattr(lic, 'pedido_liberou_ha_pouco', lambda pid, slug, minutos: estado['recente'])

    def criar_link(cid, slug):
        estado['links'] += 1
        return 'tok'
    monkeypatch.setattr(auth, 'criar_link_entrada', criar_link)
    return c, estado


def test_estante_entra_sem_codigo_logo_depois_do_pagamento(estante):
    c, estado = estante
    r = c.get('/pedido2/abc/abrir-app/ferroefe')
    assert r.headers['Location'].endswith('/app/ferroefe/entrar/link/tok') and estado['links'] == 1


def test_estante_com_limite_pede_codigo_passada_a_janela(estante):
    # O e-mail de entrega repassado num grupo não pode virar entrada sem código a cada vez que alguém é derrubado.
    c, estado = estante
    estado['recente'] = False
    r = c.get('/pedido2/abc/abrir-app/ferroefe')
    assert r.headers['Location'].endswith('/app/ferroefe/entrar') and estado['links'] == 0


def test_estante_sem_limite_continua_sem_codigo(estante):
    c, estado = estante
    estado.update(recente=False, limite=None)
    assert c.get('/pedido2/abc/abrir-app/fatia').headers['Location'].endswith('/app/fatia/entrar/link/tok')


def test_entrar_de_novo_no_mesmo_aparelho_encerra_a_sessao_dele(monkeypatch):
    encerradas, criadas = [], []
    monkeypatch.setattr(auth, 'encerrar_sessao', encerradas.append)
    monkeypatch.setattr(auth, 'limite_sessoes', lambda cid: 2)
    monkeypatch.setattr(auth, 'criar_sessao', lambda cid, manter=None: criadas.append(manter) or 'novo')
    with Flask(__name__).test_request_context('/', headers={'Cookie': f'{auth.COOKIE}=antigo'}):
        assert auth.nova_sessao(1) == 'novo'
    assert encerradas == ['antigo'] and criadas == [2]


def test_musicas_json_com_entrada_estranha_nao_derruba(pasta):
    dados = json.loads((pasta / 'musicas.json').read_text(encoding='utf-8'))
    dados['raw'] += ['texto solto', {'k': 'tres', 't': 'Três', 'd': '3:05'}, {'k': 'quatro', 'd': '185.4'}, {'k': 5}]
    (pasta / 'musicas.json').write_text(json.dumps(dados), encoding='utf-8')
    os.utime(pasta / 'musicas.json', (1_900_000_000, 1_900_000_000))
    por_k = {m['k']: m for m in conteudo.musicas()}
    assert set(por_k) == {'trezentos', 'inabalavel', 'tres', 'quatro'}
    assert por_k['tres']['d'] == 0 and por_k['quatro']['d'] == 185


def test_catalogo_vazio_mostra_aviso_em_vez_de_tela_preta(cliente_http, monkeypatch):
    c, estado = cliente_http
    _logar(estado, HOJE)
    monkeypatch.setattr(conteudo, 'musicas', lambda: [])
    r = c.get('/app/ferroefe/')
    assert r.status_code == 503 and 'Estamos atualizando as músicas' in r.get_data(as_text=True)


def test_entrar_da_landing_vai_para_o_dominio_do_app(monkeypatch):
    from apps.ferroefe import venda
    monkeypatch.setenv('APP_BASE_URL', 'https://lsnlivros.com.br')
    monkeypatch.setattr(venda.config, 'EH_PRODUCAO', True)
    assert venda._link_entrar() == 'https://lsnlivros.com.br/app/ferroefe/entrar'
    monkeypatch.setattr(venda.config, 'EH_PRODUCAO', False)
    assert venda._link_entrar() == '/app/ferroefe/entrar'


# ---------------------------------------------------------------- landing

@pytest.mark.parametrize('com_plano', [True, False])
def test_landing_compra_sempre_visivel_so_com_plano(cliente_http, monkeypatch, com_plano):
    from apps.ferroefe import venda
    plano = {'produto_id': 99, 'preco': 'R$ 37', 'href': '/pay/99'} if com_plano else None
    monkeypatch.setattr(venda, '_plano', lambda: plano)
    import web.checkout
    monkeypatch.setattr(web.checkout, 'rastrear_visita_funil', lambda *a, **k: 5)
    flask_app = Flask(__name__, template_folder=os.path.join(os.path.dirname(venda.__file__), '../../templates'))
    flask_app.jinja_env.globals['asset'] = lambda caminho: f'/static/{caminho}'
    with flask_app.test_request_context('/ferroefe'):
        resp = venda.landing()
    html = resp.get_data(as_text=True)
    assert 'Músicas gospel para treinar' in html and html.count('class="row"') == 1
    assert ('href="/pay/99"' in html) is com_plano
    assert ('Quero agora' in html) is com_plano and ('id="preco"' in html) is com_plano
    assert ('id="amostra-bar" hidden' in html) is not com_plano
    assert ('pedido_web_99=5' in resp.headers.get('Set-Cookie', '')) is com_plano


def test_trecho_do_celular_comeca_no_refrao(pasta, monkeypatch):
    from apps.ferroefe import venda
    letra = [[1, 'Mil ao meu lado'], [2, 'Eu sigo na linha'], [3, 'Mil cairão, mil cairão'], [4, 'Dez mil à direita'],
             [5, 'Firme, firme'], [6, 'Leão no caminho']]
    monkeypatch.setattr(conteudo, 'letra', lambda k: letra)
    assert venda._trecho('mil-cairao', 'Mil Cairão') == ['Mil cairão, mil cairão', 'Dez mil à direita', 'Firme, firme']
    assert venda._trecho('x', 'Outra') == ['Mil ao meu lado', 'Eu sigo na linha', 'Mil cairão, mil cairão']


def test_destaque_e_a_primeira_amostra_com_versiculo(pasta, monkeypatch):
    # Trocar conteudo.AMOSTRAS basta: o botão "Ouvir como ficou" e o celular desenhado seguem a lista.
    from apps.ferroefe import venda
    monkeypatch.setattr(conteudo, 'palavras', lambda: [{'t': 'Inabalável', 'r': 'Salmo 62:6', 'v': 'Só ele é a rocha'}])
    amostras = [{'k': 'trezentos', 't': 'Trezentos', 'r': 'Juízes 7', 'e': 'Rock', 'capa': 'barra'},
                {'k': 'inabalavel', 't': 'Inabalável', 'r': 'Salmo 62:6', 'e': 'Rock', 'capa': 'boxe'}]
    d = venda._destaque(amostras)
    assert d['k'] == 'inabalavel' and d['versiculo'] == 'Só ele é a rocha'
    assert d['trecho'] == ['Já contaram minha queda']
    assert venda._destaque(amostras[:1]) is None


def test_landing_segue_as_amostras_da_lista(cliente_http, monkeypatch):
    from apps.ferroefe import venda
    monkeypatch.setattr(venda, '_plano', lambda: None)
    monkeypatch.setattr(conteudo, 'AMOSTRAS', ('trezentos', 'inabalavel'))
    flask_app = Flask(__name__, template_folder=os.path.join(os.path.dirname(venda.__file__), '../../templates'))
    flask_app.jinja_env.globals['asset'] = lambda caminho: f'/static/{caminho}'
    with flask_app.test_request_context('/ferroefe'):
        html = venda.landing().get_data(as_text=True)
    assert 'data-amostra="inabalavel">Ouvir como ficou' in html and 'mil-cairao' not in html
    assert 'Salmo 62:6, que virou a música Inabalável' in html and '<b style="font-size:20px">Inabalável</b>' in html
    # Trezentos não tem capa própria: fica com a do estilo (Épico de guerra → leao2), não com a genérica.
    assert 'data-t="Trezentos" data-r="Juízes 7" data-capa="/static/apps/ferroefe/img/leao2.webp"' in html
