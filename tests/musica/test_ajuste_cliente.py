"""A cliente ajusta a música já paga (docs/MUSICA.md "A cliente ajusta a música"): o quiz da página principal em modo
ajuste (/compra/<guid>/ajustar, preenchido e fora do funil) → resumo → letra → criar → escolher. Uma vez grátis, até 7
dias depois da compra, com o mesmo rascunho do admin. Brasil e México se comportam igual."""
from datetime import datetime, timedelta

import pytest

from musica import casos_de_uso as uc
from musica import config
from musica.casos_de_uso import Recusa
from tests.musica.test_casos_de_uso import _com_previa, _pagar
from tests.musica.test_idiomas_pos_compra import _paga as _paga_mx, cliente  # noqa: F401 (fixture)

GUID = 'g-500'


def _paga(s, recursos=('musica',)):
    musica = _com_previa(s)
    assert _pagar(s, musica, recursos=recursos)
    return s.repositorio.por_id(musica['id'])


def _comecar(s, mudar, pedido='', guid=GUID, pedido_id=500):
    """O que o quiz em modo ajuste manda (já montado): as respostas dela com as mudanças (None = apagou o campo)."""
    montadas = {**s.repositorio.do_pedido(pedido_id)['respostas'], **mudar}
    return uc.cliente_comecar_ajuste(s, guid, {k: v for k, v in montadas.items() if v is not None}, pedido)


def _escrever(s):
    """O worker escreve a letra que está na fila (a última chamada de escrever_letra)."""
    _, rascunho_id, pedido = [c for c in s.agenda.chamadas if c[0] == 'letra'][-1]
    uc.escrever_letra(s, rascunho_id, pedido, getattr(s.agenda, 'devolver', False))
    return s.repositorio.por_id(rascunho_id)


def _rascunho(s, musica):
    return s.repositorio.rascunho_ativo(musica['id'])


def _criar_e_gerar(s, musica, guid=GUID):
    uc.cliente_criar_musica(s, guid)
    rascunho = _rascunho(s, musica)
    uc.consultar(s, rascunho['id'])
    return s.repositorio.por_id(rascunho['id'])


# ------------------------------------------------------------ passo 1: o que mudar decide o caminho da letra

def test_so_a_voz_mantem_a_letra_e_vai_direto_para_criar(s):
    musica = _paga(s)
    antes = len(s.agenda.chamadas)
    rascunho = _comecar(s, {'voz': 'masculina'})
    assert rascunho['rascunho_cliente'] == 1 and rascunho['status'] == 'letra_pronta'
    assert rascunho['letra_suno'] == musica['letra_suno'] and rascunho['respostas']['voz'] == 'masculina'
    assert len(s.agenda.chamadas) == antes   # nada para a IA escrever
    depois = {**s.repositorio.por_id(musica['id']), 'ajustes_comecados_cliente': 0}   # só conta o começo
    assert depois == musica   # a dela não muda até ela escolher


def test_nome_e_pronuncia_ajustam_a_letra_atual(s):
    musica = _paga(s)
    rascunho = _comecar(s, {'nome': 'Heloísa', 'pronuncia': 'Heloísa se fala Eloísa'},
                                         'no refrão, "mãezinha"')
    assert rascunho['status'] == 'escrevendo'
    pedido = s.agenda.chamadas[-1][2]
    assert 'Heloísa' in pedido and 'Helena' in pedido and 'Eloísa' in pedido and 'mãezinha' in pedido
    letra = _escrever(s)
    assert letra['status'] == 'letra_pronta' and 'ajuste pedido' in letra['letra_suno']
    assert s.repositorio.por_id(musica['id'])['letra_suno'] == musica['letra_suno']


def test_so_o_pedido_escrito_ajusta_a_letra(s):
    _paga(s)
    _comecar(s, {}, 'trocar cunhada por cunhado')
    assert s.agenda.chamadas[-1][2] == 'trocar cunhada por cunhado'


def test_ocasiao_ou_lembrancas_pedem_letra_nova_com_o_pedido_junto(s):
    musica = _paga(s)
    rascunho = _comecar(s, {'ocasiao': 'Aniversário', 'clima': 'emocionante'}, 'citar o sítio')
    assert rascunho['status'] == 'escrevendo' and rascunho['letra_suno'] is None
    assert s.agenda.chamadas[-1] == ('letra', rascunho['id'], 'citar o sítio')
    assert _escrever(s)['status'] == 'letra_pronta'
    assert s.repositorio.por_id(musica['id'])['respostas'].get('ocasiao') is None


