"""ROI de todos os produtos com os custos variáveis (ApiFrame + SMS): saem do Lucro Líquido e do ROI de cada produto,
e a linha Total é a soma das linhas (antes o template recalculava o total por conta própria)."""
import sys
import types
from decimal import Decimal

import pytest

from tests.hotmart.test_admin import RAIZ


def _linha(pid, nome, investido, web):
    return {'id': pid, 'nome': nome, 'total_investido': Decimal(investido), 'total_pix': Decimal('0'),
            'total_web': Decimal(web), 'total_cartao': Decimal('0'), 'total_hotmart': Decimal('0')}


@pytest.fixture
def cliente(monkeypatch):
    from flask import Flask
    from flask_login import LoginManager, UserMixin
    from admin import admin_bp, views

    class Usuario(UserMixin):
        id, email, nome, primeiro_acesso = 1, 'admin@teste', 'Admin', False

        def is_admin(self):
            return True

    linhas = [_linha(17, 'Música de Presente', '100', '200'), _linha(12, 'Fatia de Bolo', '10', '30')]
    banco = types.SimpleNamespace(execute_query=lambda *a, **k: [dict(l) for l in linhas] if k.get('fetch_all') else None)
    monkeypatch.setattr(views, 'db', banco)
    monkeypatch.setitem(sys.modules, 'database', types.SimpleNamespace(db=banco))
    monkeypatch.setattr(views, '_custo_wpp_periodo', lambda *a, **k: {})
    monkeypatch.setattr(views, 'custos_variaveis_periodo', lambda *a, **k: {17: {
        'geracoes': 50, 'creditos': 550, 'apiframe_usd': 5.445, 'apiframe_reais': 32.0,
        'sms_qtd': 100, 'sms_reais': 9.0, 'total_reais': 41.0}})
    monkeypatch.setattr(views, 'cotacao_apiframe', lambda: {'ptax': 5.0, 'ptax_data': None, 'ptax_fallback': True,
                                                            'iof': 0.0, 'fator': 5.0})
    app = Flask(__name__, template_folder=str(RAIZ / 'app' / 'admin' / 'templates'))
    app.secret_key = 'teste'
    app.add_template_filter(lambda v: f'R$ {float(v or 0):.2f}', 'brl')
    LoginManager(app).request_loader(lambda request: Usuario())
    app.register_blueprint(admin_bp, url_prefix='/admin')
    return app.test_client()


def test_custos_variaveis_saem_do_lucro_e_o_total_e_a_soma(cliente):
    html = cliente.get('/admin/roi-produtos?imposto=0').get_data(as_text=True)
    assert 'Custos variáveis' in html and 'Gerador 32.00 · SMS 9.00' in html
    assert '+R$ 59.00' in html     # Música: 200 − 100 − 41
    assert '+R$ 20.00' in html     # Fatia: 30 − 10, sem custo variável
    assert '+R$ 79.00' in html     # Total = 59 + 20
    assert '1.59×' in html         # ROI da Música: (200 − 41) / 100
    assert '1.72×' in html         # ROI total: (230 − 41) / 110


def test_funil_de_previas_por_faixa(monkeypatch):
    from admin import views
    linhas = ([{'cliente': f'a{i}@x', 'previas': 1, 'comprou': int(i < 2), 'geracoes': 1, 'creditos': 11}
               for i in range(10)]
              + [{'cliente': 'b@x', 'previas': 1, 'comprou': 1, 'geracoes': 2, 'creditos': 22},   # 1 nova tentativa
                 {'cliente': 'c@x', 'previas': 5, 'comprou': 0, 'geracoes': 5, 'creditos': 55},
                 {'cliente': None, 'previas': 1, 'comprou': 0, 'geracoes': 1, 'creditos': 11}])
    chamadas = []
    monkeypatch.setattr(views, 'db', types.SimpleNamespace(
        execute_query=lambda sql, params, **k: chamadas.append(sql) or linhas))
    monkeypatch.setattr(views, 'cotacao_apiframe', lambda: {'fator': 5.0})
    monkeypatch.setattr('musica.config.GERADORES', ['apiframe:suno'])   # Suno (o .env do dev pode estar no Mureka)
    monkeypatch.delenv('APIFRAME_USD_POR_CREDITO', raising=False)
    funil = views._funil_previas(17, 'ini', 'fim')
    assert 'rascunho_de IS NULL' in chamadas[0]       # ajuste pós-venda não é prévia
    assert "SUM(IF((resultado <=> 'falhou' AND LEFT(gerador, 9) <=> 'apiframe:'), 0, creditos))" in chamadas[0]   # a Apiframe devolve os créditos da que falhou
    faixas = {f['faixa']: f for f in funil['faixas']}
    assert list(faixas) == ['1', '4+', 'sem identificação']
    # a nova tentativa automática não muda a faixa (ela viu 1 prévia), mas o custo dela conta
    assert faixas['1']['clientes'] == 11 and faixas['1']['compraram'] == 3
    assert faixas['1']['geracoes'] == 12 and faixas['1']['custo_reais'] == pytest.approx(132 * 0.0099 * 5.0)
    assert faixas['1']['custo_por_venda'] == pytest.approx(132 * 0.0099 * 5.0 / 3)
    assert faixas['4+']['custo_por_venda'] is None
    assert funil['custo_geracao'] == pytest.approx(11 * 0.0099 * 5.0)
    assert funil['clientes'] == 13 and funil['compraram'] == 3


