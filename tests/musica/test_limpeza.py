"""Limpeza das não pagas em dois tempos (docs/MUSICA.md "Limpeza"): aos 7 dias saem só os arquivos e a prévia expira
(página avisa, checkout recusa); a linha fica para o funil e só sai aos 90 dias."""
from datetime import datetime, timedelta

import pytest

from musica import casos_de_uso as uc
from musica import config
from musica.casos_de_uso import Recusa
from tests.musica.conftest import RESPOSTAS
from tests.musica.test_rotas_idiomas import RESPOSTAS_MX, cliente  # noqa: F401 (fixture)

PRODUTO = 20


def _musica(s, dias, produto=PRODUTO, idioma='pt-BR', respostas=RESPOSTAS, **campos):
    """Música com prévia pronta criada há `dias` dias, com os arquivos no disco."""
    musica = uc.criar_musica(s, produto, dict(respostas), 'a@b.com', '', '1.2.3.4', idioma=idioma)
    s.repositorio.atualizar(musica['id'], **{'status': 'previa_pronta', 'titulo': 'T',
                                             'letra_exibicao': '[Chorus]\nOi', 'faixas': [{'numero': 1}, {'numero': 2}],
                                             'criado_em': datetime.now() - timedelta(days=dias), **campos})
    for arquivo in (s.arquivos.previa(musica['token'], 1), s.arquivos.completa(musica['token'], 1)):
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_bytes(b'mp3')
    return s.repositorio.por_id(musica['id'])


def _tem_arquivos(s, musica):
    return s.arquivos.pasta(musica['token']).exists()


def _pedido(s, musica, pedido_id, estado_id, dias_atras):
    s.repositorio.pedidos[pedido_id] = {'id': pedido_id, 'guid': f'g{pedido_id}', 'email': 'a@b.com',
                                        'estado_id': estado_id}
    s.repositorio.vincular_pedido(musica['id'], pedido_id)
    s.repositorio.vinculos_em[pedido_id] = datetime.now() - timedelta(days=dias_atras)


def test_apaga_so_os_arquivos_da_nao_paga_com_mais_de_7_dias(s):
    velha = _musica(s, 8)
    resultado = uc.limpar_antigas(s)
    assert resultado == {'arquivos_apagados': 1, 'linhas_apagadas': 0, 'clipes_limpos': 0}
    assert not _tem_arquivos(s, velha)
    depois = s.repositorio.por_id(velha['id'])   # a linha fica (funil, origem das vendas) até os 90 dias
    assert depois is not None and depois['arquivos_apagados_em'] is not None


def test_nao_apaga_o_que_ainda_pode_ser_pago_ou_ja_foi(s):
    recente = _musica(s, 6)
    paga = _musica(s, 30, liberada_em=datetime.now())
    com_pedido_pago = _musica(s, 30)   # pago, mas a liberação ainda não rodou
    _pedido(s, com_pedido_pago, 501, 1000, 20)
    com_pedido_recente = _musica(s, 10)   # PIX estático / cartão em reconciliação / OXXO pendente
    _pedido(s, com_pedido_recente, 502, 1002, 2)
    rascunho_ativo = _musica(s, 30)
    s.repositorio.atualizar(rascunho_ativo['id'], rascunho_de=paga['id'])

    assert uc.limpar_antigas(s)['arquivos_apagados'] == 0
    for musica in (recente, paga, com_pedido_pago, com_pedido_recente, rascunho_ativo):
        assert _tem_arquivos(s, musica), musica['id']
        assert s.repositorio.por_id(musica['id'])['arquivos_apagados_em'] is None


def test_pedido_antigo_nao_pago_nao_segura_e_rascunho_usado_sai(s):
    abandonada = _musica(s, 20)
    _pedido(s, abandonada, 503, 1002, 15)   # abriu o checkout há 15 dias e não pagou
    paga = _musica(s, 30, liberada_em=datetime.now())
    rascunho_usado = _musica(s, 30)
    s.repositorio.atualizar(rascunho_usado['id'], rascunho_de=paga['id'], rascunho_usado_em=datetime.now())

    assert uc.limpar_antigas(s)['arquivos_apagados'] == 2
    assert not _tem_arquivos(s, abandonada) and not _tem_arquivos(s, rascunho_usado)
    assert _tem_arquivos(s, paga)


def test_segunda_rodada_nao_apaga_mais_nada(s):
    _musica(s, 8)
    assert uc.limpar_antigas(s)['arquivos_apagados'] == 1
    assert uc.limpar_antigas(s) == {'arquivos_apagados': 0, 'linhas_apagadas': 0, 'clipes_limpos': 0}