def test_letra_nova_leva_o_pedido_para_a_ia():
    from musica.adaptadores.letra_openai import mensagem_do_quiz
    assert 'também pediu:\ncitar o sítio' in mensagem_do_quiz({'nome': 'A'}, None, 'citar o sítio', 'pt-BR')
    assert 'también pidió:\ncitar' in mensagem_do_quiz({'nome': 'A'}, None, 'citar', 'es-MX')


def test_sem_mudanca_e_combinacao_invalida_sao_recusadas(s):
    _paga(s)
    with pytest.raises(Recusa, match='Mude alguma'):
        _comecar(s, {'nome': ' Helena ', 'voz': 'feminina'})   # igual (espaços não contam)
    with pytest.raises(Recusa, match='não combinam'):
        _comecar(s, {'estilo': 'samba', 'voz': 'dupla'})
    with pytest.raises(Recusa, match='Faltou preencher'):
        _comecar(s, {'nome': ''})
    assert _rascunho(s, s.repositorio.do_pedido(500)) is None


def test_campos_da_compra_ficam_travados(s):
    musica = _paga(s)
    rascunho = _comecar(s, {'voz': 'masculina', 'email': 'x@y.com', 'pedido_id': 9})
    assert rascunho['email'] is None and rascunho['pedido_id'] is None and 'email' not in rascunho['respostas']
    assert s.repositorio.por_id(musica['id'])['email'] == musica['email']


# ------------------------------------------------------------ passo 2: ajustes da letra (até 3)

def test_ate_tres_ajustes_da_letra(s):
    _paga(s)
    _comecar(s, {}, 'primeiro pedido')   # o do passo 1 não conta
    _escrever(s)
    for i in range(config.LIMITE_AJUSTES_CLIENTE):
        assert uc.ajuste_da_compra(s, GUID)['ajustes_restantes'] == config.LIMITE_AJUSTES_CLIENTE - i
        uc.cliente_pedir_ajuste(s, GUID, f'ajuste {i}')
        with pytest.raises(Recusa, match='sendo reescrita|já está sendo escrita'):
            uc.cliente_pedir_ajuste(s, GUID, 'clique duplo')
        _escrever(s)
    with pytest.raises(Recusa, match='todos os ajustes'):
        uc.cliente_pedir_ajuste(s, GUID, 'mais um')


# ------------------------------------------------------------ passo 3: criar usa o ajuste grátis

def test_criar_usa_o_ajuste_uma_vez_so(s):
    musica = _paga(s)
    _comecar(s, {'voz': 'masculina'})
    rascunho = _criar_e_gerar(s, musica)
    assert rascunho['status'] == 'previa_pronta' and rascunho['faixas']
    assert s.repositorio.por_id(musica['id'])['ajuste_cliente_em']
    with pytest.raises(Recusa, match='já está sendo criada'):
        uc.cliente_criar_musica(s, GUID)   # já pronta: não gera de novo (cada geração custa crédito)
    with pytest.raises(Recusa, match='não pode mais mudar'):
        uc.cliente_pedir_ajuste(s, GUID, 'mudar depois de criar')


def test_clique_duplo_no_criar(s):
    musica = _paga(s)
    _comecar(s, {'voz': 'masculina'})
    uc.cliente_criar_musica(s, GUID)
    with pytest.raises(Recusa, match='já está sendo criada'):
        uc.cliente_criar_musica(s, GUID)
    assert _rascunho(s, musica)['status'] == 'gerando'


def test_gerador_falhou_de_vez_ela_tenta_de_novo_algumas_vezes(s):
    musica = _paga(s)
    _comecar(s, {'voz': 'masculina'})
    uc.cliente_criar_musica(s, GUID)
    rascunho = _rascunho(s, musica)
    for _ in range(config.TENTATIVAS_AJUSTE_CLIENTE):
        s.repositorio.atualizar(rascunho['id'], status='erro')
        uc.cliente_criar_musica(s, GUID)
    s.repositorio.atualizar(rascunho['id'], status='erro')
    with pytest.raises(Recusa, match='equipe já foi avisada'):
        uc.cliente_criar_musica(s, GUID)


def test_gerador_recusou_na_hora_mensagem_da_cliente(s, monkeypatch):
    from musica.dominio import modelos as m_
    musica = _paga(s)
    _comecar(s, {'voz': 'masculina'})

    def recusa(*a, **k):
        raise m_.ErroGerador('sem crédito')
    monkeypatch.setattr(s.gerador, 'criar', recusa)
    with pytest.raises(Recusa, match='estúdio está ocupado') as e:
        uc.cliente_criar_musica(s, GUID)
    assert e.value.status == 503 and _rascunho(s, musica)['status'] == 'letra_pronta'   # pode tentar de novo
    assert s.repositorio.por_id(musica['id'])['ajuste_cliente_em'] is None   # nada foi criado: o ajuste não conta
    uc.cliente_pedir_ajuste(s, GUID, 'enquanto isso, mudar o refrão')        # e a letra ainda pode mudar


