"""Clipe animado comprado depois da música (docs/MUSICA.md "Clipe animado"): o botão da área da compra leva ao plano
complemento (fora da vitrine), o checkout confere a música JÁ comprada, o pagamento libera só o clipe (nunca o falso
"paga de novo") e as duas áreas da compra (a do pedido da música e a do clipe) mostram o clipe — um por música."""
import pytest

from musica import casos_de_uso as uc
from musica import integracao, rotas
from musica.casos_de_uso import Recusa
from musica.dominio.recursos import plano_vende_complemento, plano_vende_musica
from tests.musica.test_clipe_compra import cliente  # noqa: F401 (fixture)
from tests.musica.test_idiomas_pos_compra import PRODUTO, _paga

PLANO_CLIPE = {'slug': 'clipe-avulso', 'padrao': 0, 'principais': [{'tipo': 'musica', 'recurso': 'animacao'}]}
PLANO_JUNTO = {'slug': 'clipe', 'padrao': 0, 'principais': [{'tipo': 'musica', 'recurso': 'musica'},
                                                            {'tipo': 'musica', 'recurso': 'animacao'}]}


def _so_musica(s):
    return _paga(s, idioma='pt-BR', recursos=('musica',), guid='g-musica')


def _pedido_do_clipe(s, musica, pedido_id=701, pago=True, guid=None):
    s.repositorio.pedidos[pedido_id] = {'id': pedido_id, 'guid': guid or f'g-{pedido_id}', 'email': 'a@b.c',
                                        'estado_id': 1000 if pago else 1002, 'dns_origem': 'site.com'}
    s.repositorio.itens[pedido_id] = ['animacao']
    uc.vincular_complemento(s, musica['token'], pedido_id, PRODUTO)


# ------------------------------------------------------------------ o plano

def test_plano_complemento_e_o_que_vende_so_o_clipe():
    assert plano_vende_complemento(PLANO_CLIPE) and plano_vende_musica(PLANO_CLIPE)   # precisa do token também
    assert not plano_vende_complemento(PLANO_JUNTO)
    assert not plano_vende_complemento({'principais': [{'tipo': 'musica', 'recurso': 'musica'}]})
    assert not plano_vende_complemento(None)


# ------------------------------------------------------------------ checkout

def test_checkout_do_clipe_aceita_a_musica_comprada(s):
    musica = _so_musica(s)
    assert uc.musica_para_complemento(s, musica['token'], PRODUTO)['id'] == musica['id']
    with pytest.raises(Recusa, match='já foi comprada'):   # o plano da música continua recusando
        uc.musica_para_checkout(s, musica['token'], PRODUTO)


def test_checkout_do_clipe_recusa_musica_nao_comprada_ou_de_outro_produto(s):
    musica = uc.criar_musica(s, PRODUTO, {'para_quem': 'Mãe', 'nome': 'Ana', 'lembrancas': 'praia', 'de': 'Leo'}, 'a@b.c', '', '1.2.3.4')
    with pytest.raises(Recusa):
        uc.musica_para_complemento(s, musica['token'], PRODUTO)
    paga = _so_musica(s)
    with pytest.raises(Recusa):
        uc.musica_para_complemento(s, paga['token'], PRODUTO + 1)
    with pytest.raises(Recusa):
        uc.musica_para_complemento(s, '', PRODUTO)


@pytest.mark.parametrize('recursos', [('musica', 'animacao'), ('musica', 'videoclipe')])
def test_checkout_do_clipe_recusa_quem_ja_tem_clipe(s, recursos):
    musica = _paga(s, idioma='pt-BR', recursos=recursos, guid='g-musica')
    with pytest.raises(Recusa, match='já tem o clipe'):
        uc.musica_para_complemento(s, musica['token'], PRODUTO)


def test_checkout_do_clipe_recusa_depois_do_clipe_pago(s):
    musica = _so_musica(s)
    _pedido_do_clipe(s, musica)
    assert uc.liberar_do_pedido(s, 701)
    with pytest.raises(Recusa, match='já tem o clipe'):
        uc.musica_para_complemento(s, musica['token'], PRODUTO)


