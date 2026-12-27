"""WhatsApp da Música: musica_pronta para quem comprou, presente_surpresa para quem ganha, os avisos da Meta
(entregue/falhou), o toque em "Ouvir minha música" e o número só de avisos fora do fluxo de venda."""
from datetime import datetime, timedelta

import pytest

from musica import casos_de_uso as uc
from musica import config
from musica.casos_de_uso import Recusa
from musica.dominio import regras
from tests.musica.test_casos_de_uso import PRODUTO, _com_previa, _pagar


@pytest.fixture(autouse=True)
def whatsapp_ligado(monkeypatch):
    monkeypatch.setattr(config, 'WHATSAPP_ATIVO', True)


def _comprada(s, recursos=('musica', 'entrega_email'), whatsapp='(61) 98111-2222'):
    musica = _com_previa(s)
    s.repositorio.pedidos[500] = {'id': 500, 'guid': 'g-500', 'email': 'patricia@exemplo.com', 'estado_id': 1002,
                                  'dns_origem': 'site.com.br', 'contact_name': 'Patrícia Souza'}
    uc.vincular_ao_pedido(s, musica['token'], 500, PRODUTO, whatsapp)
    s.repositorio.pedidos[500]['estado_id'] = 1000
    s.repositorio.itens[500] = list(recursos)
    assert uc.liberar_do_pedido(s, 500)
    return s.repositorio.por_id(musica['id'])


def _status(wamid, status, erros=None, para='5561982223333'):
    st = {'id': wamid, 'status': status, 'recipient_id': para}
    if erros:
        st['errors'] = erros
    return {'metadata': {'phone_number_id': '1376511528883172'}, 'statuses': [st]}


def _botao(de, payload, tipo='button'):
    msg = {'from': de, 'type': tipo}
    if tipo == 'button':
        msg['button'] = {'payload': payload, 'text': 'Ouvir minha música'}
    else:
        msg['text'] = {'body': payload}
    return {'metadata': {'phone_number_id': '1376511528883172'}, 'messages': [msg]}


# ------------------------------------------------------------------ regras

@pytest.mark.parametrize('entrada,saida', [
    ('(61) 98111-2222', '5561981112222'), ('+55 61 98111-2222', '5561981112222'),
    ('(061) 98111-2222', '5561981112222'), ('0 61 98111-2222', '5561981112222'),   # 0 da operadora
    ('(55) 99123-4567', '5555991234567'),                                           # DDD 55 (Santa Maria/RS)
    ('61 8111-2222', ''), ('(61) 3322-4455', ''), ('556133224455', ''),             # sem o 9 / fixo: sem WhatsApp
    ('351912345678', '351912345678'),                                               # gravado com DDI de fora
    ('123', ''), ('', ''), (None, ''), (61981112222, '5561981112222'),
])
def test_telefone_no_formato_da_meta(entrada, saida):
    assert regras.telefone_whatsapp(entrada) == saida


@pytest.mark.parametrize('entrada,ddi,saida', [('912 345 678', '351', '351912345678'), ('2025550123', '1', '12025550123'),
                                               ('351912345678', '351', '351912345678'), ('12', '351', '')])
def test_telefone_com_ddi_de_fora(entrada, ddi, saida):
    assert regras.telefone_whatsapp(entrada, ddi) == saida


def test_mesmo_telefone_com_e_sem_o_nove():
    assert regras.mesmo_telefone('556182696770', '5561982696770')
    assert not regras.mesmo_telefone('556182696770', '5511982696770')   # outro DDD
    assert not regras.mesmo_telefone('', '5561982696770')


@pytest.mark.parametrize('respostas,texto', [
    ({'para_quem': 'Mãe', 'nome': 'Helena', 'apelido': 'Dona Lena'}, 'sua mãe Dona Lena'),
    ({'para_quem': 'Amigo', 'nome': 'Marcelo', 'apelido': 'Celo'}, 'seu amigo Celo'),
    ({'para_quem': 'Mais de uma pessoa', 'nome': 'Ana, Bia e Carla'}, 'Ana, Bia e Carla'),
    ({'para_quem': 'Para mim', 'nome': 'Patrícia'}, 'você'),
    ({'para_quem': 'Outra pessoa', 'nome': 'Zé'}, 'Zé'),
    ({'para_quem': 'Minha ex', 'nome': 'Juliana', 'apelido': 'Ju'}, 'sua ex Ju'),
    ({'para_quem': 'Meu ex', 'nome': 'Rafael'}, 'seu ex Rafael'),
])
def test_para_quem_com_relacao(respostas, texto):
    assert regras.para_quem_com_relacao(respostas) == texto


# ------------------------------------------------------------- comprador