# ------------------------------------------------------------ passo 4: usar ou manter

def test_usar_troca_pela_nova_no_mesmo_token_e_refaz_o_video(s):
    musica = _paga(s, recursos=('musica', 'videoclipe'))
    s.repositorio.atualizar(musica['id'], video_status='pronto', video_versao=1)
    fotos = s.arquivos.pasta_video(musica['token']) / 'fotos'
    fotos.mkdir(parents=True)
    (fotos / '00.jpg').write_bytes(b'jpg')
    _comecar(s, {'voz': 'masculina'})
    _criar_e_gerar(s, musica)
    assert uc.cliente_usar(s, GUID)['video'] is True
    atual = s.repositorio.por_id(musica['id'])
    assert atual['token'] == musica['token'] and atual['respostas']['voz'] == 'masculina' and atual['refeita_em']
    assert atual['video_status'] == 'fazendo' and s.notificador.emails == []   # sem e-mail: ela está na tela
    assert uc.ajuste_da_compra(s, GUID)['situacao'] == uc.USADO
    with pytest.raises(Recusa, match='já usou'):
        _comecar(s, {'voz': 'feminina'})


def test_manter_depois_de_ouvir_usa_o_ajuste(s):
    musica = _paga(s)
    _comecar(s, {'voz': 'masculina'})
    rascunho = _criar_e_gerar(s, musica)
    assert uc.cliente_manter(s, GUID) is True
    assert s.repositorio.por_id(rascunho['id']) is None
    assert s.repositorio.por_id(musica['id'])['respostas']['voz'] == 'feminina'
    assert uc.ajuste_da_compra(s, GUID)['situacao'] == uc.USADO


def test_desistir_antes_de_criar_devolve_o_ajuste(s):
    musica = _paga(s)
    _comecar(s, {}, 'um pedido')
    assert uc.cliente_manter(s, GUID) is False
    assert s.repositorio.por_id(musica['id'])['ajuste_cliente_em'] is None
    assert uc.ajuste_da_compra(s, GUID)['situacao'] == uc.PODE


def test_depois_de_ir_ao_gerador_desistir_nao_devolve_o_ajuste(s):
    """Senão: falha, desiste, começa outro, gera de novo... crédito sem fim (a equipe refaz pelo admin)."""
    musica = _paga(s)
    _comecar(s, {'voz': 'masculina'})
    uc.cliente_criar_musica(s, GUID)
    s.repositorio.atualizar(_rascunho(s, musica)['id'], status='erro')
    assert uc.cliente_manter(s, GUID) is True
    assert uc.ajuste_da_compra(s, GUID)['situacao'] == uc.USADO


def test_falhou_de_vez_avisa_a_equipe_uma_vez_so(s):
    """O aviso sai na última tentativa; recarregar a página ou chamar de novo não repete o WhatsApp da equipe."""
    musica = _paga(s)
    _comecar(s, {'voz': 'masculina'})
    uc.cliente_criar_musica(s, GUID)
    rascunho = _rascunho(s, musica)
    for _ in range(config.TENTATIVAS_AJUSTE_CLIENTE):
        s.repositorio.atualizar(rascunho['id'], status='erro')
        uc.cliente_criar_musica(s, GUID)
    s.repositorio.atualizar(rascunho['id'], status='erro')
    for _ in range(3):
        with pytest.raises(Recusa, match='equipe já foi avisada'):
            uc.cliente_criar_musica(s, GUID)
    avisos = [a for a in s.notificador.alertas if 'última tentativa' in a and f"#{musica['id']}" in a]
    assert len(avisos) == 1


def test_admin_criando_no_rascunho_dela_usa_o_ajuste(s):
    musica = _paga(s)
    _comecar(s, {'voz': 'masculina'})
    rascunho = _rascunho(s, musica)
    uc.gerar_rascunho(s, rascunho['id'])   # o admin clicou em "Criar a música" no rascunho dela
    uc.consultar(s, rascunho['id'])
    uc.usar_rascunho(s, rascunho['id'])
    assert uc.ajuste_da_compra(s, GUID)['situacao'] == uc.USADO


def test_lembrancas_antigas_maiores_que_o_limite_nao_contam_como_mudanca(s):
    from musica.dominio.quiz import MAX_LETRAS_LEMBRANCAS
    musica = _paga(s)
    longas = 'Lembrança antiga. ' * 250   # ~4500 letras: quiz de 3 caixas
    s.repositorio.atualizar(musica['id'], respostas={**musica['respostas'], 'lembrancas': longas})
    montadas = {**s.repositorio.por_id(musica['id'])['respostas'], 'lembrancas': longas[:MAX_LETRAS_LEMBRANCAS], 'voz': 'masculina'}
    resumo = uc.cliente_resumo_ajuste(s, GUID, montadas)
    assert resumo['mudou'] == ['voz'] and resumo['letra'] == uc.IGUAL
    assert resumo['depois']['lembrancas'] == longas


