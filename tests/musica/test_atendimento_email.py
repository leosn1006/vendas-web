"""A fila de atendimento por e-mail responde a Música (docs/ATENDIMENTO_EMAIL.md "Música"): o contexto (compra, ajuste,
prévia, quiz, presente), a decisão, os textos em pt-BR e es-MX e quando a resposta sai sozinha."""
import os
from datetime import datetime, timedelta

import pytest

os.environ.setdefault('OPENAI_API_KEY', 'sk-teste-nao-usada')

from musica import casos_de_uso as uc  # noqa: E402
from musica import integracao  # noqa: E402
from fluxos.email_respostas import decidir, montar_resposta  # noqa: E402
from fluxos.email_vinculo import Vinculo  # noqa: E402
from tests.musica.test_casos_de_uso import PRODUTO, _com_previa, _pagar  # noqa: E402
from tests.musica.test_idiomas_pos_compra import _paga as _paga_mx  # noqa: E402

PRODUTO_EMAIL = {'id': PRODUTO, 'nome': 'Canção de Presente', 'email_nome_remetente': 'Canção de Presente',
                 'email_cor_primaria': '#7a2e8f'}
PEDIDO_PAGO = {'id': 500, 'guid': 'g-500', 'email': 'patricia@exemplo.com', 'estado_id': 1000,
               'produto_id': PRODUTO, 'dns_origem': 'site.com.br'}


@pytest.fixture
def ctx(s, monkeypatch):
    """contexto_atendimento com o repositório falso; o produto dos testes vende música."""
    s.repositorio.produtos_musica = {PRODUTO}
    monkeypatch.setattr(integracao, 'servicos', lambda: s)
    return s


@pytest.fixture
def links(monkeypatch):
    monkeypatch.setenv('APP_BASE_URL', 'https://lsnlivros.com.br')


def _resposta(contexto, categoria='outros', pedido=None, vazio=False, nome='Patrícia', tem_comprovante=False):
    decisao = decidir('vendas', categoria, Vinculo(pedido=pedido), PRODUTO_EMAIL, False, tem_comprovante,
                      musica=contexto)
    html = None
    if decisao.resposta_tipo:
        html = montar_resposta(decisao.resposta_tipo, pedido, PRODUTO_EMAIL, nome, musica=contexto, vazio=vazio,
                               categoria=categoria)
    return decisao, html


# ------------------------------------------------------------ contexto: quem é ela

def test_compra_paga_pelo_email_dela_confere_e_tem_o_link_da_area_da_compra(ctx):
    musica = _com_previa(ctx)
    assert _pagar(ctx, musica)
    c = integracao.contexto_atendimento('Patricia@Exemplo.com', PEDIDO_PAGO, 'email')
    assert c['situacao'] == 'compra' and c['confere'] and c['caminho'] == '/musica/compra/g-500'
    assert c['ajuste'] == 'pode' and c['prazo'] and c['idioma'] == 'pt-BR'


def test_pedido_achado_por_email_escrito_no_corpo_nao_confere(ctx):
    musica = _com_previa(ctx)
    assert _pagar(ctx, musica)
    c = integracao.contexto_atendimento('outra.pessoa@gmail.com', PEDIDO_PAGO, 'email')
    assert c['situacao'] == 'compra' and not c['confere']
    # Nem a conversa basta: ela pode ter sido ligada ao pedido por um e-mail escrito no corpo
    assert not integracao.contexto_atendimento('outra.pessoa@gmail.com', PEDIDO_PAGO, 'thread')['confere']
    assert integracao.contexto_atendimento('patricia@exemplo.com', PEDIDO_PAGO, 'thread')['confere']


def test_musica_paga_sem_link_vai_para_uma_pessoa_e_nunca_recebe_o_quiz(ctx, links):
    ctx.repositorio.pedidos[502] = {'id': 502, 'guid': 'g-502', 'email': 'patricia@exemplo.com', 'estado_id': 1000}
    c = integracao.contexto_atendimento('patricia@exemplo.com', {**PEDIDO_PAGO, 'id': 502}, 'email')
    assert c['situacao'] == 'pedido'
    assert _resposta(c, 'outros')[0].estado == 'a_responder'
    sem_guid = {'situacao': 'compra', 'produto_id': PRODUTO, 'idioma': 'pt-BR', 'confere': True, 'caminho': None}
    assert _resposta(sem_guid, 'quer_comprar')[0].estado == 'a_responder'


