"""Saúde de cada gerador da Música (o disjuntor), no Redis — docs/MUSICA.md "Troca automática de gerador".

Por quê (dez/2026): o gerador caiu três vezes (Mureka 19/11, Suno 08/12, Mureka 22/12) e em todas alguém precisou
perceber e trocar à mão; em 22/12, ~74 clientes ficaram sem prévia numa manhã. A troca por música (casos_de_uso:
a nova tentativa vai para outro gerador) já salva a cliente; o disjuntor evita que TODA música nova comece pelo que
está fora (cada uma perderia de 15 s a 6 min, e créditos) e diz quando ele voltou.

Marcas (por gerador, `chave` = 'apiframe:mureka'...):
  musica_gerador:falhas:<g>         conjunto de músicas que falharam seguidas (o sucesso apaga)
  musica_gerador:ultima_falha:<g>   hora da falha mais recente
  musica_gerador:aberto_desde:<g>   hora em que ele saiu da frente (o sucesso apaga)
  musica_gerador:sonda:<g>          a música que está testando se ele voltou (uma por vez)
  musica_gerador:ultima_troca:<g>   / :voltou_em:<g>  para o admin (ficam 30 dias)

Regras:
  abre       DISJUNTOR_FALHAS falhas de músicas DIFERENTES, sem sucesso no meio (uma letra que o modelo recusa sempre
             não tira o gerador do ar para todo mundo)
  aberto     as músicas novas começam pela reserva
  meio aberto  DISJUNTOR_MINUTOS depois da última falha, a próxima música testa o gerador (só uma por vez; se ela falhar,
             a nova tentativa dela vai para a reserva e o disjuntor fica aberto mais DISJUNTOR_MINUTOS)
  fecha      no 1º sucesso dele

Redis fora do ar: todo gerador conta como disponível (vale a ordem do .env e a troca por música) — nunca deixamos de
gerar por causa do Redis.
"""
import logging
import time
from datetime import datetime

logger = logging.getLogger(__name__)

_TTL_S = 24 * 3600            # as marcas do estado somem sozinhas
_TTL_HISTORICO_S = 30 * 24 * 3600
_SONDA_S = 7 * 60             # > MINUTOS_PARA_TRAVA: a sonda que travou libera sozinha


class SaudeGerador:
    def __init__(self, falhas_para_abrir: int = 3, minutos_aberto: int = 15, cliente=None):
        self.falhas_para_abrir, self.minutos_aberto, self._cliente = falhas_para_abrir, minutos_aberto, cliente

    def _r(self):
        if self._cliente is None:
            from redis_cliente import cliente
            return cliente()
        return self._cliente

    @staticmethod
    def _k(nome, chave):
        return f'musica_gerador:{nome}:{chave}'

    def disponivel(self, chave: str) -> bool:
        """Pode começar uma música neste gerador? Fechado: sim. Aberto: não, até DISJUNTOR_MINUTOS depois da última
        falha; aí sim, para UMA música por vez (a sonda)."""
        try:
            r = self._r()
            aberto = r.get(self._k('aberto_desde', chave))
            if aberto is None:
                return True
            ultima = float(r.get(self._k('ultima_falha', chave)) or aberto)
            if time.time() - ultima < self.minutos_aberto * 60:
                return False
            return bool(r.set(self._k('sonda', chave), '1', nx=True, ex=_SONDA_S))
        except Exception as e:
            logger.warning(f'[MUSICA-GERADOR] Redis indisponível ao ler {chave}: {e}')
            return True

    def falhou(self, chave: str, musica_id) -> None:
        try:
            r, agora = self._r(), time.time()
            r.set(self._k('ultima_falha', chave), agora, ex=_TTL_S)
            r.sadd(self._k('falhas', chave), str(musica_id))
            r.expire(self._k('falhas', chave), _TTL_S)
            r.delete(self._k('sonda', chave))
            if (r.scard(self._k('falhas', chave)) >= self.falhas_para_abrir
                    and r.set(self._k('aberto_desde', chave), agora, nx=True, ex=_TTL_S)):
                r.set(self._k('ultima_troca', chave), agora, ex=_TTL_HISTORICO_S)
                logger.warning(f'[MUSICA-GERADOR] {chave} fora: {self.falhas_para_abrir} músicas seguidas falharam; '
                               f'as novas começam pela reserva (teste de volta em {self.minutos_aberto} min)')
            else:   # já aberto (a sonda falhou): renova, senão uma queda de mais de 24 h fecharia sozinha
                r.expire(self._k('aberto_desde', chave), _TTL_S)
        except Exception as e:
            logger.warning(f'[MUSICA-GERADOR] Redis indisponível ao gravar a falha de {chave}: {e}')

    def liberar_sonda(self, chave: str) -> None:
        """A música que pegou a vez de testar não chegou a criar o job neste gerador (recusa que não é queda, ex.:
        letra longa para o Mureka): a próxima testa, sem esperar os 7 min da trava."""
        try:
            self._r().delete(self._k('sonda', chave))
        except Exception as e:
            logger.warning(f'[MUSICA-GERADOR] Redis indisponível ao liberar a sonda de {chave}: {e}')

    def deu_certo(self, chave: str) -> None:
        try:
            r = self._r()
            aberto = r.get(self._k('aberto_desde', chave))
            for nome in ('falhas', 'aberto_desde', 'sonda'):
                r.delete(self._k(nome, chave))
            if aberto is not None:
                r.set(self._k('voltou_em', chave), time.time(), ex=_TTL_HISTORICO_S)
                minutos = (time.time() - float(aberto)) / 60
                logger.warning(f'[MUSICA-GERADOR] {chave} voltou (ficou fora {minutos:.0f} min)')
        except Exception as e:
            logger.warning(f'[MUSICA-GERADOR] Redis indisponível ao gravar o sucesso de {chave}: {e}')

    def estado(self, chave: str) -> dict:
        """Para o admin: {'aberto_desde', 'ultima_troca', 'voltou_em'} (datetime ou None) e 'falhas_seguidas'."""
        def hora(nome):
            valor = r.get(self._k(nome, chave))
            return datetime.fromtimestamp(float(valor)) if valor is not None else None
        try:
            r = self._r()
            return {'aberto_desde': hora('aberto_desde'), 'ultima_troca': hora('ultima_troca'),
                    'voltou_em': hora('voltou_em'), 'falhas_seguidas': int(r.scard(self._k('falhas', chave)) or 0)}
        except Exception as e:
            logger.warning(f'[MUSICA-GERADOR] Redis indisponível ao ler o estado de {chave}: {e}')
            return {'aberto_desde': None, 'ultima_troca': None, 'voltou_em': None, 'falhas_seguidas': 0}
