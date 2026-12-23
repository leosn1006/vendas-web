"""Troca automática de gerador (docs/MUSICA.md "Troca automática de gerador").

Dez/2026: o gerador caiu três vezes (Mureka 19/11, Suno 08/12, Mureka 22/12) e em todas alguém precisou perceber e
trocar à mão; em 22/12, ~74 clientes ficaram sem prévia numa manhã. Aqui: 'mureka' (principal, 6 créditos) e 'suno'
(reserva, 11) são dois geradores simulados; o disjuntor roda com um Redis de mentira e um relógio dos testes."""
import pytest

from musica import casos_de_uso as uc
from musica.adaptadores import saude_gerador
from musica.adaptadores.gerador_apiframe import GeradorApiframe
from musica.adaptadores.gerador_simulado import GeradorSimulado
from musica.adaptadores.saude_gerador import SaudeGerador
from musica.casos_de_uso import Recusa
from musica.dominio.modelos import GERACAO_FALHOU, ErroGerador, PedidoGeracao, ResultadoGeracao
from tests.musica.test_casos_de_uso import _nova
from tests.musica.test_refazer import _gerar, _paga


class RedisFake:
    """get/set(nx, ex)/delete/sadd/scard/expire, com validade pelo relógio do disjuntor (saude_gerador.time)."""

    def __init__(self):
        self.d, self.vence = {}, {}

    def _vivo(self, k):
        if k in self.vence and saude_gerador.time.time() >= self.vence[k]:
            self.d.pop(k, None)
            self.vence.pop(k, None)
        return k in self.d

    def get(self, k):
        valor = self.d.get(k) if self._vivo(k) else None
        return valor if valor is None or isinstance(valor, str) else None

    def set(self, k, v, nx=False, ex=None):
        if nx and self._vivo(k):
            return None
        self.d[k] = str(v)
        if ex:
            self.vence[k] = saude_gerador.time.time() + ex
        return True

    def delete(self, k):
        self.vence.pop(k, None)
        return 1 if self.d.pop(k, None) is not None else 0

    def sadd(self, k, v):
        self._vivo(k)
        self.d.setdefault(k, set()).add(v)

    def scard(self, k):
        return len(self.d.get(k) or ()) if self._vivo(k) else 0

    def expire(self, k, s):
        if self._vivo(k):
            self.vence[k] = saude_gerador.time.time() + s
            return True
        return False


class RedisFora:
    def __getattr__(self, nome):
        def falha(*a, **k):
            raise ConnectionError('redis fora')
        return falha


@pytest.fixture
def relogio(monkeypatch):
    agora = {'t': 1_000_000.0}
    monkeypatch.setattr(saude_gerador.time, 'time', lambda: agora['t'])
    return agora


@pytest.fixture
def dois(s, relogio):
    """Mureka principal, Suno reserva, disjuntor com 3 falhas / 15 min."""
    mureka = GeradorSimulado(segundos_ate_pronta=0, modelo='mureka', creditos=6)
    suno = GeradorSimulado(segundos_ate_pronta=0, modelo='suno', creditos=11)
    s.gerador, s.geradores = mureka, [mureka, suno]
    s.saude = SaudeGerador(3, 15, cliente=RedisFake())
    s.repositorio.musicas_criadas_recentes = lambda *a, **k: 0   # várias músicas do mesmo IP de teste
    return mureka, suno


def _criar(s, email='patricia@exemplo.com'):
    musica = _nova(s)
    s.repositorio.atualizar(musica['id'], email=email)
    uc.escrever_letra(s, musica['id'])
    uc.gerar(s, musica['token'], f'ip-{email}')
    return s.repositorio.por_id(musica['id'])


def _consultar_ate_acabar(s, musica_id):
    """Como a cadeia do Celery: a nova tentativa agenda a própria consulta (consultar devolve False na troca de job)."""
    for _ in range(6):
        if s.repositorio.por_id(musica_id)['status'] != 'gerando':
            break
        uc.consultar(s, musica_id)
    return s.repositorio.por_id(musica_id)


