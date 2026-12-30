"""Protótipo do funil em vídeo da Música (/musica/v2) no computador, SEM banco, Redis, WhatsApp, e-mail, SMS nem PIX.

Usa as páginas e os casos de uso de verdade com os adaptadores de memória dos testes. A letra é escrita de verdade se
houver OPENAI_API_KEY no ambiente (custa centavos); a música é sempre um EXEMPLO pronto (não gasta crédito do gerador).

    .venv/bin/python scripts/prototipo_musica_video.py            # http://127.0.0.1:5077/musica/v2
"""
import importlib.util
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'app'))
sys.path.insert(0, str(RAIZ))
os.environ.update(MUSICA_WHATSAPP_ATIVO='0', MUSICA_GERADOR='simulado', WPP_WEB_API_URL='', TURNSTILE_SECRET='',
                  TURNSTILE_SITE_KEY='', MUSICA_LIMITE_PREVIAS_DIA='999', MUSICA_LIMITE_LETRAS_DIA='999')

from flask import Flask, redirect, send_from_directory  # noqa: E402

from musica import casos_de_uso as uc  # noqa: E402
from musica import config, fabrica, idiomas, rotas  # noqa: E402
from musica.adaptadores.arquivos import Arquivos  # noqa: E402
from musica.adaptadores.audio_ffmpeg import AudioFfmpeg  # noqa: E402
from musica.adaptadores.gerador_simulado import GeradorSimulado  # noqa: E402
from musica.adaptadores.transcritor_openai import DitadoOpenAI, DitadoSimulado  # noqa: E402

_spec = importlib.util.spec_from_file_location('memoria_dos_testes', RAIZ / 'tests' / 'musica' / 'conftest.py')
memoria = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(memoria)

EXEMPLOS = RAIZ / 'app' / 'musica' / 'static' / 'exemplos'
PRODUTO = {'id': 17, 'nome': 'Canção de Presente', 'email_nome_remetente': 'Canção de Presente',
           'email_remetente': ''}


class AudioDeExemplo(AudioFfmpeg):
    """No lugar da música gerada, uma das músicas de exemplo do site."""
    vez = 0

    def baixar(self, url, destino):
        destino.parent.mkdir(parents=True, exist_ok=True)
        nomes = ['casal-mi.mp3', 'namorados-bia.mp3']
        shutil.copyfile(EXEMPLOS / nomes[AudioDeExemplo.vez % 2], destino)
        AudioDeExemplo.vez += 1


class AgendaNoProcesso(memoria.AgendaMemoria):
    """O que o Celery faria, numa thread."""

    def _depois(self, segundos, f, *args):
        def rodar():
            try:
                f(SERVICOS, *args)
            except Exception as e:   # noqa: BLE001 — protótipo: mostra e segue
                print('[protótipo] erro na tarefa:', type(e).__name__, e)
        t = threading.Timer(segundos, rodar)
        t.daemon = True
        t.start()

    def escrever_letra(self, musica_id, ajuste=None, devolver=False):
        self._depois(1.5, uc.escrever_letra, musica_id, ajuste, devolver)

    def consultar(self, musica_id, depois_de_segundos=0):
        def olhar(s, musica_id):
            if uc.consultar(s, musica_id):
                self.consultar(musica_id, 2)
        self._depois(min(depois_de_segundos, 4) or 1, olhar, musica_id)


DITADO = DitadoSimulado() if config.LETRA_SIMULADA else DitadoOpenAI(config.MODELO_DITADO)
SERVICOS = fabrica.Servicos(
    gerador=GeradorSimulado(segundos_ate_pronta=12), escritor=fabrica.criar_escritor(), transcritor=None,
    ditado=DITADO,
    audio=AudioDeExemplo(), video=memoria.VideoFalso(), repositorio=memoria.RepositorioMemoria(),
    notificador=memoria.NotificadorMemoria(), agenda=AgendaNoProcesso(),
    arquivos=Arquivos(Path(tempfile.mkdtemp(prefix='prototipo-musica-'))),
    instrucoes_letra=idiomas.instrucoes_letra(idiomas.IDIOMA_PADRAO), estilos=idiomas.estilos(idiomas.IDIOMA_PADRAO))

