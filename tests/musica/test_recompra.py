"""Recompra e indicação (15/12/2026, docs/MUSICA.md): o convite para fazer outra música no fim do que já sai depois da
compra (área da compra, página do presente, P.S. dos e-mails), com a origem medida no quadro "De onde veio a compra".
Nenhuma mensagem nova; sem preço; o GCLID da compra antiga nunca viaja."""
import io
from datetime import datetime, timedelta

import pytest
from flask import Flask

from musica import casos_de_uso as uc
from musica import integracao, links, mensagens, rotas
from musica.dominio import regras
from tests.musica.conftest import RESPOSTAS
from tests.musica.test_casos_de_uso import _com_previa, _pagar
from tests.musica.test_idiomas_pos_compra import _paga as _paga_idioma
from tests.musica.test_whatsapp import _comprada, _status

PAGOU = datetime(2026, 12, 15, 15, 0)


# ------------------------------------------------------------------ regra

def test_origem_so_da_lista():
    assert regras.origem_valida('compra-fim') == 'compra-fim'
    assert regras.origem_valida(' Email-Entrega ') == 'email-entrega'
    assert regras.origem_valida('xyz') is None and regras.origem_valida(None) is None


def test_convite_vence_o_lembrete_clicado():
    lembrete = {'marca': 'sms-previa-1', 'criado_em': PAGOU - timedelta(hours=2),
                'primeiro_clique_em': PAGOU - timedelta(hours=1), 'ultimo_clique_em': None, 'cliques_humanos': 1}
    assert regras.origem_da_venda(PAGOU, [lembrete], 'compra-fim')['grupo'] == 'recompra'
    assert regras.origem_da_venda(PAGOU, [lembrete], 'inventada')['grupo'] == 'lembrete'


def test_quem_ja_comprou_e_voltou_sem_convite():
    assert regras.origem_da_venda(PAGOU, [], ja_comprou=True)['grupo'] == 'cliente_antiga'
    assert regras.origem_da_venda(PAGOU, [], ja_comprou=False)['grupo'] == 'site'


# ------------------------------------------------------------------ rotas e páginas

@pytest.fixture
def cliente(s, monkeypatch):
    monkeypatch.setattr(rotas, 'servicos', lambda: s)
    monkeypatch.setattr(rotas, '_produto', lambda idioma=None: {'id': 17, 'nome': 'X', 'email_nome_remetente': 'Marca'})
    monkeypatch.setattr(rotas, '_planos_a_venda', lambda: [])
    monkeypatch.setattr(rotas, '_empresa', lambda: {'razao_social': 'LBE', 'cnpj': '1', 'email_suporte': 'a@b.c'})
    monkeypatch.setattr(rotas, '_rascunho_do_funil', lambda: None)
    monkeypatch.setattr(rotas, '_pedido_origem', lambda: None)
    monkeypatch.setattr(rotas, '_origem_confiavel', lambda: True)
    monkeypatch.setattr(rotas, '_turnstile_ok', lambda token: True)
    app = Flask('teste')
    from musica import registrar
    registrar(app)
    return app.test_client()


def _cookie(cliente):
    c = cliente.get_cookie('musica_origem_17')
    return c.value if c else None


def _criar(cliente):
    corpo = {'respostas': {**RESPOSTAS, 'ocasiao': 'Aniversário', 'pessoas': [{'nome': 'Helena'}],
                           'lembrancas': 'bolo de fubá aos domingos'},
             'email': 'patricia@exemplo.com'}
    r = cliente.post('/musica/api/musicas', json=corpo)
    assert r.status_code == 200, r.get_json()
    return r.get_json()['token']


def test_convite_grava_a_origem_na_musica_nova(cliente, s):
    cliente.get('/musica/?origem=compra-fim')
    assert _cookie(cliente) == 'compra-fim'
    token = _criar(cliente)
    assert s.repositorio.por_token(token)['origem'] == 'compra-fim'


def test_quiz_direto_tambem_guarda_a_origem(cliente):
    cliente.get('/musica/criar?origem=email-entrega')
    assert _cookie(cliente) == 'email-entrega'


def test_origem_inventada_e_ignorada(cliente, s):
    cliente.get('/musica/?origem=hacker')
    assert _cookie(cliente) is None
    assert s.repositorio.por_token(_criar(cliente))['origem'] is None


