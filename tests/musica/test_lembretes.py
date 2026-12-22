"""Lembretes da Música: quem parou na letra ou na prévia recebe lembretes 15 min e 3 h depois de entrar na etapa; no
checkout, 30 min e 3 h. O e-mail sai a qualquer hora; o SMS vai no 1º da prévia e no 1º e 2º do checkout
(config.LEMBRETES_SMS) e o do 2º, só das 8h às 22h (fora disso fica guardado até a janela abrir). A série é da PESSOA (o e-mail), uma por etapa, faça quantas músicas fizer (docs/MUSICA.md
"Lembretes")."""
from datetime import datetime, timedelta

import pytest

from musica import casos_de_uso as uc
from musica import config, links, mensagens
from musica.dominio import regras
from musica.portas import EmailNaoSaiu
from tests.musica.test_casos_de_uso import _com_previa

MINUTOS, DIAS = config.LEMBRETES_MINUTOS['previa'], config.LEMBRETES_DIAS
DIA = datetime(2026, 10, 27, 10, 0)   # dentro da janela


def _serie(desde, enviados=0, ultimo=None, musica_id=None, inicio=None):
    return {'inicio': inicio or desde, 'desde': desde, 'enviados': enviados, 'ultimo_em': ultimo, 'musica_id': musica_id}


@pytest.fixture(autouse=True)
def relogio(s):
    s.repositorio.agora = DIA   # criado_em das músicas e a janela da compra no mesmo relógio dos testes


# --------------------------------------------------------------- regras

@pytest.mark.parametrize('musica,etapa', [
    ({'status': 'letra_pronta', 'email': 'a@b.com'}, 'letra'),
    ({'status': 'previa_pronta', 'email': 'a@b.com'}, 'previa'),
    ({'status': 'previa_pronta', 'email': 'a@b.com', 'em_checkout': 1}, 'checkout'),
    ({'status': 'previa_pronta', 'email': 'a@b.com', 'liberada_em': DIA}, None),       # já paga
    ({'status': 'gerando', 'email': 'a@b.com'}, None),                                 # "outra versão" saindo
    ({'status': 'previa_pronta', 'email': None}, None),
])
def test_etapa(musica, etapa):
    assert regras.etapa_lembrete(musica) == etapa


@pytest.mark.parametrize('depois,enviados,acao', [
    (timedelta(minutes=10), 0, (None, 0)),
    (timedelta(minutes=15), 0, ('enviar', 1)),
    (timedelta(hours=2), 1, (None, 0)),
    (timedelta(hours=3), 1, ('enviar', 2)),
    (timedelta(hours=24), 2, (None, 0)),           # não existe mais o 3º (24 h)
    (timedelta(hours=5), 0, ('enviar', 2)),        # venceram dois: sai só o mais recente
])
def test_tempos(depois, enviados, acao):
    assert regras.proximo_lembrete(_serie(DIA - depois, enviados), None, DIA, MINUTOS, DIAS) == acao


@pytest.mark.parametrize('etapa,primeiro', [('letra', 15), ('previa', 15), ('checkout', 30)])
def test_tempos_por_etapa(etapa, primeiro):
    minutos = regras.minutos_da_etapa(config.LEMBRETES_MINUTOS, etapa)
    assert minutos == (primeiro, 180)
    assert regras.proximo_lembrete(_serie(DIA - timedelta(minutes=primeiro - 1)), None, DIA, minutos, DIAS) == (None, 0)
    assert regras.proximo_lembrete(_serie(DIA - timedelta(minutes=primeiro)), None, DIA, minutos, DIAS) == ('enviar', 1)


def test_sem_serie_comeca_o_relogio():
    assert regras.proximo_lembrete(None, None, DIA, MINUTOS, DIAS) == ('zerar', 0)


def test_email_sai_a_qualquer_hora():
    serie = _serie(datetime(2026, 10, 27, 23, 30))   # entrou na etapa às 23h30
    assert regras.proximo_lembrete(serie, None, datetime(2026, 10, 27, 23, 45), MINUTOS, DIAS) == ('enviar', 1)
    serie['enviados'] = 1
    assert regras.proximo_lembrete(serie, None, datetime(2026, 10, 28, 2, 30), MINUTOS, DIAS) == ('enviar', 2)


@pytest.mark.parametrize('numero,hora,sai', [
    (1, 3, True), (1, 23, True),                   # o 1º sai a qualquer hora
    (2, 3, False), (2, 7, False), (2, 22, False),  # o 2º espera a janela
    (2, 8, True), (2, 21, True),
])
def test_sms_do_segundo_lembrete_so_na_janela(numero, hora, sai):
    assert regras.sms_agora(numero, hora, config.LEMBRETES_JANELA, config.LEMBRETES_SMS_SEM_HORARIO_ATE) is sai


def test_intervalo_minimo_por_pessoa():
    serie = _serie(DIA - timedelta(hours=3), 1)
    assert regras.proximo_lembrete(serie, DIA - timedelta(minutes=30), DIA, MINUTOS, DIAS, 120) == (None, 0)
    assert regras.proximo_lembrete(serie, DIA - timedelta(hours=2), DIA, MINUTOS, DIAS, 120) == ('enviar', 2)


def _m(id_, status='previa_pronta', email='a@b.com', criado=DIA, **extra):
    return {'id': id_, 'status': status, 'email': email, 'criado_em': criado, **extra}


