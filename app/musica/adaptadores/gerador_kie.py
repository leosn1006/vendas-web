"""GeradorMusica pela kie.ai → Suno (dez/2026: o principal; a Apiframe fica de reserva — docs/MUSICA.md "Troca
automática de gerador", seção "kie.ai").

O mesmo Suno V5_5 da Apiframe por ~metade do preço (12 créditos ≈ US$ 0,06 por geração, o par de músicas) e mais rápido
(~40 s). Revendedor pequeno, não oficial (o Suno não tem API pública): por isso fica na frente com a Apiframe de reserva
automática, e o prazo para travar é curto (3 min) — a cliente não pode esperar por ela.

Documentação: https://docs.kie.ai/suno-api/generate-music e .../generate-music-callbacks.
Diferente da Apiframe:
- a kie responde HTTP 200 mesmo no erro: quem diz se deu certo é o `code` do JSON (200 = ok);
- o resultado (`resultJson`) vem como TEXTO com JSON dentro;
- o aviso de fim (callback) não é assinado: só serve para disparar a consulta, que pergunta à própria kie;
- os arquivos ficam lá só 14 dias (baixamos na hora, como sempre).
"""
import json
import logging

import requests

from musica.adaptadores.gerador_apiframe import nao_chegou
from musica.dominio.modelos import (GERACAO_ANDAMENTO, GERACAO_FALHOU, GERACAO_PRONTA, ErroGerador, Faixa,
                                    PedidoGeracao, ResultadoGeracao)

log = logging.getLogger(__name__)

URL_API = 'https://api.kie.ai/api/v1'
# `code` do JSON: 401 chave, 402 sem crédito (conta: pula a kie, a Apiframe é outra conta); 429 limite de pedidos,
# 455 manutenção, 5xx erro dela (queda: conta no disjuntor); o resto (422 pedido inválido...) é recusa simples.
CODIGOS_DA_CONTA = {401, 402}
CODIGOS_FORA = {429, 455}
ESTADOS_ANDAMENTO = {'waiting', 'queuing', 'generating'}