def test_pedido_nao_pago_volta_para_a_previa(ctx):
    musica = _com_previa(ctx)
    ctx.repositorio.pedidos[501] = {'id': 501, 'guid': 'g-501', 'email': 'patricia@exemplo.com', 'estado_id': 1002,
                                    'dns_origem': 'site.com.br'}
    uc.vincular_ao_pedido(ctx, musica['token'], 501, PRODUTO)
    c = integracao.contexto_atendimento('patricia@exemplo.com', {**PEDIDO_PAGO, 'id': 501, 'estado_id': 1002},
                                        'email')
    assert c['situacao'] == 'previa' and c['caminho'] == f"/musica/p/{musica['token']}"


def test_previa_pelo_email_de_quem_escreveu_e_previa_velha_vira_quiz(ctx):
    musica = _com_previa(ctx)
    c = integracao.contexto_atendimento('patricia@exemplo.com', produto_do_alias=PRODUTO)
    assert c['situacao'] == 'previa' and c['confere'] and c['dominio'] == 'site.com.br'
    ctx.repositorio.atualizar(musica['id'], criado_em=datetime.now() - timedelta(days=40))
    c = integracao.contexto_atendimento('patricia@exemplo.com', produto_do_alias=PRODUTO)
    assert c['situacao'] is None and c['produto_id'] == PRODUTO   # escreveu para o musica@: o quiz


def test_ebook_continua_dos_ebooks(ctx):
    ebook = {**PEDIDO_PAGO, 'id': 900, 'produto_id': 11}
    assert integracao.contexto_atendimento('maria@gmail.com') is None
    assert integracao.contexto_atendimento('maria@gmail.com', ebook, 'email') is None
    assert integracao.contexto_atendimento('maria@gmail.com', ebook, 'thread', produto_do_alias=PRODUTO) is None


def test_quem_recebeu_o_presente_fica_com_uma_pessoa(ctx, links):
    musica = _com_previa(ctx)
    assert _pagar(ctx, musica)
    ctx.repositorio.atualizar(musica['id'], presente_thread_id='th-presente')
    c = integracao.contexto_atendimento('helena@gmail.com', thread_id='th-presente')
    assert c['situacao'] == 'presente' and not c['confere']
    assert _resposta(c, 'quer_comprar')[0].estado == 'a_responder'
    assert _resposta(c, 'agradecimento')[0].estado == 'sem_acao'


# ------------------------------------------------------------ decisão e textos

def test_email_vazio_para_a_musica_recebe_o_quiz_avisando_o_branco(ctx, links):
    c = integracao.contexto_atendimento('nova@gmail.com', produto_do_alias=PRODUTO)
    decisao, html = _resposta({**c, 'idioma': 'pt-BR'}, vazio=True, nome='')
    assert decisao.resposta_tipo == 'musica_quiz'
    assert 'chegou em branco' in html and 'https://lsnlivros.com.br/musica/' in html
    assert 'chave Pix' not in html and 'Estante' not in html and 'Canção de Presente' in html


def test_compra_recebe_a_area_da_compra_e_o_video_que_falta(ctx, links):
    musica = _com_previa(ctx)
    assert _pagar(ctx, musica, recursos=('musica', 'videoclipe'))
    c = integracao.contexto_atendimento('patricia@exemplo.com', PEDIDO_PAGO, 'email')
    decisao, html = _resposta(c, 'duvida_uso', PEDIDO_PAGO)
    assert decisao.resposta_tipo == 'musica_compra'
    assert 'https://site.com.br/musica/compra/g-500' in html and 'compra/g-500#video' in html
    assert 'Dona Lena' in html and 'Estante' not in html and 'livro' not in html


@pytest.mark.parametrize('situacao,esperado', [('pode', 'musica_ajuste'), ('andamento', 'musica_ajuste'),
                                               ('usado', None), ('prazo', None), ('equipe', None)])