def test_integracao_escolhe_a_conferencia_pelo_plano(s, monkeypatch):
    monkeypatch.setattr(integracao, 'servicos', lambda: s)
    musica = _so_musica(s)
    integracao.conferir_para_checkout(musica['token'], PRODUTO, PLANO_CLIPE)
    with pytest.raises(Recusa):
        integracao.conferir_para_checkout(musica['token'], PRODUTO, PLANO_JUNTO)
    s.repositorio.pedidos[702] = {'id': 702, 'guid': 'g-702', 'email': 'a@b.c', 'estado_id': 1002}
    integracao.vincular_ao_pedido(musica['token'], 702, PRODUTO, plano=PLANO_CLIPE)
    assert s.repositorio.do_pedido(702)['id'] == musica['id']


def test_checkout_do_clipe_recusa_musica_de_outro_idioma(s, monkeypatch):
    monkeypatch.setattr(integracao, 'servicos', lambda: s)
    musica = _paga(s, idioma='es-MX', recursos=('musica',), guid='g-mx')
    with pytest.raises(Recusa):
        integracao.conferir_para_checkout(musica['token'], PRODUTO, PLANO_CLIPE)


# ------------------------------------------------------------------ liberação

def test_pagar_o_clipe_libera_so_o_clipe_sem_o_aviso_de_paga_de_novo(s):
    musica = _so_musica(s)
    _pedido_do_clipe(s, musica)
    assert uc.liberar_do_pedido(s, 701)
    m = s.repositorio.por_id(musica['id'])
    assert m['clipe_pedido_id'] == 701 and m['pedido_id'] == 700   # a música continua do pedido dela
    assert not any('paga de novo' in a for a in s.notificador.alertas)
    assert not uc.liberar_do_pedido(s, 701)   # idempotente, sem aviso
    assert not s.notificador.alertas


def test_dois_pix_do_clipe_avisam_a_equipe(s):
    musica = _so_musica(s)
    _pedido_do_clipe(s, musica, 701)
    s.repositorio.pedidos[703] = {'id': 703, 'guid': 'g-703', 'email': 'a@b.c', 'estado_id': 1000}
    s.repositorio.itens[703] = ['animacao']
    s.repositorio.vincular_pedido(musica['id'], 703)   # a corrida: as duas abas passaram na conferência
    assert uc.liberar_do_pedido(s, 701)
    assert not uc.liberar_do_pedido(s, 703)
    assert any('Clipe da música' in a and 'pago de novo' in a and '#703' in a for a in s.notificador.alertas)
    assert not any('paga de novo' in a for a in s.notificador.alertas)


def test_clipe_pago_de_musica_nao_paga_avisa_e_nao_libera(s):
    musica = uc.criar_musica(s, PRODUTO, {'para_quem': 'Mãe', 'nome': 'Ana', 'lembrancas': 'praia', 'de': 'Leo'}, 'a@b.c', '', '1.2.3.4')
    s.repositorio.pedidos[704] = {'id': 704, 'guid': 'g-704', 'email': 'a@b.c', 'estado_id': 1000}
    s.repositorio.itens[704] = ['animacao']
    s.repositorio.vincular_pedido(musica['id'], 704)
    assert not uc.liberar_do_pedido(s, 704)
    m = s.repositorio.por_id(musica['id'])
    assert not m['liberada_em'] and not m['clipe_pedido_id']
    assert any('não está paga' in a for a in s.notificador.alertas)


def test_plano_com_clipe_junto_marca_o_clipe_pago(s):
    musica = _paga(s, idioma='pt-BR', recursos=('musica', 'animacao'), guid='g-junto')
    assert s.repositorio.por_id(musica['id'])['clipe_pedido_id'] == 700


# ------------------------------------------------------------------ área da compra

def test_as_duas_areas_mostram_o_clipe(s):
    musica = _so_musica(s)
    _, _, recursos = uc.compra(s, 'g-musica')
    assert 'animacao' not in recursos
    _pedido_do_clipe(s, musica, guid='g-clipe')
    uc.liberar_do_pedido(s, 701)
    for guid in ('g-musica', 'g-clipe'):
        pedido, m, recursos = uc.compra(s, guid)
        assert m['id'] == musica['id'] and {'musica', 'animacao'} <= recursos
    assert 'animacao' in uc.musica_liberada(s, musica['token'])[1]


def test_clipe_nao_pago_nao_aparece(s):
    musica = _so_musica(s)
    _pedido_do_clipe(s, musica, pago=False)
    _, _, recursos = uc.compra(s, 'g-musica')
    assert 'animacao' not in recursos


