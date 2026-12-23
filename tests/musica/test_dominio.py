"""Regras puras da Música (sem banco, sem provedor)."""
import hashlib
import hmac
import json
from datetime import datetime, timedelta

import pytest

from musica.adaptadores.gerador_apiframe import GeradorApiframe, interpretar_job
from musica.dominio import legenda, regras
from musica.dominio.modelos import GERACAO_ANDAMENTO, GERACAO_FALHOU, GERACAO_PRONTA
from musica.dominio.recursos import papel_permitido
from tests.musica.conftest import RESPOSTAS


def test_estilo_que_saiu_do_quiz_vira_o_de_hoje_na_criacao_e_na_leitura():
    from musica.adaptadores.repositorio_mysql import _musica
    from musica.dominio.quiz import CHAVES_VALIDAS, MAX_PESSOAS
    for antigo, atual in (('arrocha', 'sertanejo'), ('sertanejo_raiz', 'sertanejo'), ('piseiro', 'forro'), ('rock', 'rock')):
        assert regras.montar_respostas({'estilo': antigo}, CHAVES_VALIDAS, MAX_PESSOAS)['estilo'] == atual
        assert _musica({'respostas': f'{{"estilo": "{antigo}"}}'})['respostas']['estilo'] == atual


def test_montar_geracao_junta_estilo_clima_e_voz(s):
    pedido = regras.montar_geracao(RESPOSTAS, 'Pra Você, Dona Lena', '[Chorus]\nLena', s.estilos)
    assert pedido.titulo == 'Pra Você, Dona Lena'
    assert pedido.estilo.startswith(s.estilos['estilos']['sertanejo'])
    assert s.estilos['clima']['emocionante'] in pedido.estilo
    assert pedido.genero_vocal == s.estilos['voz']['feminina']['genero_vocal']
    assert pedido.negativo == s.estilos['negativo'] + ', ' + s.estilos['negativo_estilo']['sertanejo']


def test_estilo_desconhecido_usa_pop(s):
    pedido = regras.montar_geracao({'estilo': 'xx', 'clima': 'yy', 'voz': 'zz'}, '', 'letra', s.estilos)
    assert pedido.estilo.startswith(s.estilos['estilos']['pop'])
    assert pedido.titulo == 'Música de presente'


@pytest.mark.parametrize('duracao,inicio', [(180, 35), (75, 35), (60, 20), (30, 0), (None, 0)])
def test_previa_comeca_perto_do_refrao(duracao, inicio):
    assert regras.inicio_previa(duracao, 40) == inicio


def test_para_leitura_tira_marcacoes_e_marca_o_refrao():
    texto = '[Verse 1]\nEra domingo\n\n[Pre-Chorus]\nE eu lembro\n\n[Chorus]\nLena, Lena'
    assert regras.para_leitura(texto) == 'Era domingo\n\nE eu lembro\n\n(Refrão)\nLena, Lena'


def test_para_quem_prefere_o_apelido():
    assert regras.para_quem(RESPOSTAS) == 'Dona Lena'
    assert regras.para_quem({'nome': 'Helena'}) == 'Helena'
    assert regras.para_quem({}) == 'quem você ama'


def test_travou_depois_do_limite():
    agora = datetime(2026, 10, 17, 12, 0)
    assert regras.travou(agora - timedelta(minutes=7), agora, 6)
    assert not regras.travou(agora - timedelta(minutes=5), agora, 6)
    assert not regras.travou(None, agora, 6)


@pytest.mark.parametrize('nome,email,quando,erro', [
    ('', 'a@b.com', None, 'nome'),
    ('Lena', 'sem-arroba', None, 'e-mail'),
    ('Lena', 'a@b.com', datetime(2026, 10, 17, 11, 0), 'horário'),       # passado
    ('Lena', 'a@b.com', datetime(2027, 3, 1, 9, 0), 'horário'),          # mais de 90 dias
    ('Lena', 'a@b.com', None, None),                                      # agora
    ('Lena', 'a@b.com', datetime(2026, 10, 25, 0, 0), None),              # meia-noite do aniversário
])
def test_validar_presente(nome, email, quando, erro):
    resultado = regras.validar_presente(nome, email, quando, datetime(2026, 10, 17, 12, 0))
    assert (resultado is None) if erro is None else (erro in resultado.lower())