def test_ajuste_da_letra_que_falhou_nao_gasta_o_pedido(s, monkeypatch):
    from musica.dominio import modelos as m_
    musica = _paga(s)
    _comecar(s, {}, 'primeiro pedido')
    _escrever(s)
    uc.cliente_pedir_ajuste(s, GUID, 'mais um')

    def falha(*a, **k):
        raise m_.ErroLetra('OpenAI fora')
    monkeypatch.setattr(s.escritor, 'escrever', falha)
    _escrever(s)
    rascunho = _rascunho(s, musica)
    assert rascunho['status'] == 'letra_pronta' and rascunho['ajustes_letra'] == 0
    assert uc.ajuste_da_compra(s, GUID)['ajustes_restantes'] == config.LIMITE_AJUSTES_CLIENTE


def test_pedido_dela_conta_antes_de_ir_para_a_fila(s, monkeypatch):
    """O worker pode falhar e devolver antes de a requisição terminar: contar depois apagaria a devolução."""
    from musica.dominio import modelos as m_
    musica = _paga(s)
    _comecar(s, {}, 'primeiro pedido')
    _escrever(s)
    rascunho_id = _rascunho(s, musica)['id']

    def falha(*a, **k):
        raise m_.ErroLetra('OpenAI fora')
    monkeypatch.setattr(s.escritor, 'escrever', falha)
    agendar = s.agenda.escrever_letra

    def worker_rapido(musica_id, ajuste=None, devolver=False):   # o worker roda antes de a requisição voltar
        agendar(musica_id, ajuste, devolver)
        uc.escrever_letra(s, musica_id, ajuste, devolver)
    monkeypatch.setattr(s.agenda, 'escrever_letra', worker_rapido)
    uc.cliente_pedir_ajuste(s, GUID, 'mais um')
    assert s.repositorio.por_id(rascunho_id)['ajustes_letra'] == 0


def test_ajuste_do_admin_que_falhou_nao_devolve_um_ajuste_a_ela(s, monkeypatch):
    from musica.dominio import modelos as m_
    musica = _paga(s)
    _comecar(s, {}, 'primeiro pedido')
    _escrever(s)
    rascunho = _rascunho(s, musica)
    s.repositorio.atualizar(rascunho['id'], ajustes_letra=config.LIMITE_AJUSTES_CLIENTE)
    uc.ajustar_rascunho(s, rascunho['id'], 'o admin pediu')

    def falha(*a, **k):
        raise m_.ErroLetra('OpenAI fora')
    monkeypatch.setattr(s.escritor, 'escrever', falha)
    _escrever(s)
    assert _rascunho(s, musica)['ajustes_letra'] == config.LIMITE_AJUSTES_CLIENTE


def test_letra_que_falhou_tem_mensagem_propria(s, monkeypatch):
    from musica.dominio import modelos as m_
    musica = _paga(s)
    _comecar(s, {'ocasiao': None, 'lembrancas': 'Outra lembrança, bem diferente da primeira.'})

    def falha(*a, **k):
        raise m_.ErroLetra('OpenAI fora')
    monkeypatch.setattr(s.escritor, 'escrever', falha)
    _escrever(s)
    assert _rascunho(s, musica)['status'] == 'erro_letra'
    for acao in (lambda: uc.cliente_pedir_ajuste(s, GUID, 'mais um'), lambda: uc.cliente_criar_musica(s, GUID)):
        with pytest.raises(Recusa, match='Não deu para escrever a letra nova'):
            acao()


@pytest.mark.parametrize('respostas', [
    {'nome': 'Ana', 'pronuncia': 'Aná (com acento no a)'},   # o admin editou fora do formato "<nome> se fala ..."
    {'nome': 'Ana e Bia', 'apelido': 'Aninha e Bibi (editado)', 'pronuncia': 'Bia se fala Bía',
     'pessoas': [{'nome': 'Ana', 'apelido': 'Aninha', 'pronuncia': ''}, {'nome': 'Bia', 'apelido': '', 'pronuncia': 'Bía'}]},
])
def test_pessoas_que_ela_nao_mexeu_ficam_como_estao(respostas):
    from musica.dominio import regras
    original = {'para_quem': 'filha', **respostas}
    pessoas = regras.pessoas_para_o_quiz(original)
    bruto = {'para_quem': 'filha', 'pessoas': pessoas}
    montadas = regras.montar_respostas(bruto, {'para_quem'}, 5)
    regras.manter_pessoas_sem_mudanca(montadas, pessoas, original)
    assert uc.mudancas(original, montadas) == []
    pessoas[0]['apelido'] = 'Nina'   # mexeu: vale o que ela mandou
    montadas = regras.montar_respostas({**bruto, 'pessoas': pessoas}, {'para_quem'}, 5)
    regras.manter_pessoas_sem_mudanca(montadas, pessoas, original)
    assert 'apelido' in uc.mudancas(original, montadas)