def test_ajuste_so_dentro_do_prazo(ctx, links, situacao, esperado):
    musica = _com_previa(ctx)
    assert _pagar(ctx, musica)
    c = {**integracao.contexto_atendimento('patricia@exemplo.com', PEDIDO_PAGO, 'email'), 'ajuste': situacao}
    decisao, html = _resposta(c, 'ajuste_musica', PEDIDO_PAGO)
    assert decisao.resposta_tipo == esperado
    if situacao == 'pode':
        assert 'compra/g-500/ajustar' in html and c['prazo'] in html and 'uma vez, grátis' in html
    if situacao == 'andamento':
        assert 'Continuar o ajuste' in html


def test_previa_recebe_o_link_da_previa_no_dominio_dela(ctx, links):
    musica = _com_previa(ctx)
    c = integracao.contexto_atendimento('patricia@exemplo.com', produto_do_alias=PRODUTO)
    decisao, html = _resposta(c, 'quer_comprar')
    assert decisao.resposta_tipo == 'musica_previa'
    assert f"https://site.com.br/musica/p/{musica['token']}" in html and 'Quero a música completa' in html
    assert _resposta(c, 'pagou_e_cobrado')[0].estado == 'a_responder'   # "já paguei": uma pessoa confere


def test_comprovante_e_pagamento_ficam_com_uma_pessoa(ctx, links):
    musica = _com_previa(ctx)
    assert _pagar(ctx, musica)
    c = integracao.contexto_atendimento('patricia@exemplo.com', PEDIDO_PAGO, 'email')
    assert _resposta(c, 'outros', PEDIDO_PAGO, tem_comprovante=True)[0].estado == 'a_responder'
    assert _resposta(c, 'pagamento', PEDIDO_PAGO)[0].estado == 'a_responder'
    assert _resposta(c, 'reclamacao', PEDIDO_PAGO)[0].estado == 'a_responder'


def test_mexico_em_espanhol(ctx, links):
    _paga_mx(ctx)
    pedido = {'id': 700, 'guid': 'g-mx', 'email': 'patricia@ejemplo.com', 'estado_id': 1000, 'produto_id': PRODUTO,
              'dns_origem': 'site.com'}
    c = integracao.contexto_atendimento('patricia@ejemplo.com', pedido, 'email')
    assert c['idioma'] == 'es-MX'
    _, html = _resposta(c, 'outros', pedido, nome='Patricia')
    assert '¡Hola, Patricia!' in html and 'https://site.com/mx/cancion/compra/g-mx' in html
    assert 'Abrir mi canción' in html and 'Olá' not in html
    _, html = _resposta({**c, 'ajuste': 'pode'}, 'ajuste_musica', pedido)
    assert 'Cambiar mi canción' in html and 'una sola vez' in html
    quiz = {'situacao': None, 'produto_id': PRODUTO, 'idioma': 'es-MX', 'confere': False, 'caminho': None}
    _, html = _resposta(quiz, 'quer_comprar')
    assert 'https://lsnlivros.com.br/mx/cancion/' in html and 'Hacer mi canción' in html


def test_textos_do_atendimento_existem_nos_dois_idiomas():
    from musica import idiomas
    pt = idiomas.textos('pt-BR')['atendimento_email']
    es = idiomas.textos('es-MX')['atendimento_email']
    assert set(pt) == set(es)
    assert all('"' not in v for v in list(pt.values()) + list(es.values()))


# ------------------------------------------------------------ envio automático

@pytest.fixture
def auto(monkeypatch):
    import database
    monkeypatch.setattr(database, 'thread_email_ja_respondido', lambda t: False)
    monkeypatch.setattr(database, 'contar_respostas_automaticas_recentes', lambda e, horas=24: 0)
    monkeypatch.setenv('EMAIL_ATENDIMENTO_AUTO_TIPOS', 'musica_compra,musica_ajuste,musica_previa,musica_quiz')