def test_fotos_do_clipe_pelo_link_do_pedido_do_clipe(s):
    import io
    musica = _so_musica(s)
    _pedido_do_clipe(s, musica, guid='g-clipe')
    uc.liberar_do_pedido(s, 701)
    assert uc.receber_foto_clipe(s, 'g-clipe', 'quem_recebe', io.BytesIO(b'foto'), True) == 1
    uc.iniciar_clipe(s, 'g-musica', 1, True)   # o link do pedido da música serve também
    assert s.agenda.chamadas[-1] == ('clipe', musica['id'])


# ------------------------------------------------------------------ o botão

@pytest.fixture
def planos(monkeypatch):
    import database
    lista = [{'slug': 'basico', 'ativo': 1, 'padrao': 1}, {'slug': 'clipe-avulso', 'ativo': 1, 'padrao': 0}]
    por_slug = {'basico': {'slug': 'basico', 'padrao': 1, 'principais': [{'tipo': 'musica', 'recurso': 'musica'}]},
                'clipe-avulso': {**PLANO_CLIPE, 'preco_promocional': 14.9}}
    monkeypatch.setattr(database, 'listar_planos_produto', lambda pid: lista)
    monkeypatch.setattr(database, 'get_plano_venda', lambda pid, slug=None: por_slug.get(slug))
    monkeypatch.delenv(f'CHECKOUT_VALOR_TESTE_PRODUTO_{PRODUTO}', raising=False)
    return lista


def test_botao_do_clipe_para_quem_tem_so_a_musica(s, planos):
    musica = _so_musica(s)
    oferta = rotas._oferta_clipe(musica, {'musica'})
    base = f"/pay/{PRODUTO}?plano=clipe-avulso&musica={musica['token']}&compra="
    assert oferta['link'].startswith(base) and 'g-musica' not in oferta['link']   # o guid da área não vai no link
    assert uc.comprador_para_checkout(s, oferta['link'].removeprefix(base), musica['token'])
    assert '14,90' in oferta['preco']


def test_sem_botao_com_clipe_com_plano_inativo_ou_fora_do_brasil(s, planos):
    musica = _so_musica(s)
    assert rotas._oferta_clipe(musica, {'musica', 'animacao'}) is None
    assert rotas._oferta_clipe(musica, {'musica', 'videoclipe'}) is None
    assert rotas._oferta_clipe({**musica, 'clipe_pedido_id': 9}, {'musica'}) is None
    assert rotas._oferta_clipe({**musica, 'idioma': 'es-MX'}, {'musica'}) is None
    planos[1]['ativo'] = 0
    assert rotas._oferta_clipe(musica, {'musica'}) is None


def test_area_da_compra_mostra_e_esconde_o_botao(s, planos, cliente):  # noqa: F811
    musica = _so_musica(s)
    html = cliente.get('/musica/compra/g-musica').get_data(as_text=True)
    assert 'id="clipe-oferta"' in html and 'plano=clipe-avulso' in html and 'R$ 14,90' in html
    assert '&amp;compra=' in html and 'compra=g-musica' not in html   # dados de quem comprou, sem expor o guid
    _pedido_do_clipe(s, musica, guid='g-clipe')
    uc.liberar_do_pedido(s, 701)
    html = cliente.get('/musica/compra/g-musica').get_data(as_text=True)
    assert 'id="clipe-oferta"' not in html and 'id="clipe"' in html


# ------------------------------------------------------------------ correções da revisão (22/12)

def test_pedido_do_clipe_sem_musica_ligada_avisa_a_equipe(s):
    s.repositorio.pedidos[705] = {'id': 705, 'guid': 'g-705', 'email': 'a@b.c', 'estado_id': 1000}
    s.repositorio.itens[705] = ['animacao']
    assert not uc.liberar_do_pedido(s, 705)
    assert any('#705' in a and 'sem música ligada' in a for a in s.notificador.alertas)


def test_pedido_do_clipe_nao_herda_o_clique_do_anuncio(s):
    musica = _so_musica(s)
    _pedido_do_clipe(s, musica, 706)
    assert 706 in s.repositorio.sem_campanha   # a conversão do anúncio já foi a da música


# ------------------------------------------------------------------ checkout preenchido com quem comprou (23/12)

@pytest.fixture(autouse=True)
def _segredo(monkeypatch):
    from musica import config
    monkeypatch.setattr(config, 'SEGREDO_LINKS', 'segredo-de-teste')


def _com_whatsapp(s, musica):
    s.repositorio.atualizar(musica['id'], whatsapp='5561981163324', presente_nome='Rosa', presente_email='rosa@x.com')
    return s.repositorio.por_id(musica['id'])