def test_desistir_e_recomecar_tem_limite(s):
    """Cada começo pode custar uma letra da OpenAI: sem limite, desistir e recomeçar seria um gasto sem fim."""
    musica = _paga(s)
    for _ in range(config.RECOMECOS_AJUSTE_CLIENTE):
        _comecar(s, {'voz': 'masculina'})
        uc.cliente_manter(s, GUID)
    with pytest.raises(Recusa, match='muitas vezes'):
        _comecar(s, {'voz': 'masculina'})
    assert _rascunho(s, musica) is None


def test_usar_com_o_video_sendo_feito_espera(s):
    musica = _paga(s, recursos=('musica', 'videoclipe'))
    _comecar(s, {'voz': 'masculina'})
    _criar_e_gerar(s, musica)
    s.repositorio.atualizar(musica['id'], video_status='fazendo')
    with pytest.raises(Recusa, match='videoclipe está sendo feito'):
        uc.cliente_usar(s, GUID)


# ------------------------------------------------------------ quando dá para ajustar

def test_prazo_de_sete_dias(s):
    musica = _paga(s)
    s.repositorio.atualizar(musica['id'], liberada_em=datetime.now() - timedelta(days=config.DIAS_AJUSTE_CLIENTE, hours=1))
    assert uc.ajuste_da_compra(s, GUID)['situacao'] == uc.PRAZO
    with pytest.raises(Recusa, match='7 dias'):
        _comecar(s, {'voz': 'masculina'})
    s.repositorio.atualizar(musica['id'], liberada_em=datetime.now() - timedelta(days=config.DIAS_AJUSTE_CLIENTE - 1))
    assert uc.ajuste_da_compra(s, GUID)['situacao'] == uc.PODE


def test_rascunho_do_admin_bloqueia_a_cliente_e_o_dela_bloqueia_o_admin(s):
    musica = _paga(s)
    uc.criar_rascunho(s, musica['id'], {'voz': 'masculina'})   # o admin começou
    assert uc.ajuste_da_compra(s, GUID)['situacao'] == uc.EQUIPE
    with pytest.raises(Recusa, match='equipe já está cuidando'):
        _comecar(s, {'voz': 'masculina'})
    with pytest.raises(Recusa, match='terminou'):
        uc.cliente_criar_musica(s, GUID)   # nada de mexer no rascunho do admin pela página dela
    uc.descartar_rascunho(s, _rascunho(s, musica)['id'])
    _comecar(s, {'voz': 'masculina'})
    assert uc.ajuste_da_compra(s, GUID)['situacao'] == uc.ANDAMENTO
    with pytest.raises(Recusa, match='Já existe'):
        uc.criar_rascunho(s, musica['id'], {})   # o admin vê o rascunho dela (com selo) e usa ou descarta


def test_compra_nao_paga_nao_ajusta(s):
    musica = _com_previa(s)
    s.repositorio.pedidos[500] = {'id': 500, 'guid': GUID, 'email': 'p@x.com', 'estado_id': 1003}
    with pytest.raises(Recusa) as e:
        uc.ajuste_da_compra(s, GUID)
    assert e.value.status == 404 and musica


# ------------------------------------------------------------ resumo e caminho da letra

def test_resumo_diz_o_que_mudou_e_nao_grava_nada(s):
    musica = _paga(s)
    montadas = {**musica['respostas'], 'nome': 'Heloísa', 'estilo': 'pagode', 'voz': 'masculina'}
    resumo = uc.cliente_resumo_ajuste(s, GUID, montadas)
    assert resumo['mudou'] == ['nome', 'estilo', 'voz'] and resumo['letra'] == uc.NOVA   # estilo pede letra nova
    assert _rascunho(s, musica) is None and s.repositorio.por_id(musica['id']) == musica
    nada = uc.cliente_resumo_ajuste(s, GUID, {**musica['respostas'], 'lembrancas': musica['respostas']['lembrancas'] + '\n '})
    assert nada['mudou'] == [] and nada['letra'] == uc.IGUAL