def test_so_a_musica_recebe_a_oferta_do_clipe_com_video(s):
    musica = _comprada(s)
    assert musica['whatsapp'] == '5561981112222'
    assert ('whatsapp_comprador', musica['id']) in s.agenda.chamadas
    uc.whatsapp_comprador(s, musica['id'])
    telefone, modelo, variaveis, _ = s.notificador.whatsapps[0]
    assert (telefone, modelo) == ('5561981112222', 'musica_pronta_oferta_v2')
    assert variaveis == ['Patrícia', 'sua mãe Dona Lena']             # o link vai no botão, não no texto
    assert s.notificador.botoes_url[0] == 'g-500'                      # só o guid: o template monta o endereço
    m = s.repositorio.por_id(musica['id'])
    assert (m['comprador_wa_msg_id'], m['comprador_wa_modelo'], m['comprador_wa_status']) == \
        ('wamid-1', 'musica_pronta_oferta_v2', 'enviado')
    uc.whatsapp_comprador(s, musica['id'])                     # tarefa repetida: não manda de novo
    assert len(s.notificador.whatsapps) == 1


def test_musica_com_clipe_recebe_o_de_criar_o_clipe(s):
    musica = _comprada(s, recursos=('musica', 'animacao'))
    uc.whatsapp_comprador(s, musica['id'])
    _, modelo, variaveis, _ = s.notificador.whatsapps[0]
    assert modelo == 'musica_pronta_clipe_v2' and len(variaveis) == 2 and s.notificador.botoes_url[0] == 'g-500'


@pytest.mark.parametrize('recursos,preco', [
    (('musica', 'videoclipe'), 19.90),   # videoclipe de fotos (plano antigo): sem template com vídeo
    (('musica',), 24.90),                # o clipe avulso mudou de preço: o texto aprovado diz R$ 19,90
    (('musica',), None),                 # o produto não vende o clipe avulso agora (sem o botão na área)
])
def test_sem_condicao_para_a_oferta_sai_o_musica_pronta(s, recursos, preco):
    s.repositorio.preco_clipe = preco
    musica = _comprada(s, recursos=recursos)
    uc.whatsapp_comprador(s, musica['id'])
    _, modelo, variaveis, _ = s.notificador.whatsapps[0]
    assert modelo == 'musica_pronta' and variaveis[2].endswith('/musica/compra/g-500')
    assert s.notificador.botoes_url[0] is None


@pytest.mark.parametrize('recursos,ja_tem_clipe,preco,modelo', [
    ({'musica'}, False, 19.90, 'musica_pronta_oferta_v2'),
    ({'musica'}, False, 19.9000001, 'musica_pronta_oferta_v2'),
    ({'musica', 'animacao'}, False, None, 'musica_pronta_clipe_v2'),
    ({'musica', 'videoclipe'}, False, 19.90, 'musica_pronta'),
    ({'musica'}, True, 19.90, 'musica_pronta'),                  # clipe já pago (antes do aviso sair)
    ({'musica'}, False, 14.90, 'musica_pronta'),
    ({'musica'}, False, None, 'musica_pronta'),
])
def test_regra_do_modelo(recursos, ja_tem_clipe, preco, modelo):
    assert regras.modelo_musica_pronta(recursos, ja_tem_clipe, preco) == modelo


def test_falha_do_aviso_com_video_manda_o_musica_pronta_uma_vez(s):
    musica = _comprada(s)
    uc.whatsapp_comprador(s, musica['id'])
    erro = [{'code': 131049, 'title': 'This message was not delivered to maintain healthy ecosystem engagement.'}]
    uc.webhook_whatsapp(s, _status('wamid-1', 'failed', erro, para='5561981112222'))
    assert s.agenda.chamadas.count(('whatsapp_comprador', musica['id'])) == 2   # a da liberação + a da troca
    assert s.repositorio.por_id(musica['id'])['comprador_wa_status'] == 'falhou'
    uc.webhook_whatsapp(s, _status('wamid-1', 'failed', erro, para='5561981112222'))   # aviso repetido da Meta
    assert s.agenda.chamadas.count(('whatsapp_comprador', musica['id'])) == 2
    uc.whatsapp_comprador(s, musica['id'])                     # a tarefa da troca
    _, modelo, variaveis, _ = s.notificador.whatsapps[1]
    assert modelo == 'musica_pronta' and variaveis[2].endswith('/musica/compra/g-500')
    m = s.repositorio.por_id(musica['id'])
    assert (m['comprador_wa_msg_id'], m['comprador_wa_modelo'], m['comprador_wa_status']) == \
        ('wamid-2', 'musica_pronta', 'enviado')
    assert m['comprador_wa_erro'].startswith('131049')         # fica o motivo da troca (medição)
    uc.whatsapp_comprador(s, musica['id'])                     # tarefa repetida: não manda de novo
    uc.webhook_whatsapp(s, _status('wamid-1', 'delivered', para='5561981112222'))   # aviso atrasado do 1º envio
    assert len(s.notificador.whatsapps) == 2 and s.repositorio.por_id(musica['id'])['comprador_wa_status'] == 'enviado'


def test_erro_passageiro_na_troca_continua_na_troca(s, monkeypatch):
    from musica.portas import ErroPassageiro
    musica = _comprada(s)
    uc.whatsapp_comprador(s, musica['id'])
    uc.webhook_whatsapp(s, _status('wamid-1', 'failed', [{'code': 131049}], para='5561981112222'))
    original = s.notificador.whatsapp

    def cai(*a, **k):
        raise ErroPassageiro('timeout da Meta')
    monkeypatch.setattr(s.notificador, 'whatsapp', cai)
    with pytest.raises(ErroPassageiro):
        uc.whatsapp_comprador(s, musica['id'])                 # a troca bate num erro passageiro
    monkeypatch.setattr(s.notificador, 'whatsapp', original)
    uc.whatsapp_comprador(s, musica['id'])                     # a nova tentativa da tarefa
    assert [w[1] for w in s.notificador.whatsapps] == ['musica_pronta_oferta_v2', 'musica_pronta']