def test_checkout_do_clipe_preenche_com_quem_comprou(s):
    musica = _com_whatsapp(s, _so_musica(s))
    assert uc.comprador_para_checkout(s, uc.codigo_compra(musica['token']), musica['token']) == {
        'nome': 'Patricia López', 'email': 'patricia@ejemplo.com', 'whatsapp': '5561981163324'}


def test_checkout_do_clipe_nunca_usa_os_dados_de_quem_ganhou(s):
    musica = _com_whatsapp(s, _so_musica(s))
    dados = uc.comprador_para_checkout(s, uc.codigo_compra(musica['token']), musica['token'])
    assert 'Rosa' not in dados.values() and 'rosa@x.com' not in dados.values()


def test_checkout_do_clipe_nao_preenche_so_com_o_token(s):
    """O token também está com quem ganhou (página do presente, QR): sem a assinatura da área, checkout em branco."""
    musica = _com_whatsapp(s, _so_musica(s))
    codigo = uc.codigo_compra(musica['token'])
    expira, _, assinatura = codigo.partition('.')
    assert uc.comprador_para_checkout(s, '', musica['token']) == {}
    assert uc.comprador_para_checkout(s, 'g-musica', musica['token']) == {}   # nem com o guid cru
    assert uc.comprador_para_checkout(s, f'{int(expira) + 1}.{assinatura}', musica['token']) == {}   # adulterado
    assert uc.comprador_para_checkout(s, codigo, '') == {}


def test_checkout_do_clipe_assinatura_de_outra_musica_nao_serve(s):
    musica = _com_whatsapp(s, _so_musica(s))
    outra = uc.criar_musica(s, PRODUTO, {'para_quem': 'Mãe', 'nome': 'Ana', 'lembrancas': 'praia', 'de': 'Leo'},
                            'a@b.c', '', '1.2.3.4')
    assert uc.comprador_para_checkout(s, uc.codigo_compra(outra['token']), musica['token']) == {}
    assert uc.comprador_para_checkout(s, uc.codigo_compra(outra['token']), outra['token']) == {}   # não comprada


def test_checkout_do_clipe_sem_secret_key_nao_preenche(s, monkeypatch):
    from musica import config
    musica = _com_whatsapp(s, _so_musica(s))
    monkeypatch.setattr(config, 'SEGREDO_LINKS', config.SEGREDO_PADRAO)
    assert uc.comprador_para_checkout(s, uc.codigo_compra(musica['token']), musica['token']) == {}


def test_checkout_do_clipe_assinatura_vence(s):
    import time
    musica = _com_whatsapp(s, _so_musica(s))
    codigo = uc.codigo_compra(musica['token'], agora=time.time() - uc.VALIDADE_CODIGO_COMPRA - 60)
    assert uc.comprador_para_checkout(s, codigo, musica['token']) == {}


def _prefill(monkeypatch, s, url, plano):
    import importlib
    from flask import Flask
    web = importlib.import_module('web')
    monkeypatch.setattr(integracao, 'servicos', lambda: s)
    app = Flask(__name__)
    with app.test_request_context(url):
        return web._prefill_musica(plano)


def test_checkout_web_do_clipe_preenche_so_com_a_assinatura(s, monkeypatch):
    musica = _com_whatsapp(s, _so_musica(s))
    base = f"/pay/{PRODUTO}?plano=clipe-avulso&musica={musica['token']}"
    codigo = uc.codigo_compra(musica['token'])
    assert _prefill(monkeypatch, s, f'{base}&compra={codigo}', PLANO_CLIPE)['nome'] == 'Patricia López'
    # antes de 23/12 o token sozinho trazia o e-mail e o WhatsApp do quiz — quem ganhou o presente também tem o token
    assert _prefill(monkeypatch, s, base, PLANO_CLIPE) == {}


def test_checkout_web_da_musica_continua_com_o_quiz(s, monkeypatch):
    musica = uc.criar_musica(s, PRODUTO, {'para_quem': 'Mãe', 'nome': 'Ana', 'lembrancas': 'praia', 'de': 'Leo'},
                             'ana@gmail.com', '5561981163324', '1.2.3.4')
    dados = _prefill(monkeypatch, s, f"/pay/{PRODUTO}?musica={musica['token']}", PLANO_JUNTO)
    assert dados == {'email': 'ana@gmail.com', 'whatsapp': '5561981163324'}