def _detalhe(s, musica_id):
    return [(g['gerador'], g['creditos'], g['motivo'], g['resultado'])
            for g in s.repositorio.geracoes_detalhe if g['musica_id'] == musica_id]


# ------------------------------------------------------------------ troca por música

def test_tudo_bem_gera_no_principal_e_grava_gerador_e_creditos(s, dois):
    musica = _consultar_ate_acabar(s, _criar(s)['id'])
    assert musica['status'] == 'previa_pronta'
    assert (musica['provedor'], musica['gerador']) == ('simulado:mureka', 'simulado:mureka')
    assert _detalhe(s, musica['id']) == [('simulado:mureka', 6, 'primeira', 'pronta')]


def test_falha_no_principal_a_nova_tentativa_vai_para_a_reserva(s, dois):
    mureka, _ = dois
    mureka.falhar = True   # 22/12: todo job do Mureka termina em "Generation failed"
    musica = _consultar_ate_acabar(s, _criar(s)['id'])
    assert musica['status'] == 'previa_pronta' and musica['gerador'] == 'simulado:suno'
    # as duas gerações ficam gravadas; o ROI tira os 6 do Mureka que falhou (a Apiframe devolve)
    assert _detalhe(s, musica['id']) == [('simulado:mureka', 6, 'primeira', 'falhou'),
                                         ('simulado:suno', 11, 'nova_tentativa', 'pronta')]


def test_os_dois_falhando_alterna_e_para_no_limite_de_tentativas(s, dois):
    mureka, suno = dois
    mureka.falhar = suno.falhar = True
    musica = _consultar_ate_acabar(s, _criar(s)['id'])
    assert musica['status'] == 'erro'
    assert [g[0] for g in _detalhe(s, musica['id'])] == ['simulado:mureka', 'simulado:suno', 'simulado:mureka']


def test_travou_conta_como_falha_e_troca(s, dois, monkeypatch):
    from datetime import datetime, timedelta
    mureka, _ = dois
    mureka.segundos = 10_000   # nunca fica pronta
    musica = _criar(s)
    s.repositorio.atualizar(musica['id'], gerando_desde=datetime.now() - timedelta(minutes=30))
    musica = _consultar_ate_acabar(s, musica['id'])
    assert musica['status'] == 'previa_pronta' and musica['gerador'] == 'simulado:suno'
    assert _detalhe(s, musica['id'])[0][3] == 'travou'


def test_recusa_na_criacao_passa_para_a_reserva_na_hora(s, dois):
    mureka, _ = dois
    mureka.recusar = ErroGerador('Apiframe recusou o pedido (503)', fora_do_ar=True)
    musica = _criar(s)
    assert musica['status'] == 'gerando' and musica['provedor'] == 'simulado:suno'
    assert _detalhe(s, musica['id']) == [('simulado:suno', 11, 'primeira', None)]   # recusa não gasta crédito


def test_sem_credito_nao_tenta_outro_modelo_do_mesmo_provedor(s, dois):
    mureka, suno = dois
    mureka.recusar = ErroGerador('Apiframe recusou o pedido (402)', da_conta=True)
    musica = _nova(s)
    uc.escrever_letra(s, musica['id'])
    with pytest.raises(Recusa):
        uc.gerar(s, musica['token'], 'ip')
    assert suno.pedidos == []   # a conta é a mesma: o Suno daria o mesmo 402
    assert s.repositorio.por_id(musica['id'])['status'] == 'letra_pronta'


def test_sem_credito_num_provedor_tenta_um_gerador_de_outro_provedor(s, dois):
    mureka, suno = dois

    class Outro(GeradorSimulado):
        nome = 'outro'
    outro = Outro(segundos_ate_pronta=0)
    s.geradores = [mureka, suno, outro]
    mureka.recusar = ErroGerador('402', da_conta=True)
    musica = _criar(s)
    assert musica['provedor'] == 'outro' and suno.pedidos == []
    assert _consultar_ate_acabar(s, musica['id'])['status'] == 'previa_pronta'   # consultado pelo gerador dela