def test_recusa_no_envio_do_com_video_manda_o_musica_pronta_na_hora(s, monkeypatch):
    musica = _comprada(s)
    original = s.notificador.whatsapp

    def recusa_o_com_video(telefone, modelo, *a, **k):
        if modelo != 'musica_pronta':
            raise ValueError('[TEMPLATE-ENVIAR] status=400 (#132012) Parameter format does not match')
        return original(telefone, modelo, *a, **k)
    monkeypatch.setattr(s.notificador, 'whatsapp', recusa_o_com_video)
    uc.whatsapp_comprador(s, musica['id'])
    assert [w[1] for w in s.notificador.whatsapps] == ['musica_pronta']
    m = s.repositorio.por_id(musica['id'])
    assert (m['comprador_wa_modelo'], m['comprador_wa_status']) == ('musica_pronta', 'enviado')
    assert m['comprador_wa_erro'].startswith('envio:') and '132012' in m['comprador_wa_erro']


def test_recusa_no_envio_do_proprio_musica_pronta_sobe(s, monkeypatch):
    s.repositorio.preco_clipe = None
    musica = _comprada(s)

    def recusa(*a, **k):
        raise ValueError('status=400')
    monkeypatch.setattr(s.notificador, 'whatsapp', recusa)
    with pytest.raises(ValueError):
        uc.whatsapp_comprador(s, musica['id'])                 # a tarefa registra no log (como antes)


def test_duas_tarefas_ao_mesmo_tempo_so_uma_envia(s):
    musica = _comprada(s)
    lida = s.repositorio.por_id(musica['id'])['comprador_wa_reserva']
    assert s.repositorio.reservar_aviso_comprador(musica['id'], lida, 'musica_pronta_oferta_v2', False)
    assert not s.repositorio.reservar_aviso_comprador(musica['id'], lida, 'musica_pronta_oferta_v2', False)
    s.repositorio.reservar_aviso_comprador = lambda *a: False   # outra tarefa reservou antes desta
    uc.whatsapp_comprador(s, musica['id'])
    assert s.notificador.whatsapps == []


def test_falha_que_perde_tambem_a_segunda_leitura_fica_no_log(s, caplog):
    musica = _comprada(s)
    s.repositorio.atualizar(musica['id'], comprador_wa_modelo='musica_pronta_oferta_v2', comprador_wa_em=datetime.now())
    uc.webhook_whatsapp(s, _status('wamid-9', 'failed', [{'code': 131049}], para='5561981112222'),
                        ultima_tentativa=True)
    assert 'segunda leitura' in caplog.text and not any(c[0] == 'reler_status_whatsapp' for c in s.agenda.chamadas)


def test_falha_do_proprio_musica_pronta_nao_reenvia(s):
    s.repositorio.preco_clipe = None
    musica = _comprada(s)
    uc.whatsapp_comprador(s, musica['id'])
    uc.webhook_whatsapp(s, _status('wamid-1', 'failed', [{'code': 131026}], para='5561981112222'))
    assert s.agenda.chamadas.count(('whatsapp_comprador', musica['id'])) == 1
    uc.whatsapp_comprador(s, musica['id'])
    assert len(s.notificador.whatsapps) == 1
    assert s.repositorio.por_id(musica['id'])['comprador_wa_status'] == 'falhou'


def test_entregue_e_lido_gravam_o_status_sem_voltar(s):
    musica = _comprada(s)
    uc.whatsapp_comprador(s, musica['id'])
    uc.webhook_whatsapp(s, _status('wamid-1', 'read', para='5561981112222'))
    uc.webhook_whatsapp(s, _status('wamid-1', 'delivered', para='5561981112222'))   # fora de ordem
    assert s.repositorio.por_id(musica['id'])['comprador_wa_status'] == 'lido'
    assert s.notificador.alertas == [] and len(s.notificador.whatsapps) == 1


def test_aviso_antes_do_wamid_gravado_e_lido_de_novo(s):
    musica = _comprada(s)
    s.repositorio.atualizar(musica['id'], comprador_wa_modelo='musica_pronta_oferta_v2', comprador_wa_em=datetime.now())
    uc.webhook_whatsapp(s, _status('wamid-9', 'failed', [{'code': 131049}], para='5561981112222'))
    assert any(c[0] == 'reler_status_whatsapp' for c in s.agenda.chamadas)


def _pedido_do_clipe(s, musica, pedido_id=701):
    s.repositorio.pedidos[pedido_id] = {'id': pedido_id, 'guid': f'g-{pedido_id}', 'email': 'patricia@exemplo.com',
                                        'estado_id': 1000, 'dns_origem': 'site.com.br', 'contact_name': 'Patrícia Souza'}
    s.repositorio.itens[pedido_id] = ['animacao']
    uc.vincular_complemento(s, musica['token'], pedido_id, PRODUTO)


