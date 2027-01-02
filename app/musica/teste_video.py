"""Teste A/B da página em vídeo (docs/MUSICA_VIDEO.md "Teste A/B", migration 129).

Quem chega do anúncio em /musica/ (só Brasil) é sorteado entre a landing de sempre ('atual') e a página em vídeo da
apresentadora ('video'). A variante fica no rascunho da visita (pedidos.variante_landing) e no cookie, e nunca troca.

Ordem (a primeira que decide vale):
  1. teste desligado (percentual 0)    → atual (o botão de desligar vale até para quem tem cookie), salvo o QA:
  2. ?ab=video|atual (QA)              → a pedida, marcada '-forcado' (fora do resultado)
  3. cookie de QA ('-forcado')         → continua a mesma
  4. robô (AdsBot do Google etc.)      → sorteio, como gente, mas sem gravar nada (fora da conta). NUNCA "robô sempre
                                         na atual": mostrar ao revisor do Google Ads uma página diferente da que as
                                         pessoas veem é cloaking ("Circumventing systems"), suspensão da conta
  5. convite (recompra/indicação)      → atual, fora do teste (mesmo com cookie: quem já comprou não é visita de anúncio)
  6. variante já gravada no rascunho   → a mesma
  7. cookie do sorteio                 → a mesma (rascunho novo depois de 24 h, outro F5, voltou digitando o endereço)
  8. visita de anúncio                 → sorteio pelo percentual (Google: gclid/gbraid/wbraid; Meta: utm_source=meta
                                         + campanha, meta_clique.clique_meta — a Meta entrou em 01/2027)
  9. o resto (orgânico sem cookie)     → atual, fora do teste
"""
import random
from datetime import datetime

VARIANTES = ('atual', 'video')
# Quando cada canal entrou no sorteio, além do `teste_landing.inicio` (vale o mais recente): a Meta ficou fora por
# engano até o deploy de 01/01/2027 23h41 (horário de Brasília, como todos os containers). O custo do anúncio só
# entra em dia INTEIRO de teste do canal (database.busca_teste_landing).
CANAL_ENTROU_EM = {'meta': datetime(2027, 1, 1, 23, 41)}
# O começo do teste (31/12/2026 19h57) fica fixo aqui: o teste_landing.inicio é sobrescrito a cada religada, e o
# 1º dia voltaria a ter o custo do dia inteiro sobre as visitas da noite.
TESTE_COMECOU_EM = datetime(2026, 12, 31, 19, 57)
SUFIXO_QA = '-forcado'
COOKIE_DIAS = 30


def nome_cookie(produto_id: int) -> str:
    return f'musica_ab_{int(produto_id)}'


def _do_cookie(valor: str):
    """('video', False) | ('atual', True) ... ou (None, False) para cookie ausente ou estranho."""
    valor = valor or ''
    qa = valor.endswith(SUFIXO_QA)
    base = valor[:-len(SUFIXO_QA)] if qa else valor
    return (base, qa) if base in VARIANTES else (None, False)


def decidir(*, percentual: int, forcado: str | None, cookie: str | None, do_pedido: str | None,
            campanha: bool, convite: bool, robo: bool, sorteio=None) -> dict:
    """{'mostrar': 'atual'|'video', 'gravar': variante para o rascunho ou None, 'cookie': valor a gravar ou None}.
    `gravar` só é usado se o rascunho ainda não tem variante (exceto QA, que sempre grava: tira o pedido da conta)."""
    def sortear():
        return 'video' if (sorteio or random.random)() * 100 < percentual else 'atual'

    do_cookie, qa = _do_cookie(cookie)
    if (percentual or 0) <= 0 and forcado not in VARIANTES and not qa:
        return {'mostrar': 'atual', 'gravar': None, 'cookie': None}
    if forcado in VARIANTES:
        marca = forcado + SUFIXO_QA
        return {'mostrar': forcado, 'gravar': marca, 'cookie': marca}
    if do_cookie and qa:
        return {'mostrar': do_cookie, 'gravar': do_cookie + SUFIXO_QA, 'cookie': None}
    if robo:
        return {'mostrar': sortear(), 'gravar': None, 'cookie': None}
    if convite:
        return {'mostrar': 'atual', 'gravar': None, 'cookie': None}
    base_pedido, _ = _do_cookie(do_pedido)
    if base_pedido:
        return {'mostrar': base_pedido, 'gravar': None, 'cookie': None if do_cookie else do_pedido}
    if do_cookie:
        return {'mostrar': do_cookie, 'gravar': do_cookie, 'cookie': None}
    if campanha:
        variante = sortear()
        return {'mostrar': variante, 'gravar': variante, 'cookie': variante}
    return {'mostrar': 'atual', 'gravar': None, 'cookie': None}