def test_link_dela_so_sai_sozinho_quando_confere(auto):
    from fluxos.fluxo_email_conversas import _pode_enviar_sozinho
    for tipo in ('musica_compra', 'musica_ajuste', 'musica_previa'):
        assert _pode_enviar_sozinho(tipo, 'email', 't', 'a@x.com', confere=True)
        assert not _pode_enviar_sozinho(tipo, 'email', 't', 'a@x.com', confere=False)   # e-mail escrito no corpo
        assert not _pode_enviar_sozinho(tipo, 'telefone', 't', 'a@x.com')
    assert _pode_enviar_sozinho('musica_quiz', None, 't', 'a@x.com')   # o quiz não tem nada dela


# ------------------------------------------------------------ o leitor (_triar, _resposta_ia)

def test_vazio_para_a_musica_nao_e_chave_pix_nem_chama_a_ia(monkeypatch):
    import agente_triagem_email
    from fluxos.fluxo_email_conversas import _triar

    def ia(*a, **k):
        raise AssertionError('não devia chamar a IA')
    monkeypatch.setattr(agente_triagem_email, 'triar_email', ia)
    t = _triar('', '', 'musica@lsnlivros.com.br', [], False, da_musica=True)
    assert (t.tipo, t.categoria) == ('vendas', 'outros')


def test_triagem_recebe_a_dica_da_musica(monkeypatch):
    import agente_triagem_email
    from fluxos.fluxo_email_conversas import _triar
    chamadas = []
    monkeypatch.setattr(agente_triagem_email, 'triar_email', lambda *a, **k: chamadas.append(k) or 'ok')
    assert _triar('Quero mudar o nome na música', '', 'musica@', [], False, da_musica=True) == 'ok'
    assert chamadas == [{'da_musica': True}]


def test_ia_que_falha_nao_derruba_a_analise(monkeypatch):
    from fluxos.fluxo_email_conversas import _resposta_ia

    class Banco:
        def get_produto_disponivel_web(self, pid):
            return {'id': pid}

        def buscar_historico_email_conversa(self, pid, limite=10):
            raise ValueError('produto sem prompt_vendas_email')
    assert _resposta_ia(Banco(), {'id': 1, 'produto_id': PRODUTO}, 'oi') is None


CHAVE_MUSICA = {'produto_id': PRODUTO, 'aponta_produto': 1, 'vende_musica': 1}
CHAVE_EBOOK = {'produto_id': 11, 'aponta_produto': 1, 'vende_musica': 0}


def _analisar_email(monkeypatch, ctx, texto, remetente='nova@gmail.com', pedido=None, metodo=None, assunto='',
                    chave=CHAVE_MUSICA, triagem=None):
    """_analisar com Gmail e banco falsos: e-mail para o musica@ (chave PIX antiga da Música)."""
    import agente_triagem_email
    import base64
    from fluxos import email_vinculo
    from fluxos import fluxo_email_conversas as mod

    class Banco:
        def buscar_chave_pix_do_email(self, destinatarios):
            return chave

        def get_produto_by_id(self, pid):
            return PRODUTO_EMAIL if pid == PRODUTO else {'id': pid, 'nome': 'Tempero'}
    monkeypatch.setattr(email_vinculo, 'vincular', lambda *a, **k: Vinculo(pedido=pedido, metodo=metodo))
    if triagem:
        monkeypatch.setattr(agente_triagem_email, 'triar_email', lambda *a, **k: triagem)
    corpo = base64.urlsafe_b64encode(texto.encode()).decode()
    full = {'id': 'm1', 'threadId': 't1', 'payload': {'mimeType': 'text/plain', 'body': {'data': corpo},
                                                      'headers': [{'name': 'Subject', 'value': assunto}]}}
    registro = {'remetente_email': remetente, 'gmail_thread_id': 't1', 'destinatario': 'musica@lsnlivros.com.br',
                'recebido_em': datetime.now()}
    analise = mod._analisar(None, Banco(), full, 'm1', registro, '', ['musica@lsnlivros.com.br'])
    return registro, analise


def test_vazio_para_o_musica_vira_quiz_do_alias_da_musica(ctx, links, monkeypatch):
    """O caso de 03/12: e-mail em branco para o musica@ ganhava "esse endereço é a nossa chave Pix... livro"."""
    registro, analise = _analisar_email(monkeypatch, ctx, '')
    assert registro['categoria'] == 'outros' and registro['resposta_tipo'] == 'musica_quiz'
    assert registro['produto_id'] == PRODUTO and 'chegou em branco' in registro['resposta_html']
    assert 'chave Pix' not in registro['resposta_html'] and not analise['confere']