def test_clipe_comprado_depois_so_avisa_com_a_flag(s):
    musica = _comprada(s)
    _pedido_do_clipe(s, musica)
    assert uc.liberar_do_pedido(s, 701)
    assert not any(c[0] == 'whatsapp_clipe' for c in s.agenda.chamadas)   # template ainda não aprovado
    uc.whatsapp_clipe(s, musica['id'], 701)
    assert not any(w[1] == 'clipe_liberado' for w in s.notificador.whatsapps)


def test_clipe_comprado_depois_com_a_flag(s, monkeypatch):
    monkeypatch.setattr(config, 'WHATSAPP_CLIPE_LIBERADO', True)
    musica = _comprada(s)
    _pedido_do_clipe(s, musica)
    assert uc.liberar_do_pedido(s, 701)
    assert ('whatsapp_clipe', musica['id'], 701) in s.agenda.chamadas
    uc.whatsapp_clipe(s, musica['id'], 701)
    uc.whatsapp_clipe(s, musica['id'], 701)                    # tarefa repetida
    enviados = [(w, b) for w, b in zip(s.notificador.whatsapps, s.notificador.botoes_url) if w[1] == 'clipe_liberado']
    assert len(enviados) == 1
    (telefone, _, variaveis, _), botao = enviados[0]
    assert telefone == '5561981112222' and variaveis == ['Patrícia'] and botao == 'g-701'


def test_sem_whatsapp_no_checkout_nao_agenda(s):
    musica = _comprada(s, whatsapp='')
    assert not any(c[0] == 'whatsapp_comprador' for c in s.agenda.chamadas)
    assert musica['whatsapp'] in (None, '')


# --------------------------------------------------------- quem ganha

def test_agendamento_pede_email_ou_whatsapp_e_confirmacao(s):
    _comprada(s)
    with pytest.raises(Recusa, match='e-mail ou o WhatsApp'):
        uc.agendar_presente(s, 'g-500', 'Lena', '', '', None)
    with pytest.raises(Recusa, match='Confirme'):
        uc.agendar_presente(s, 'g-500', 'Lena', '', '', None, whatsapp='61 98222-3333')
    uc.agendar_presente(s, 'g-500', 'Lena', '', '', None, whatsapp='61 98222-3333', confirmo=True)


def test_whatsapp_desligado_ignora_o_numero(s, monkeypatch):
    _comprada(s)
    monkeypatch.setattr(config, 'WHATSAPP_ATIVO', False)
    with pytest.raises(Recusa, match='e-mail ou o WhatsApp'):
        uc.agendar_presente(s, 'g-500', 'Lena', '', '', None, whatsapp='61 98222-3333', confirmo=True)


def test_presente_por_email_e_whatsapp_cada_um_uma_vez(s):
    musica = _comprada(s)
    uc.agendar_presente(s, 'g-500', 'Lena', 'lena@exemplo.com', '', None, whatsapp='61 98222-3333', confirmo=True)
    assert uc.enviar_presentes(s) == 2
    presente = [w for w in s.notificador.whatsapps if w[1] == 'presente_surpresa']
    assert presente == [('5561982223333', 'presente_surpresa', ['Lena', 'Patrícia'], musica['token'])]
    m = s.repositorio.por_id(musica['id'])
    assert m['presente_wa_status'] == 'enviado' and m['presente_wa_msg_id']
    # o e-mail volta (caixa lotada): a nova tentativa manda só o e-mail
    uc.presente_devolvido(s, m['presente_thread_id'], ['lena@exemplo.com'])
    s.repositorio.atualizar(musica['id'], presente_em=datetime.now() - timedelta(minutes=1))
    assert uc.enviar_presentes(s) == 1
    assert len([w for w in s.notificador.whatsapps if w[1] == 'presente_surpresa']) == 1


def test_entregue_e_lido_avisam_quem_comprou_uma_vez(s):
    musica = _comprada(s)
    uc.agendar_presente(s, 'g-500', 'Lena', '', '', None, whatsapp='61 98222-3333', confirmo=True)
    uc.enviar_presentes(s)
    wamid = s.repositorio.por_id(musica['id'])['presente_wa_msg_id']
    uc.webhook_whatsapp(s, _status(wamid, 'delivered'))
    uc.webhook_whatsapp(s, _status(wamid, 'read'))
    feitas = [w for w in s.notificador.whatsapps if w[1] == 'entrega_feita']
    assert feitas == [('5561981112222', 'entrega_feita', ['Patrícia', 'Lena'], None)]
    assert s.repositorio.por_id(musica['id'])['presente_wa_status'] == 'entregue'


def test_entregue_sem_whatsapp_do_comprador_vai_por_email(s):
    musica = _comprada(s, whatsapp='')
    uc.agendar_presente(s, 'g-500', 'Lena', '', '', None, whatsapp='61 98222-3333', confirmo=True)
    uc.enviar_presentes(s)
    uc.webhook_whatsapp(s, _status(s.repositorio.por_id(musica['id'])['presente_wa_msg_id'], 'delivered'))
    assert any('chegou' in e['assunto'] and e['destino'] == 'patricia@exemplo.com' for e in s.notificador.emails)


