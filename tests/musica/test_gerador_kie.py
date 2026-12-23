"""Suno pela kie.ai como gerador principal (docs/MUSICA.md "kie.ai"; 23/12/2026).

A kie responde HTTP 200 mesmo no erro (quem diz é o `code` do JSON), o resultado vem como texto com JSON dentro e o
aviso de fim não é assinado. Ela fica na frente com a Apiframe de reserva automática e um prazo curto (3 min): nenhuma
venda pode se perder se a kie falhar."""
import json
from datetime import datetime, timedelta

import pytest
import requests

from musica import casos_de_uso as uc
from musica.adaptadores import gerador_kie
from musica.adaptadores.gerador_kie import GeradorKie
from musica.adaptadores.gerador_simulado import GeradorSimulado
from musica.adaptadores.saude_gerador import SaudeGerador
from musica.dominio.modelos import (GERACAO_ANDAMENTO, GERACAO_FALHOU, GERACAO_PRONTA, ErroGerador, PedidoGeracao,
                                    ResultadoGeracao)
from tests.musica.test_troca_gerador import RedisFake, _consultar_ate_acabar, _criar, _detalhe, relogio  # noqa: F401

PEDIDO = PedidoGeracao(titulo='Luiza, Desde Aquele São João', letra='[Verse]\nLuiza...', estilo='MPB acústico',
                       genero_vocal='f', negativo='rap')


class Resposta:
    def __init__(self, corpo=None, status_code=200, texto=None):
        self.corpo, self.status_code = corpo, status_code
        self.text = texto if texto is not None else json.dumps(corpo)

    def json(self):
        if self.corpo is None:
            raise ValueError('sem JSON')
        return self.corpo

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f'{self.status_code}')


def _post(monkeypatch, resposta):
    chamadas = []

    def post(url, **k):
        chamadas.append((url, k))
        if isinstance(resposta, Exception):
            raise resposta
        return resposta
    monkeypatch.setattr(gerador_kie.requests, 'post', post)
    return chamadas


def _get(monkeypatch, resposta):
    def get(url, **k):
        if isinstance(resposta, Exception):
            raise resposta
        return resposta
    monkeypatch.setattr(gerador_kie.requests, 'get', get)


# ------------------------------------------------------------------ criar

def test_criar_manda_o_suno_com_a_letra_e_devolve_o_task_id(monkeypatch):
    chamadas = _post(monkeypatch, Resposta({'code': 200, 'msg': 'success', 'data': {'taskId': 'abc123'}}))
    assert GeradorKie('chave', 'V5_5', 12).criar(PEDIDO, None) == 'abc123'
    url, k = chamadas[0]
    assert url == 'https://api.kie.ai/api/v1/jobs/createTask'
    assert k['headers'] == {'Authorization': 'Bearer chave'}
    assert k['timeout'] == (5, 18)   # a criação roda no request (gunicorn mata aos 30 s)
    assert k['json'] == {'model': 'ai-music-api/generate', 'input': {
        'custom_mode': True, 'instrumental': False, 'model': 'V5_5', 'title': PEDIDO.titulo, 'lyrics': PEDIDO.letra,
        'style': 'MPB acústico', 'negative_tags': 'rap', 'vocal_gender': 'f'}}   # sem callBackUrl (dev) e sem max_mode


def test_criar_com_url_publica_manda_o_aviso_e_corta_os_campos(monkeypatch):
    chamadas = _post(monkeypatch, Resposta({'code': 200, 'data': {'taskId': 't'}}))
    longo = PedidoGeracao(titulo='T' * 100, letra='L', estilo='E' * 1200, genero_vocal='m', negativo='N' * 600)
    GeradorKie('k').criar(longo, 'https://exemplo/musica/webhook/kie')
    corpo = chamadas[0][1]['json']
    assert corpo['callBackUrl'] == 'https://exemplo/musica/webhook/kie'
    assert (len(corpo['input']['title']), len(corpo['input']['style']), len(corpo['input']['negative_tags'])) == \
        (80, 1000, 500)


def test_sem_chave_e_problema_da_conta_e_nem_chama(monkeypatch):
    chamadas = _post(monkeypatch, Resposta({'code': 200, 'data': {'taskId': 't'}}))
    with pytest.raises(ErroGerador) as erro:
        GeradorKie('').criar(PEDIDO, None)
    assert erro.value.da_conta and not erro.value.talvez_criado and chamadas == []