def test_uma_musica_por_pessoa_a_mais_avancada_e_mais_recente():
    musicas = [_m(1, em_checkout=1), _m(2), _m(3, status='letra_pronta'), _m(4, email=' Outra@b.com')]
    escolhidas = regras.escolher_lembretes(musicas, {}, DIA, MINUTOS, DIAS)
    assert sorted((m['id'], e) for m, e, _, _ in escolhidas) == [(1, 'checkout'), (4, 'previa')]


def test_serie_acabada_numa_etapa_nao_silencia_outra_etapa():
    series = {('a@b.com', 'checkout'): _serie(DIA - timedelta(days=1), 3)}
    escolhidas = regras.escolher_lembretes([_m(1, em_checkout=1), _m(2)], series, DIA, MINUTOS, DIAS)
    assert [(m['id'], e) for m, e, _, _ in escolhidas] == [(2, 'previa')]


def test_serie_acabada_so_recomeca_se_ela_voltar_dias_depois():
    series = {('a@b.com', 'previa'): _serie(DIA - timedelta(days=4), 3)}
    assert regras.escolher_lembretes([_m(1, criado=DIA - timedelta(days=4))], series, DIA, MINUTOS, DIAS) == []
    volta = regras.escolher_lembretes([_m(2, criado=DIA)], series, DIA, MINUTOS, DIAS)   # criada depois da janela
    assert [(m['id'], serie) for m, _, serie, _ in volta] == [(2, None)]


def test_musica_nova_continua_a_contagem_com_relogio_proprio():
    """Série da letra de dois dias atrás com 1 enviado; ela faz outra letra agora: o próximo é o 2º, às 3 h da música
    nova — não o de 24 h na hora."""
    series = {('a@b.com', 'letra'): _serie(DIA - timedelta(days=2), 1, DIA - timedelta(days=2), musica_id=1)}
    (musica, etapa, serie, _), = regras.escolher_lembretes([_m(2, status='letra_pronta')], series, DIA, MINUTOS, DIAS)
    assert serie['desde'] == DIA and serie['enviados'] == 1 and serie['trocou']
    assert regras.proximo_lembrete(serie, None, DIA + timedelta(minutes=20), MINUTOS, DIAS) == (None, 0)
    assert regras.proximo_lembrete(serie, None, DIA + timedelta(hours=3), MINUTOS, DIAS) == ('enviar', 2)


def test_musica_que_avancou_nao_volta_para_a_etapa_anterior():
    """A marca é da música (musicas.lembrete_etapa): vale mesmo que outra música dela tenha assumido a série."""
    series = {('a@b.com', 'previa'): _serie(DIA - timedelta(days=1), 1, musica_id=1),
              ('a@b.com', 'checkout'): _serie(DIA - timedelta(hours=20), 2, musica_id=2)}
    assert regras.escolher_lembretes([_m(1, lembrete_etapa='checkout')], series, DIA, MINUTOS, DIAS) == []


def test_outra_versao_da_musica_da_vez_nao_mexe_no_relogio():
    """A música da vez (4) está gerando outra versão: a mais antiga (3) não assume nem recomeça o relógio."""
    series = {('a@b.com', 'previa'): {**_serie(DIA - timedelta(hours=1), 1, musica_id=4), 'musica_status': 'gerando'}}
    assert regras.escolher_lembretes([_m(3)], series, DIA, MINUTOS, DIAS) == []
    series[('a@b.com', 'previa')]['musica_status'] = 'previa_pronta'   # a versão nova ficou pronta: a 4 segue
    (_, _, serie, _), = regras.escolher_lembretes([_m(3), _m(4)], series, DIA, MINUTOS, DIAS)
    assert serie['desde'] == DIA - timedelta(hours=1) and not serie.get('trocou')


def test_musica_da_vez_parada_em_erro_nao_trava_a_pessoa():
    series = {('a@b.com', 'previa'): {**_serie(DIA - timedelta(hours=1), 1, musica_id=4), 'musica_status': 'erro'}}
    (musica, _, serie, _), = regras.escolher_lembretes([_m(3)], series, DIA, MINUTOS, DIAS)
    assert musica['id'] == 3 and serie['trocou'] and serie['enviados'] == 1


def test_etapa_esperando_nao_trava_as_outras():
    """O checkout espera a música da vez (em produção), mas a letra de outra música dela segue."""
    series = {('a@b.com', 'checkout'): {**_serie(DIA - timedelta(hours=1), 1, musica_id=9), 'musica_status': 'gerando'}}
    escolhidas = regras.escolher_lembretes([_m(3, em_checkout=1), _m(2, status='letra_pronta')], series, DIA,
                                           MINUTOS, DIAS)
    assert [(m['id'], e) for m, e, _, _ in escolhidas] == [(2, 'letra')]


def test_marca_da_musica_so_quando_o_lembrete_sai(s, monkeypatch):
    musica = _na_etapa(s, 'checkout')
    _rodar(s, monkeypatch, DIA)                                        # só começa a série
    assert s.repositorio.por_id(musica['id'])['lembrete_etapa'] is None
    _rodar(s, monkeypatch, DIA + timedelta(minutes=30))                # 1º lembrete do checkout saiu
    assert s.repositorio.por_id(musica['id'])['lembrete_etapa'] == 'checkout'


def test_trocar_de_musica_nao_estica_a_validade():
    """O relógio recomeça na troca, mas a série vale 3 dias do início: fazer uma música nova a cada 2 dias não a
    mantém viva para sempre."""
    series = {('a@b.com', 'letra'): _serie(DIA - timedelta(hours=1), 1, musica_id=1, inicio=DIA - timedelta(days=4))}
    dentro_da_janela = DIA - timedelta(days=1, hours=12)   # criada antes de a janela (início + 3 dias) fechar
    assert regras.escolher_lembretes([_m(2, status='letra_pronta', criado=dentro_da_janela)], series, DIA,
                                     MINUTOS, DIAS) == []