def test_letra_longa_para_o_mureka_vai_para_o_suno_sem_contar_falha(s, dois):
    mureka, _ = dois
    mureka.recusar = ErroGerador('letra com 3200 caracteres (o Mureka aceita até 3.000)')
    for i in range(4):
        assert _criar(s, f'p{i}@exemplo.com')['provedor'] == 'simulado:suno'
    assert s.saude.disponivel('simulado:mureka')   # não é queda: o disjuntor não abre


def test_outra_versao_tem_as_proprias_tentativas_com_a_troca(s, dois):
    """A 1ª prévia já precisou de 2 gerações (Mureka falhou, Suno fez): a outra versão ainda troca de gerador."""
    mureka, suno = dois
    mureka.falhar = True
    musica = _consultar_ate_acabar(s, _criar(s)['id'])
    assert musica['geracoes'] == 2
    uc.outra_versao(s, musica['token'])
    musica = _consultar_ate_acabar(s, musica['id'])
    assert musica['status'] == 'previa_pronta' and musica['outras_versoes'] == 1
    assert [g[2:] for g in _detalhe(s, musica['id'])][-2:] == [('outra_versao', 'falhou'), ('nova_tentativa', 'pronta')]


def test_outra_versao_que_falhou_mantem_o_gerador_da_previa_anterior(s, dois):
    mureka, suno = dois
    mureka.falhar = True
    musica = _consultar_ate_acabar(s, _criar(s)['id'])
    assert musica['gerador'] == 'simulado:suno'
    suno.falhar = True   # os dois caem durante a outra versão
    uc.outra_versao(s, musica['token'])
    musica = _consultar_ate_acabar(s, musica['id'])
    assert musica['status'] == 'previa_pronta' and musica['faixas']   # a prévia anterior continua à venda
    assert musica['gerador'] == 'simulado:suno'                          # e o gerador é o dela, não o que falhou


@pytest.mark.parametrize('segundos, chamados', [(0.5, ['mureka', 'suno', 'c']), (10, ['mureka'])])
def test_recusa_rapida_tenta_o_proximo_e_lenta_nao(s, dois, monkeypatch, segundos, chamados):
    """"Criar a música" roda no request (gunicorn mata aos 30 s) e cada chamada pode levar até 23 s: só tenta o próximo
    gerador se a recusa veio em menos de 3 s."""
    mureka, suno = dois
    terceiro = GeradorSimulado(segundos_ate_pronta=0, modelo='c')
    s.geradores = [mureka, suno, terceiro]
    relogio = {'t': 0.0}
    monkeypatch.setattr(uc.time, 'monotonic', lambda: relogio['t'])

    feitos = []

    def recusa(nome):
        def criar(pedido, webhook):
            feitos.append(nome)
            relogio['t'] += segundos
            raise ErroGerador('Apiframe recusou o pedido (503)', fora_do_ar=True)
        return criar
    mureka.criar, suno.criar, terceiro.criar = recusa('mureka'), recusa('suno'), recusa('c')
    musica = _nova(s)
    uc.escrever_letra(s, musica['id'])
    with pytest.raises(Recusa):
        uc.gerar(s, musica['token'], 'ip')
    assert feitos == chamados


# ------------------------------------------------------------------ disjuntor

def _falhar_musicas(s, n, prefixo='f'):
    for i in range(n):
        _consultar_ate_acabar(s, _criar(s, f'{prefixo}{i}@exemplo.com')['id'])


def test_tres_musicas_falhando_as_novas_ja_comecam_pela_reserva(s, dois):
    mureka, suno = dois
    mureka.falhar = True
    _falhar_musicas(s, 3)
    pedidos_antes = len(mureka.pedidos)
    musica = _criar(s, 'nova@exemplo.com')
    assert musica['provedor'] == 'simulado:suno' and len(mureka.pedidos) == pedidos_antes
    assert s.saude.estado('simulado:mureka')['aberto_desde'] is not None


def test_uma_musica_falhando_varias_vezes_nao_abre_o_disjuntor(s, dois):
    mureka, suno = dois
    mureka.falhar = suno.falhar = True
    _consultar_ate_acabar(s, _criar(s)['id'])   # 2 falhas no Mureka, 1 no Suno, a mesma música
    assert s.saude.disponivel('simulado:mureka') and s.saude.disponivel('simulado:suno')