@pytest.mark.parametrize('recurso,papel,ok', [
    ('musica', 'principal', True), ('videoclipe', 'principal', True), ('animacao', 'principal', True),
    ('animacao', 'bump', False), ('qrcode', 'bump', True),
    ('entrega_email', 'bump', True), ('musica', 'bump', False), ('qrcode', 'principal', False),
    ('qrcode', 'bonus', False), ('inexistente', 'principal', False),
])
def test_papel_do_recurso_no_plano(recurso, papel, ok):
    assert papel_permitido(recurso, papel) is ok


def test_legenda_encaixa_as_linhas_nos_tempos():
    linhas = legenda.linhas_da_letra('[Verse]\nEra domingo de manhã\n\n[Chorus]\n(Lena) minha flor')
    assert linhas == ['Era domingo de manhã', 'Lena minha flor']
    palavras = [{'palavra': p, 'inicio': i, 'fim': i + 0.5} for i, p in
                enumerate(['era', 'domingo', 'de', 'manha', 'uh', 'lena', 'minha', 'flor'])]
    tempos = legenda.alinhar(linhas, palavras)
    assert [t[2] for t in tempos] == linhas
    assert tempos[0][0] == 0 and tempos[1][0] == 5


def _ouvidas(texto, ruido_a_cada=0):
    """Palavras 'ouvidas', 0,5 s cada; `ruido_a_cada` põe um 'uh' a cada n palavras."""
    palavras, t = [], 0.0
    for i, p in enumerate(texto.split()):
        if ruido_a_cada and i and i % ruido_a_cada == 0:
            palavras.append({'palavra': 'uh', 'inicio': t, 'fim': t + 0.5})
            t += 0.5
        palavras.append({'palavra': p, 'inicio': t, 'fim': t + 0.5})
        t += 0.5
    return palavras


LINHAS_DANI = ['Daniela eu vou te cantar', 'o que guardei no coração', 'desde o dia em que te vi',
               'meu mundo ganhou outra canção', 'na praia de mãos dadas', 'a gente riu do pôr do sol']


def test_encaixe_com_a_letra_perfeita_da_tempo_a_todas_as_linhas():
    tempos = legenda.encaixar(LINHAS_DANI, _ouvidas(' '.join(LINHAS_DANI)))
    assert [t[2] for t in tempos] == LINHAS_DANI
    assert all(a < b for a, b, _ in tempos)
    assert [t[0] for t in tempos] == sorted(t[0] for t in tempos)


def test_linha_nao_ouvida_no_meio_nao_arrasta_as_seguintes():
    """O defeito do encaixe por janela: depois de uma linha que a transcrição não ouviu, ele pulava para um trecho
    falso à frente e perdia as linhas seguintes."""
    ouvido = ' '.join(l for i, l in enumerate(LINHAS_DANI) if i not in (1, 3))
    tempos = legenda.encaixar(LINHAS_DANI, _ouvidas(ouvido))
    assert [t[2] for t in tempos] == [LINHAS_DANI[i] for i in (0, 2, 4, 5)]


def test_encaixe_aguenta_erros_de_transcricao_e_ruido():
    ouvido = ('Daniella eu vou te cantando o que guardei no coracao desde o dia que te vi meu mundo ganhou '
              'outra cancao na praia de mao dada a gente riu do por do sol')
    tempos = legenda.encaixar(LINHAS_DANI, _ouvidas(ouvido, ruido_a_cada=4))
    assert [t[2] for t in tempos] == LINHAS_DANI


