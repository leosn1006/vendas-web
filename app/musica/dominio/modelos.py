"""Os objetos que circulam entre os casos de uso e as portas (sem Flask, sem banco, sem provedor)."""
from dataclasses import dataclass, field

# Caminho de uma música antes do pagamento:
# escrevendo → letra_pronta → gerando → processando → previa_pronta
#     ↘ erro_letra                 ↘ erro (avisa a equipe; a cliente vê "estamos finalizando")
# O pagamento não muda o status: a música paga é a que tem liberada_em (pedido pago).
ESCREVENDO = 'escrevendo'
LETRA_PRONTA = 'letra_pronta'
ERRO_LETRA = 'erro_letra'
GERANDO = 'gerando'
PROCESSANDO = 'processando'
PREVIA_PRONTA = 'previa_pronta'
ERRO = 'erro'

# Resultado de uma geração (o mesmo formato vem de qualquer provedor).
GERACAO_ANDAMENTO = 'gerando'
GERACAO_PRONTA = 'pronto'
GERACAO_FALHOU = 'falhou'


@dataclass(frozen=True)
class PedidoGeracao:
    """O que o gerador recebe para compor a música."""
    titulo: str
    letra: str            # letra com as marcações de estrutura ([Verse], [Chorus]...)
    estilo: str           # gênero, clima e voz em texto
    genero_vocal: str     # 'f' | 'm'
    negativo: str         # o que evitar


@dataclass(frozen=True)
class Faixa:
    url: str              # onde baixar (do provedor; nunca vai para o navegador da cliente)
    duracao: float | None


@dataclass(frozen=True)
class ResultadoGeracao:
    status: str                              # GERACAO_ANDAMENTO | GERACAO_PRONTA | GERACAO_FALHOU
    faixas: list[Faixa] = field(default_factory=list)
    erro: str = ''
    travou: bool = False                     # FALHOU por passar de MINUTOS_PARA_TRAVA (o job pode terminar e cobrar)
    sem_audio: bool = False                  # FALHOU com o job concluído, mas sem áudio (o provedor cobrou)


@dataclass(frozen=True)
class Letra:
    titulo: str
    letra_exibicao: str
    letra_suno: str
    observacao: str = ''


class ErroGerador(Exception):
    """O gerador recusou ou não respondeu ao pedido de geração. Na troca automática (docs/MUSICA.md "Troca
    automática de gerador"), quem decide o que fazer depois:
    - `fora_do_ar`: o gerador está com problema (sem conexão, 5xx, 429). Conta para o disjuntor dele.
    - `da_conta`: o problema é da conta no provedor (sem crédito, 402). Não adianta tentar outro modelo do mesmo
      provedor (a conta é a mesma), só um gerador de outro provedor.
    - `talvez_criado`: a resposta não chegou a tempo, mas o pedido pode ter sido aceito (e cobrado). Não tenta outro
      gerador: seriam dois jobs pagos, um sem registro no ROI.
    Os três desligados (ex.: letra longa demais para o Mureka): tenta o próximo, sem contar falha."""

    def __init__(self, mensagem='', *, fora_do_ar=False, da_conta=False, talvez_criado=False):
        super().__init__(mensagem)
        self.fora_do_ar, self.da_conta, self.talvez_criado = fora_do_ar, da_conta, talvez_criado


class ErroLetra(Exception):
    """A IA não conseguiu escrever a letra (recusa, resposta inválida ou fora do ar)."""


class ErroVideo(Exception):
    """Não deu para montar o videoclipe."""


class ErroImagem(Exception):
    """O gerador de imagem do clipe animado não entregou (fora do ar, recusou o conteúdo, demorou demais)."""
