"""O filtro de período compartilhado (admin/includes/_filtro_periodo.html) repassa as variáveis `origem` e `forma` do
template como campos escondidos (filtros de Pagamentos). Uma tela que use esses nomes para outra coisa manda o
conteúdo inteiro na URL ao filtrar: em dez/2026 o quadro "De onde veio a compra" (então `origem`) estourou o limite da
linha de requisição ("Request Line is too large"). As variáveis reservadas só podem aparecer nas telas donas.
"""
import re
from pathlib import Path

import jinja2
import pytest
from jinja2 import meta

PASTA = Path(__file__).resolve().parents[2] / 'app' / 'admin' / 'templates'
RESERVADAS = {'origem', 'forma'}
TELAS = sorted(p for p in (PASTA / 'admin').glob('*.html')
               if "_filtro_periodo.html" in p.read_text(encoding='utf-8'))
DONAS = {'produto_pagamentos.html': {'origem'}, 'produto_financeiro.html': {'forma'}}   # donas dos filtros


@pytest.mark.parametrize('tela', TELAS, ids=lambda p: p.name)
def test_tela_com_filtro_de_periodo_nao_usa_variavel_reservada(tela):
    fonte = tela.read_text(encoding='utf-8')
    ambiente = jinja2.Environment()
    for nome in re.findall(r'\|\s*(\w+)', fonte):   # os filtros do app (brl...) não importam para a análise
        ambiente.filters.setdefault(nome, lambda valor, *a, **k: valor)
    usadas = meta.find_undeclared_variables(ambiente.parse(fonte))
    alheias = (usadas & RESERVADAS) - DONAS.get(tela.name, set())
    assert not alheias, f'{tela.name} usa {alheias}, que o filtro de período repassa na URL'


def test_filtro_so_repete_origem_e_forma_quando_sao_texto():
    ambiente = jinja2.Environment(loader=jinja2.FileSystemLoader(str(PASTA)))
    ambiente.globals['request'] = type('R', (), {'path': '/admin/x'})()
    tpl = ambiente.get_template('admin/includes/_filtro_periodo.html')
    assert 'name="origem" value="web"' in tpl.render(origem='web', forma='pix', data_ini='', data_fim='')
    assert 'name="forma" value="pix"' in tpl.render(origem='web', forma='pix', data_ini='', data_fim='')
    html = tpl.render(origem={'total': 42, 'grupos': []}, forma=None, data_ini='', data_fim='')
    assert 'name="origem"' not in html and 'name="forma"' not in html
