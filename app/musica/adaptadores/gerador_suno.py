"""GeradorMusica direto numa conta própria do Suno (sem a Apiframe) — AINDA NÃO IMPLEMENTADO.

Para usar (como principal ou como mais uma reserva da troca automática — docs/MUSICA.md):
1. Implemente aqui os 3 métodos da porta portas.GeradorMusica (criar, consultar, webhook_valido),
   devolvendo os mesmos objetos de dominio/modelos.py (PedidoGeracao → job_id → ResultadoGeracao); nas quedas,
   ErroGerador(fora_do_ar=True) (conta para o disjuntor); sem crédito, ErroGerador(da_conta=True). Ponha `creditos`.
2. `suno` em MUSICA_GERADORES no .env (ex.: apiframe:mureka,apiframe:suno,suno). Nada mais no módulo muda.

Antes: confirmar se o Suno oferece acesso oficial por API para uso comercial (as "APIs do Suno" conhecidas
são de terceiros, como a Apiframe) e os direitos de uso das músicas geradas.
"""
from musica.dominio.modelos import ErroGerador, PedidoGeracao, ResultadoGeracao


class GeradorSuno:
    nome = 'suno'

    def __init__(self, **credenciais):
        self.credenciais = credenciais

    def criar(self, pedido: PedidoGeracao, webhook_url: str | None) -> str:
        raise ErroGerador('Gerador Suno direto ainda não implementado (tire `suno` do MUSICA_GERADORES)')

    def consultar(self, job_id: str) -> ResultadoGeracao:
        raise ErroGerador('Gerador Suno direto ainda não implementado')

    def webhook_valido(self, corpo: bytes, cabecalhos: dict) -> str | None:
        return None