@pytest.mark.parametrize('codigo, fora, conta', [
    (401, False, True),    # chave errada
    (402, False, True),    # sem crédito: pula a kie (a Apiframe é outra conta)
    (429, True, False),    # limite de pedidos
    (455, True, False),    # manutenção
    (500, True, False),
    (422, False, False),   # pedido inválido: recusa simples, tenta o próximo
])
def test_erro_no_code_do_json_com_http_200(monkeypatch, codigo, fora, conta):
    _post(monkeypatch, Resposta({'code': codigo, 'msg': 'erro', 'data': None}))
    with pytest.raises(ErroGerador) as erro:
        GeradorKie('k').criar(PEDIDO, None)
    assert (erro.value.fora_do_ar, erro.value.da_conta, erro.value.talvez_criado) == (fora, conta, False)


def test_code_200_sem_task_id_e_recusa(monkeypatch):
    _post(monkeypatch, Resposta({'code': 200, 'msg': 'success', 'data': {}}))
    with pytest.raises(ErroGerador) as erro:
        GeradorKie('k').criar(PEDIDO, None)
    assert not (erro.value.fora_do_ar or erro.value.da_conta or erro.value.talvez_criado)


@pytest.mark.parametrize('status, fora, conta, talvez', [(503, True, False, False), (502, True, False, True),
                                                         (403, False, True, False), (400, False, False, False)])
def test_erro_http_de_verdade(monkeypatch, status, fora, conta, talvez):
    _post(monkeypatch, Resposta(None, status_code=status, texto='<html>erro</html>'))
    with pytest.raises(ErroGerador) as erro:
        GeradorKie('k').criar(PEDIDO, None)
    assert (erro.value.fora_do_ar, erro.value.da_conta, erro.value.talvez_criado) == (fora, conta, talvez)


def test_http_200_sem_json_pode_ter_criado(monkeypatch):
    _post(monkeypatch, Resposta(None, texto='<html>'))
    with pytest.raises(ErroGerador) as erro:
        GeradorKie('k').criar(PEDIDO, None)
    assert erro.value.fora_do_ar and erro.value.talvez_criado


@pytest.mark.parametrize('corpo', [None, [], 'texto', 5])
def test_http_200_com_json_que_nao_e_objeto_e_erro_do_gerador(monkeypatch, corpo):
    """Só ErroGerador cai na troca: outra exceção deixaria a música presa em "gerando" sem job."""
    resposta = Resposta({'x': 1})
    resposta.json = lambda: corpo
    _post(monkeypatch, resposta)
    with pytest.raises(ErroGerador) as erro:
        GeradorKie('k').criar(PEDIDO, None)
    assert erro.value.fora_do_ar and erro.value.talvez_criado


def test_consulta_com_json_que_nao_e_objeto_espera(monkeypatch):
    resposta = Resposta({'x': 1})
    resposta.json = lambda: [1]
    _get(monkeypatch, resposta)
    assert GeradorKie('k').consultar('t').status == GERACAO_ANDAMENTO


def test_rede_antes_do_envio_troca_e_depois_do_envio_nao(monkeypatch):
    for excecao, talvez in ((requests.ConnectTimeout('x'), False), (requests.ReadTimeout('x'), True),
                            (requests.ConnectionError('NameResolutionError: Failed to resolve api.kie.ai'), False)):
        _post(monkeypatch, excecao)
        with pytest.raises(ErroGerador) as erro:
            GeradorKie('k').criar(PEDIDO, None)
        assert erro.value.fora_do_ar and erro.value.talvez_criado is talvez


# ------------------------------------------------------------------ consultar

def _tarefa(estado, **extra):
    return Resposta({'code': 200, 'msg': 'success', 'data': {'taskId': 't', 'state': estado, **extra}})


def test_pronta_le_o_result_json_que_vem_como_texto(monkeypatch):
    resultado = {'code': 200, 'data': [{'audio_url': 'https://tempfile/1.mp3', 'duration': 168.0, 'id': 'a'},
                                       {'audio_url': 'https://tempfile/2.mp3', 'duration': 170.5, 'id': 'b'}]}
    _get(monkeypatch, _tarefa('success', resultJson=json.dumps(resultado), creditsConsumed=12.0))
    r = GeradorKie('k').consultar('t')
    assert r.status == GERACAO_PRONTA
    assert [(f.url, f.duracao) for f in r.faixas] == [('https://tempfile/1.mp3', 168.0), ('https://tempfile/2.mp3', 170.5)]


def test_pronta_sem_audio_e_falha_cobrada(monkeypatch):
    _get(monkeypatch, _tarefa('success', resultJson=json.dumps({'code': 200, 'data': [{'id': 'a'}]})))
    r = GeradorKie('k').consultar('t')
    assert r.status == GERACAO_FALHOU and r.sem_audio


def test_falhou_traz_a_mensagem_da_kie(monkeypatch):
    _get(monkeypatch, _tarefa('fail', failMsg='Generation failed'))
    r = GeradorKie('k').consultar('t')
    assert r.status == GERACAO_FALHOU and 'Generation failed' in r.erro and not r.sem_audio