def test_legenda_fica_na_tela_ate_a_proxima_linha():
    tempos = legenda.alinhar(LINHAS_DANI[:2], _ouvidas(' '.join(LINHAS_DANI[:2])))
    assert tempos[0][1] == pytest.approx(tempos[1][0] - 0.05)
    assert tempos[1][1] - tempos[1][0] >= 0.8


# ------------------------------------------------------------------ Apiframe (borda)

def test_apiframe_interpreta_os_status():
    pronto = interpretar_job({'status': 'COMPLETED', 'result': {'tracks': [{'audioUrl': 'u1', 'duration': 150}]}})
    assert pronto.status == GERACAO_PRONTA and pronto.faixas[0].url == 'u1'
    assert interpretar_job({'status': 'FAILED', 'error': 'x'}).status == GERACAO_FALHOU
    assert interpretar_job({'status': 'PROCESSING'}).status == GERACAO_ANDAMENTO


def test_apiframe_confere_a_assinatura_do_webhook():
    g = GeradorApiframe('chave-secreta', 'V5_5')
    corpo = json.dumps({'jobId': 'job-1', 'status': 'COMPLETED'}).encode()
    segredo = hashlib.sha256(b'chave-secreta').hexdigest().encode()
    assinatura = hmac.new(segredo, corpo, hashlib.sha256).hexdigest()
    assert g.webhook_valido(corpo, {'X-Webhook-Signature': assinatura}) == 'job-1'
    assert g.webhook_valido(corpo, {'X-Webhook-Signature': 'sha256=' + assinatura}) == 'job-1'
    assert g.webhook_valido(corpo, {'X-Webhook-Signature': 'errada'}) is None
    assert g.webhook_valido(corpo, {}) is None


def _pedido_enviado(monkeypatch, gerador, letra='[Verse]\nLena, meu bem'):
    """Chama criar() e devolve o corpo que iria para o Apiframe (sem rede)."""
    from musica.adaptadores import gerador_apiframe as ga
    from musica.dominio.modelos import PedidoGeracao
    enviado = {}

    class _Resposta:
        status_code = 202
        text = ''

        @staticmethod
        def json():
            return {'jobId': 'job-9'}

    def post(url, headers, json, timeout):
        enviado.update(url=url, corpo=json)
        return _Resposta()
    monkeypatch.setattr(ga.requests, 'post', post)
    pedido = PedidoGeracao(titulo='Lena', letra=letra, estilo='modern Brazilian sertanejo, warm female vocals',
                           genero_vocal='f', negativo='rap')
    assert gerador.criar(pedido, 'https://x/webhook') == 'job-9'
    return enviado['corpo']


def test_apiframe_suno_continua_igual(monkeypatch):
    corpo = _pedido_enviado(monkeypatch, GeradorApiframe('k', 'V5_5'))
    assert corpo['model'] == 'suno' and corpo['prompt'].startswith('[Verse]')
    assert corpo['sunoParams']['style'].startswith('modern Brazilian sertanejo')
    assert corpo['sunoParams']['negative_tags'] == 'rap' and corpo['sunoParams']['vocal_gender'] == 'f'
    assert corpo['webhookEvents'] == ['completed', 'failed']


def test_apiframe_mureka_manda_a_letra_em_lyrics_e_o_estilo_no_prompt(monkeypatch):
    """Plano B da queda do Suno (08/12/2026): só os campos que o Mureka aceita (campo a mais = 400)."""
    corpo = _pedido_enviado(monkeypatch, GeradorApiframe('k', 'V5_5', 'mureka', 'auto'))
    assert set(corpo) == {'model', 'prompt', 'murekaParams', 'webhookUrl', 'webhookEvents'}
    assert corpo['model'] == 'mureka'
    assert corpo['murekaParams'] == {'model_version': 'auto', 'lyrics': '[Verse]\nLena, meu bem'}
    assert corpo['prompt'] == 'modern Brazilian sertanejo, warm female vocals'   # voz e idioma já vêm no estilo