def test_sucesso_no_meio_zera_a_contagem(s, dois):
    mureka, _ = dois
    mureka.falhar = True
    _falhar_musicas(s, 2)
    mureka.falhar = False
    _consultar_ate_acabar(s, _criar(s, 'ok@exemplo.com')['id'])
    mureka.falhar = True
    _falhar_musicas(s, 2, 'g')
    assert s.saude.disponivel('simulado:mureka')


def test_volta_ao_principal_depois_de_15_min_com_uma_musica_testando(s, dois, relogio):
    mureka, _ = dois
    mureka.falhar = True
    _falhar_musicas(s, 3)
    relogio['t'] += 14 * 60
    assert _criar(s, 'a@exemplo.com')['provedor'] == 'simulado:suno'
    relogio['t'] += 2 * 60
    mureka.falhar = False   # o Mureka voltou
    sonda = _criar(s, 'b@exemplo.com')
    assert sonda['provedor'] == 'simulado:mureka'
    assert _criar(s, 'c@exemplo.com')['provedor'] == 'simulado:suno'   # só uma testa por vez
    _consultar_ate_acabar(s, sonda['id'])
    assert s.saude.estado('simulado:mureka')['aberto_desde'] is None   # fechou
    assert s.saude.estado('simulado:mureka')['voltou_em'] is not None
    assert _criar(s, 'd@exemplo.com')['provedor'] == 'simulado:mureka'


def test_sonda_que_falha_fica_aberto_mais_15_min_e_ela_vai_para_a_reserva(s, dois, relogio):
    mureka, _ = dois
    mureka.falhar = True
    _falhar_musicas(s, 3)
    relogio['t'] += 16 * 60
    sonda = _consultar_ate_acabar(s, _criar(s, 'b@exemplo.com')['id'])
    assert sonda['status'] == 'previa_pronta' and sonda['gerador'] == 'simulado:suno'
    relogio['t'] += 10 * 60
    assert _criar(s, 'c@exemplo.com')['provedor'] == 'simulado:suno'


def test_os_dois_fora_tenta_assim_mesmo_pelo_principal(s, dois):
    mureka, suno = dois
    for chave in ('simulado:mureka', 'simulado:suno'):
        for i in range(3):
            s.saude.falhou(chave, i)
    assert _criar(s)['provedor'] == 'simulado:mureka'


def test_redis_fora_vale_a_ordem_e_a_troca_por_musica(s, dois):
    mureka, _ = dois
    s.saude = SaudeGerador(3, 15, cliente=RedisFora())
    mureka.falhar = True
    musica = _consultar_ate_acabar(s, _criar(s)['id'])
    assert musica['status'] == 'previa_pronta' and musica['gerador'] == 'simulado:suno'
    assert s.saude.estado('simulado:mureka')['aberto_desde'] is None


def test_queda_de_mais_de_24h_nao_fecha_sozinha(s, dois, relogio):
    mureka, _ = dois
    mureka.falhar = True
    _falhar_musicas(s, 3)
    for hora in range(1, 30):   # a cada 15+ min uma música testa e falha, por mais de um dia
        relogio['t'] += 3600
        _consultar_ate_acabar(s, _criar(s, f'h{hora}@exemplo.com')['id'])
    assert s.saude.estado('simulado:mureka')['aberto_desde'] is not None
    relogio['t'] += 60
    assert _criar(s, 'depois@exemplo.com')['provedor'] == 'simulado:suno'


def test_sonda_recusada_sem_queda_devolve_a_vez_de_testar(s, dois, relogio):
    mureka, _ = dois
    mureka.falhar = True
    _falhar_musicas(s, 3)
    relogio['t'] += 16 * 60
    mureka.falhar = False
    mureka.recusar = ErroGerador('letra com 3100 caracteres (o Mureka aceita até 3.000)')
    assert _criar(s, 'longa@exemplo.com')['provedor'] == 'simulado:suno'
    mureka.recusar = None
    assert _criar(s, 'curta@exemplo.com')['provedor'] == 'simulado:mureka'   # testa já, sem esperar 7 min