@pytest.mark.parametrize('resposta', [_tarefa('waiting'), _tarefa('queuing'), _tarefa('generating'),
                                      _tarefa('estado-novo'), requests.ConnectionError('x'),
                                      Resposta(None, texto='<html>'), Resposta(None, status_code=502),
                                      Resposta({'code': 500, 'msg': 'erro', 'data': None})])
def test_em_andamento_ou_resposta_ruim_espera_a_trava(monkeypatch, resposta):
    _get(monkeypatch, resposta)
    assert GeradorKie('k').consultar('t').status == GERACAO_ANDAMENTO


@pytest.mark.parametrize('corpo, esperado', [
    (b'{"code": 200, "data": {"task_id": "t1", "callbackType": "complete"}}', 't1'),
    (b'{"code": 200, "data": {"taskId": "t2", "state": "success"}}', 't2'),
    (b'{"taskId": "t3"}', 't3'),
    (b'{"code": 200, "data": {"task_id": "t4", "callbackType": "first"}}', None),   # intermediário: não abre outra
    (b'{"code": 200, "data": {"task_id": "t5", "callbackType": "text"}}', None),    # cadeia de consultas
    (b'{"code": 200, "data": {"taskId": "t6", "state": "generating"}}', None),
    (b'{"code": 200, "data": {"taskId": "t7", "state": "fail"}}', 't7'),
    (b'{"code": 200, "data": {}}', None),
    (b'lixo', None),
    (b'[1, 2]', None),
])
def test_aviso_so_traz_o_id_da_tarefa(corpo, esperado):
    assert GeradorKie('k').webhook_valido(corpo, {}) == esperado


# ------------------------------------------------------------------ na troca automática

class KieFake(GeradorSimulado):
    """Simulado com a identidade e o prazo da kie (o adaptador de verdade está testado acima)."""
    nome = 'kie'
    minutos_para_trava = 3


@pytest.fixture
def kie_na_frente(s, relogio):
    kie = KieFake(segundos_ate_pronta=0, modelo='suno', creditos=12)
    suno = GeradorSimulado(segundos_ate_pronta=0, modelo='suno', creditos=11)
    mureka = GeradorSimulado(segundos_ate_pronta=0, modelo='mureka', creditos=6)
    s.gerador, s.geradores = kie, [kie, suno, mureka]
    s.saude = SaudeGerador(3, 15, cliente=RedisFake())
    s.repositorio.musicas_criadas_recentes = lambda *a, **k: 0
    return kie, suno, mureka


def test_kie_gera_e_grava_a_chave_e_os_creditos(s, kie_na_frente):
    musica = _consultar_ate_acabar(s, _criar(s)['id'])
    assert musica['status'] == 'previa_pronta' and musica['gerador'] == 'kie:suno'
    assert _detalhe(s, musica['id']) == [('kie:suno', 12, 'primeira', 'pronta')]


def test_kie_travada_por_mais_de_3_min_vai_para_a_reserva(s, kie_na_frente):
    kie, _, _ = kie_na_frente
    kie.segundos = 10_000   # fica na fila da kie
    musica = _criar(s)
    s.repositorio.atualizar(musica['id'], gerando_desde=datetime.now() - timedelta(minutes=4))
    musica = _consultar_ate_acabar(s, musica['id'])
    assert musica['status'] == 'previa_pronta' and musica['gerador'] == 'simulado:suno'
    assert [(g[0], g[3]) for g in _detalhe(s, musica['id'])] == [('kie:suno', 'travou'),
                                                                 ('simulado:suno', 'pronta')]


def test_a_apiframe_continua_com_6_min(s, kie_na_frente):
    _, suno, _ = kie_na_frente
    s.gerador = suno
    s.geradores = [suno]
    suno.segundos = 10_000
    musica = _criar(s)
    s.repositorio.atualizar(musica['id'], gerando_desde=datetime.now() - timedelta(minutes=4))
    assert uc.consultar(s, musica['id']) is True   # 4 min < 6: ainda espera
    assert s.repositorio.por_id(musica['id'])['status'] == 'gerando'


def test_kie_falhou_a_nova_tentativa_vai_para_a_apiframe(s, kie_na_frente):
    kie, _, _ = kie_na_frente
    kie.falhar = True
    musica = _consultar_ate_acabar(s, _criar(s)['id'])
    assert musica['status'] == 'previa_pronta' and musica['gerador'] == 'simulado:suno'


