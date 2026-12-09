"""Recuperação das músicas que ficaram em erro numa queda do gerador (ferramentas/recuperar_erros.py)."""
from datetime import timedelta

import pytest

from musica import casos_de_uso as uc
from musica import mensagens
from musica.dominio import regras
from musica.dominio.modelos import ErroGerador
from tests.musica.test_casos_de_uso import _nova
from tests.musica.test_lembretes import DIA, _rodar


@pytest.fixture(autouse=True)
def relogio(s, monkeypatch):
    s.repositorio.agora = DIA
    monkeypatch.setattr(uc, '_agora', lambda: DIA)


def _em_erro(s, **campos):
    musica = _nova(s, **campos)
    uc.escrever_letra(s, musica['id'])
    s.repositorio.atualizar(musica['id'], status='erro', erro='Generation failed', geracoes=3)
    return s.repositorio.por_id(musica['id'])


def _recuperada(s, **campos):
    musica = _em_erro(s, **campos)
    assert uc.regerar_recuperacao(s, musica['id']) == 'gerando'
    uc.consultar(s, musica['id'])
    return s.repositorio.por_id(musica['id'])


def test_gera_de_novo_e_a_previa_fica_pronta_com_custo_de_recuperacao(s):
    musica = _recuperada(s)
    assert musica['status'] == 'previa_pronta' and musica['faixas']
    assert s.repositorio.geracoes_registradas[-1][3] == 'recuperacao'
    assert s.repositorio.para_recuperar(DIA) == []   # não entra de novo


def test_so_recupera_musica_em_erro(s):
    musica = _em_erro(s)
    s.repositorio.atualizar(musica['id'], status='previa_pronta')
    assert uc.regerar_recuperacao(s, musica['id']) == 'fora'
    assert s.repositorio.geracoes_registradas == []


def test_gerador_recusou_volta_para_erro(s, monkeypatch):
    musica = _em_erro(s)
    monkeypatch.setattr(s.gerador, 'criar', lambda *a, **k: (_ for _ in ()).throw(ErroGerador('fora')))
    assert uc.regerar_recuperacao(s, musica['id']) == 'recusou'
    assert s.repositorio.por_id(musica['id'])['status'] == 'erro'


def test_aviso_vai_para_a_previa_e_conta_como_1o_lembrete(s, monkeypatch):
    musica = _recuperada(s, whatsapp='11999998888')
    assert uc.avisar_recuperada(s, musica['id']) == {'email': True, 'sms': True}
    [email] = s.notificador.emails
    assert email['assunto'] == 'A música de Dona Lena ficou pronta 🎵'   # o apelido, como nos lembretes
    assert 'Desculpe pela espera' in email['html'] and '/sem-lembretes' in email['html']
    [link] = s.notificador.links
    assert link['marca'] == 'email-recuperacao-1' and link['destino'].endswith(f"/musica/p/{musica['token']}")
    [sms] = s.notificador.smss
    assert 'ficou pronta! Desculpe a demora' in sms['texto'] and len(sms['texto']) <= 160
    # o automático de 15 min não sai junto; o 2º da prévia sai no tempo normal (3 h)
    assert _rodar(s, monkeypatch, DIA + timedelta(minutes=15)) == 0
    assert _rodar(s, monkeypatch, DIA + timedelta(hours=3)) == 1
    assert s.repositorio.series[(regras.chave_email(musica['email']), 'previa')]['enviados'] == 2


def test_sem_celular_so_email(s):
    musica = _recuperada(s)
    assert uc.avisar_recuperada(s, musica['id']) == {'email': True, 'sms': False}
    assert s.notificador.smss == []


def test_nao_avisa_quem_nao_esta_com_a_previa_pronta(s):
    musica = _em_erro(s)
    assert uc.avisar_recuperada(s, musica['id']) == {'email': False, 'sms': False}
    assert s.notificador.emails == [] and s.repositorio.series == {}


def test_gmail_falhou_apaga_o_link(s):
    musica = _recuperada(s)
    s.notificador.falhar_email = RuntimeError('Gmail fora')   # erro desconhecido: pode ter saído, o link fica
    uc.avisar_recuperada(s, musica['id'])
    from musica.portas import EmailNaoSaiu
    musica2 = _recuperada(s)
    s.notificador.falhar_email = EmailNaoSaiu('cota')
    assert uc.avisar_recuperada(s, musica2['id'])['email'] is False
    assert [l['musica_id'] for l in s.notificador.links] == [musica['id']]   # só o do e-mail que pode ter saído


@pytest.mark.parametrize('idioma,assunto,trecho', [
    ('pt-BR', 'A música de Lena ficou pronta 🎵', 'Ouvir a minha música'),
    ('es-MX', 'La canción de Lena ya está lista 🎵', 'Escuchar mi canción'),
])
def test_textos_nos_dois_idiomas(idioma, assunto, trecho):
    titulo, corpo = mensagens.recuperacao('Patrícia', 'Lena', 'https://x/m/1', 'https://x/sair', idioma)
    assert titulo == assunto and trecho in corpo and 'Patrícia' in corpo and 'https://x/sair' in corpo