def test_resposta_que_nao_chegou_nao_tenta_outro_gerador(s, dois):
    """Read timeout: o Mureka pode ter aceitado (e cobrado); tentar o Suno seria um 2º job pago, sem registro."""
    mureka, suno = dois
    mureka.recusar = ErroGerador('a Apiframe não respondeu a tempo', fora_do_ar=True, talvez_criado=True)
    musica = _nova(s)
    uc.escrever_letra(s, musica['id'])
    with pytest.raises(Recusa):
        uc.gerar(s, musica['token'], 'ip')
    assert suno.pedidos == []


def test_no_worker_a_nova_tentativa_tenta_todos_mesmo_lento_ou_talvez_criado(s, dois, monkeypatch):
    """No worker não há limite de 30 s e a cliente vem antes: Suno lento e "talvez criado" não deixam a música em erro
    com tentativas sobrando — vai para o próximo (aqui, o Mureka de novo)."""
    mureka, suno = dois
    relogio = {'t': 0.0}
    monkeypatch.setattr(uc.time, 'monotonic', lambda: relogio['t'])
    musica = _criar(s)   # 1ª no Mureka
    mureka.falhar = True

    def suno_lento(pedido, webhook):
        relogio['t'] += 23
        raise ErroGerador('a Apiframe não respondeu (ReadTimeout)', fora_do_ar=True, talvez_criado=True)
    suno.criar = suno_lento
    uc.consultar(s, musica['id'])   # Mureka FAILED → worker: Suno sem resposta → Mureka de novo
    musica = s.repositorio.por_id(musica['id'])
    assert musica['status'] == 'gerando' and musica['provedor'] == 'simulado:mureka'


@pytest.mark.parametrize('codigo, talvez', [(500, False), (503, False), (429, False), (502, True), (504, True),
                                            (524, True), (400, False)])
def test_apiframe_gateway_e_talvez_criado(monkeypatch, codigo, talvez):
    from musica.adaptadores import gerador_apiframe

    class Resposta:
        status_code, text = codigo, 'erro'
    monkeypatch.setattr(gerador_apiframe.requests, 'post', lambda *a, **k: Resposta())
    pedido = PedidoGeracao(titulo='T', letra='L', estilo='E', genero_vocal='f', negativo='N')
    with pytest.raises(ErroGerador) as erro:
        GeradorApiframe('k', 'V5_5', 'mureka').criar(pedido, None)
    assert erro.value.talvez_criado is talvez


def test_apiframe_timeout_de_leitura_e_talvez_criado_e_de_conexao_nao(monkeypatch):
    import requests
    from musica.adaptadores import gerador_apiframe
    pedido = PedidoGeracao(titulo='T', letra='L', estilo='E', genero_vocal='f', negativo='N')
    casos = ((requests.ReadTimeout('x'), True), (requests.ConnectTimeout('x'), False),
             (requests.ConnectionError("HTTPSConnectionPool: NewConnectionError('[Errno 111] Connection refused')"), False),
             (requests.ConnectionError('NameResolutionError: Failed to resolve api.apiframe.ai'), False),
             # depois do envio: a Apiframe pode ter aceitado
             (requests.ConnectionError("('Connection aborted.', RemoteDisconnected('Remote end closed connection'))"), True),
             (requests.exceptions.ChunkedEncodingError('Connection broken'), True))
    for excecao, talvez in casos:
        def post(*a, excecao=excecao, **k):
            raise excecao
        monkeypatch.setattr(gerador_apiframe.requests, 'post', post)
        with pytest.raises(ErroGerador) as erro:
            GeradorApiframe('k', 'V5_5', 'mureka').criar(pedido, None)
        assert erro.value.fora_do_ar and erro.value.talvez_criado is talvez