@pytest.mark.parametrize('anuncio', ['gclid=abc', 'gad_campaignid=123', 'fbclid=xyz', 'gbraid=1'])
def test_clique_de_anuncio_apaga_a_origem(cliente, s, anuncio):
    cliente.get('/musica/?origem=presente-fim')
    cliente.get(f'/musica/?{anuncio}')
    assert _cookie(cliente) is None
    assert s.repositorio.por_token(_criar(cliente))['origem'] is None


def test_sem_convite_a_musica_nasce_sem_origem(cliente, s):
    assert s.repositorio.por_token(_criar(cliente))['origem'] is None


def test_area_da_compra_tem_o_convite_no_fim(cliente, s):
    musica = _com_previa(s)
    _pagar(s, musica)
    html = cliente.get('/musica/compra/g-500').get_data(as_text=True)
    convite = html.index('Tem mais alguém que merece uma música assim?')
    assert 'href="/musica/?origem=compra-fim"' in html and 'Fazer uma música para outra pessoa' in html
    assert convite > html.index('Ver a letra')          # depois do que ela veio fazer
    assert 'R$' not in html[convite:convite + 600]       # sem preço


def test_pagina_do_presente_convida_depois_da_letra_sem_preco(cliente, s):
    musica = _com_previa(s)
    _pagar(s, musica)
    html = cliente.get(f"/musica/m/{musica['token']}").get_data(as_text=True)
    convite = html.index('Você também pode fazer uma música assim')
    assert 'href="/musica/?origem=presente-fim"' in html and convite > html.index('Ver a letra')
    assert 'R$' not in html


def test_paginas_do_mexico_convidam_em_espanhol(cliente, s, monkeypatch):
    monkeypatch.setattr(rotas, '_produto', lambda idioma=None: {'id': 30, 'nome': 'X', 'email_nome_remetente': 'Marca'})
    musica = _paga_idioma(s)
    compra = cliente.get('/mx/cancion/compra/g-mx').get_data(as_text=True)
    assert '¿Hay alguien más que merezca una canción así?' in compra
    assert 'href="/mx/cancion/?origem=compra-fim"' in compra
    presente = cliente.get(f"/mx/cancion/m/{musica['token']}").get_data(as_text=True)
    assert 'Tú también puedes hacer una canción así' in presente


# ------------------------------------------------------------------ e-mails que já saem

def test_link_do_convite_sem_anuncio_no_prefixo_do_idioma():
    assert links.outra_musica('site.com', 'pt-BR', 'email-entrega') == 'https://site.com/musica/?origem=email-entrega'
    assert links.outra_musica('site.com', 'es-MX', 'email-video') == 'https://site.com/mx/cancion/?origem=email-video'


@pytest.mark.parametrize('idioma, texto', [('pt-BR', 'Faça uma para outra pessoa'),
                                           ('es-MX', 'Haz una para otra persona')])
def test_ps_e_uma_frase_com_link_de_texto(idioma, texto):
    html = mensagens.outra_musica('https://x/m/R1?a=1&b=2', idioma)
    assert texto in html and 'href="https://x/m/R1?a=1&amp;b=2"' in html
    assert 'display:inline-block' not in html            # não é botão
    assert mensagens.outra_musica(None, idioma) == ''


def test_presente_por_email_leva_o_ps_com_link_marcado(s):
    musica = _com_previa(s)
    _pagar(s, musica, recursos=('musica', 'entrega_email'))
    uc.agendar_presente(s, 'g-500', 'Lena', 'lena@exemplo.com', '', None)
    assert uc.enviar_presentes(s) == 1
    assert 'Faça uma para outra pessoa' in s.notificador.emails[-1]['html']
    link = s.notificador.links[-1]
    assert link['marca'] == 'recompra-email-presente' and link['destino'].endswith('/musica/?origem=email-presente')
    assert f"/m/R{link['id']}" in s.notificador.emails[-1]['html']      # o link curto, não o direto


def test_video_pronto_leva_o_ps(s):
    musica = _com_previa(s)
    _pagar(s, musica, recursos=('musica', 'videoclipe'))
    uc.receber_foto(s, 'g-500', io.BytesIO(b'f1'), True)
    uc.iniciar_video(s, 'g-500', 1, False)
    uc.fazer_video(s, musica['id'])
    aviso = s.notificador.emails[-1]
    assert aviso['assunto'] == 'Seu videoclipe ficou pronto 🎬' and 'Faça uma para outra pessoa' in aviso['html']
    assert s.notificador.links[-1]['marca'] == 'recompra-email-video'