def test_lotes_repetem_ate_acabar_e_respeitam_o_teto(s, monkeypatch):
    musicas = [_musica(s, 9) for _ in range(5)]
    original = s.repositorio.arquivos_para_apagar
    monkeypatch.setattr(s.repositorio, 'arquivos_para_apagar', lambda dias, limite=500: original(dias, 2))
    monkeypatch.setattr(config, 'LIMPEZA_MAX_POR_RODADA', 4)
    assert uc.limpar_antigas(s)['arquivos_apagados'] == 4   # 3 lotes de 2 (o último cortado pelo teto)
    assert sum(_tem_arquivos(s, m) for m in musicas) == 1
    assert uc.limpar_antigas(s)['arquivos_apagados'] == 1   # o dia seguinte termina


def test_paga_entre_a_consulta_e_o_apagamento_fica(s, monkeypatch):
    musica = _musica(s, 8)
    lote = s.repositorio.arquivos_para_apagar(7)
    s.repositorio.atualizar(musica['id'], liberada_em=datetime.now())   # pagou enquanto a rodada andava
    chamadas = iter([lote, []])
    monkeypatch.setattr(s.repositorio, 'arquivos_para_apagar', lambda dias, limite=500: next(chamadas))
    assert uc.limpar_antigas(s)['arquivos_apagados'] == 0
    assert _tem_arquivos(s, musica)


def test_checkout_recusa_previa_expirada(s):
    musica = _musica(s, 8)
    uc.limpar_antigas(s)
    with pytest.raises(Recusa) as erro:
        uc.musica_para_checkout(s, musica['token'], PRODUTO)
    assert erro.value.status == 410 and 'expirou' in erro.value.mensagem


@pytest.mark.parametrize('idioma, produto, respostas, prefixo, titulo, botao', [
    ('pt-BR', 17, RESPOSTAS, '/musica', 'Esta prévia expirou', 'href="/musica/criar"'),
    ('es-MX', 30, RESPOSTAS_MX, '/mx/cancion', 'Esta muestra ya expiró', 'href="/mx/cancion/crear"'),
])
def test_pagina_da_previa_expirada_no_idioma_dela(s, cliente, idioma, produto, respostas, prefixo,  # noqa: F811
                                                   titulo, botao):
    musica = _musica(s, 8, produto=produto, idioma=idioma, respostas=respostas)
    assert cliente.get(f'{prefixo}/p/{musica["token"]}').status_code == 200   # antes da limpeza: a prévia
    uc.limpar_antigas(s)
    r = cliente.get(f'{prefixo}/p/{musica["token"]}')
    html = r.get_data(as_text=True)
    assert r.status_code == 410 and titulo in html and botao in html


# ============================================================ achados da revisão (19/12)

def test_prazo_conta_da_ultima_geracao_e_nada_em_andamento_e_tocado(s):
    refeita = _musica(s, 11, gerando_desde=datetime.now() - timedelta(days=1))   # recuperação refez ontem
    gerando = _musica(s, 9, status='gerando')
    escrevendo = _musica(s, 9, status='escrevendo')
    velha = _musica(s, 9, gerando_desde=datetime.now() - timedelta(days=8))
    assert uc.limpar_antigas(s)['arquivos_apagados'] == 1
    assert not _tem_arquivos(s, velha)
    for musica in (refeita, gerando, escrevendo):
        assert _tem_arquivos(s, musica), musica['id']


@pytest.mark.parametrize('acao', ['outra_versao', 'gerar', 'pedir_ajuste'])
def test_previa_expirada_nao_gera_de_novo(s, acao):
    musica = _musica(s, 8)
    uc.limpar_antigas(s)
    if acao != 'outra_versao':   # gerar e ajuste partem da letra pronta
        s.repositorio.atualizar(musica['id'], status='letra_pronta')
    chamar = {'outra_versao': lambda: uc.outra_versao(s, musica['token']),
              'gerar': lambda: uc.gerar(s, musica['token'], '1.2.3.4'),
              'pedir_ajuste': lambda: uc.pedir_ajuste(s, musica['token'], 'muda o refrão')}[acao]
    with pytest.raises(Recusa) as erro:
        chamar()
    assert erro.value.status == 410
    assert s.repositorio.geracoes_registradas == [] and s.agenda.chamadas == [('letra', musica['id'], None)]


def test_pago_depois_de_expirar_nao_libera_avisa_a_equipe_e_sai_da_reconciliacao(s):
    musica = _musica(s, 8)
    _pedido(s, musica, 510, 1002, 15)   # checkout aberto há 15 dias (não segura a limpeza)
    uc.limpar_antigas(s)
    s.repositorio.pedidos[510]['estado_id'] = 1000   # o PIX estático foi pago agora
    s.repositorio.itens[510] = ['musica']
    assert uc.liberar_do_pedido(s, 510) is False
    assert s.repositorio.por_id(musica['id'])['liberada_em'] is None
    assert any('expirou' in m for m in s.notificador.alertas)
    assert s.repositorio.pagas_sem_liberar() == []   # a manutenção de 5 em 5 min não repete o aviso