@pytest.mark.parametrize('mudou,pedido,caminho', [
    (['voz'], '', 'igual'), (['voz'], 'trocar o refrão', 'ajuste'), (['nome', 'pronuncia'], '', 'ajuste'),
    (['estilo'], '', 'nova'), (['lembrancas', 'nome'], '', 'nova'), ([], 'só a letra', 'ajuste')])
def test_caminho_da_letra(mudou, pedido, caminho):
    assert uc.caminho_da_letra(mudou, pedido) == caminho


def test_tirar_o_apelido_conta_como_mudanca(s):
    musica = _paga(s)
    assert uc.cliente_resumo_ajuste(s, GUID, {k: v for k, v in musica['respostas'].items() if k != 'apelido'})['mudou'] == ['apelido']


def test_so_tirar_a_pronuncia_nao_reescreve_a_letra_do_zero(s):
    musica = _paga(s)
    s.repositorio.atualizar(musica['id'], respostas={**musica['respostas'], 'pronuncia': 'Helena se fala Elena'})
    rascunho = _comecar(s, {'pronuncia': None})
    assert rascunho['status'] == 'letra_pronta' and rascunho['letra_suno'] == musica['letra_suno']


@pytest.mark.parametrize('respostas,esperado', [
    ({'nome': 'Helena', 'apelido': 'Lena', 'pronuncia': 'Helena se fala Elena'},
     [{'nome': 'Helena', 'apelido': 'Lena', 'pronuncia': 'Elena'}]),
    ({'nome': 'Theo', 'pronuncia': 'fala Téo, com acento'}, [{'nome': 'Theo', 'apelido': '', 'pronuncia': 'fala Téo, com acento'}]),
    ({'nome': 'Ana e Bia', 'pessoas': [{'nome': 'Ana', 'apelido': '', 'pronuncia': ''}, {'nome': 'Bia', 'apelido': 'Bibi', 'pronuncia': ''}]},
     [{'nome': 'Ana', 'apelido': '', 'pronuncia': ''}, {'nome': 'Bia', 'apelido': 'Bibi', 'pronuncia': ''}]),
])
def test_pessoas_para_o_quiz_desfaz_o_que_o_quiz_juntou(respostas, esperado):
    from musica.dominio import regras
    assert regras.pessoas_para_o_quiz(respostas) == esperado


def test_pessoas_ida_e_volta_nao_muda_nada():
    """Preencher o quiz e mandar de volta sem mexer dá as mesmas respostas (senão o resumo acusaria mudança)."""
    from musica.dominio import quiz as _quiz, regras
    for idioma, se_fala, e in (('pt-BR', ' se fala ', ' e '), ('es-MX', ' se dice ', ' y ')):
        q = _quiz.do_idioma(idioma)
        for original in ({'nome': 'Helena', 'apelido': 'Lena', 'pronuncia': f'Helena{se_fala}Elena'},
                         {'nome': f'Ana{e}Bia', 'apelido': f'Ana{e}Bibi',
                          'pessoas': [{'nome': 'Ana', 'apelido': '', 'pronuncia': ''}, {'nome': 'Bia', 'apelido': 'Bibi', 'pronuncia': ''}]}):
            volta = regras.montar_respostas({'pessoas': regras.pessoas_para_o_quiz(original, se_fala)}, q.CHAVES_VALIDAS,
                                            q.MAX_PESSOAS, q, e, se_fala)
            assert uc.mudancas(original, volta) == [], (idioma, original, volta)


# ------------------------------------------------------------ páginas e API (Brasil e México)

def _paga_br_no_cliente(s):
    from tests.musica.test_idiomas_pos_compra import _paga as paga
    return paga(s, idioma='pt-BR', guid='g-br')


def _corpo_quiz(musica, se_fala=' se fala ', **mudar):
    """O que o quiz em modo ajuste manda: respostas + pessoas + lembranças + "de"."""
    from musica.dominio import regras
    r = musica['respostas']
    respostas = {k: v for k, v in r.items() if k not in ('nome', 'apelido', 'pronuncia', 'pessoas')}
    respostas['pessoas'] = regras.pessoas_para_o_quiz(r, se_fala)
    respostas.update(mudar)
    return respostas


def _modo_ajuste(pagina):
    """O objeto AJUSTE que o quiz recebe (o tojson escapa acentos e <>, por isso lido como JSON)."""
    import json
    import re
    return json.loads(re.search(r'const AJUSTE = (.*?);\n', pagina).group(1))


