"""Custo do gerador no ROI: cada pedido de geração aceito vira uma linha em musica_geracoes (motivo + créditos);
recusa do gerador não gasta crédito; falha ao registrar nunca trava a música (docs/MUSICA.md "Custos")."""
import pytest

from musica import casos_de_uso as uc
from musica import config
from musica.casos_de_uso import Recusa
from musica.dominio.modelos import GERACAO_FALHOU, ErroGerador, ResultadoGeracao
from tests.musica.test_casos_de_uso import PRODUTO, _com_previa, _nova
from tests.musica.test_refazer import _paga


def _motivos(s):
    return [g[3] for g in s.repositorio.geracoes_registradas]


def test_primeira_geracao_registra_musica_produto_job_e_creditos(s, monkeypatch):
    monkeypatch.setattr(config, 'APIFRAME_CREDITOS_GERACAO', 7)
    musica = _com_previa(s)
    [(musica_id, produto_id, job_id, motivo, creditos)] = s.repositorio.geracoes_registradas
    assert (musica_id, produto_id, motivo) == (musica['id'], PRODUTO, 'primeira')
    assert job_id == musica['job_id'] and job_id
    assert creditos == 7   # o valor da configuração (11 no Suno, 6 no Mureka: test_dominio)


def test_outra_versao_e_nova_tentativa_tem_motivo_proprio(s):
    musica = _com_previa(s)
    uc.outra_versao(s, musica['token'])
    uc.tratar_resultado(s, s.repositorio.por_id(musica['id']), ResultadoGeracao(GERACAO_FALHOU, erro='x'))
    assert _motivos(s) == ['primeira', 'outra_versao', 'nova_tentativa']


def test_ajuste_pos_venda_registra_no_rascunho(s):
    original = _paga(s)
    rascunho = uc.criar_rascunho(s, original['id'], {})
    uc.gerar_rascunho(s, rascunho['id'])
    assert s.repositorio.geracoes_registradas[-1][:4] == (rascunho['id'], PRODUTO, s.repositorio.por_id(
        rascunho['id'])['job_id'], 'ajuste')


def test_recusa_do_gerador_nao_registra(s):
    musica = _nova(s)
    uc.escrever_letra(s, musica['id'])

    class GeradorFora:
        nome = 'x'

        def criar(self, *a):
            raise ErroGerador('sem crédito')
    s.gerador = GeradorFora()
    with pytest.raises(Recusa):
        uc.gerar(s, musica['token'], 'ip')
    assert s.repositorio.geracoes_registradas == []


def test_erro_ao_registrar_nao_trava_a_musica(s):
    def quebra(*a):
        raise RuntimeError('banco fora')
    s.repositorio.registrar_geracao = quebra
    musica = _com_previa(s)
    assert musica['status'] == 'previa_pronta' and musica['geracoes'] == 1