def test_job_de_antes_do_deploy_tambem_troca_na_nova_tentativa(s, monkeypatch):
    """Job criado antes da troca automática (provedor só 'apiframe', pelo MUSICA_APIFRAME_MODELO=suno de 22/12)."""
    from musica import config
    monkeypatch.setattr(config, 'APIFRAME_MODELO', 'suno')
    mureka = GeradorApiframe('k', 'V5_5', 'mureka', creditos=6)
    suno = GeradorApiframe('k', 'V5_5', 'suno', creditos=11)
    s.gerador, s.geradores = mureka, [mureka, suno]
    pedidos = []
    monkeypatch.setattr(GeradorApiframe, 'criar', lambda self, pedido, webhook: pedidos.append(self.modelo) or 'job-2')
    musica = _nova(s)
    uc.escrever_letra(s, musica['id'])
    s.repositorio.atualizar(musica['id'], status='gerando', job_id='job-1', provedor='apiframe', geracoes=1)
    from musica.dominio.modelos import GERACAO_FALHOU, ResultadoGeracao
    uc.tratar_resultado(s, s.repositorio.por_id(musica['id']), ResultadoGeracao(GERACAO_FALHOU, erro='Generation failed'))
    assert pedidos == ['mureka']   # o Suno (que criou o job antigo) acabou de falhar: vai para o Mureka


# ------------------------------------------------------------------ os outros caminhos

def test_job_antigo_sem_gerador_e_consultado_pelo_provedor(s, dois):
    musica = _criar(s)
    s.repositorio.atualizar(musica['id'], provedor='simulado')   # job de antes da migration 124: só o provedor
    assert _consultar_ate_acabar(s, musica['id'])['status'] == 'previa_pronta'


def test_webhook_do_provedor_vale_para_os_dois_modelos(s):
    mureka = GeradorApiframe('chave', 'V5_5', 'mureka', creditos=6)
    suno = GeradorApiframe('chave', 'V5_5', 'suno', creditos=11)
    s.gerador, s.geradores = mureka, [mureka, suno]
    musica = _nova(s, status='gerando', job_id='job-1', provedor='apiframe:suno')
    import hashlib
    import hmac
    corpo = b'{"jobId": "job-1"}'
    segredo = hashlib.sha256(b'chave').hexdigest().encode()
    assinatura = hmac.new(segredo, corpo, hashlib.sha256).hexdigest()
    assert uc.aviso_do_gerador(s, 'apiframe', corpo, {'X-Webhook-Signature': assinatura})
    assert ('consultar', musica['id']) in [c[:2] for c in s.agenda.chamadas]
    assert not uc.aviso_do_gerador(s, 'outro', corpo, {'X-Webhook-Signature': assinatura})


def test_ajuste_depois_da_venda_vai_para_o_principal_mesmo_feita_na_reserva(s, dois):
    """Decisão de 22/12: a alteração é sempre gerada no principal (Mureka), não no gerador que fez a original."""
    mureka, suno = dois
    original = _paga(s)
    s.repositorio.atualizar(original['id'], gerador='simulado:suno')
    rascunho = _gerar(s, uc.criar_rascunho(s, original['id'], {}))
    assert rascunho['gerador'] == 'simulado:mureka'
    assert _detalhe(s, rascunho['id']) == [('simulado:mureka', 6, 'ajuste', 'pronta')]
    uc.usar_rascunho(s, rascunho['id'])
    assert s.repositorio.por_id(original['id'])['gerador'] == 'simulado:mureka'   # a música dela agora é a nova


def test_ajuste_com_o_principal_fora_vai_para_a_reserva(s, dois):
    mureka, _ = dois
    original = _paga(s)
    for i in range(3):
        s.saude.falhou('simulado:mureka', 100 + i)
    assert _gerar(s, uc.criar_rascunho(s, original['id'], {}))['gerador'] == 'simulado:suno'


def test_recuperacao_segue_a_troca(s, dois):
    mureka, _ = dois
    mureka.falhar = True
    musica = _nova(s)
    uc.escrever_letra(s, musica['id'])
    s.repositorio.atualizar(musica['id'], status='erro', erro='Generation failed', geracoes=3)
    assert uc.regerar_recuperacao(s, musica['id']) == 'gerando'
    musica = _consultar_ate_acabar(s, musica['id'])
    assert musica['status'] == 'previa_pronta' and musica['gerador'] == 'simulado:suno'