def test_entrega_feita_que_nao_sai_vai_por_email(s):
    musica = _comprada(s)
    uc.agendar_presente(s, 'g-500', 'Lena', '', '', None, whatsapp='61 98222-3333', confirmo=True)
    uc.enviar_presentes(s)
    wamid = s.repositorio.por_id(musica['id'])['presente_wa_msg_id']
    original = s.notificador.whatsapp

    def falha_no_aviso(telefone, modelo, variaveis, payload_botao=None):
        if modelo == 'entrega_feita':
            raise ValueError('Meta fora')
        return original(telefone, modelo, variaveis, payload_botao)
    s.notificador.whatsapp = falha_no_aviso
    uc.webhook_whatsapp(s, _status(wamid, 'delivered'))
    assert any('chegou' in e['assunto'] for e in s.notificador.emails)


def test_falhou_avisa_com_botao_e_libera_para_corrigir(s):
    musica = _comprada(s)
    uc.agendar_presente(s, 'g-500', 'Lena', '', '', None, whatsapp='61 98222-3333', confirmo=True)
    uc.enviar_presentes(s)
    wamid = s.repositorio.por_id(musica['id'])['presente_wa_msg_id']
    uc.webhook_whatsapp(s, _status(wamid, 'failed', [{'code': 131026, 'title': 'Message undeliverable'}]))
    uc.webhook_whatsapp(s, _status(wamid, 'failed'))                     # repetido: um aviso só
    avisos = [e for e in s.notificador.emails if 'pelo seu WhatsApp' in e['assunto']]
    assert len(avisos) == 1 and '/musica/compra/g-500/enviar' in avisos[0]['html']
    assert s.repositorio.por_id(musica['id'])['presente_wa_status'] == 'falhou'
    uc.agendar_presente(s, 'g-500', 'Lena', '', '', None, whatsapp='61 98222-4444', confirmo=True)   # corrige


def test_erro_no_envio_tambem_avisa_quem_comprou(s):
    _comprada(s)
    uc.agendar_presente(s, 'g-500', 'Lena', '', '', None, whatsapp='61 98222-3333', confirmo=True)

    def falha(*a, **k):
        raise ValueError('(#131030) Recipient phone number not in allowed list')
    s.notificador.whatsapp = falha
    assert uc.enviar_presentes(s) == 0
    assert any('pelo seu WhatsApp' in e['assunto'] for e in s.notificador.emails)


def test_whatsapp_invalido_e_recusado_mesmo_com_email(s):
    _comprada(s)
    with pytest.raises(Recusa, match='DDD'):
        uc.agendar_presente(s, 'g-500', 'Lena', 'lena@exemplo.com', '', None, whatsapp='9123-4567', confirmo=True)


def test_corrigir_o_whatsapp_nao_reenvia_o_email_que_chegou(s):
    musica = _comprada(s)
    uc.agendar_presente(s, 'g-500', 'Lena', 'lena@exemplo.com', '', None, whatsapp='61 98222-3333', confirmo=True)
    uc.enviar_presentes(s)
    wamid = s.repositorio.por_id(musica['id'])['presente_wa_msg_id']
    uc.webhook_whatsapp(s, _status(wamid, 'failed'))
    uc.agendar_presente(s, 'g-500', 'Lena', 'lena@exemplo.com', '', None, whatsapp='61 98222-4444', confirmo=True)
    emails_antes = len([e for e in s.notificador.emails if e['destino'] == 'lena@exemplo.com'])
    assert uc.enviar_presentes(s) == 1
    assert len([e for e in s.notificador.emails if e['destino'] == 'lena@exemplo.com']) == emails_antes
    assert [w[0] for w in s.notificador.whatsapps if w[1] == 'presente_surpresa'] == ['5561982223333', '5561982224444']


def test_aviso_da_meta_antes_do_wamid_gravado_e_lido_de_novo(s):
    musica = _comprada(s)
    uc.agendar_presente(s, 'g-500', 'Lena', '', '', None, whatsapp='61 98222-3333', confirmo=True)
    uc.enviar_presentes(s)
    wamid = s.repositorio.por_id(musica['id'])['presente_wa_msg_id']
    s.repositorio.atualizar(musica['id'], presente_wa_msg_id=None)          # o "failed" chegou antes do UPDATE
    uc.webhook_whatsapp(s, _status(wamid, 'failed'))
    _, statuses, depois = [c for c in s.agenda.chamadas if c[0] == 'reler_status_whatsapp'][0]
    assert depois == 60
    s.repositorio.atualizar(musica['id'], presente_wa_msg_id=wamid)
    uc.webhook_whatsapp(s, {'statuses': statuses}, ultima_tentativa=True)
    assert s.repositorio.por_id(musica['id'])['presente_wa_status'] == 'falhou'
    uc.webhook_whatsapp(s, _status('wamid-de-outra-coisa', 'sent'), ultima_tentativa=True)
    assert len([c for c in s.agenda.chamadas if c[0] == 'reler_status_whatsapp']) == 1


