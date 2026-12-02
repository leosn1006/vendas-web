"""Cota de envio do Gmail do admin@ (todos os e-mails do sistema saem por ele, e os endereços dos produtos — musica@,
tempero@... — são apelidos da mesma caixa, com a mesma cota).

Em dez/2026 os lembretes (~89% do envio) esgotavam a cota e o Gmail passava a recusar TUDO, inclusive a entrega de
quem pagou. A regra agora: venda primeiro, follow-up depois.
- Quando o Gmail recusa por limite (HTTP 429), `fluxos/_email_gmail.enviar` liga o sinal por 1 h; com ele ligado, os
  follow-ups por e-mail (lembretes da Contribuição, PIX não pago) não saem, e os lembretes da Música saem só por SMS.
  A entrega continua tentando (tasks.enviar_email_entrega e a varredura tasks.reenviar_entregas_pendentes).
- Os lembretes da Música por e-mail têm teto por dia (passou dele, só SMS) e por rodada (musica/config.py).
Redis fora do ar: nada é bloqueado (os follow-ups seguem como antes).
"""
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

CHAVE_ESTOURADA = 'email:cota_estourada'


def _redis():
    from redis_cliente import cliente
    return cliente()


def _hoje() -> str:
    """O dia no horário de Brasília (o servidor de produção roda em UTC: a virada seria às 21h, no meio da janela)."""
    return datetime.now(ZoneInfo('America/Sao_Paulo')).date().isoformat()


def e_limite_do_gmail(erro) -> bool:
    """O erro é a recusa do Gmail por limite de envio (HttpError 429 / rateLimitExceeded)?"""
    status = getattr(getattr(erro, 'resp', None), 'status', None)
    texto = str(erro).lower()
    limite = ('ratelimitexceeded' in texto or 'user-rate limit exceeded' in texto or 'dailylimitexceeded' in texto
              or 'sending limit' in texto)
    return status == 429 or (status in (403, None) and limite)


def marcar_estourada(segundos: int = 3600) -> None:
    try:
        _redis().set(CHAVE_ESTOURADA, '1', ex=segundos)
        logger.warning(f'[COTA-EMAIL] Gmail recusou por limite: follow-ups parados por {segundos // 60} min')
    except Exception as e:
        logger.warning(f'[COTA-EMAIL] Redis indisponível ao marcar a cota estourada: {e}')


def estourada() -> bool:
    """A cota do Gmail estourou há menos de 1 h? (Follow-ups esperam; a entrega de quem pagou tem prioridade.)"""
    try:
        return bool(_redis().get(CHAVE_ESTOURADA))
    except Exception:
        return False


def cabe_no_dia(tipo: str, maximo: int) -> bool:
    """Ainda cabe mais um envio de `tipo` hoje (dia de Brasília)? Teto 0 = desligado. Redis fora: cabe.
    Só confere; quem envia chama `contar` depois que o e-mail saiu."""
    if maximo <= 0:
        return False
    try:
        return int(_redis().get(f'email:enviados:{tipo}:{_hoje()}') or 0) < maximo
    except Exception:
        return True


def contar(tipo: str) -> None:
    """Mais um envio de `tipo` hoje (depois de o e-mail sair)."""
    try:
        r = _redis()
        chave = f'email:enviados:{tipo}:{_hoje()}'
        r.set(chave, 0, ex=2 * 86400, nx=True)
        r.incr(chave)
    except Exception:
        pass


def travar(chave: str, segundos: int = 1800) -> bool:
    """Trava curta (ex.: a entrega de um pedido, entre a tentativa da tarefa e a varredura). Redis fora: segue."""
    try:
        return bool(_redis().set(f'trava:{chave}', '1', ex=segundos, nx=True))
    except Exception:
        return True


def destravar(chave: str) -> None:
    try:
        _redis().delete(f'trava:{chave}')
    except Exception:
        pass


def falhas(chave: str, somar: bool = False) -> int:
    """Quantas vezes algo (ex.: a entrega de um pedido) falhou por outro motivo que não a cota, nos últimos 3 dias."""
    try:
        r = _redis()
        if somar:
            r.set(f'falhas:{chave}', 0, ex=3 * 86400, nx=True)
            return int(r.incr(f'falhas:{chave}'))
        return int(r.get(f'falhas:{chave}') or 0)
    except Exception:
        return 0
