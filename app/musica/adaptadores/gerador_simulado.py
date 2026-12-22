"""GeradorMusica de mentira, para o dev e os testes: não gasta crédito; fica 'pronta' alguns segundos depois
com duas faixas 'simulado' (o adaptador de áudio gera um tom de 2min30 no lugar do download).

Os testes da troca automática montam dois (`modelo='a'`, `modelo='b'`) e ligam `falhar` (o job termina em FAILED,
como na queda do Mureka de 22/12/2026) ou `recusar` (a criação já recusa, como um 5xx)."""
import time

from musica.dominio.modelos import (GERACAO_ANDAMENTO, GERACAO_FALHOU, GERACAO_PRONTA, Faixa, PedidoGeracao,
                                    ResultadoGeracao)

URL_SIMULADA = 'simulado'


class GeradorSimulado:
    nome = 'simulado'

    def __init__(self, segundos_ate_pronta: float = 6, modelo: str | None = None, creditos: int = 0):
        self.segundos, self.modelo, self.creditos = segundos_ate_pronta, modelo, creditos
        self.falhar = False      # o job termina em FAILED ("Generation failed")
        self.recusar = None      # None ou um ErroGerador: a criação recusa com ele
        self.pedidos = []        # o que foi pedido (os testes conferem o corpo de cada modelo)

    def criar(self, pedido: PedidoGeracao, webhook_url: str | None) -> str:
        if self.recusar:
            raise self.recusar
        self.pedidos.append(pedido)
        return f'simulado-{self.modelo or "x"}-{int(time.time() * 1000)}'   # milissegundos (sem arredondar)

    def consultar(self, job_id: str) -> ResultadoGeracao:
        if self.falhar:
            return ResultadoGeracao(GERACAO_FALHOU, erro='Generation failed — please retry or contact support')
        criado = int(job_id.rsplit('-', 1)[1]) / 1000
        if time.time() - criado < self.segundos:
            return ResultadoGeracao(GERACAO_ANDAMENTO)
        return ResultadoGeracao(GERACAO_PRONTA, [Faixa(URL_SIMULADA, 150.0), Faixa(URL_SIMULADA, 150.0)])

    def webhook_valido(self, corpo: bytes, cabecalhos: dict) -> str | None:
        return None