def test_presente_chegou_leva_o_ps(s, monkeypatch):
    from musica import config
    monkeypatch.setattr(config, 'WHATSAPP_ATIVO', True)
    musica = _comprada(s, whatsapp='')
    uc.agendar_presente(s, 'g-500', 'Lena', '', '', None, whatsapp='61 98222-3333', confirmo=True)
    uc.enviar_presentes(s)
    uc.webhook_whatsapp(s, _status(s.repositorio.por_id(musica['id'])['presente_wa_msg_id'], 'delivered'))
    chegou = next(e for e in s.notificador.emails if 'chegou' in e['assunto'])
    assert 'Faça uma para outra pessoa' in chegou['html']
    assert s.notificador.links[-1]['marca'] == 'recompra-email-presente-chegou'


def test_lembrete_das_fotos_nao_leva_o_ps(s, monkeypatch):
    """E-mail que cobra uma tarefa (ou avisa problema) fica sem o convite."""
    musica = _com_previa(s)
    _pagar(s, musica, recursos=('musica', 'videoclipe'))
    assunto, corpo = mensagens.video_esperando_fotos('Patrícia', 'Lena', 'https://x', 20)
    assert 'outra pessoa' not in corpo
    assunto, corpo = mensagens.presente_nao_entregue('Lena', 'l@x.com', 'https://x', 3)
    assert 'outra pessoa' not in corpo


def test_link_curto_que_falha_vira_link_direto(s):
    musica = _com_previa(s)
    _pagar(s, musica, recursos=('musica', 'entrega_email'))
    s.notificador.falhar_link = True
    uc.agendar_presente(s, 'g-500', 'Lena', 'lena@exemplo.com', '', None)
    assert uc.enviar_presentes(s) == 1                                   # o presente sai mesmo assim
    assert '/musica/?origem=email-presente' in s.notificador.emails[-1]['html']


def test_entrega_do_mexico_leva_o_ps_em_espanhol(s, monkeypatch):
    _paga_idioma(s)
    monkeypatch.setattr(integracao, 'servicos', lambda: s)
    dados = integracao.musica_do_pedido_pago({'id': 700, 'guid': 'g-mx'})
    _, html = integracao.email_de_entrega({'id': 700, 'contact_name': 'Patricia López'}, dados,
                                          'https://site.com/mx/cancion/compra/g-mx', '#0700', 'Canción de Regalo',
                                          '#E11D48', '#BE123C')
    assert 'Haz una para otra persona' in html and s.notificador.links[-1]['marca'] == 'recompra-email-entrega'
    assert s.notificador.links[-1]['destino'] == 'https://site.com/mx/cancion/?origem=email-entrega'


def test_bloco_da_entrega_que_falha_nao_derruba_a_entrega(monkeypatch):
    monkeypatch.setattr(integracao, 'servicos', lambda: (_ for _ in ()).throw(RuntimeError('banco fora')))
    assert integracao.bloco_outra_musica_da_entrega(1) == ''


# ------------------------------------------------------------------ quadro "De onde veio a compra"

def test_quadro_separa_recompra_e_cliente_antiga_e_fecha_com_o_total(s):
    s.repositorio.relatorio_primeiras = {'antiga@x.com': datetime(2026, 11, 1)}
    s.repositorio.relatorio_vendas = [
        {'pedido_id': 1, 'pago_em': PAGOU, 'valor': 19.9, 'email': 'nova@x.com', 'origem': 'email-entrega'},
        {'pedido_id': 2, 'pago_em': PAGOU, 'valor': 29.9, 'email': 'antiga@x.com', 'origem': None},
        {'pedido_id': 3, 'pago_em': PAGOU, 'valor': 19.9, 'email': 'site@x.com', 'origem': None},
    ]
    s.repositorio.relatorio_links_recompra = [
        {'id': 9, 'marca': 'recompra-email-entrega', 'criado_em': PAGOU - timedelta(days=1),
         'primeiro_clique_em': PAGOU - timedelta(hours=20), 'ultimo_clique_em': None, 'cliques_humanos': 2},
        {'id': 10, 'marca': 'recompra-email-entrega', 'criado_em': PAGOU - timedelta(days=1),
         'primeiro_clique_em': None, 'ultimo_clique_em': None, 'cliques_humanos': 0},
    ]
    musica = uc.criar_musica(s, 17, dict(RESPOSTAS), 'nova@x.com', '', '1.2.3.4', origem='email-entrega')
    s.repositorio.atualizar(musica['id'], criado_em=PAGOU - timedelta(hours=2))
    q = uc.origem_das_vendas(s, 17, PAGOU - timedelta(days=2), PAGOU + timedelta(hours=1), 0.09)
    grupos = {g['chave']: g['vendas'] for g in q['grupos']}
    assert grupos == {'site': 1, 'lembrete': 0, 'sem_clique': 0, 'recompra': 1, 'cliente_antiga': 1}
    assert sum(grupos.values()) == q['total'] == 3
    entrega = next(r for r in q['recompra'] if r['origem'] == 'email-entrega')
    assert (entrega['enviados'], entrega['clicaram'], entrega['cliques'], entrega['criadas'], entrega['vendas'],
            entrega['valor']) == (2, 1, 2, 1, 1, 19.9)
    assert [r['origem'] for r in q['recompra']] == ['email-entrega']   # origem sem nada não aparece


