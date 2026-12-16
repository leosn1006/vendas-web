"""Novelas (Novela de Bolso): capítulos grátis → compra no checkout v2 → o resto liberado no mesmo player.
Operação e decisões: docs/NOVELAS.md.

  dados.py       consultas (novelas, novela_capitulos, novela_eventos; pedido 1012)
  regras.py      o que libera cada capítulo e o que vale como evento (sem banco)
  rotas.py       páginas, vídeos (X-Accel-Redirect para o nginx) e a API do player
  integracao.py  o que o checkout, a Estante e o e-mail de entrega usam daqui
  publicar.py    sobe uma novela: compacta os mp4, converte as legendas e grava os capítulos
"""
import logging


def registrar(flask_app):
    """Um problema no módulo deixa só as novelas fora do ar, nunca o resto do site."""
    try:
        from novelas.rotas import bp
        flask_app.register_blueprint(bp)
    except Exception as e:
        logging.getLogger(__name__).error(f'[NOVELA] Módulo NÃO carregado (fora do ar): {e}')