def test_erro_passageiro_tenta_de_novo_e_depois_avisa(s):
    from musica.portas import ErroPassageiro
    musica = _comprada(s)
    uc.agendar_presente(s, 'g-500', 'Lena', '', '', None, whatsapp='61 98222-3333', confirmo=True)

    def fora(*a, **k):
        raise ErroPassageiro('503')
    s.notificador.whatsapp = fora
    assert uc.enviar_presentes(s) == 0
    assert s.repositorio.por_id(musica['id'])['presente_wa_status'] == 'erro1'
    assert not any('pelo seu WhatsApp' in e['assunto'] for e in s.notificador.emails)
    uc.enviar_presentes(s)                                                   # 2ª rodada
    uc.enviar_presentes(s)                                                   # 3ª: desiste e avisa
    assert s.repositorio.por_id(musica['id'])['presente_wa_status'] == 'falhou'
    assert len([e for e in s.notificador.emails if 'pelo seu WhatsApp' in e['assunto']]) == 1


def test_corrigir_o_email_nao_reenvia_o_whatsapp_que_chegou(s):
    musica = _comprada(s)
    uc.agendar_presente(s, 'g-500', 'Lena', 'lena@errado.com', '', None, whatsapp='61 98222-3333', confirmo=True)
    uc.enviar_presentes(s)
    m = s.repositorio.por_id(musica['id'])
    uc.webhook_whatsapp(s, _status(m['presente_wa_msg_id'], 'delivered'))
    uc.presente_devolvido(s, m['presente_thread_id'], ['lena@errado.com'])   # volta: nova tentativa, enviado_em limpo
    uc.agendar_presente(s, 'g-500', 'Lena', 'lena@certo.com', '', None, whatsapp='61 98222-3333', confirmo=True)
    uc.enviar_presentes(s)
    assert len([w for w in s.notificador.whatsapps if w[1] == 'presente_surpresa']) == 1
    assert s.notificador.emails[-1]['destino'] == 'lena@certo.com'


def test_status_de_outras_mensagens_nao_e_relido(s):
    musica = _comprada(s)
    uc.whatsapp_comprador(s, musica['id'])
    uc.webhook_whatsapp(s, _status('wamid-do-musica-pronta', 'delivered', para='5561981112222'))
    assert not any(c[0] == 'reler_status_whatsapp' for c in s.agenda.chamadas)


def test_whatsapp_antigo_sem_ddi_e_normalizado(s):
    musica = _comprada(s, whatsapp='')
    s.repositorio.atualizar(musica['id'], whatsapp='61981112222')            # gravado pelo quiz antigo
    uc.whatsapp_comprador(s, musica['id'])
    assert s.notificador.whatsapps[0][0] == '5561981112222'


# --------------------------------------------------------- botão e mensagens

def test_botao_manda_o_link_para_quem_ganhou(s):
    musica = _comprada(s)
    uc.agendar_presente(s, 'g-500', 'Lena', '', '', None, whatsapp='61 98222-3333', confirmo=True)
    uc.enviar_presentes(s)
    uc.webhook_whatsapp(s, _botao('556182223333', musica['token']))     # a Meta devolve sem o 9
    texto = [w for w in s.notificador.whatsapps if w[1] == 'texto']
    assert len(texto) == 1 and texto[0][0] == '556182223333'
    assert f"/musica/m/{musica['token']}" in texto[0][2][0] and 'Lena' in texto[0][2][0]
    uc.webhook_whatsapp(s, _botao('556182223333', musica['token']))     # tocou de novo logo em seguida
    assert len([w for w in s.notificador.whatsapps if w[1] == 'texto']) == 1


@pytest.mark.parametrize('de,payload,tipo', [
    ('5511999998888', None, 'button'),          # outro número tocou com o token certo
    ('556182223333', 'f' * 32, 'button'),       # token que não existe
    ('556182223333', 'oi, tudo bem?', 'text'),  # mensagem comum: o número não responde
])
def test_o_resto_e_ignorado(s, de, payload, tipo):
    musica = _comprada(s)
    uc.agendar_presente(s, 'g-500', 'Lena', '', '', None, whatsapp='61 98222-3333', confirmo=True)
    uc.enviar_presentes(s)
    antes = len(s.notificador.whatsapps)
    uc.webhook_whatsapp(s, _botao(de, payload or musica['token'], tipo))
    assert len(s.notificador.whatsapps) == antes


# ------------------------------------------------ fora do fluxo de venda

def test_webhook_do_numero_so_avisos_nao_vira_lead(monkeypatch):
    import database
    import whatsapp_orquestrador as orq
    import musica.integracao as integ
    entregues = []
    monkeypatch.setattr(database, 'numero_so_avisos', lambda pid: pid == '1376511528883172')
    monkeypatch.setattr(integ, 'webhook_whatsapp', lambda valor: entregues.append(valor))
    monkeypatch.setattr(orq, 'extrair_dados_mensagem', lambda m: pytest.fail('número só de avisos entrou no fluxo de venda'))
    corpo = {'entry': [{'changes': [{'value': _status('wamid-1', 'delivered')}]}]}
    assert 'Música' in orq.recebe_webhook(corpo)
    assert entregues == [corpo['entry'][0]['changes'][0]['value']]


def test_outros_numeros_seguem_como_antes(monkeypatch):
    import database
    import whatsapp_orquestrador as orq
    seguiu = []
    monkeypatch.setattr(database, 'numero_so_avisos', lambda pid: False)
    monkeypatch.setattr(orq, 'extrair_dados_mensagem', lambda m: seguiu.append(m))
    orq.recebe_webhook({'entry': [{'changes': [{'value': {'metadata': {'phone_number_id': '999'}}}]}]})
    assert seguiu


