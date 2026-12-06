"""Link curto /m/<codigo> (docs/SMS.md): 7 caracteres sem os que se confundem, maiúscula ≠ minúscula, cada acesso
registrado e robô não conta como clique."""
import pytest
from flask import Flask

import links_curtos

NAVEGADOR = {'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148 Safari/604.1',
             'X-Real-IP': '177.1.2.3'}


@pytest.fixture
def cliente(banco):
    app = Flask(__name__)
    app.register_blueprint(links_curtos.bp)
    return app.test_client()


def test_codigo():
    codigos = {links_curtos.gerar_codigo() for _ in range(3000)}
    assert len(codigos) == 3000
    assert all(len(c) == 7 and set(c) <= set(links_curtos.ALFABETO) for c in codigos)
    assert not set('0O1lI') & set(links_curtos.ALFABETO) and len(links_curtos.ALFABETO) == 57
    assert not any(links_curtos._PROIBIDOS.search(c) for c in codigos)


def test_endereco_com_protocolo():
    """Com https:// o celular sempre faz o link clicável (sem ele, o teste de 14/11 não virou link)."""
    assert links_curtos.endereco('https://lsnlivros.com.br/', 'Ab3dEf9') == 'https://lsnlivros.com.br/m/Ab3dEf9'
    assert links_curtos.endereco('lsnlivros.com.br', 'Ab3dEf9') == 'https://lsnlivros.com.br/m/Ab3dEf9'
    assert links_curtos.endereco('http://localhost', 'Ab3dEf9') == 'http://localhost/m/Ab3dEf9'
    for vazio in ('', None, 'https://', 'https:///'):
        with pytest.raises(ValueError):
            links_curtos.endereco(vazio, 'Ab3dEf9')


def test_redireciona_e_conta_o_clique(banco, cliente):
    link = links_curtos.criar('https://lsnlivros.com.br/musica/p/tok', 'musica_lembrete', 'musica', 9)
    r = cliente.get(f"/m/{link['codigo']}", headers=NAVEGADOR)
    assert r.status_code == 302 and r.headers['Location'] == 'https://lsnlivros.com.br/musica/p/tok'
    assert banco.links[link['id']]['cliques_humanos'] == 1
    assert banco.acessos[-1] == {'codigo': link['codigo'], 'link_id': link['id'], 'ip': '177.1.2.3',
                                 'ua': NAVEGADOR['User-Agent'], 'robo': 0}


def test_maiuscula_e_minuscula_sao_codigos_diferentes(banco, cliente):
    link = links_curtos.criar('https://x.com.br/a', 'teste')
    trocado = link['codigo'].swapcase()
    r = cliente.get(f'/m/{trocado}', headers=NAVEGADOR)
    assert r.headers['Location'] == '/' and banco.acessos[-1]['link_id'] is None


@pytest.mark.parametrize('ua', [
    'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Mobile Safari/537.36',
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.7.5',
    'Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36',
    # tablet Android e "site para computador" do Chrome: o mesmo UA do Google, mas da operadora
    'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36',
    'Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0'])
def test_celular_tablet_e_chromebook_nao_sao_robo(ua):
    assert not links_curtos.eh_robo(ua, ip='177.1.2.3')


GOOGLE_UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36'


@pytest.mark.parametrize('ip', ['66.249.66.1', '66.102.8.3', '192.178.5.9', '192.179.1.1', '74.125.210.7',
                                '64.233.172.4'])
def test_chrome_de_servidor_nas_redes_do_google_e_robo(ip):
    assert links_curtos.eh_robo(GOOGLE_UA, ip=ip)


def test_redes_do_google_iguais_na_migration_116():
    """A recontagem do histórico (migration 116) usa as mesmas redes do filtro."""
    import ipaddress
    import re
    from pathlib import Path
    sql = (Path(__file__).resolve().parents[2] / 'migrations' / '116_links_curtos_robo_google.sql').read_text()
    faixas = re.findall(r"\(INET_ATON\('([\d.]+)'\), INET_ATON\('([\d.]+)'\)\)", sql)
    redes = {next(ipaddress.summarize_address_range(ipaddress.ip_address(a), ipaddress.ip_address(b)))
             for a, b in faixas}
    ipv4 = {r for r in links_curtos.REDES_GOOGLE if r.version == 4}
    assert len(faixas) == len(ipv4) and redes == ipv4