def test_pedido_de_saida_vale_90_dias(s, monkeypatch):
    musica = _na_etapa(s, 'previa', 'maria@gmail.com')
    s.repositorio.lembretes_saida['maria@gmail.com'] = DIA - timedelta(days=30)
    assert s.repositorio.candidatas_lembrete() == []
    s.repositorio.lembretes_saida['maria@gmail.com'] = DIA - timedelta(days=91)
    assert [m['id'] for m in s.repositorio.candidatas_lembrete()] == [musica['id']]


def test_serie_vencida_nao_envia_mesmo_chamada_direto():
    assert regras.proximo_lembrete(_serie(DIA - timedelta(days=4), 1), None, DIA, MINUTOS, DIAS) == (None, 0)


def test_sem_nome_nao_fica_oi_oi():
    for etapa in ('letra', 'previa', 'checkout'):
        for n in (1, 2, 3):
            _, corpo = mensagens.lembrete(etapa, n, '', 'Helena', 'x', 'y')
            assert 'Oi, Oi' not in corpo and ', .' not in corpo and '>, ' not in corpo, (etapa, n)
    assert 'Leo, você já fez' in mensagens.lembrete('letra', 2, 'Leo', 'Helena', 'x', 'y')[1]
    assert 'Você já fez' in mensagens.lembrete('letra', 2, '', 'Helena', 'x', 'y')[1]


# ------------------------------------------------------------ caso de uso

def _na_etapa(s, etapa, email=None):
    musica = _com_previa(s)
    if email:
        s.repositorio.atualizar(musica['id'], email=email)
    if etapa == 'letra':
        s.repositorio.atualizar(musica['id'], status='letra_pronta')
    if etapa == 'checkout':
        uc.checkout_aberto(s, musica['token'])
        s.repositorio.atualizar(musica['id'], pedido_aberto_id=777, pedido_aberto_plano='videoclipe')
    return s.repositorio.por_id(musica['id'])


def _rodar(s, monkeypatch, agora):
    monkeypatch.setattr(uc, '_agora', lambda: agora)
    return uc.enviar_lembretes(s)


@pytest.mark.parametrize('etapa,primeiro', [('letra', 15), ('previa', 15), ('checkout', 30)])
def test_dois_emails_por_etapa(s, monkeypatch, etapa, primeiro):
    musica = _na_etapa(s, etapa)
    assert _rodar(s, monkeypatch, DIA) == 0                                   # entrou na etapa: só começa o relógio
    if primeiro > 15:
        assert _rodar(s, monkeypatch, DIA + timedelta(minutes=15)) == 0       # checkout: ela ainda pode estar pagando
    for depois in (timedelta(minutes=primeiro), timedelta(hours=3)):
        assert _rodar(s, monkeypatch, DIA + depois) == 1
        assert _rodar(s, monkeypatch, DIA + depois + timedelta(minutes=5)) == 0   # nada repetido
    for depois in (timedelta(hours=24), timedelta(hours=48)):
        assert _rodar(s, monkeypatch, DIA + depois) == 0                      # o de 24 h saiu
    assert len(s.notificador.emails) == 2 and {e['destino'] for e in s.notificador.emails} == {musica['email']}
    assunto_1 = mensagens.lembrete(etapa, 1, '', regras.para_quem(musica['respostas']), 'x', 'y')[0]
    assert s.notificador.emails[0]['assunto'] == assunto_1
    html = s.notificador.emails[0]['html']
    assert f"/musica/p/{musica['token']}/sem-lembretes" in html
    assert 'https://lsnlivros.com.br/m/E1' in html                            # o botão é o link curto marcado
    link = s.notificador.links[0]
    assert link['marca'] == f'email-{etapa}-1' and link['musica_id'] == musica['id']
    if etapa == 'checkout':
        assert f"/pay/{musica['produto_id']}?pedido=777&plano=videoclipe&musica={musica['token']}" in link['destino']
    else:
        assert link['destino'].endswith(f"/musica/p/{musica['token']}")


def test_avancar_de_etapa_comeca_a_serie_da_nova(s, monkeypatch):
    musica = _na_etapa(s, 'letra')
    _rodar(s, monkeypatch, DIA)
    _rodar(s, monkeypatch, DIA + timedelta(minutes=15))                       # 1º da letra
    s.repositorio.atualizar(musica['id'], status='previa_pronta')             # criou a música e ouviu
    _rodar(s, monkeypatch, DIA + timedelta(minutes=20))                       # começa a série da prévia
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=35)) == 0           # 2 h desde o último e-mail dela
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=15 + 120)) == 1     # 1º da prévia
    assuntos = [e['assunto'] for e in s.notificador.emails]
    assert assuntos[0].startswith('A letra de') and assuntos[1].startswith('Gostou da música de')