def test_chave_errada_na_kie_vai_direto_para_a_apiframe(s, kie_na_frente, monkeypatch):
    """O adaptador de verdade com 401: problema da conta da kie, a Apiframe (outro provedor) gera na hora."""
    _, suno, mureka = kie_na_frente
    kie = GeradorKie('errada', 'V5_5', 12)
    s.gerador, s.geradores = kie, [kie, suno, mureka]
    _post(monkeypatch, Resposta({'code': 401, 'msg': 'You do not have access permissions', 'data': None}))
    musica = _criar(s)
    assert musica['status'] == 'gerando' and musica['provedor'] == 'simulado:suno'
    assert _detalhe(s, musica['id']) == [('simulado:suno', 11, 'primeira', None)]   # a recusa não gasta crédito
    assert _consultar_ate_acabar(s, musica['id'])['status'] == 'previa_pronta'


def test_sem_credito_na_kie_nao_pula_os_outros_da_apiframe(s, kie_na_frente):
    """da_conta pula só o provedor da kie: o Suno e o Mureka da Apiframe continuam valendo."""
    kie, suno, _ = kie_na_frente
    kie.recusar = ErroGerador('kie recusou o pedido (code 402)', da_conta=True)
    musica = _criar(s)
    assert musica['provedor'] == 'simulado:suno' and len(suno.pedidos) == 1


def test_aviso_da_kie_dispara_a_consulta(s):
    kie = GeradorKie('k', 'V5_5', 12)
    s.gerador, s.geradores = kie, [kie]
    from tests.musica.test_casos_de_uso import _nova
    musica = _nova(s, status='gerando', job_id='tarefa-1', provedor='kie:suno')
    assert uc.aviso_do_gerador(s, 'kie', b'{"code": 200, "data": {"task_id": "tarefa-1"}}', {})
    assert ('consultar', musica['id']) in [c[:2] for c in s.agenda.chamadas]


def test_nome_no_admin():
    assert uc.nome_gerador('kie:suno') == 'Suno (kie)'


# ------------------------------------------------------------------ configuração

def test_config_aceita_kie_e_creditos_12(monkeypatch):
    from musica import config
    monkeypatch.setenv('MUSICA_GERADORES', 'kie:suno,apiframe:suno,apiframe:mureka')
    monkeypatch.setenv('AMBIENTE', 'producao')
    assert config._geradores() == ['kie:suno', 'apiframe:suno', 'apiframe:mureka']
    assert config.creditos_do_gerador('kie:suno') == 12
    assert config.creditos_do_gerador('apiframe:suno') == 11


def test_fabrica_monta_a_kie():
    from musica import fabrica
    gerador = fabrica.criar_gerador('kie:suno')
    assert isinstance(gerador, GeradorKie) and uc.chave_gerador(gerador) == 'kie:suno'
    assert gerador.creditos == 12 and gerador.minutos_para_trava == 3


def test_interpretar_tarefa_result_json_quebrado_e_sem_audio():
    r = gerador_kie.interpretar_tarefa({'state': 'success', 'resultJson': '{quebrado'})
    assert r == ResultadoGeracao(GERACAO_FALHOU, erro='kie terminou sem nenhuma faixa com áudio', sem_audio=True)


def test_tirar_a_kie_da_ordem_nao_perde_o_job_que_esta_gerando_nela(s, kie_na_frente, monkeypatch):
    """Voltar atrás (kie:suno fora do MUSICA_GERADORES) com músicas gerando na kie: o job continua consultado nela."""
    _, suno, mureka = kie_na_frente
    kie = GeradorKie('k', 'V5_5', 12)
    s.gerador, s.geradores, s.geradores_fora = suno, [suno, mureka], [kie]
    from tests.musica.test_casos_de_uso import _nova
    musica = _nova(s, status='gerando', job_id='tarefa-1', provedor='kie:suno')
    resultado = {'code': 200, 'data': [{'audio_url': 'https://tempfile/1.mp3', 'duration': 160.0}]}
    perguntas = []

    def get(url, params=None, **k):
        perguntas.append(params['taskId'])
        return _tarefa('success', resultJson=json.dumps(resultado))
    monkeypatch.setattr(gerador_kie.requests, 'get', get)
    assert uc._gerador_da_musica(s, s.repositorio.por_id(musica['id'])) is kie
    uc.consultar(s, musica['id'])
    assert perguntas == ['tarefa-1'] and suno.pedidos == []
    assert uc.aviso_do_gerador(s, 'kie', b'{"data": {"task_id": "tarefa-1"}}', {})


def test_fabrica_monta_os_geradores_fora_da_ordem(monkeypatch):
    from musica import config, fabrica
    monkeypatch.setattr(config, 'GERADORES', ['apiframe:suno', 'apiframe:mureka'])
    fora = [uc.chave_gerador(g) for g in
            (fabrica.criar_gerador(n) for n in fabrica.GERADORES_REAIS if n not in config.GERADORES)]
    assert fora == ['kie:suno']