@pytest.mark.parametrize('ip', ['::ffff:66.249.66.1', '2001:4860:4801::1', '209.85.238.10'])
def test_robo_do_google_por_ipv6_e_outras_redes(ip):
    assert links_curtos.eh_robo(GOOGLE_UA, ip=ip)


@pytest.mark.parametrize('ip', ['177.1.2.3', '66.249.0.1', '', None, 'lixo'])
def test_mesmo_ua_fora_do_google_conta_como_gente(ip):
    assert not links_curtos.eh_robo(GOOGLE_UA, ip=ip)


def test_robo_do_google_no_link_nao_conta_clique(banco, cliente):
    link = links_curtos.criar('https://x.com.br/a', 'teste')
    cliente.get(f"/m/{link['codigo']}", headers={'User-Agent': GOOGLE_UA, 'X-Real-IP': '66.249.66.1'})
    assert banco.links[link['id']]['cliques_humanos'] == 0 and banco.acessos[-1]['robo'] == 1
    cliente.get(f"/m/{link['codigo']}", headers={'User-Agent': GOOGLE_UA, 'X-Real-IP': '177.1.2.3'})   # tablet
    assert banco.links[link['id']]['cliques_humanos'] == 1 and banco.acessos[-1]['robo'] == 0


@pytest.mark.parametrize('ua', ['WhatsApp/2.24.1 A', 'facebookexternalhit/1.1 Facebot Twitterbot/1.0',
                                'TelegramBot (like TwitterBot)', 'curl/8.4.0', '', 'antispam/1.0.0'])
def test_robo_nao_conta_clique(banco, cliente, ua):
    link = links_curtos.criar('https://x.com.br/a', 'teste')
    r = cliente.get(f"/m/{link['codigo']}", headers={'User-Agent': ua})
    assert r.status_code == 302 and banco.links[link['id']]['cliques_humanos'] == 0 and banco.acessos[-1]['robo'] == 1


def test_inexistente_vai_para_o_inicio_e_fica_registrado(banco, cliente):
    r = cliente.get('/m/ZZZZZZZ', headers=NAVEGADOR)
    assert r.status_code == 302 and r.headers['Location'] == '/'
    assert banco.acessos[-1]['link_id'] is None and banco.acessos[-1]['codigo'] == 'ZZZZZZZ'


def test_marca_e_ultimo_clique(banco, cliente):
    link = links_curtos.criar('https://x.com.br/a', 'musica_lembrete', 'musica', 9, marca='email-previa-1')
    assert banco.links[link['id']]['marca'] == 'email-previa-1'
    cliente.get(f"/m/{link['codigo']}", headers={'User-Agent': 'curl/8.4.0'})
    assert banco.links[link['id']]['ultimo_clique_em'] is None                 # robô não marca
    cliente.get(f"/m/{link['codigo']}", headers=NAVEGADOR)
    assert banco.links[link['id']]['ultimo_clique_em'] is not None


def test_apagar_so_link_sem_clique(banco, cliente):
    sem = links_curtos.criar('https://x.com.br/a', 'musica_lembrete')
    com = links_curtos.criar('https://x.com.br/b', 'musica_lembrete')
    cliente.get(f"/m/{com['codigo']}", headers=NAVEGADOR)
    links_curtos.apagar(sem['id'])
    links_curtos.apagar(com['id'])
    assert sem['id'] not in banco.links and com['id'] in banco.links


def test_acesso_logo_depois_de_criado_e_verificador(banco, cliente):
    """Antivírus/verificador de e-mail abre o link segundos depois de ele nascer, com cara de navegador."""
    link = links_curtos.criar('https://x.com.br/a', 'musica_lembrete', marca='email-previa-1')
    banco.links[link['id']]['recem_criado'] = 1
    r = cliente.get(f"/m/{link['codigo']}", headers=NAVEGADOR)
    assert r.status_code == 302 and banco.links[link['id']]['cliques_humanos'] == 0 and banco.acessos[-1]['robo'] == 1