def test_compradora_escreve_vazio_e_recebe_a_area_da_compra(ctx, links, monkeypatch):
    musica = _com_previa(ctx)
    assert _pagar(ctx, musica)
    registro, analise = _analisar_email(monkeypatch, ctx, '', remetente='patricia@exemplo.com',
                                        pedido=PEDIDO_PAGO, metodo='email')
    assert registro['resposta_tipo'] == 'musica_compra' and registro['pedido_id'] == 500
    assert 'https://site.com.br/musica/compra/g-500' in registro['resposta_html'] and analise['confere']


def test_pedido_de_ebook_achado_para_o_musica_e_descartado(ctx, links, monkeypatch):
    ebook = {**PEDIDO_PAGO, 'id': 900, 'produto_id': 11}
    registro, _ = _analisar_email(monkeypatch, ctx, '', remetente='maria@gmail.com', pedido=ebook, metodo='email')
    assert registro['pedido_id'] is None and registro['resposta_tipo'] == 'musica_quiz'


def test_pedido_so_no_assunto_nao_e_email_em_branco(ctx, links, monkeypatch):
    from agente_triagem_email import TriagemEmail
    musica = _com_previa(ctx)
    assert _pagar(ctx, musica)
    registro, _ = _analisar_email(monkeypatch, ctx, '', remetente='patricia@exemplo.com', pedido=PEDIDO_PAGO,
                                  metodo='email', assunto='Errei o nome da minha mãe',
                                  triagem=TriagemEmail(tipo='vendas', categoria='ajuste_musica', motivo='x'))
    assert registro['resposta_tipo'] == 'musica_ajuste' and 'chegou em branco' not in registro['resposta_html']
    registro, _ = _analisar_email(monkeypatch, ctx, '', remetente='patricia@exemplo.com', pedido=PEDIDO_PAGO,
                                  metodo='email', assunto='Re: Pedido #500 ✅ A música de Dona Lena está pronta')
    assert 'chegou em branco' in registro['resposta_html']   # o assunto do nosso e-mail não conta


def test_aviso_de_empresa_para_o_musica_continua_ruido(ctx, links, monkeypatch):
    from agente_triagem_email import TriagemEmail
    registro, _ = _analisar_email(monkeypatch, ctx, 'Nova venda aprovada! Acesse o painel.', remetente='no@hotmart.com',
                                  triagem=TriagemEmail(tipo='ruido', categoria='ruido', motivo='aviso automático'))
    assert registro['estado'] == 'sem_acao' and registro['resposta_tipo'] is None


def test_quem_tem_previa_e_escreve_para_a_chave_do_ebook_segue_nos_ebooks(ctx, links, monkeypatch):
    _com_previa(ctx)
    registro, _ = _analisar_email(monkeypatch, ctx, '', remetente='patricia@exemplo.com', chave=CHAVE_EBOOK)
    assert registro['categoria'] == 'chave_pix' and registro['resposta_tipo'] == 'chave_pix'


def test_espanhol_sem_produto_do_mexico_fica_em_portugues(monkeypatch):
    from types import SimpleNamespace
    from fluxos.fluxo_email_conversas import _idioma_da_musica
    monkeypatch.setattr(integracao, 'produto_da_musica', lambda idioma: None)
    c = _idioma_da_musica({'situacao': None, 'produto_id': PRODUTO, 'idioma': None}, SimpleNamespace(idioma='es'))
    assert c['idioma'] == 'pt-BR' and c['produto_id'] == PRODUTO
    monkeypatch.setattr(integracao, 'produto_da_musica', lambda idioma: {'id': 31})
    c = _idioma_da_musica({'situacao': None, 'produto_id': PRODUTO, 'idioma': None}, SimpleNamespace(idioma='es'))
    assert c['idioma'] == 'es-MX' and c['produto_id'] == 31


# ------------------------------------------------------------ segunda revisão (04/12)

