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


@pytest.mark.parametrize('idioma,regras', [
    ('pt-BR', ('corrija só os erros óbvios', 'O refrão é o coração da música', 'O sentido vem antes da rima',
               'manteiga derretida', 'Cite só a ocasião escolhida', 'Pedido de casamento', 'Respeito não é frieza')),
    ('es-MX', ('corrige solo los errores obvios', 'El coro es el corazón de la canción', 'El sentido va antes que la rima',
               'pan de Dios', 'Menciona solo la ocasión elegida', 'Propuesta de matrimonio', 'Respeto no es frialdad')),
])
def test_as_instrucoes_propostas_existem_nos_dois_idiomas(idioma, regras):
    proposta = cl.instrucoes_propostas(idioma)
    assert proposta != idiomas.instrucoes_letra(idioma)   # o site continua com a oficial
    for regra in regras:
        assert regra in proposta, regra
    assert '"titulo"' in proposta and '"letra_suno"' in proposta   # o formato da resposta não mudou