def test_quiz_em_modo_ajuste_fora_do_funil(cliente, s):
    musica = _paga_br_no_cliente(s)
    compra = cliente.get('/musica/compra/g-br').get_data(as_text=True)
    assert 'Quer mudar algo na sua música?' in compra and '/musica/compra/g-br/ajustar' in compra
    assert 'uma única vez, grátis, até ' in compra
    pagina = cliente.get('/musica/compra/g-br/ajustar').get_data(as_text=True)
    modo = _modo_ajuste(pagina)
    assert 'Ajustar a minha música' in pagina and modo['url_resumo'] == '/musica/api/compra/g-br/ajuste/resumo'
    assert modo['pessoas'] == [{'nome': 'Helena', 'apelido': 'Dona Lena', 'pronuncia': ''}]
    assert modo['lembrancas'] == 'Bolo de fubá aos domingos' and modo['de'] == 'Patrícia'
    assert modo['respostas']['estilo'] == 'sertanejo' and 'nome' not in modo['respostas']
    assert 'window.etapaFunil = function () {}' in pagina and 'cf-turnstile' not in pagina
    assert 'href="/musica/compra/g-br"' in pagina and musica


def test_quiz_de_venda_continua_igual(cliente, s):
    pagina = cliente.get('/musica/criar').get_data(as_text=True)
    assert 'const AJUSTE = null;' in pagina and 'href="/musica/"' in pagina and 'Criar minha música' in pagina


def test_fluxo_inteiro_no_brasil(cliente, s):
    musica = _paga_br_no_cliente(s)
    r = cliente.post('/musica/api/compra/g-br/ajuste/resumo', json={'respostas': _corpo_quiz(musica, voz='masculina')})
    assert r.status_code == 200, r.get_json()
    assert r.get_json() == {'mudou': [{'campo': 'Voz', 'so_mudou': False, 'antes': 'Voz feminina',
                                       'depois': 'Voz masculina'}], 'letra': 'igual'}
    assert _rascunho(s, musica) is None   # o resumo não grava nada
    nada = cliente.post('/musica/api/compra/g-br/ajuste/resumo', json={'respostas': _corpo_quiz(musica)}).get_json()
    assert nada == {'mudou': [], 'letra': 'igual'}
    r = cliente.post('/musica/api/compra/g-br/ajuste', json={'respostas': _corpo_quiz(musica, voz='masculina'), 'pedido': ''})
    assert r.status_code == 200, r.get_json()
    assert 'Continuar o ajuste' in cliente.get('/musica/compra/g-br').get_data(as_text=True)
    pagina = cliente.get('/musica/compra/g-br/ajustar').get_data(as_text=True)
    assert 'A letra continua a mesma' in pagina and 'Esta é a sua única vez' in pagina
    assert 'Ajustes da letra: 3 de 3 restantes.' in pagina
    assert cliente.post('/musica/api/compra/g-br/ajuste/criar').status_code == 200
    assert cliente.get('/musica/api/compra/g-br/ajuste').get_json() == {'situacao': 'andamento', 'status': 'gerando'}
    uc.consultar(s, _rascunho(s, musica)['id'])
    pagina = cliente.get('/musica/compra/g-br/ajustar').get_data(as_text=True)
    assert 'Ficar com a nova' in pagina and '/musica/compra/g-br/ajustar/1.mp3' in pagina
    assert cliente.get('/musica/compra/g-br/ajustar/1.mp3').status_code == 200
    r = cliente.post('/musica/api/compra/g-br/ajuste/usar')
    assert r.get_json()['voltar'] == '/musica/compra/g-br?ajuste=usada'
    compra = cliente.get('/musica/compra/g-br?ajuste=usada').get_data(as_text=True)
    assert 'A sua música agora é a nova' in compra and 'Quer mudar algo' not in compra
    assert 'Você já usou o ajuste grátis' in cliente.get('/musica/compra/g-br/ajustar').get_data(as_text=True)
    assert s.repositorio.por_id(musica['id'])['respostas']['voz'] == 'masculina'