def test_previa_so_conta_se_escreveu_para_o_endereco_da_musica(ctx, monkeypatch):
    """Cliente de e-book que um dia fez uma prévia e escreve para o admin@ sobre receitas não recebe a prévia; o
    México (sem remetente próprio, os e-mails saem do EMAIL_FROM) conta pelo endereço de onde saem os e-mails dela."""
    _com_previa(ctx)
    monkeypatch.setenv('EMAIL_FROM', 'admin@lsnlivros.com.br')
    assert integracao.contexto_atendimento('patricia@exemplo.com', destinatarios=['receitas@lsnlivros.com.br']) is None
    c = integracao.contexto_atendimento('patricia@exemplo.com', destinatarios=['Admin@lsnlivros.com.br'])
    assert c['situacao'] == 'previa' and c['confere']


def test_pedido_da_musica_com_contexto_falhando_vai_para_uma_pessoa(ctx, links, monkeypatch):
    from fluxos import fluxo_email_conversas as mod
    monkeypatch.setattr(mod, '_contexto_musica', lambda *a, **k: None)
    musica = mod.contexto_musica_do_pedido(PEDIDO_PAGO, 'patricia@exemplo.com', 'email', 't1')
    assert musica['situacao'] == 'pedido'
    assert _resposta(musica, 'acesso_estante', PEDIDO_PAGO)[0].estado == 'a_responder'   # nunca a Estante
    monkeypatch.setattr(integracao, 'produto_vende_musica', lambda pid: (_ for _ in ()).throw(RuntimeError('banco')))
    assert mod.contexto_musica_do_pedido(PEDIDO_PAGO, 'a@x.com', 'email', 't1')['situacao'] == 'pedido'
    assert mod.contexto_musica_do_pedido({**PEDIDO_PAGO, 'produto_id': 11}, 'a@x.com', 'email', 't1')['situacao'] \
        == 'pedido'   # sem como saber: uma pessoa


def test_ebook_continua_ebook_no_contexto_do_pedido(ctx):
    from fluxos import fluxo_email_conversas as mod
    assert mod.contexto_musica_do_pedido({**PEDIDO_PAGO, 'produto_id': 11}, 'a@x.com', 'email', 't1') is None


def test_so_o_alias_nao_diz_a_ia_que_e_cliente(ctx, links, monkeypatch):
    import agente_triagem_email
    from agente_triagem_email import TriagemEmail
    chamadas = []
    monkeypatch.setattr(agente_triagem_email, 'triar_email',
                        lambda *a, **k: chamadas.append(k) or TriagemEmail(tipo='ruido', categoria='ruido', motivo='x'))
    registro, _ = _analisar_email(monkeypatch, ctx, 'Venda aprovada: Canção de Presente', remetente='no@hotmart.com')
    assert chamadas == [{'da_musica': False}] and registro['estado'] == 'sem_acao'
    chamadas.clear()
    _com_previa(ctx)
    _analisar_email(monkeypatch, ctx, 'Quero ouvir completa', remetente='patricia@exemplo.com')
    assert [c['da_musica'] for c in chamadas] == [True]
    assert 'NÃO PAGA: prévia de' in chamadas[0]['ficha'] and '"Dona Lena"' in chamadas[0]['ficha']


@pytest.mark.parametrize('assunto', ['RV: Tu canción está lista', 'R: Pedido', 'TR: Votre chanson', 'AW: x'])
def test_encaminhado_em_outros_idiomas_e_em_branco(assunto):
    from fluxos.fluxo_email_conversas import _em_branco
    assert _em_branco('', assunto, [])
    assert not _em_branco('', 'Errei o nome', [])


def test_link_segue_a_url_publica_da_musica(ctx, links, monkeypatch):
    from musica import config
    monkeypatch.setattr(config, 'URL_PUBLICA', 'https://musica.exemplo.com')
    musica = _com_previa(ctx)
    assert _pagar(ctx, musica)
    c = integracao.contexto_atendimento('patricia@exemplo.com', PEDIDO_PAGO, 'email')
    _, html = _resposta(c, 'outros', PEDIDO_PAGO)
    assert 'https://musica.exemplo.com/musica/compra/g-500' in html
