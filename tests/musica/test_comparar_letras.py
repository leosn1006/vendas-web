"""Ferramenta que compara a letra de hoje com a das instruções propostas (musica.ferramentas.comparar_letras), antes
de trocar as instruções do site. Sem rede: o escritor é falso."""
import random
import sys

import pytest

from musica import config, idiomas
from musica.dominio.modelos import Letra
from musica.ferramentas import comparar_letras as cl


class _Escritor:
    def __init__(self, falha_em=()):
        self.chamadas, self.falha_em = [], set(falha_em)

    def escrever(self, instrucoes, respostas, letra_anterior=None, ajuste=None, idioma=None):
        self.chamadas.append({'instrucoes': instrucoes, 'respostas': respostas, 'idioma': idioma})
        if respostas.get('nome') in self.falha_em:
            raise RuntimeError('timeout')
        lado = 'NOVA' if instrucoes.startswith('PROPOSTA') else 'HOJE'
        return Letra(titulo='T', letra_exibicao=f"{lado} de {respostas['nome']}", letra_suno='x')


def _hoje(idioma):
    return f'OFICIAL {idioma}'


def _musica(mid, nome, idioma='pt-BR'):
    return {'id': mid, 'idioma': idioma, 'letra_exibicao': f'GUARDADA de {nome}',
            'respostas': {'nome': nome, 'lembrancas': 'praia', 'email': 'a@b.c', 'whatsapp': '5561981163324'}}


def test_grava_as_duas_letras_as_cegas_e_a_chave_separada():
    texto, chave = cl.comparar([_musica(1, 'Ana'), _musica(2, 'Bia')], _Escritor(), _hoje, lambda i: 'PROPOSTA',
                               sorteio=random.Random(3))
    for nome in ('Ana', 'Bia'):
        assert f'HOJE de {nome}' in texto and f'NOVA de {nome}' in texto
    assert 'hoje' not in texto.replace('HOJE', '') and 'proposta' not in texto   # o texto não diz qual é qual
    assert chave.count('A = ') == 2 and 'proposta' in chave and 'hoje' in chave
    assert 'GUARDADA' not in texto   # as duas letras saem na hora, com o mesmo modelo (a guardada pode ser antiga)


def test_a_ordem_a_b_e_sorteada():
    ordens = set()
    for semente in range(20):
        _, chave = cl.comparar([_musica(1, 'Ana')], _Escritor(), _hoje, lambda i: 'PROPOSTA',
                               sorteio=random.Random(semente))
        ordens.add('A = hoje' in chave)
    assert ordens == {True, False}


def test_usa_as_instrucoes_propostas_do_idioma_e_tira_o_contato():
    escritor = _Escritor()
    texto, _ = cl.comparar([_musica(1, 'Ana', 'es-MX')], escritor, _hoje, lambda i: f'PROPOSTA {i}')
    assert [c['instrucoes'] for c in escritor.chamadas] == ['OFICIAL es-MX', 'PROPOSTA es-MX']
    for chamada in escritor.chamadas:
        assert chamada['idioma'] == 'es-MX'
        assert 'email' not in chamada['respostas'] and 'whatsapp' not in chamada['respostas']
    assert 'a@b.c' not in texto and '5561981163324' not in texto


def test_uma_letra_que_falha_nao_perde_as_outras():
    texto, chave = cl.comparar([_musica(1, 'Ana'), _musica(2, 'Bia')], _Escritor(falha_em={'Ana'}), _hoje,
                               lambda i: 'PROPOSTA')
    assert 'NOVA de Bia' in texto and 'Ana' not in texto and chave.count('A = ') == 1


def test_nao_roda_com_a_letra_simulada(monkeypatch):
    monkeypatch.setattr(config, 'LETRA_SIMULADA', True)
    monkeypatch.setattr(sys, 'argv', ['comparar_letras', '--ids', '1'])
    with pytest.raises(SystemExit, match='IA de verdade'):
        cl.main()


@pytest.mark.parametrize('propostas,idioma_da_musica,para', [
    ({'pt-BR'}, 'es-MX', True),    # só a proposta do Brasil e música do México: para antes de pagar a letra de hoje
    ({'es-MX'}, 'es-MX', False),   # a proposta do idioma da música existe: segue (mesmo sem --idioma)
    (set(), 'pt-BR', True),
])
def test_sem_a_proposta_do_idioma_da_musica_nao_chama_a_ia(monkeypatch, tmp_path, propostas, idioma_da_musica, para):
    import musica.adaptadores.letra_openai as letra_openai
    import musica.adaptadores.repositorio_mysql as repositorio_mysql
    for idioma in propostas:
        (tmp_path / idioma).mkdir()
        (tmp_path / idioma / cl.ARQUIVO_PROPOSTA).write_text('PROPOSTA', encoding='utf-8')
    monkeypatch.setattr(config, 'LETRA_SIMULADA', False)
    monkeypatch.setattr(config, 'PASTA_ARQUIVOS', tmp_path)
    monkeypatch.setattr(cl, 'arquivo_proposta', lambda idioma: tmp_path / idioma / cl.ARQUIVO_PROPOSTA)

    class _Repo:
        def por_id(self, mid):
            return _musica(mid, 'Ana', idioma_da_musica)
    escritor = _Escritor()
    monkeypatch.setattr(repositorio_mysql, 'RepositorioMysql', _Repo)
    monkeypatch.setattr(letra_openai, 'LetraOpenAI', lambda *a, **k: escritor)
    monkeypatch.setattr(sys, 'argv', ['comparar_letras', '--ids', '1'])
    if para:
        with pytest.raises(SystemExit, match='Não há proposta para comparar em ' + idioma_da_musica):
            cl.main()
        assert escritor.chamadas == []
    else:
        cl.main()
        assert len(escritor.chamadas) == 2


@pytest.mark.parametrize('idioma,regras', [
    ('pt-BR', ('corrija só os erros óbvios', 'O refrão é o coração da música', 'O sentido vem antes da rima',
               'manteiga derretida', 'Cite só a ocasião escolhida', 'Pedido de casamento', 'Respeito não é frieza',
               'A lembrança mais específica nunca fica de fora', 'Letra pronta', 'já é marido ou esposa',
               'a ocasião é "Pedido de casamento"', 'vale a regra 24',
               '"Aceita" sozinho não é pedido', 'vale mais que as regras abaixo', 'nunca como a ocasião da música')),
    ('es-MX', ('corrige solo los errores obvios', 'El coro es el corazón de la canción', 'El sentido va antes que la rima',
               'pan de Dios', 'Menciona solo la ocasión elegida', 'Propuesta de matrimonio', 'Respeto no es frialdad',
               'El recuerdo más específico nunca se queda fuera', 'Letra ya escrita', 'ya es su esposo o esposa',
               'aplica la regla 27',
               '"Aceptas" solo no es propuesta', 'vale más que las reglas de abajo', 'nunca como la ocasión de la canción')),
])
def test_as_instrucoes_oficiais_tem_as_regras_da_versao_3(idioma, regras):
    """A proposta ganhou a comparação às cegas (24/12/2026) e virou a oficial."""
    oficial = idiomas.instrucoes_letra(idioma)
    for regra in regras:
        assert regra in oficial, regra
    assert 'PROPOSTA' not in oficial and 'PROPUESTA' not in oficial
    assert '"titulo"' in oficial and '"letra_suno"' in oficial   # o formato da resposta não mudou
