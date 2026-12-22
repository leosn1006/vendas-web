"""Saúde da API Pix do BB, por conta (tenant: lsn-livros, lbe-livros), guardada no Redis.

Por quê (dez/2026): na pane de 20/12 o BB recusou as consultas (403) por duas horas. A tela do Pix seguiu girando, a
reserva não confirmou ninguém e o lembrete do checkout ("falta só o pagamento") foi para quem já tinha pago. Três
contestaram o Pix no banco. Erro do BB e "ainda não pagou" voltavam iguais (None): o sistema não sabia que o BB caiu.

Marcas (todas por tenant):
  bb_pix:erro_desde:<t>      hora da 1ª falha; só é gravada se não existe e é APAGADA no 1º sucesso de consulta
  bb_pix:ultimo_erro_em:<t>  hora da falha mais recente (sempre regravada)
  bb_pix:rodada_ok_em:<t>    hora da última reserva completa (24 h) sem nenhuma falha do BB

Usos:
  bb_lento              tela do Pix e página da música: aviso "o banco está demorando" (falha sem sucesso há > 1 min)
  esperar_para_consultar a tela não pergunta ao BB por 1 min depois de uma falha (não pendura os workers numa pane)
  pode_avisar_cobranca  lembretes de pagamento só depois que o BB voltou E uma reserva completa rodou sem erro
  reservar_consulta     cada pedido pergunta ao BB no máximo a cada 20 s, mesmo com várias abas abertas

Redis fora do ar: tudo volta ao comportamento de antes (consulta sempre, sem aviso, lembretes normais) — nunca
deixamos de confirmar um pagamento nem de cobrar por causa do Redis.
"""
import logging
import time

logger = logging.getLogger(__name__)

ESPERA_DEPOIS_DO_ERRO_S = 60   # sem perguntar ao BB pela tela depois de uma falha
LENTO_DEPOIS_DE_S = 60         # falha sem nenhum sucesso por mais que isso = "banco lento"
INTERVALO_POR_PEDIDO_S = 20    # uma pergunta ao BB por pedido a cada N s
SONDA_A_CADA_S = 30            # com o BB em falha, uma tela por conta testa o BB a cada N s
_TTL_S = 24 * 3600             # as marcas somem sozinhas se ninguém mais consultar o BB

# Status do BB que contam como "o BB está com problema" (não um erro nosso, como um parâmetro inválido = 400).
STATUS_DE_FALHA = (401, 403, 429)


def _r():
    from redis_cliente import cliente
    return cliente()


def _chave(nome: str, tenant: str) -> str:
    return f'bb_pix:{nome}:{tenant}'


def _hora(nome: str, tenant: str):
    try:
        valor = _r().get(_chave(nome, tenant))
        return float(valor) if valor is not None else None
    except Exception as e:
        logger.warning(f'[BB-SAUDE] Redis indisponível ao ler {nome}/{tenant}: {e}')
        return None


def eh_falha(status: int) -> bool:
    return status >= 500 or status in STATUS_DE_FALHA


def registrar_erro(tenant: str, motivo: str = '') -> None:
    try:
        r, agora = _r(), time.time()
        if r.set(_chave('erro_desde', tenant), agora, nx=True, ex=_TTL_S):
            logger.warning(f'[BB-SAUDE][{tenant}] ⚠️ BB começou a falhar ({motivo})')
        r.set(_chave('ultimo_erro_em', tenant), agora, ex=_TTL_S)
    except Exception as e:
        logger.warning(f'[BB-SAUDE] Redis indisponível ao registrar erro do BB ({tenant}): {e}')


def registrar_sucesso(tenant: str) -> None:
    """O BB respondeu uma consulta de Pix (achando ou não): apaga o início do erro."""
    try:
        if _r().delete(_chave('erro_desde', tenant)):
            logger.info(f'[BB-SAUDE][{tenant}] ✅ BB voltou a responder')
    except Exception as e:
        logger.warning(f'[BB-SAUDE] Redis indisponível ao registrar sucesso do BB ({tenant}): {e}')


def registrar_rodada_ok(tenant: str) -> None:
    """Reserva completa (todos os pendentes das 24 h) terminou sem nenhuma falha do BB."""
    try:
        _r().set(_chave('rodada_ok_em', tenant), time.time(), ex=_TTL_S)
    except Exception as e:
        logger.warning(f'[BB-SAUDE] Redis indisponível ao registrar rodada ok ({tenant}): {e}')


def bb_lento(tenant: str) -> bool:
    desde = _hora('erro_desde', tenant)
    return desde is not None and time.time() - desde > LENTO_DEPOIS_DE_S


def esperar_para_consultar(tenant: str) -> bool:
    ultimo = _hora('ultimo_erro_em', tenant)
    return ultimo is not None and time.time() - ultimo < ESPERA_DEPOIS_DO_ERRO_S


def pode_avisar_cobranca(tenant: str) -> bool:
    """True se nunca falhou (nas últimas 24 h) ou se, depois da última falha, uma reserva completa rodou sem erro —
    aí quem pagou durante a pane já foi confirmado e só recebe cobrança quem de fato não pagou."""
    ultimo = _hora('ultimo_erro_em', tenant)
    if ultimo is None:
        return True
    if _hora('erro_desde', tenant) is not None:
        # O BB ainda não respondeu nenhuma consulta desde a falha: uma reserva sem nada para perguntar (sem pendentes)
        # não prova que ele voltou. O 1º sucesso (tela, reserva ou a varredura de hora em hora) apaga a marca.
        return False
    rodada = _hora('rodada_ok_em', tenant)
    return rodada is not None and rodada > ultimo


def falhou_desde(tenant: str, instante: float) -> bool:
    """Houve falha do BB nesta conta a partir de `instante` (time.time())? Para a reserva saber se a consulta que
    acabou de fazer falhou — consultar_pix_por_txid devolve None tanto para "não pagou" quanto para erro."""
    ultimo = _hora('ultimo_erro_em', tenant)
    return ultimo is not None and ultimo >= instante


def pode_sondar(tenant: str) -> bool:
    """Com o BB em falha (erro_desde), passada a pausa de 1 min, só UMA tela por conta testa o BB a cada 30 s — sem
    isso, todas as telas abertas perguntariam juntas no fim da pausa e penduraríamos os workers do mesmo jeito. As
    outras só leem o nosso banco. BB sem falha: True."""
    if _hora('erro_desde', tenant) is None:
        return True
    try:
        return bool(_r().set(_chave('sondando', tenant), 1, nx=True, ex=SONDA_A_CADA_S))
    except Exception as e:
        logger.warning(f'[BB-SAUDE] Redis indisponível ao reservar a sonda ({tenant}): {e}')
        return True


def reservar_consulta(pedido_id) -> bool:
    """True = pode perguntar ao BB por este pedido agora (e marca a pergunta pelos próximos 20 s)."""
    try:
        return bool(_r().set(f'bb_pix:consulta:{pedido_id}', 1, nx=True, ex=INTERVALO_POR_PEDIDO_S))
    except Exception as e:
        logger.warning(f'[BB-SAUDE] Redis indisponível ao reservar consulta do pedido #{pedido_id}: {e}')
        return True