def test_funil_custo_por_geracao_divide_so_pelas_cobradas(monkeypatch):
    """A geração devolvida (falha da Apiframe) não tem custo e não entra na média por geração."""
    from admin import views
    linhas = [{'cliente': 'a@x', 'previas': 1, 'comprou': 1, 'geracoes': 3, 'cobradas': 1, 'creditos': 11},
              {'cliente': 'b@x', 'previas': 1, 'comprou': 0, 'geracoes': 1, 'cobradas': 1, 'creditos': 11}]
    monkeypatch.setattr(views, 'db', types.SimpleNamespace(execute_query=lambda sql, params, **k: linhas))
    monkeypatch.setattr(views, 'cotacao_apiframe', lambda: {'fator': 5.0})
    monkeypatch.delenv('APIFRAME_USD_POR_CREDITO', raising=False)
    funil = views._funil_previas(17, 'ini', 'fim')
    assert funil['faixas'][0]['geracoes'] == 4                          # o volume conta todas
    assert funil['custo_geracao'] == pytest.approx(11 * 0.0099 * 5.0)   # 22 créditos / 2 cobradas (não / 4)


def test_funil_custo_da_kie_no_preco_dela(monkeypatch):
    """Crédito da kie (US$ 0,005) e da Apiframe (US$ 0,0099) não se somam no mesmo preço."""
    from admin import views
    linhas = [{'cliente': 'a@x', 'previas': 1, 'comprou': 1, 'geracoes': 1, 'cobradas': 1, 'creditos': 12,
               'creditos_kie': 12},
              {'cliente': 'b@x', 'previas': 1, 'comprou': 0, 'geracoes': 2, 'cobradas': 2, 'creditos': 23,
               'creditos_kie': 12}]   # kie travou (12) + Suno da Apiframe (11)
    chamadas = []
    monkeypatch.setattr(views, 'db', types.SimpleNamespace(
        execute_query=lambda sql, params, **k: chamadas.append(sql) or linhas))
    monkeypatch.setattr(views, 'cotacao_apiframe', lambda: {'fator': 5.0})
    monkeypatch.delenv('APIFRAME_USD_POR_CREDITO', raising=False)
    monkeypatch.delenv('KIE_USD_POR_CREDITO', raising=False)
    funil = views._funil_previas(17, 'ini', 'fim')
    total = (24 * 0.005 + 11 * 0.0099) * 5.0
    assert funil['faixas'][0]['custo_reais'] == pytest.approx(total)
    assert funil['custo_geracao'] == pytest.approx(total / 3)
    assert "LEFT(gerador, 4) <=> 'kie:'" in chamadas[0]


def test_funil_sem_geracao_usa_o_preco_do_principal(monkeypatch):
    from admin import views
    monkeypatch.setattr(views, 'db', types.SimpleNamespace(execute_query=lambda sql, params, **k: []))
    monkeypatch.setattr(views, 'cotacao_apiframe', lambda: {'fator': 5.0})
    monkeypatch.setattr('musica.config.GERADORES', ['kie:suno', 'apiframe:suno'])
    monkeypatch.delenv('KIE_USD_POR_CREDITO', raising=False)
    assert views._funil_previas(17, 'ini', 'fim')['custo_geracao'] == pytest.approx(12 * 0.005 * 5.0)