rotas.servicos = lambda: SERVICOS
rotas._produto = lambda idioma=None: PRODUTO if idiomas.valido(idioma or rotas._idioma()) == idiomas.IDIOMA_PADRAO else None
rotas._empresa = lambda: {'razao_social': '', 'cnpj': '', 'email_suporte': ''}
rotas._rascunho_do_funil = lambda: None
rotas._pedido_origem = lambda: None
rotas._origem_confiavel = lambda: True
rotas._erro_email = lambda email: None if '@' in email else 'Confira o e-mail.'
rotas._ditado_excedido = lambda: False
# Os mesmos planos e preços do site (30/12/2026): só a música, com o clipe animado e o popup "última chance".
CHECKOUT = '/checkout-do-prototipo'
PLANOS = [
    {'nome': 'Música completa', 'descricao': '', 'preco': 'R$ 19,90', 'videoclipe': False, 'clipe': False, 'padrao': True,
     'link': CHECKOUT},
    {'nome': 'Música + Clipe animado', 'descricao': '', 'preco': 'R$ 34,90', 'videoclipe': False, 'clipe': True,
     'padrao': False, 'link': CHECKOUT + '?plano=clipe'}]


def _oferta():
    return {'nome': 'Música + Clipe animado', 'videoclipe': False, 'clipe': True, 'preco_cheio': 'R$ 34,90',
            'preco': 'R$ 29,90', 'economia': 'R$ 5,00', 'expira': int(time.time()) + 86400,
            'link': CHECKOUT + '?plano=clipe'}


rotas._planos_e_oferta_da_previa = lambda token: (PLANOS, _oferta())
# O exemplo do clipe fica fora do projeto (PROTOTIPO_CLIPE = pasta com clipe-exemplo.mp4 e .jpg); sem ela, cartão sem vídeo.
PASTA_CLIPE = os.getenv('PROTOTIPO_CLIPE', '')
rotas._vitrine_clipe = lambda: ({'video': '/exemplo-do-clipe/clipe-exemplo.mp4', 'capa': '/exemplo-do-clipe/clipe-exemplo.jpg'}
                                if PASTA_CLIPE else None)

app = Flask(__name__, static_folder=str(RAIZ / 'static'))
app.config['TEMPLATES_AUTO_RELOAD'] = True
app.register_blueprint(rotas.bp)


@app.get('/')
def raiz():
    return redirect('/musica/v2')


@app.get('/exemplo-do-clipe/<arquivo>')
def exemplo_do_clipe(arquivo):
    return send_from_directory(PASTA_CLIPE, arquivo, conditional=True)


@app.post('/api/v1/quiz/progresso')
def progresso():
    from flask import request
    d = request.get_json(force=True, silent=True) or {}
    print('[funil]', d.get('pagina'), d.get('etapa'), d.get('nome'), flush=True)
    return '', 204


@app.get('/checkout-do-prototipo')
def checkout():
    return ('<meta name="viewport" content="width=device-width"><body style="font:20px/1.5 system-ui;background:#0f0e0d;'
            'color:#f5f5f4;padding:40px 24px;max-width:520px;margin:auto"><h1>Fim do protótipo</h1><p>No site de verdade, '
            'este botão abre o checkout de sempre (PIX ou cartão).</p><p><a style="color:#fda4af" href="/musica/v2">'
            'Ver de novo desde o começo</a></p>')


if __name__ == '__main__':
    porta = int(os.getenv('PORTA', '5077'))
    app.run(host=os.getenv('ENDERECO', '127.0.0.1'), port=porta, debug=False, threaded=True)