def test_varias_musicas_da_mesma_pessoa_dois_lembretes_na_etapa(s, monkeypatch):
    """4 músicas na prévia (refez, ou para várias pessoas), "outra versão" no meio: 2 e-mails da prévia, não 2 por
    música — e o seguinte fala da música mais nova que está pronta (a da "outra versão" ainda está sendo feita)."""
    _na_etapa(s, 'previa', 'maria@gmail.com')
    _rodar(s, monkeypatch, DIA)
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=15)) == 1
    novas = [_na_etapa(s, 'previa', 'Maria@Gmail.com ') for _ in range(3)]
    s.repositorio.atualizar(novas[-1]['id'], status='gerando')                # "outra versão" da mais nova
    for depois in (timedelta(minutes=30), timedelta(hours=3), timedelta(hours=5)):
        _rodar(s, monkeypatch, DIA + depois)
    s.repositorio.atualizar(novas[-1]['id'], status='previa_pronta')
    for depois in (timedelta(hours=24), timedelta(hours=30), timedelta(days=2), timedelta(days=4)):
        _rodar(s, monkeypatch, DIA + depois)
    assert len(s.notificador.emails) == 2
    assert f"/musica/p/{novas[1]['token']}" in s.notificador.emails[-1]['html']


def test_parar_vale_para_a_pessoa(s, monkeypatch):
    _na_etapa(s, 'previa', 'maria@gmail.com')
    b = _na_etapa(s, 'letra', 'maria@gmail.com')
    assert uc.parar_lembretes(s, b['token'])
    _rodar(s, monkeypatch, DIA)
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=15)) == 0
    assert s.repositorio.candidatas_lembrete() == []


def test_comprou_uma_nao_recebe_lembrete_da_outra(s):
    paga = _na_etapa(s, 'previa', 'maria@gmail.com')
    _na_etapa(s, 'letra', 'maria@gmail.com')
    s.repositorio.atualizar(paga['id'], liberada_em=DIA)
    assert s.repositorio.candidatas_lembrete() == []


def test_musica_feita_logo_depois_da_compra_nao_recebe_lembrete(s):
    """O caso de 24/11: pagou e, 17 min depois, fez outra música; 24 h depois recebia 3 lembretes dela ("já está
    pago"). Música criada até LEMBRETES_HORAS_DEPOIS_DA_COMPRA depois da compra não recebe lembrete nenhum."""
    paga = _na_etapa(s, 'previa', 'maria@gmail.com')
    nova = _na_etapa(s, 'previa', 'maria@gmail.com')
    s.repositorio.agora = DIA
    compra = DIA - timedelta(days=2)
    s.repositorio.atualizar(paga['id'], liberada_em=compra, criado_em=compra - timedelta(minutes=30))
    s.repositorio.atualizar(nova['id'], criado_em=compra + timedelta(minutes=17))
    assert s.repositorio.candidatas_lembrete() == []


def test_segunda_venda_de_verdade_recebe_lembrete(s):
    """Comprou para a mãe e, dias depois, começou uma para o marido: os lembretes da nova saem normalmente."""
    paga = _na_etapa(s, 'previa', 'maria@gmail.com')
    nova = _na_etapa(s, 'previa', 'maria@gmail.com')
    s.repositorio.agora = DIA
    compra = DIA - timedelta(days=3)
    s.repositorio.atualizar(paga['id'], liberada_em=compra, criado_em=compra - timedelta(minutes=30))
    depois = timedelta(hours=config.LEMBRETES_HORAS_DEPOIS_DA_COMPRA + 1)
    s.repositorio.atualizar(nova['id'], criado_em=compra + depois)
    assert [m['id'] for m in s.repositorio.candidatas_lembrete()] == [nova['id']]


def test_compra_antiga_nao_bloqueia_musica_nova(s):
    """Comprou há 10 dias e fez outra música agora: a nova recebe lembretes."""
    antiga = _na_etapa(s, 'previa', 'maria@gmail.com')
    nova = _na_etapa(s, 'previa', 'maria@gmail.com')
    s.repositorio.atualizar(antiga['id'], liberada_em=DIA - timedelta(days=10), criado_em=DIA - timedelta(days=10))
    assert [m['id'] for m in s.repositorio.candidatas_lembrete()] == [nova['id']]


def test_checkout_aberto_grava_so_a_primeira_vez(s, monkeypatch):
    musica = _com_previa(s)
    monkeypatch.setattr(uc, '_agora', lambda: DIA)
    uc.checkout_aberto(s, musica['token'])
    monkeypatch.setattr(uc, '_agora', lambda: DIA + timedelta(hours=2))
    uc.checkout_aberto(s, musica['token'])
    assert s.repositorio.por_id(musica['id'])['checkout_aberto_em'] == DIA


def test_link_do_checkout_sem_pedido_aberto():
    m = {'token': 'f' * 32, 'produto_id': 17, 'dominio': 'lsnlivros.com.br'}
    assert links.checkout(m).endswith(f"/pay/17?musica={'f' * 32}")


def test_pix_da_musica_sai_do_lembrete_generico():
    """Pedido de música não recebe o e-mail genérico de PIX: a etapa checkout dos lembretes cuida dele."""
    import inspect
    import database
    assert 'musica_pedidos' in inspect.getsource(database.buscar_pedidos_followup_pagamento_web)


def test_email_da_musica_ja_gravado_na_chave_dos_lembretes(s):
    """Os lembretes comparam o e-mail como gravado (com índice): a criação já o normaliza."""
    from tests.musica.conftest import RESPOSTAS
    musica = uc.criar_musica(s, 17, dict(RESPOSTAS), '  Maria@Gmail.COM ', '', '1.2.3.4')
    assert musica['email'] == 'maria@gmail.com' == regras.chave_email(' Maria@Gmail.COM')


def test_cota_do_gmail_estourada_lembrete_sai_so_por_sms(s, monkeypatch):
    musica = _na_etapa(s, 'previa')
    s.repositorio.atualizar(musica['id'], whatsapp='5511912345678')
    _rodar(s, monkeypatch, DIA)
    s.notificador.cota = False
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=15)) == 0 and s.notificador.emails == []
    assert len(s.notificador.smss) == 1                                   # o SMS (Comtele) não depende do Gmail