@pytest.mark.parametrize('idioma, idioma_no_estilo', [('pt-BR', 'Brazilian Portuguese'), ('es-MX', 'Mexican Spanish')])
def test_mureka_leva_idioma_e_voz_no_estilo_nos_dois_idiomas(s, dois, idioma, idioma_no_estilo):
    mureka, _ = dois
    musica = _nova(s, idioma=idioma)
    s.repositorio.atualizar(musica['id'], respostas={**musica['respostas'], 'estilo': 'pop', 'voz': 'masculina'})
    uc.escrever_letra(s, musica['id'])
    uc.gerar(s, musica['token'], 'ip')
    pedido = mureka.pedidos[-1]
    corpo = GeradorApiframe('k', 'V5_5', 'mureka')._corpo_mureka(pedido)
    assert idioma_no_estilo in corpo['prompt'] and 'vocals' in corpo['prompt']
    assert corpo['murekaParams']['lyrics'] == pedido.letra


def test_painel_do_gerador_na_analytics(s, dois):
    mureka, _ = dois
    mureka.falhar = True
    _falhar_musicas(s, 3)
    painel = uc.painel_geradores(s, 17, None, None)
    linhas = {l['gerador']: l for l in painel['geradores']}
    assert linhas['simulado:mureka']['principal'] and linhas['simulado:mureka']['fora_desde'] is not None
    assert linhas['simulado:mureka']['falhas'] == 3 and linhas['simulado:suno']['prontas'] == 3
    assert linhas['simulado:suno']['com_previa'] == 3 and linhas['simulado:mureka']['com_previa'] == 0
    # as gerações contam todas; os créditos só voltam nas falhas da Apiframe (GERACAO_DEVOLVIDA): no simulado, não
    assert linhas['simulado:mureka']['geracoes'] == 3 and linhas['simulado:mureka']['creditos'] == 18
    assert linhas['simulado:suno']['creditos'] == 33
    # o mesmo painel com uma falha da Apiframe: os créditos dela voltam
    s.repositorio.geracoes_detalhe.append({'musica_id': 0, 'produto_id': 17, 'job_id': 'j', 'motivo': 'primeira',
                                           'creditos': 6, 'gerador': 'apiframe:mureka', 'resultado': 'falhou'})
    linhas = {l['gerador']: l for l in uc.painel_geradores(s, 17, None, None)['geradores']}
    assert linhas['apiframe:mureka']['falhas'] == 1 and linhas['apiframe:mureka']['creditos'] == 0


def test_concluido_sem_audio_e_falha_mas_conta_custo(s, dois, monkeypatch):
    """A Apiframe concluiu (cobrou) e não mandou áudio: para a música e o disjuntor é falha (troca de modelo), mas o
    resultado é 'sem_audio', não 'falhou', para o crédito continuar no ROI."""
    mureka, _ = dois
    monkeypatch.setattr(mureka, 'consultar', lambda job_id: ResultadoGeracao(
        GERACAO_FALHOU, erro='terminou sem nenhuma faixa com áudio', sem_audio=True))
    musica = _consultar_ate_acabar(s, _criar(s)['id'])
    assert musica['status'] == 'previa_pronta' and musica['gerador'] == 'simulado:suno'
    assert _detalhe(s, musica['id'])[0] == ('simulado:mureka', 6, 'primeira', 'sem_audio')
    linhas = {l['gerador']: l for l in uc.painel_geradores(s, 17, None, None)['geradores']}
    assert linhas['simulado:mureka']['falhas'] == 1 and linhas['simulado:mureka']['creditos'] == 6


def test_corpo_do_suno_nao_muda():
    pedido = PedidoGeracao(titulo='T', letra='L', estilo='E', genero_vocal='f', negativo='N')
    corpo = GeradorApiframe('k', 'V5_5', 'suno')._corpo_suno(pedido)
    assert corpo['sunoParams']['vocal_gender'] == 'f' and corpo['prompt'] == 'L'