def test_numero_so_avisos_fora_do_rodizio_da_tela_de_planos_e_do_pedido(monkeypatch):
    import database
    from admin import planos_views
    consultas = []

    class Db:
        def execute_query(self, sql, params=None, **k):
            consultas.append(sql)
            return None
    monkeypatch.setattr(database, 'db', Db())
    monkeypatch.setattr(planos_views, 'db', Db())
    database.get_phone_number_id_produto(17)
    planos_views._tem_whatsapp(17)
    assert all('responde_mensagens = 1' in c for c in consultas) and len(consultas) == 2


# --------------------------------------------------------- envio à Meta

def test_enviar_template_monta_o_botao_com_a_etiqueta(monkeypatch):
    import whatsapp
    enviado = {}

    class Resposta:
        status_code = 200

        def json(self):
            return {'messages': [{'id': 'wamid.ABC'}]}
    monkeypatch.setattr(whatsapp, 'get_whatsapp_api_url', lambda pid: 'https://meta.teste/v1/')
    monkeypatch.setattr(whatsapp, 'get_whatsapp_token', lambda pid: 'tok')
    monkeypatch.setattr(whatsapp, '_timeout_envio', lambda pid: 5)
    monkeypatch.setattr(whatsapp, 'get_provedor_numero', lambda pid: 'meta')
    monkeypatch.setattr(whatsapp.requests, 'post', lambda url, json, **k: enviado.update(url=url, json=json) or Resposta())
    assert whatsapp.enviar_template('1376511528883172', '5561982223333', 'presente_surpresa', ['Lena', 'Patrícia'],
                                    payload_botao='abc') == 'wamid.ABC'
    t = enviado['json']['template']
    assert enviado['url'] == 'https://meta.teste/v1/1376511528883172/messages'
    assert t['name'] == 'presente_surpresa' and t['language'] == {'code': 'pt_BR'}
    assert t['components'][0]['parameters'] == [{'type': 'text', 'text': 'Lena'}, {'type': 'text', 'text': 'Patrícia'}]
    assert t['components'][1] == {'type': 'button', 'sub_type': 'quick_reply', 'index': '0',
                                  'parameters': [{'type': 'payload', 'payload': 'abc'}]}
    whatsapp.enviar_template('1', '55', 'musica_pronta', ['a', 'b', 'c'])
    assert len(enviado['json']['template']['components']) == 1   # sem botão


def test_enviar_template_recusa_gateway_e_trata_rede_como_passageira(monkeypatch):
    import requests
    import whatsapp
    monkeypatch.setattr(whatsapp, 'get_provedor_numero', lambda pid: 'wpp_web')
    with pytest.raises(ValueError, match='gateway'):
        whatsapp.enviar_template('1', '55', 'musica_pronta', ['a', 'b', 'c'])
    monkeypatch.setattr(whatsapp, 'get_provedor_numero', lambda pid: 'meta')
    monkeypatch.setattr(whatsapp, 'get_whatsapp_api_url', lambda pid: 'https://meta.teste/v1/')
    monkeypatch.setattr(whatsapp, 'get_whatsapp_token', lambda pid: 'tok')
    monkeypatch.setattr(whatsapp, '_timeout_envio', lambda pid: 5)

    def demora(*a, **k):
        raise requests.exceptions.ReadTimeout('demorou')
    monkeypatch.setattr(whatsapp.requests, 'post', demora)
    with pytest.raises(whatsapp.ErroTransienteWhatsApp):
        whatsapp.enviar_template('1', '55', 'musica_pronta', ['a', 'b', 'c'])


def test_numero_so_avisos_usa_a_leitura_anterior_se_o_banco_falhar(monkeypatch):
    import database

    class Db:
        def execute_query(self, *a, **k):
            raise RuntimeError('MySQL fora')
    monkeypatch.setattr(database, 'db', Db())
    monkeypatch.setitem(database._CACHE_SO_AVISOS, 'ids', frozenset({'1376511528883172'}))
    monkeypatch.setitem(database._CACHE_SO_AVISOS, 'quando', 0)
    assert database.numero_so_avisos('1376511528883172')


@pytest.mark.parametrize('gravado,do_checkout,ddi,fica', [
    ('5561981112222', '(61) 98222-4444', '55', '5561982224444'),   # trocou
    ('5561981112222', '', '55', None),                              # viu preenchido e apagou: não quer mensagens
    ('5561981112222', None, '55', '5561981112222'),                 # pedido sem o campo
    ('5561981112222', '(61) 3322-4455', '55', '5561981112222'),     # fixo: não grava nem apaga
    ('351912345678', '', '55', '351912345678'),                     # de fora: o campo não mostrou, não some
    (None, '912 345 678', '351', '351912345678'),                   # de fora pelo seletor do checkout
])
def test_whatsapp_do_checkout(s, gravado, do_checkout, ddi, fica):
    """O checkout abre com o WhatsApp do quiz; o que ela deixar lá é o que vale (apagar = não quer mensagens)."""
    musica = _com_previa(s)
    s.repositorio.atualizar(musica['id'], whatsapp=gravado)
    s.repositorio.pedidos[501] = {'id': 501, 'guid': 'g-501', 'email': 'a@b.com', 'estado_id': 1002}
    uc.vincular_ao_pedido(s, musica['token'], 501, PRODUTO, do_checkout, ddi)
    assert s.repositorio.por_id(musica['id'])['whatsapp'] == fica


