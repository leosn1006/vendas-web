"""Músicas, letras e versículos do Ferro e Fé, lidos de storage/ferroefe/ (fora do git: o repositório é público).

Arquivos (copiados do repositório do Bruno, ver docs/FERROEFE.md):
    musicas.json   {"raw": [...], "sinc": {k: [[segundo, linha], ...]}}
    palavras.json  [{"t": título da música, "r": passagem, "v": versículo}]
    audio/<k>.mp3

Lidos uma vez por processo e relidos sozinhos quando um json muda (a chave do cache é a data do arquivo) ou,
no máximo, a cada minuto (para pegar um mp3 trocado sem mexer nos json): publicar não exige reiniciar o app.
"""
import hashlib
import json
import logging
import os
import re
import time
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

PASTA = Path(os.getenv('FERROEFE_PASTA', '/app/storage/ferroefe'))

# As 3 músicas grátis da página de vendas (README do Bruno).
AMOSTRAS = ('mil-cairao', 'quem-contra-nos', 'cadeia-quebrada')

# Nome de estilo que não combina com o público cristão (decisão de 30/12/2026): o som fica, o nome muda.
_ESTILO_RENOMEADO = {'Épico viking': 'Épico de guerra'}

_K_VALIDO = re.compile(r'^[a-z0-9-]{1,60}$')


def _mtime(caminho: Path) -> int:
    try:
        return int(caminho.stat().st_mtime)
    except OSError:
        return 0


@lru_cache(maxsize=2)
def _carregar(mtime_musicas: int, mtime_palavras: int, minuto: int) -> dict:
    try:
        bruto = json.loads((PASTA / 'musicas.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as e:
        logger.error(f"[FERROEFE] musicas.json não abriu em {PASTA}: {e}")
        bruto = {'raw': [], 'sinc': {}}
    try:
        palavras = json.loads((PASTA / 'palavras.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as e:
        logger.error(f"[FERROEFE] palavras.json não abriu em {PASTA}: {e}")
        palavras = []
    if not isinstance(palavras, list):
        palavras = []
    sinc = bruto.get('sinc') if isinstance(bruto, dict) and isinstance(bruto.get('sinc'), dict) else {}
    musicas = []
    for m in (bruto.get('raw') if isinstance(bruto, dict) and isinstance(bruto.get('raw'), list) else []):
        k = m.get('k') if isinstance(m, dict) else None
        if not isinstance(k, str) or not _K_VALIDO.fullmatch(k):
            logger.warning(f"[FERROEFE] música ignorada no musicas.json (k inválido): {str(m)[:80]}")
            continue
        # Uma entrada estranha (duração "3:05", texto no lugar de número) não pode derrubar a página inteira.
        try:
            duracao = int(float(m.get('d') or 0))
        except (TypeError, ValueError):
            logger.warning(f"[FERROEFE] duração inválida em {k}: {m.get('d')!r}")
            duracao = 0
        musicas.append({
            't': str(m.get('t', '')), 'r': str(m.get('r', '')), 'm': str(m.get('m', '')), 'f': str(m.get('f', '')),
            'k': k, 'd': duracao,
            'e': _ESTILO_RENOMEADO.get(m.get('e', ''), m.get('e', '')),
            # Versões que vão no ?v= das URLs (o navegador guarda áudio e letra por 30 dias): áudio = data do mp3
            # (o Bruno refaz a música → baixa a nova); letra = resumo do conteúdo dela (corrigir a letra no
            # musicas.json também chega a quem já ouviu).
            'ver': _mtime(PASTA / 'audio' / f'{k}.mp3'),
            'vl': _versao_letra(sinc.get(k)),
        })
    return {'musicas': musicas, 'por_k': {m['k']: m for m in musicas}, 'sinc': sinc, 'palavras': palavras}


def _versao_letra(linhas) -> str:
    texto = json.dumps(linhas or [], ensure_ascii=False, separators=(',', ':'))
    return hashlib.md5(texto.encode('utf-8')).hexdigest()[:8]


def _dados() -> dict:
    return _carregar(_mtime(PASTA / 'musicas.json'), _mtime(PASTA / 'palavras.json'), int(time.time() // 60))


def musicas() -> list[dict]:
    """As músicas, sem as letras (a letra de cada uma é buscada quando ela toca)."""
    return _dados()['musicas']


def musica(k: str) -> dict | None:
    return _dados()['por_k'].get(k or '')


def letra(k: str) -> list:
    """[[segundo, linha], ...] da música, ou [] se não houver."""
    return _dados()['sinc'].get(k or '') or []


def palavras() -> list[dict]:
    return _dados()['palavras']


def amostras() -> list[dict]:
    return [m for k in AMOSTRAS if (m := musica(k))]