class GeradorKie:
    nome = 'kie'          # o provedor (musicas.provedor; o webhook é /musica/webhook/kie)
    modelo = 'suno'       # chave 'kie:suno'
    minutos_para_trava = 3   # passou disso sem ficar pronta: falha e a nova tentativa vai para a reserva

    def __init__(self, chave: str, versao: str = 'V5_5', creditos: int = 0):
        self.chave, self.versao = chave, versao
        self.creditos = creditos   # por geração (o par de músicas), gravado em musica_geracoes

    def _cabecalhos(self) -> dict:
        return {'Authorization': f'Bearer {self.chave}'}

    def criar(self, pedido: PedidoGeracao, webhook_url: str | None) -> str:
        if not self.chave:
            raise ErroGerador('KIE_API_KEY não configurada', da_conta=True)
        corpo = {'model': 'ai-music-api/generate', 'input': self._entrada(pedido)}
        if webhook_url:
            corpo['callBackUrl'] = webhook_url
        try:
            # Mesmo prazo da Apiframe (casos_de_uso: a criação roda no request; o gunicorn mata aos 30 s).
            resposta = requests.post(f'{URL_API}/jobs/createTask', headers=self._cabecalhos(), json=corpo,
                                     timeout=(5, 18))
        except requests.RequestException as erro:
            if nao_chegou(erro):   # nem conectou: seguro tentar outro gerador
                raise ErroGerador('sem conexão com a kie', fora_do_ar=True) from erro
            raise ErroGerador(f'a kie não respondeu ({type(erro).__name__})', fora_do_ar=True,
                              talvez_criado=True) from erro
        if resposta.status_code >= 400:   # erro HTTP de verdade (gateway, proxy): a mesma leitura da Apiframe
            codigo = resposta.status_code
            raise ErroGerador(f'kie recusou o pedido (HTTP {codigo}): {resposta.text[:300]}',
                              fora_do_ar=codigo >= 500 or codigo == 429, da_conta=codigo in (401, 402, 403),
                              talvez_criado=codigo in (502, 504) or 520 <= codigo <= 529)
        try:
            dados = resposta.json()
        except ValueError as erro:   # HTTP 200 sem JSON: não dá para saber se criou; trata como queda que pode ter criado
            raise ErroGerador('kie respondeu sem JSON', fora_do_ar=True, talvez_criado=True) from erro
        if not isinstance(dados, dict):   # null, lista...: o mesmo caso (só ErroGerador cai na troca de gerador)
            raise ErroGerador(f'kie respondeu fora do formato: {resposta.text[:200]}', fora_do_ar=True,
                              talvez_criado=True)
        codigo = _codigo(dados)
        task_id = str((dados.get('data') if isinstance(dados.get('data'), dict) else {}).get('taskId') or '')
        if codigo != 200 or not task_id:
            raise ErroGerador(f"kie recusou o pedido (code {codigo}): {str(dados.get('msg') or '')[:300]}",
                              fora_do_ar=codigo in CODIGOS_FORA or (codigo or 0) >= 500,
                              da_conta=codigo in CODIGOS_DA_CONTA)
        return task_id

    def _entrada(self, pedido: PedidoGeracao) -> dict:
        """Os mesmos campos do Suno na Apiframe (gerador_apiframe._corpo_suno), com os nomes da kie. Sem max_mode
        (custa o dobro)."""
        return {
            'custom_mode': True,      # a letra é a nossa
            'instrumental': False,
            'model': self.versao,
            'title': pedido.titulo[:80],
            'lyrics': pedido.letra,
            'style': pedido.estilo[:1000],
            'negative_tags': pedido.negativo[:500],
            'vocal_gender': pedido.genero_vocal,
        }

    def consultar(self, job_id: str) -> ResultadoGeracao:
        try:
            resposta = requests.get(f'{URL_API}/jobs/recordInfo', params={'taskId': job_id},
                                    headers=self._cabecalhos(), timeout=20)
            resposta.raise_for_status()
            dados = resposta.json()
        except (requests.RequestException, ValueError) as erro:
            log.warning(f'[MUSICA-KIE] Falha ao consultar a tarefa {job_id}: {erro}')
            return ResultadoGeracao(GERACAO_ANDAMENTO)   # tenta de novo na próxima consulta (a trava cuida do resto)
        if not isinstance(dados, dict) or _codigo(dados) != 200 or not isinstance(dados.get('data'), dict):
            log.warning(f'[MUSICA-KIE] Consulta da tarefa {job_id} sem dados: {str(dados)[:200]}')
            return ResultadoGeracao(GERACAO_ANDAMENTO)
        return interpretar_tarefa(dados['data'])

    def webhook_valido(self, corpo: bytes, cabecalhos: dict) -> str | None:
        """A kie não assina o aviso: devolvemos só o id da tarefa, e quem decide é a consulta que ele dispara
        (casos_de_uso.aviso_do_gerador), que pergunta à própria kie — um aviso falso só gasta uma consulta.
        Aviso intermediário (o Suno avisa também na letra e na 1ª faixa: callbackType text/first, ou state ainda em
        andamento) fica de fora: cada aviso aceito abre outra cadeia de consultas (a que já roda resolve)."""
        try:
            dados = json.loads(corpo)
        except (ValueError, TypeError):
            return None
        if not isinstance(dados, dict):
            return None
        interno = dados.get('data') if isinstance(dados.get('data'), dict) else {}
        if str(interno.get('callbackType') or dados.get('callbackType') or '').lower() in ('text', 'first') \
                or str(interno.get('state') or '').lower() in ESTADOS_ANDAMENTO:
            return None
        return str(interno.get('task_id') or interno.get('taskId') or dados.get('taskId') or '') or None


def _codigo(dados) -> int | None:
    try:
        return int(dados.get('code'))
    except (TypeError, ValueError, AttributeError):
        return None


def interpretar_tarefa(dados: dict) -> ResultadoGeracao:
    """`data` do recordInfo → resultado. success: as faixas do resultJson (texto com JSON); fail: o failMsg."""
    estado = str(dados.get('state') or '').lower()
    if estado == 'success':
        try:
            resultado = json.loads(dados.get('resultJson') or '{}')
        except (TypeError, ValueError):
            resultado = {}
        itens = resultado.get('data') if isinstance(resultado, dict) else None
        faixas = [Faixa(f['audio_url'], f.get('duration')) for f in itens or []
                  if isinstance(f, dict) and f.get('audio_url')]
        if not faixas:   # concluída (cobrada) sem áudio: falha para a música, custo no ROI
            return ResultadoGeracao(GERACAO_FALHOU, erro='kie terminou sem nenhuma faixa com áudio', sem_audio=True)
        return ResultadoGeracao(GERACAO_PRONTA, faixas)
    if estado == 'fail':
        return ResultadoGeracao(GERACAO_FALHOU, erro=f"kie: {dados.get('failMsg') or dados.get('failCode') or 'fail'}")
    if estado and estado not in ESTADOS_ANDAMENTO:
        log.warning(f'[MUSICA-KIE] Estado desconhecido {estado!r}: tratado como em andamento (a trava cuida)')
    return ResultadoGeracao(GERACAO_ANDAMENTO)