def test_apiframe_mureka_recusa_letra_maior_que_o_limite(monkeypatch):
    from musica.dominio.modelos import ErroGerador
    with pytest.raises(ErroGerador):
        _pedido_enviado(monkeypatch, GeradorApiframe('k', 'V5_5', 'mureka'), letra='la ' * 1001)


def test_apiframe_modelo_desconhecido_nao_sobe():
    with pytest.raises(ValueError):
        GeradorApiframe('k', 'V5_5', 'udio')


def test_creditos_por_geracao_seguem_o_modelo():
    from musica import config
    from musica.fabrica import criar_gerador
    assert config.creditos_do_gerador('apiframe:mureka') == 6
    assert config.creditos_do_gerador('apiframe:suno') == 11
    assert config.creditos_do_gerador('simulado') == 0 and config.creditos_do_gerador(None) == 0
    assert (criar_gerador('apiframe:mureka').modelo, criar_gerador('apiframe:mureka').creditos) == ('mureka', 6)
    assert (criar_gerador('apiframe:suno').modelo, criar_gerador('apiframe:suno').creditos) == ('suno', 11)


def test_ordem_dos_geradores_no_env():
    """MUSICA_GERADORES dá a ordem (principal, reserva); sem ela, o MUSICA_GERADOR/MUSICA_APIFRAME_MODELO de antes, com
    o outro modelo de reserva; item errado sai com aviso (nunca derruba a Música); o valor fixo antigo não vale mais."""
    import importlib
    from musica import config
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv('AMBIENTE', 'desenvolvimento')
            mp.setenv('MUSICA_GERADORES', 'apiframe:mureka, apiframe:suno')
            assert importlib.reload(config).GERADORES == ['apiframe:mureka', 'apiframe:suno']
            mp.setenv('MUSICA_GERADORES', 'apiframe:udio,apiframe:suno')   # erro de digitação: o item sai
            assert importlib.reload(config).GERADORES == ['apiframe:suno']
            mp.delenv('MUSICA_GERADORES')
            mp.setenv('MUSICA_GERADOR', 'apiframe')
            mp.setenv('MUSICA_APIFRAME_MODELO', 'mureka')
            assert importlib.reload(config).GERADORES == ['apiframe:mureka', 'apiframe:suno']
            mp.setenv('MUSICA_APIFRAME_MODELO', 'mureca')   # erro de digitação: volta ao Suno, não derruba a Música
            assert importlib.reload(config).GERADORES == ['apiframe:suno', 'apiframe:mureka']
            mp.setenv('MUSICA_GERADOR', 'simulado')
            assert importlib.reload(config).GERADORES == ['simulado']
            mp.setenv('MUSICA_APIFRAME_CREDITOS_GERACAO', '99')
            assert importlib.reload(config).creditos_do_gerador('apiframe:suno') == 11
            # produção nunca usa o simulado (a cliente ouviria um tom de teste): erro no .env = os dois da Apiframe
            mp.setenv('AMBIENTE', 'producao')
            assert importlib.reload(config).GERADORES == ['apiframe:mureka', 'apiframe:suno']
            mp.setenv('MUSICA_GERADORES', 'apiframe-mureka,apiframe-suno')   # hífen no lugar de dois-pontos
            assert importlib.reload(config).GERADORES == ['apiframe:mureka', 'apiframe:suno']
            mp.setenv('MUSICA_GERADORES', 'simulado,apiframe:suno')
            assert importlib.reload(config).GERADORES == ['apiframe:suno']
    finally:
        importlib.reload(config)   # depois de devolver o ambiente original, mesmo se um assert falhar


def test_nomes_quem_recebe_de_uma_pessoa_e_do_grupo():
    assert regras.nomes_quem_recebe({'nome': 'Helena', 'apelido': 'Lena'}) == ['Helena', 'Lena']
    grupo = {'nome': 'Ana e Bia', 'pessoas': [{'nome': 'Ana'}, {'nome': 'Bia', 'apelido': 'Bibi'}]}
    assert regras.nomes_quem_recebe(grupo) == ['Ana', 'Bia', 'Bibi']
