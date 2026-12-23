"""GeradorMusica pela Apiframe → Suno ou Mureka (um objeto por modelo; a fábrica monta os de config.GERADORES, em
ordem, e os casos de uso trocam de um para o outro quando um falha — docs/MUSICA.md "Troca automática de gerador").
Para um provedor fora da Apiframe, ver gerador_suno.py.

Documentação: https://apiframe.ai/docs/music/suno, https://apiframe.ai/docs/music/mureka e
https://apiframe.ai/docs/webhooks. Cada geração devolve 2 versões (faixas): Suno 11 créditos, Mureka 6. A consulta do
job e o webhook são iguais nos dois: o job de um modelo é consultado por qualquer objeto daqui.
"""
import hashlib
import hmac
import json
import logging

import requests

from musica.dominio.modelos import (GERACAO_ANDAMENTO, GERACAO_FALHOU, GERACAO_PRONTA, ErroGerador, Faixa,
                                    PedidoGeracao, ResultadoGeracao)

log = logging.getLogger(__name__)

URL_API = 'https://api.apiframe.ai/v2'
STATUS_FALHA = {'FAILED', 'ERROR', 'CANCELED', 'CANCELLED', 'TIMEOUT'}


class GeradorApiframe:
    nome = 'apiframe'   # o provedor (musicas.provedor; o webhook é /musica/webhook/apiframe nos dois modelos)

    def __init__(self, chave: str, versao_suno: str, modelo: str = 'suno', versao_mureka: str = 'auto',
                 creditos: int = 0):
        if modelo not in ('suno', 'mureka'):
            raise ValueError(f'modelo da Apiframe inválido: {modelo!r} (suno ou mureka)')
        self.chave, self.versao_suno, self.modelo, self.versao_mureka = chave, versao_suno, modelo, versao_mureka
        self.creditos = creditos   # por geração (o par de músicas), gravado em musica_geracoes

    def criar(self, pedido: PedidoGeracao, webhook_url: str | None) -> str:
        if not self.chave:
            raise ErroGerador('APIFRAME_API_KEY não configurada', da_conta=True)
        corpo = self._corpo_mureka(pedido) if self.modelo == 'mureka' else self._corpo_suno(pedido)
        if webhook_url:
            corpo['webhookUrl'] = webhook_url
            corpo['webhookEvents'] = ['completed', 'failed']
        try:
            # (conexão, resposta). A criação só enfileira o job (~1 s), mas numa Apiframe lenta damos tempo: 23 s cabem
            # no request (gunicorn mata aos 30 s); a troca só tenta o 2º se o 1º falhou rápido (casos_de_uso).
            resposta = requests.post(f'{URL_API}/music/generate', headers={'X-API-Key': self.chave}, json=corpo,
                                     timeout=(5, 18))
        except requests.RequestException as erro:
            if nao_chegou(erro):   # nem conectou: seguro tentar outro gerador
                raise ErroGerador('sem conexão com a Apiframe', fora_do_ar=True) from erro
            # o pedido foi enviado (timeout de resposta, conexão derrubada no meio): o job pode ter sido criado e cobrado
            raise ErroGerador(f'a Apiframe não respondeu ({type(erro).__name__})', fora_do_ar=True,
                              talvez_criado=True) from erro
        if resposta.status_code >= 400:
            codigo = resposta.status_code
            # 402 = sem crédito (a conta é a mesma nos dois modelos); 401/403 = chave. 5xx/429 = a Apiframe com problema.
            # 502/504/52x vêm do gateway na frente dela: o pedido pode ter chegado e virado um job pago.
            raise ErroGerador(f'Apiframe recusou o pedido ({codigo}): {resposta.text[:300]}',
                              fora_do_ar=codigo >= 500 or codigo == 429, da_conta=codigo in (401, 402, 403),
                              talvez_criado=codigo in (502, 504) or 520 <= codigo <= 529)
        return resposta.json()['jobId']

    def _corpo_mureka(self, pedido: PedidoGeracao) -> dict:
        """Mureka: a letra vai em murekaParams.lyrics (até 3.000) e o estilo no prompt (até 1.024). Não há campo de
        voz, título nem negative_tags: a voz (dupla, coral...) e o idioma já estão no estilo (conteudo/<idioma>/
        estilos.json). Letra maior que o limite: recusa (e a troca automática tenta o Suno), nunca canta cortada (a
        letra da IA tem ~700; a editada já é limitada a 3.000)."""
        if len(pedido.letra) > 3000:
            raise ErroGerador(f'letra com {len(pedido.letra)} caracteres (o Mureka aceita até 3.000)')
        return {'model': 'mureka', 'prompt': pedido.estilo[:1024],
                'murekaParams': {'model_version': self.versao_mureka, 'lyrics': pedido.letra}}

    def _corpo_suno(self, pedido: PedidoGeracao) -> dict:
        return {
            'model': 'suno',
            'prompt': pedido.letra,
            'sunoParams': {
                'custom_mode': True,       # o prompt é a nossa letra
                'auto_lyrics': False,
                'instrumental': False,
                'model_version': self.versao_suno,
                'title': pedido.titulo[:80],
                'style': pedido.estilo[:1000],
                'negative_tags': pedido.negativo[:500],
                'vocal_gender': pedido.genero_vocal,
            },
        }

    def consultar(self, job_id: str) -> ResultadoGeracao:
        try:
            resposta = requests.get(f'{URL_API}/jobs/{job_id}', headers={'X-API-Key': self.chave}, timeout=20)
            resposta.raise_for_status()
        except requests.RequestException as erro:
            log.warning(f'[MUSICA-APIFRAME] Falha ao consultar o job {job_id}: {erro}')
            return ResultadoGeracao(GERACAO_ANDAMENTO)   # tenta de novo na próxima consulta
        try:
            return interpretar_job(resposta.json())
        except ValueError:   # corpo que não é JSON: tenta de novo na próxima consulta
            log.warning(f'[MUSICA-APIFRAME] Resposta inválida ao consultar o job {job_id}')
            return ResultadoGeracao(GERACAO_ANDAMENTO)

    def webhook_valido(self, corpo: bytes, cabecalhos: dict) -> str | None:
        """O segredo é o SHA-256 da chave da API; a assinatura é o HMAC-SHA256 do corpo."""
        assinatura = cabecalhos.get('X-Webhook-Signature') or ''
        if not self.chave or not assinatura:
            return None
        segredo = hashlib.sha256(self.chave.encode()).hexdigest().encode()
        esperado = hmac.new(segredo, corpo, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(esperado, assinatura.removeprefix('sha256=')):
            return None
        try:
            return str(json.loads(corpo).get('jobId') or '') or None
        except (ValueError, AttributeError):
            return None


_SINAIS_NAO_CONECTOU = ('NewConnectionError', 'NameResolutionError', 'Failed to resolve', 'Connection refused',
                        'Name or service not known', 'nodename nor servname')


def nao_chegou(erro: Exception) -> bool:
    """O pedido nem saiu (timeout de conexão, conexão recusada, DNS)? Só aí é seguro mandar para outro gerador: depois do
    envio (sem resposta, conexão derrubada, resposta cortada) a Apiframe pode ter aceitado o job."""
    if isinstance(erro, requests.ConnectTimeout):
        return True
    if isinstance(erro, requests.ConnectionError) and not isinstance(erro, requests.ReadTimeout):
        return any(sinal in repr(erro) for sinal in _SINAIS_NAO_CONECTOU)
    return False


def interpretar_job(dados: dict) -> ResultadoGeracao:
    status = (dados.get('status') or '').upper()
    if status == 'COMPLETED':
        faixas = [Faixa(f['audioUrl'], f.get('duration')) for f in (dados.get('result') or {}).get('tracks') or []
                  if isinstance(f, dict) and f.get('audioUrl')]
        if not faixas:
            return ResultadoGeracao(GERACAO_FALHOU, erro='terminou sem nenhuma faixa com áudio', sem_audio=True)
        return ResultadoGeracao(GERACAO_PRONTA, faixas)
    if status in STATUS_FALHA:
        return ResultadoGeracao(GERACAO_FALHOU, erro=str(dados.get('error') or status))
    return ResultadoGeracao(GERACAO_ANDAMENTO)