def test_teto_de_lembretes_por_e_mail_por_dia(s, monkeypatch):
    monkeypatch.setattr(config, 'LEMBRETES_EMAIL_POR_DIA', 1)
    for i in range(3):
        _na_etapa(s, 'previa', email=f'p{i}@exemplo.com')
    _rodar(s, monkeypatch, DIA)
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=15)) == 1   # 3 vencidos, só 1 e-mail cabe no dia
    assert len(s.notificador.emails) == 1


def test_teto_por_rodada_espalha_o_pico(s, monkeypatch):
    monkeypatch.setattr(config, 'LEMBRETES_POR_RODADA', 2)
    for i in range(5):
        _na_etapa(s, 'previa', email=f'r{i}@exemplo.com')
    _rodar(s, monkeypatch, DIA)
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=15)) == 2
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=20)) == 2
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=25)) == 1


def test_sem_email_e_sem_sms_possivel_o_lembrete_espera(s, monkeypatch):
    _na_etapa(s, 'letra')                       # etapa letra: não tem SMS
    _rodar(s, monkeypatch, DIA)
    s.notificador.cota = False
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=15)) == 0
    s.notificador.cota = True
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=20)) == 1   # o 1º não se perdeu


# ------------------------------------------------- horário do SMS e reserva do teto

MADRUGADA = datetime(2026, 10, 27, 2, 0)


def _com_celular(s, etapa, email=None):
    musica = _na_etapa(s, etapa, email)
    s.repositorio.atualizar(musica['id'], whatsapp='5511912345678')
    return s.repositorio.por_id(musica['id'])


def test_de_madrugada_o_email_e_o_1o_sms_saem_na_hora(s, monkeypatch):
    _com_celular(s, 'previa')
    _rodar(s, monkeypatch, MADRUGADA)
    assert _rodar(s, monkeypatch, MADRUGADA + timedelta(minutes=15)) == 1
    assert [x['etapa'] for x in s.notificador.smss] == ['previa 1']


def test_sms_do_2o_lembrete_de_madrugada_espera_as_8h(s, monkeypatch):
    musica = _com_celular(s, 'checkout')
    _rodar(s, monkeypatch, MADRUGADA)
    _rodar(s, monkeypatch, MADRUGADA + timedelta(minutes=30))
    assert _rodar(s, monkeypatch, MADRUGADA + timedelta(hours=3)) == 1        # 5h: o e-mail do 2º sai
    assert [x['etapa'] for x in s.notificador.smss] == ['checkout 1']         # o SMS do 2º fica guardado
    _rodar(s, monkeypatch, datetime(2026, 10, 27, 7, 55))
    assert len(s.notificador.smss) == 1
    _rodar(s, monkeypatch, datetime(2026, 10, 27, 8, 0))
    assert [x['etapa'] for x in s.notificador.smss] == ['checkout 1', 'checkout 2']
    assert '/pay/' in s.notificador.smss[-1]['destino'] and s.notificador.smss[-1]['musica_id'] == musica['id']
    _rodar(s, monkeypatch, datetime(2026, 10, 27, 8, 5))
    assert len(s.notificador.smss) == 2                                       # uma vez só
    assert len(s.notificador.emails) == 2


def _segundo_de_madrugada(s, monkeypatch, etapa='checkout', email=None):
    musica = _com_celular(s, etapa, email)
    _rodar(s, monkeypatch, MADRUGADA)
    _rodar(s, monkeypatch, MADRUGADA + timedelta(minutes=30))
    _rodar(s, monkeypatch, MADRUGADA + timedelta(hours=3))
    assert len(s.notificador.smss) == 1
    return musica


def test_sms_guardado_nao_sai_se_ela_pagou(s, monkeypatch):
    musica = _segundo_de_madrugada(s, monkeypatch)
    s.repositorio.atualizar(musica['id'], liberada_em=datetime(2026, 10, 27, 6, 0))
    _rodar(s, monkeypatch, datetime(2026, 10, 27, 8, 0))
    assert len(s.notificador.smss) == 1
    assert s.repositorio.sms_guardados() == []                                # descartado


def test_2o_lembrete_da_previa_nao_leva_sms(s, monkeypatch):
    """Desde 08/12/2026 o 2º da prévia é só e-mail (config.LEMBRETES_SMS): nem na hora, nem guardado para as 8h."""
    _com_celular(s, 'previa', 'dia@exemplo.com')
    _rodar(s, monkeypatch, DIA)
    _rodar(s, monkeypatch, DIA + timedelta(minutes=15))
    assert _rodar(s, monkeypatch, DIA + timedelta(hours=3)) == 1                # o e-mail do 2º sai
    _com_celular(s, 'previa', 'noite@exemplo.com')
    _rodar(s, monkeypatch, MADRUGADA + timedelta(days=1))
    _rodar(s, monkeypatch, MADRUGADA + timedelta(days=1, minutes=15))
    _rodar(s, monkeypatch, MADRUGADA + timedelta(days=1, hours=3))
    _rodar(s, monkeypatch, datetime(2026, 10, 28, 8, 0))
    assert [x['etapa'] for x in s.notificador.smss] == ['previa 1', 'previa 1']
    assert s.repositorio.sms_guardados() == []