def test_criar_musica_ignora_origem_fora_da_lista(s):
    musica = uc.criar_musica(s, 17, dict(RESPOSTAS), 'a@b.com', '', '1.2.3.4', origem='qualquer')
    assert musica['origem'] is None


def test_reenvio_do_mesmo_email_conta_um_envio(s):
    """O reenvio da entrega (ou nova tentativa do presente) cria outro link para o mesmo e-mail: conta uma vez."""
    base = {'marca': 'recompra-email-entrega', 'criado_em': PAGOU, 'ultimo_clique_em': None, 'ref_id': 7}
    s.repositorio.relatorio_links_recompra = [
        {**base, 'id': 1, 'primeiro_clique_em': None, 'cliques_humanos': 0},
        {**base, 'id': 2, 'primeiro_clique_em': PAGOU + timedelta(minutes=5), 'cliques_humanos': 1},
    ]
    s.repositorio.relatorio_vendas = [{'pedido_id': 1, 'pago_em': PAGOU, 'valor': 19.9, 'email': 'a@x.com',
                                       'origem': 'email-entrega'}]
    q = uc.origem_das_vendas(s, 17, PAGOU - timedelta(days=1), PAGOU + timedelta(hours=1), 0.09)
    entrega = next(r for r in q['recompra'] if r['origem'] == 'email-entrega')
    assert (entrega['enviados'], entrega['clicaram'], entrega['cliques']) == (1, 1, 1)


@pytest.mark.parametrize('consulta, rascunho, reaproveita', [
    ('origem=compra-fim', {'gclid': 'velho'}, False),    # convite + rascunho de anúncio: novo, sem o GCLID antigo
    ('origem=compra-fim', {'fbc': 'fb.1'}, False),
    ('origem=compra-fim', {'gclid': ''}, True),          # rascunho sem campanha: reaproveita (o F5 não cria outro)
    ('origem=compra-fim', None, True),                   # rascunho já fechado: o de sempre (cria um novo)
    ('origem=compra-fim&gclid=abc', {'gclid': 'velho'}, True),   # convite + anúncio: vale o anúncio
    ('gclid=abc', {'gclid': 'velho'}, True),
    ('', {'gclid': 'velho'}, True),
])
def test_convite_nao_reaproveita_o_rascunho_do_anuncio_antigo(monkeypatch, consulta, rascunho, reaproveita):
    import database
    import web.checkout
    vistos = []
    monkeypatch.setattr(web.checkout, 'rastrear_visita_funil',
                        lambda req, pid, estado_novo: vistos.append(dict(req.cookies)) or 1)
    monkeypatch.setattr(database, 'get_pedido_nao_finalizado', lambda pid, produto: rascunho)
    monkeypatch.setattr(rotas, '_pid', lambda: 17)
    app = Flask('t')
    with app.test_request_context(f'/musica/?{consulta}', headers={'Cookie': 'pedido_web_17=55'}):
        rotas._rascunho_do_funil()
    assert ('pedido_web_17' in vistos[0]) is reaproveita


def test_email_que_nao_saiu_apaga_o_link_do_convite(s):
    musica = _com_previa(s)
    _pagar(s, musica, recursos=('musica', 'entrega_email'))
    uc.agendar_presente(s, 'g-500', 'Lena', 'lena@exemplo.com', '', None)
    s.notificador.falhar_email = True
    uc.enviar_presentes(s)
    assert not [l for l in s.notificador.links if l['marca'].startswith('recompra-')]


def test_sem_dominio_o_email_sai_sem_o_ps(s, monkeypatch):
    from musica import config
    monkeypatch.setattr(config, 'URL_PUBLICA', '')
    musica = _com_previa(s)
    s.repositorio.atualizar(musica['id'], dominio=None)
    assert uc.link_outra_musica(s, s.repositorio.por_id(musica['id']), 'email-presente') == {'endereco': '', 'id': None}