def test_numero_gravado_no_checkout_volta_preenchido_numa_nova_tentativa(s, monkeypatch):
    """O PIX venceu e ela reabre o checkout: o número que deu na tentativa anterior volta preenchido."""
    from types import SimpleNamespace
    from musica import integracao
    musica = _com_previa(s)
    s.repositorio.pedidos[501] = {'id': 501, 'guid': 'g-501', 'email': 'a@b.com', 'estado_id': 1002}
    uc.vincular_ao_pedido(s, musica['token'], 501, PRODUTO, '(061) 98116-3324')
    monkeypatch.setattr(integracao, 'servicos', lambda: SimpleNamespace(repositorio=s.repositorio))
    assert integracao.dados_para_checkout(musica['token'])['whatsapp'] == '5561981163324'


# ------------------------------------------------- o envio para a Meta

class _Resposta:
    status_code = 200

    def json(self):
        return {'messages': [{'id': 'wamid.X'}]}


@pytest.fixture
def meta(monkeypatch):
    import whatsapp
    enviados = []
    monkeypatch.setattr(whatsapp, 'get_provedor_numero', lambda numero: 'meta')
    monkeypatch.setattr(whatsapp, 'get_whatsapp_api_url', lambda numero: 'http://127.0.0.1:9/')
    monkeypatch.setattr(whatsapp, 'get_whatsapp_token', lambda numero: 'token')
    monkeypatch.setattr(whatsapp.requests, 'post', lambda url, json, **kw: enviados.append(json) or _Resposta())
    return enviados


def test_template_sem_video_nem_botao_de_link_sai_como_antes(meta):
    from whatsapp import enviar_template
    assert enviar_template('1', '5561981112222', 'musica_pronta', ['Ana', 'você', 'https://x/c/g']) == 'wamid.X'
    assert meta[0]['template']['components'] == [
        {'type': 'body', 'parameters': [{'type': 'text', 'text': 'Ana'}, {'type': 'text', 'text': 'você'},
                                        {'type': 'text', 'text': 'https://x/c/g'}]}]


def test_template_com_video_e_botao_de_link(meta):
    from whatsapp import enviar_template
    enviar_template('1', '5561981112222', 'musica_pronta_oferta_v2', ['Ana', 'você'],
                    video_link='https://lsnlivros.com.br/static/musica/v.mp4', botao_url='g-500')
    cabecalho, corpo, botao = meta[0]['template']['components']
    assert cabecalho == {'type': 'header', 'parameters': [
        {'type': 'video', 'video': {'link': 'https://lsnlivros.com.br/static/musica/v.mp4'}}]}
    assert corpo['type'] == 'body' and len(corpo['parameters']) == 2
    assert botao == {'type': 'button', 'sub_type': 'url', 'index': '0', 'parameters': [{'type': 'text', 'text': 'g-500'}]}


@pytest.mark.parametrize('modelo,arquivo', [('musica_pronta_oferta_v2', 'whatsapp-oferta-clipe.mp4'),
                                            ('musica_pronta_clipe_v2', 'whatsapp-com-clipe.mp4')])
def test_notificador_poe_o_video_do_modelo(meta, monkeypatch, modelo, arquivo):
    from musica.adaptadores.notificador import Notificador
    n = Notificador(repositorio=None, whatsapp_ativo=True)
    monkeypatch.setattr(n, '_numero', lambda produto_id=None: '1376511528883172')
    n.whatsapp('5561981112222', modelo, ['Ana', 'você'], botao_url='g-500')
    cabecalho, _, botao = meta[0]['template']['components']
    assert cabecalho['parameters'][0]['video']['link'] == f'https://lsnlivros.com.br/static/musica/{arquivo}'
    assert botao['parameters'][0]['text'] == 'g-500'


def test_notificador_recusa_modelo_de_botao_sem_o_guid(meta, monkeypatch):
    from musica.adaptadores.notificador import Notificador
    n = Notificador(repositorio=None, whatsapp_ativo=True)
    monkeypatch.setattr(n, '_numero', lambda produto_id=None: '1376511528883172')
    with pytest.raises(ValueError, match='botao_url'):
        n.whatsapp('5561981112222', 'musica_pronta_clipe_v2', ['Ana', 'você'])
    assert meta == []


def test_videos_do_whatsapp_existem_e_cabem_na_meta():
    from pathlib import Path
    from musica.adaptadores.notificador import MODELOS_WHATSAPP
    pasta = Path(__file__).resolve().parents[2] / 'static' / 'musica'
    for info in MODELOS_WHATSAPP.values():
        if info.get('video'):
            arquivo = pasta / info['video']
            assert arquivo.exists(), f'falta {arquivo}'
            assert arquivo.stat().st_size <= 16 * 1024 * 1024   # limite da Meta para vídeo