def test_sms_da_previa_guardado_antes_da_mudanca_e_descartado(s, monkeypatch):
    """Um SMS do 2º da prévia guardado na noite do deploy não sai às 8h."""
    musica = _com_celular(s, 'previa')
    _rodar(s, monkeypatch, MADRUGADA)
    _rodar(s, monkeypatch, MADRUGADA + timedelta(minutes=15))
    _rodar(s, monkeypatch, MADRUGADA + timedelta(hours=3))
    s.repositorio.guardar_sms(musica['email'], 'previa', 2)
    assert len(s.repositorio.sms_guardados()) == 1
    _rodar(s, monkeypatch, datetime(2026, 10, 27, 8, 0))
    assert [x['etapa'] for x in s.notificador.smss] == ['previa 1']
    assert s.repositorio.sms_guardados() == []


def test_2o_da_previa_usa_o_teto_inteiro(s, monkeypatch):
    """Sem SMS no 2º da prévia, a reserva do teto não vale para ele (como na letra): o e-mail ainda sai."""
    monkeypatch.setattr(config, 'LEMBRETES_EMAIL_POR_DIA', 10)
    _com_celular(s, 'previa')
    _rodar(s, monkeypatch, DIA)
    _rodar(s, monkeypatch, DIA + timedelta(minutes=15))
    s.notificador.lembretes_no_dia = 8                                         # 80% de 10
    assert _rodar(s, monkeypatch, DIA + timedelta(hours=3)) == 1
    assert [x['etapa'] for x in s.notificador.smss] == ['previa 1']


def test_sms_guardado_de_outra_etapa_e_descartado(s, monkeypatch):
    """SMS guardado do checkout, mas ela está na prévia (mesma pessoa, série do checkout): não sai."""
    musica = _com_celular(s, 'previa')
    _rodar(s, monkeypatch, MADRUGADA)
    _rodar(s, monkeypatch, MADRUGADA + timedelta(minutes=15))
    s.repositorio.salvar_serie(musica['email'], 'checkout', MADRUGADA, MADRUGADA, 1, MADRUGADA, musica['id'])
    s.repositorio.guardar_sms(musica['email'], 'checkout', 2)
    assert len(s.repositorio.sms_guardados()) == 1
    _rodar(s, monkeypatch, datetime(2026, 10, 27, 8, 0))
    assert [x['etapa'] for x in s.notificador.smss] == ['previa 1']
    assert s.repositorio.sms_guardados() == []


def test_sms_guardado_nao_sai_se_ela_pediu_para_parar(s, monkeypatch):
    musica = _segundo_de_madrugada(s, monkeypatch)
    uc.parar_lembretes(s, musica['token'])
    _rodar(s, monkeypatch, datetime(2026, 10, 27, 8, 0))
    assert len(s.notificador.smss) == 1


def test_letra_nao_guarda_sms(s, monkeypatch):
    musica = _com_celular(s, 'letra')
    _rodar(s, monkeypatch, MADRUGADA)
    _rodar(s, monkeypatch, MADRUGADA + timedelta(minutes=15))
    _rodar(s, monkeypatch, MADRUGADA + timedelta(hours=3))
    assert len(s.notificador.emails) == 2 and s.notificador.emails[-1]['destino'] == musica['email']
    assert s.notificador.smss == [] and s.repositorio.sms_guardados() == []


def test_teto_cheio_de_madrugada_o_2o_sai_so_pelo_sms_guardado(s, monkeypatch):
    """Sem e-mail livre e fora do horário do SMS: a série conta o lembrete (o SMS sai às 8h) — não se perde nem
    repete."""
    _com_celular(s, 'checkout')
    _rodar(s, monkeypatch, MADRUGADA)
    _rodar(s, monkeypatch, MADRUGADA + timedelta(minutes=30))
    s.notificador.cota = False
    assert _rodar(s, monkeypatch, MADRUGADA + timedelta(hours=3)) == 0
    assert len(s.notificador.smss) == 1 and len(s.repositorio.sms_guardados()) == 1
    s.notificador.cota = True
    assert _rodar(s, monkeypatch, MADRUGADA + timedelta(hours=3, minutes=5)) == 0   # não repete o e-mail
    _rodar(s, monkeypatch, datetime(2026, 10, 27, 8, 0))
    assert [x['etapa'] for x in s.notificador.smss] == ['checkout 1', 'checkout 2']


def test_reserva_do_teto_para_o_1o_lembrete(s, monkeypatch):
    """Com o dia em 80% do teto, o 2º lembrete não usa mais e-mail (o SMS sai); o 1º ainda usa."""
    monkeypatch.setattr(config, 'LEMBRETES_EMAIL_POR_DIA', 10)
    segundo = _com_celular(s, 'checkout', 'segundo@exemplo.com')
    _rodar(s, monkeypatch, DIA)
    _rodar(s, monkeypatch, DIA + timedelta(minutes=30))                        # 1º do "segundo"
    s.notificador.lembretes_no_dia = 8                                         # 80% de 10
    primeiro = _na_etapa(s, 'previa', 'primeiro@exemplo.com')
    _rodar(s, monkeypatch, DIA + timedelta(hours=2, minutes=50))               # começa a série do "primeiro"
    # 2º do "segundo" (só SMS) + 1º do "primeiro" (por e-mail)
    assert _rodar(s, monkeypatch, DIA + timedelta(hours=3, minutes=5)) == 1
    assert s.notificador.emails[-1]['destino'] == primeiro['email']
    assert [x['etapa'] for x in s.notificador.smss] == ['checkout 1', 'checkout 2']
    assert s.notificador.smss[-1]['musica_id'] == segundo['id']


