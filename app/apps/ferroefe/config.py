"""Configuração do Ferro e Fé (/app/ferroefe/): 100 músicas cristãs para treinar. Ver docs/FERROEFE.md.

O plano que vende o app (R$ 37, 365 dias) é cadastrado no admin, em "Planos e entregáveis" do produto, com o
app como item principal. As músicas, as letras e os versículos ficam em storage/ferroefe/ (fora do git).
"""
import os

from apps._nucleo.config_base import AppConfig

CONFIG = AppConfig(
    slug='ferroefe',
    nome='Ferro e Fé',
    nome_curto='Ferro e Fé',
    descricao='Treino pesado com a Palavra no fone',
    # Vazio = em produção o app, o e-mail e o checkout levam para o APP_BASE_URL (decisão de 30/12/2026:
    # qualquer domínio nosso serve, o principal é o lsnlivros.com.br).
    dominio=os.getenv('APP_FERROEFE_DOMINIO', '').strip(),
    email_suporte='admin@lsnlivros.com.br',
    email_remetente='admin@lsnlivros.com.br',
    nome_remetente='Ferro e Fé',
    cor_tema='#000000',
    cor_fundo='#000000',
    cor_botao_email='#3d74ff',
    # Piloto até o Leo e o Bruno homologarem: a Estante 2 não oferece o app no cross-sell e a landing
    # (/ferroefe) fica fora dos buscadores. A landing vende normalmente para quem tem o link.
    publico=False,
    icone_192='apps/ferroefe/icone-192.png',
    icone_512='apps/ferroefe/icone-512.png',
    # Celular + computador (decisão de 30/12/2026): a 3ª entrada derruba a mais antiga.
    max_sessoes=2,
    texto_renovacao='Renovando, você continua treinando com as 100 músicas, o treino montado e a letra no fone.',
)