def test_fluxo_igual_no_mexico(cliente, s):
    musica = _paga_mx(s)
    compra = cliente.get('/mx/cancion/compra/g-mx').get_data(as_text=True)
    assert '¿Quieres cambiar algo de tu canción?' in compra and 'una sola vez, gratis, hasta el ' in compra
    pagina = cliente.get('/mx/cancion/compra/g-mx/ajustar').get_data(as_text=True)
    modo = _modo_ajuste(pagina)
    assert 'lang="es-MX"' in pagina and 'Cambiar mi canción' in pagina and modo['pessoas'][0]['nome'] == 'Guadalupe'
    assert modo['url_resumo'] == '/mx/cancion/api/compra/g-mx/ajuste/resumo' and 'href="/mx/cancion/compra/g-mx"' in pagina
    assert modo['textos']['contato_titulo'] == 'Por último, revisa tu nombre' and 'una sola vez' in modo['unica_vez']
    corpo = _corpo_quiz(musica, ' se dice ', estilo='banda')
    r = cliente.post('/mx/cancion/api/compra/g-mx/ajuste/resumo', json={'respostas': corpo})
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d['letra'] == 'nova' and d['mudou'][0]['campo'] == 'Estilo' and d['mudou'][0]['antes'] == 'Mariachi / Ranchera'
    r = cliente.post('/mx/cancion/api/compra/g-mx/ajuste', json={'respostas': _corpo_quiz(musica, ' se dice '), 'pedido': ''})
    assert r.status_code == 400 and r.get_json()['erro'] == 'Cambia alguna opción o escribe qué quieres cambiar en la letra.'
    assert cliente.post('/mx/cancion/api/compra/g-mx/ajuste', json={'respostas': corpo, 'pedido': 'el coro'}).status_code == 200
    r = cliente.post('/mx/cancion/api/compra/g-mx/ajuste', json={'respostas': corpo, 'pedido': 'otra vez'})
    assert r.status_code == 409 and r.get_json()['erro'] == 'Ya empezaste un cambio. Recarga la página.'
    assert 'Escribiendo la letra nueva' in cliente.get('/mx/cancion/compra/g-mx/ajustar').get_data(as_text=True)
    assert _rascunho(s, musica)['respostas']['estilo'] == 'banda'


def test_prazo_traduzido_no_mexico(cliente, s):
    musica = _paga_mx(s)
    s.repositorio.atualizar(musica['id'], liberada_em=datetime.now() - timedelta(days=30))
    r = cliente.post('/mx/cancion/api/compra/g-mx/ajuste', json={'respostas': _corpo_quiz(musica, ' se dice '), 'pedido': 'x'})
    assert r.get_json()['erro'] == 'El cambio gratis vale por 7 días después de la compra.'
    pagina = cliente.get('/mx/cancion/compra/g-mx/ajustar').get_data(as_text=True)
    assert 'ese plazo ya pasó' in pagina and 'Hacer otra canción' in pagina
    assert '¿Quieres cambiar algo' not in cliente.get('/mx/cancion/compra/g-mx').get_data(as_text=True)


def test_origem_invalida_e_compra_inexistente(cliente, s, monkeypatch):
    from musica import rotas
    _paga_br_no_cliente(s)
    assert cliente.get('/musica/compra/nao-existe/ajustar').status_code == 404
    assert cliente.post('/musica/api/compra/nao-existe/ajuste', json={'respostas': {}}).status_code == 404
    assert cliente.post('/musica/api/compra/nao-existe/ajuste/resumo', json={'respostas': {}}).status_code == 404
    assert cliente.post('/musica/api/compra/g-br/ajuste/qualquer').status_code == 404
    monkeypatch.setattr(rotas, '_origem_confiavel', lambda: False)
    assert cliente.post('/musica/api/compra/g-br/ajuste', json={'respostas': {}}).status_code == 403
    assert cliente.post('/musica/api/compra/g-br/ajuste/resumo', json={'respostas': {}}).status_code == 403
    assert cliente.post('/musica/api/compra/g-br/ajuste/criar').status_code == 403


def _folhas(d, prefixo=''):
    for k, v in d.items():
        yield from (_folhas(v, f'{prefixo}{k}.') if isinstance(v, dict) else [(prefixo + k, v)])


def test_textos_do_ajuste_nos_dois_idiomas():
    from musica import idiomas
    pt, es = idiomas.textos('pt-BR'), idiomas.textos('es-MX')
    assert dict(_folhas(pt['ajustar'])).keys() == dict(_folhas(es['ajustar'])).keys()
    assert set(pt['letra']) == set(es['letra'])
    assert set(pt['ajustar']['campos']) == set(uc.CAMPOS_EDITAVEIS)
    for textos in (pt, es):   # vão em atributos (placeholder, data-confirmar): aspas duplas quebrariam o HTML
        assert not [k for k, v in _folhas(textos['ajustar']) if '"' in v and k != '_como_usar']


def test_toda_recusa_do_ajuste_tem_traducao():
    """As mensagens dos casos de uso da cliente aparecem em espanhol no México."""
    import inspect
    import re
    from musica import idiomas
    fonte = inspect.getsource(uc)[inspect.getsource(uc).index('a cliente ajusta a música já paga'):]
    textos = idiomas.textos('es-MX')
    padroes = [p for p, _ in textos['recusas_padroes']]
    for mensagem in re.findall(r"Recusa\((f?)'([^']+)'", fonte):
        f, texto = mensagem
        if f:
            assert any(re.fullmatch(p, texto.replace('{config.DIAS_AJUSTE_CLIENTE}', '7')) for p in padroes), texto
        else:
            assert texto in textos['recusas'], texto