def test_duas_rodadas_juntas_nao_mandam_o_sms_guardado_duas_vezes(s, monkeypatch):
    musica = _segundo_de_madrugada(s, monkeypatch)
    oito = datetime(2026, 10, 27, 8, 0)
    candidatas = s.repositorio.candidatas_lembrete()
    guardados = s.repositorio.sms_guardados()
    monkeypatch.setattr(s.repositorio, 'sms_guardados', lambda: guardados)   # as duas leram antes de uma tirar
    assert uc.enviar_sms_guardados(s, candidatas, oito) == 1
    assert uc.enviar_sms_guardados(s, candidatas, oito) == 0
    assert [x['musica_id'] for x in s.notificador.smss] == [musica['id']] * 2   # o 1º + o guardado, uma vez


def test_falha_ao_guardar_o_sms_nao_derruba_a_rodada(s, monkeypatch):
    _com_celular(s, 'checkout', 'a1@exemplo.com')
    _com_celular(s, 'checkout', 'a2@exemplo.com')
    _rodar(s, monkeypatch, MADRUGADA)
    _rodar(s, monkeypatch, MADRUGADA + timedelta(minutes=30))

    def quebra(*_):
        raise RuntimeError('coluna sms_guardado não existe')
    monkeypatch.setattr(s.repositorio, 'guardar_sms', quebra)
    assert _rodar(s, monkeypatch, MADRUGADA + timedelta(hours=3)) == 2   # os dois e-mails do 2º saem


def test_teto_pequeno_nao_zera_o_2o_lembrete(s, monkeypatch):
    monkeypatch.setattr(config, 'LEMBRETES_EMAIL_POR_DIA', 1)
    _na_etapa(s, 'letra')
    _rodar(s, monkeypatch, DIA)
    _rodar(s, monkeypatch, DIA + timedelta(minutes=15))
    s.notificador.lembretes_no_dia = 0                                     # virou o dia
    assert _rodar(s, monkeypatch, DIA + timedelta(hours=3)) == 1


def test_sms_guardados_saem_espalhados_pela_manha(s, monkeypatch):
    monkeypatch.setattr(config, 'LEMBRETES_POR_RODADA', 2)
    for i in range(3):
        _com_celular(s, 'checkout', f'n{i}@exemplo.com')
    for depois in (timedelta(0), timedelta(minutes=30), timedelta(minutes=35), timedelta(hours=3),
                   timedelta(hours=3, minutes=5)):
        _rodar(s, monkeypatch, MADRUGADA + depois)
    assert len(s.repositorio.sms_guardados()) == 3
    _rodar(s, monkeypatch, datetime(2026, 10, 27, 8, 0))
    assert len(s.repositorio.sms_guardados()) == 1                            # 2 saíram, 1 espera a rodada seguinte
    _rodar(s, monkeypatch, datetime(2026, 10, 27, 8, 5))
    assert s.repositorio.sms_guardados() == []
    assert sum(x['etapa'] == 'checkout 2' for x in s.notificador.smss) == 3


def test_sms_guardado_que_falha_nao_conta_como_enviado(s, monkeypatch):
    _segundo_de_madrugada(s, monkeypatch)
    s.notificador.falhar_sms = True
    candidatas = s.repositorio.candidatas_lembrete()
    assert uc.enviar_sms_guardados(s, candidatas, datetime(2026, 10, 27, 8, 0)) == 0


def test_reserva_do_teto_nao_vale_para_quem_nao_tem_sms(s, monkeypatch):
    """Na letra não há SMS: o 2º lembrete usa o teto inteiro (senão esperaria o dia virar)."""
    monkeypatch.setattr(config, 'LEMBRETES_EMAIL_POR_DIA', 10)
    _na_etapa(s, 'letra')
    _rodar(s, monkeypatch, DIA)
    _rodar(s, monkeypatch, DIA + timedelta(minutes=15))
    s.notificador.lembretes_no_dia = 8                                         # 80% de 10
    assert _rodar(s, monkeypatch, DIA + timedelta(hours=3)) == 1


def test_sms_guardado_e_descartado_se_outra_musica_assume_a_serie(s):
    s.repositorio.salvar_serie('a@b.com', 'previa', DIA, DIA, 1, DIA, 1)
    s.repositorio.guardar_sms('a@b.com', 'previa', 2)
    s.repositorio.salvar_serie('a@b.com', 'previa', DIA, DIA, 1, DIA, 1)       # mesma música: continua guardado
    assert len(s.repositorio.sms_guardados()) == 1
    s.repositorio.salvar_serie('a@b.com', 'previa', DIA, DIA, 1, DIA, 2)       # outra música: o SMS era da antiga
    assert s.repositorio.sms_guardados() == []


# ------------------------------------------------- link curto marcado no e-mail (de onde veio a compra)

class _RecusaDoGmail(Exception):
    resp = type('Resp', (), {'status': 429})()


def test_gmail_recusou_o_link_nao_conta(s, monkeypatch):
    _na_etapa(s, 'previa')
    _rodar(s, monkeypatch, DIA)
    s.notificador.falhar_email = _RecusaDoGmail('rateLimitExceeded')
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=15)) == 0
    assert s.notificador.links == []


def test_tempo_esgotado_no_gmail_mantem_o_link(s, monkeypatch):
    """Tempo esgotado pode ter entregado o e-mail: o botão dele não pode virar link morto."""
    _na_etapa(s, 'previa')
    _rodar(s, monkeypatch, DIA)
    s.notificador.falhar_email = TimeoutError('The read operation timed out')
    _rodar(s, monkeypatch, DIA + timedelta(minutes=15))
    assert len(s.notificador.links) == 1