def test_sms_da_recuperacao_cabe_em_1_parte_com_nomes_longos():
    respostas = {'para_quem': 'Mãe', 'nome': 'Maria Aparecida dos Santos Ferreira de Albuquerque'}
    texto = mensagens.lembrete_sms('Ana Cristina Beatriz', respostas, 'https://lsnlivros.com.br/m/Ab3dEf9',
                                   'Cancao de Presente', 0)
    assert len(texto) <= 160 and texto.endswith('https://lsnlivros.com.br/m/Ab3dEf9')


def test_recuperada_volta_a_ter_as_novas_tentativas_automaticas(s, monkeypatch):
    from musica.dominio.modelos import GERACAO_FALHOU, ResultadoGeracao
    musica = _em_erro(s)   # geracoes = 3 (= o máximo): sem zerar, a 1ª falha já voltaria a erro
    assert uc.regerar_recuperacao(s, musica['id']) == 'gerando'
    monkeypatch.setattr(s.gerador, 'consultar', lambda job: ResultadoGeracao(GERACAO_FALHOU, erro='falhou'))
    uc.consultar(s, musica['id'])
    assert s.repositorio.por_id(musica['id'])['status'] == 'gerando'
    assert [g[3] for g in s.repositorio.geracoes_registradas] == ['recuperacao', 'nova_tentativa']


def test_sem_email_nem_sms_possivel_nao_grava_a_serie(s):
    musica = _recuperada(s)
    s.notificador.cota = False
    assert uc.avisar_recuperada(s, musica['id']) == {'email': False, 'sms': False}
    assert s.repositorio.series == {} and s.notificador.links == []   # o lembrete normal cuida dela


def test_sms_da_recuperacao_respeita_a_janela_de_horario(s, monkeypatch):
    musica = _recuperada(s, whatsapp='11999998888')
    monkeypatch.setattr(uc, '_sms_agora', lambda m, numero, agora: False)   # madrugada
    assert uc.avisar_recuperada(s, musica['id']) == {'email': True, 'sms': False}
    assert s.notificador.smss == []


def _avisada_de_madrugada(s, monkeypatch, **campos):
    """Recuperada e avisada fora da janela do SMS: só o e-mail saiu."""
    musica = _recuperada(s, **campos)
    with monkeypatch.context() as mp:
        mp.setattr(uc, '_sms_agora', lambda m, numero, agora: False)
        assert uc.avisar_recuperada(s, musica['id'])['sms'] is False
    return musica


def test_so_o_sms_depois_para_quem_ficou_sem(s, monkeypatch):
    com = _avisada_de_madrugada(s, monkeypatch, whatsapp='11999998888')
    sem = _avisada_de_madrugada(s, monkeypatch, email='outra@exemplo.com')
    paga = _avisada_de_madrugada(s, monkeypatch, whatsapp='11988887777', email='paga@exemplo.com')
    s.repositorio.atualizar(paga['id'], liberada_em=DIA)
    ids = [com['id'], sem['id'], paga['id']]
    assert uc.sms_das_recuperadas(s, ids, enviar=False) == {com['id']: 'vai_sair', sem['id']: 'sem_celular',
                                                            paga['id']: 'fora'}
    assert s.notificador.smss == []                                   # sem --executar, nada sai
    assert uc.sms_das_recuperadas(s, ids)[com['id']] == 'ok'
    [sms] = s.notificador.smss
    assert 'ficou pronta! Desculpe a demora' in sms['texto']
    assert len(s.notificador.emails) == 3                             # só os 3 avisos; nenhum e-mail novo


def test_so_o_sms_nao_repete(s, monkeypatch):
    musica = _avisada_de_madrugada(s, monkeypatch, whatsapp='11999998888')
    s.repositorio.sms_tentados = {(musica['id'], 'recuperacao 1')}
    assert uc.sms_das_recuperadas(s, [musica['id']]) == {musica['id']: 'ja_saiu'}
    assert s.notificador.smss == []


def test_so_o_sms_exige_o_aviso_da_recuperacao(s, monkeypatch):
    musica = _recuperada(s, whatsapp='11999998888')   # prévia pronta, mas o aviso não saiu
    assert uc.sms_das_recuperadas(s, [musica['id']]) == {musica['id']: 'sem_aviso'}


def test_so_o_sms_pula_quem_abriu_o_checkout(s, monkeypatch):
    musica = _avisada_de_madrugada(s, monkeypatch, whatsapp='11999998888')
    uc.checkout_aberto(s, musica['token'])
    assert uc.sms_das_recuperadas(s, [musica['id']]) == {musica['id']: 'fora'}


def test_so_o_sms_respeita_horario_e_pedido_de_parar(s, monkeypatch):
    musica = _avisada_de_madrugada(s, monkeypatch, whatsapp='11999998888')
    with monkeypatch.context() as mp:
        mp.setattr(uc, '_sms_agora', lambda m, numero, agora: False)
        assert uc.sms_das_recuperadas(s, [musica['id']]) == {musica['id']: 'fora_do_horario'}
    s.repositorio.lembretes_saida[regras.chave_email(musica['email'])] = DIA
    assert uc.sms_das_recuperadas(s, [musica['id']]) == {musica['id']: 'fora'}
    assert s.notificador.smss == []