class _ErroDoServidorDoGmail(Exception):
    resp = type('Resp', (), {'status': 503})()


def test_erro_5xx_do_gmail_mantem_o_link(s, monkeypatch):
    """5xx pode ter entregado (a resposta se perdeu): o link fica."""
    _na_etapa(s, 'previa')
    _rodar(s, monkeypatch, DIA)
    s.notificador.falhar_email = _ErroDoServidorDoGmail('backendError')
    _rodar(s, monkeypatch, DIA + timedelta(minutes=15))
    assert len(s.notificador.links) == 1


def test_falha_antes_do_envio_apaga_o_link(s, monkeypatch):
    """Remetente do produto não achado, credencial ausente etc.: o e-mail nem foi ao Gmail, não conta como enviado."""
    _na_etapa(s, 'previa')
    _rodar(s, monkeypatch, DIA)
    s.notificador.falhar_email = EmailNaoSaiu("AttributeError: 'NoneType' object has no attribute 'get'")
    _rodar(s, monkeypatch, DIA + timedelta(minutes=15))
    assert s.notificador.links == []


def test_erro_desconhecido_no_envio_mantem_o_link(s, monkeypatch):
    """Resposta cortada depois do Gmail aceitar (IncompleteRead etc.): pode ter entregado, o link fica."""
    _na_etapa(s, 'previa')
    _rodar(s, monkeypatch, DIA)
    s.notificador.falhar_email = ValueError('resposta cortada')
    _rodar(s, monkeypatch, DIA + timedelta(minutes=15))
    assert len(s.notificador.links) == 1


def test_contador_da_cota_falhou_depois_do_envio_mantem_o_link(s, monkeypatch):
    _na_etapa(s, 'previa')
    _rodar(s, monkeypatch, DIA)

    def quebra():
        raise ConnectionError('redis fora')
    monkeypatch.setattr(s.notificador, 'contar_lembrete', quebra)
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=15)) == 1
    assert len(s.notificador.links) == 1


def test_lembrete_que_nao_monta_nao_derruba_a_rodada_nem_conta(s, monkeypatch):
    _na_etapa(s, 'previa', 'x1@exemplo.com')
    _na_etapa(s, 'previa', 'x2@exemplo.com')
    _rodar(s, monkeypatch, DIA)
    original = mensagens.lembrete
    chamadas = []

    def quebra_a_primeira(*args, **kwargs):
        chamadas.append(1)
        if len(chamadas) == 1:
            raise KeyError('frase')
        return original(*args, **kwargs)
    monkeypatch.setattr(mensagens, 'lembrete', quebra_a_primeira)
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=15)) == 1
    assert len(s.notificador.links) == 1


def test_link_curto_falhou_o_email_sai_com_o_link_direto(s, monkeypatch):
    musica = _na_etapa(s, 'previa')
    _rodar(s, monkeypatch, DIA)
    s.notificador.falhar_link = True
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=15)) == 1
    assert f"/musica/p/{musica['token']}\"" in s.notificador.emails[0]['html'].replace("'", '"')


def test_so_por_sms_nao_cria_link_de_email(s, monkeypatch):
    _com_celular(s, 'previa')
    _rodar(s, monkeypatch, DIA)
    s.notificador.cota = False
    _rodar(s, monkeypatch, DIA + timedelta(minutes=15))
    assert s.notificador.links == [] and len(s.notificador.smss) == 1


def test_no_dev_email_que_nao_saiu_nao_conta_como_enviado(s, monkeypatch):
    _na_etapa(s, 'previa')
    _rodar(s, monkeypatch, DIA)
    monkeypatch.setattr(s.notificador, 'email', lambda *a, **k: 'dev-sem-envio')
    _rodar(s, monkeypatch, DIA + timedelta(minutes=15))
    assert s.notificador.links == []


# --------------------------------------------------------------- BB com problema (dez/2026)
# Na pane de 20/12 o lembrete "falta só o pagamento" foi para quem já tinha pago e esperava o BB confirmar.

def test_bb_com_problema_segura_o_lembrete_do_checkout(s, monkeypatch):
    musica = _na_etapa(s, 'checkout')
    _rodar(s, monkeypatch, DIA)
    s.repositorio.cobranca_bloqueada.add(musica['produto_id'])
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=30)) == 0
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=45)) == 0
    assert s.notificador.emails == [] and s.notificador.smss == []
    s.repositorio.cobranca_bloqueada.clear()                       # o BB voltou e a reserva passou por todos
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=60)) == 1   # sai na rodada seguinte, com as regras de sempre
    assert s.notificador.links[0]['marca'] == 'email-checkout-1'


@pytest.mark.parametrize('etapa', ['letra', 'previa'])
def test_bb_com_problema_nao_segura_letra_nem_previa(s, monkeypatch, etapa):
    musica = _na_etapa(s, etapa)
    s.repositorio.cobranca_bloqueada.add(musica['produto_id'])
    _rodar(s, monkeypatch, DIA)
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=15)) == 1   # não falam de pagamento


def test_lembretes_do_checkout_tranquilizam_quem_ja_pagou():
    for numero in (1, 2):
        html = mensagens.lembrete('checkout', numero, '', 'a Dona Lena', 'x', 'y')[1]
        assert 'Já fez o Pix?' in html and 'Não precisa pagar de novo' in html, numero
    assert 'se você ainda não finalizou' in mensagens.lembrete('checkout', 2, '', 'a Dona Lena', 'x', 'y')[1].lower()
