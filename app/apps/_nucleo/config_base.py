"""Configuração de um app (um arquivo config.py por app, ex.: apps/fatia/config.py).

Aqui fica só o que é do app em si (nome, cores, suporte). O que se VENDE (preço, dias, bônus,
renovação) são os planos dos produtos, cadastrados no admin ("Planos e entregáveis") — ver docs/PLANOS.md.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class AppConfig:
    slug: str                       # parte da URL: /app/<slug>/ (e prefixo das tabelas app_<slug>_)
    nome: str                       # 'App Fatias'
    nome_curto: str                 # nome embaixo do ícone na tela inicial
    descricao: str
    # Domínio oficial (sem https://). O ícone instalado e o cookie de sessão ficam presos ao
    # domínio, então todo link para o app (Estante, e-mail, checkout) usa este. Vazio = o mesmo
    # domínio de quem chamou (útil no dev).
    dominio: str
    email_suporte: str
    # Remetente dos e-mails do app (código de login, avisos). Precisa estar em "Enviar e-mail
    # como" do Gmail do admin@ (ver CLAUDE.md), senão o Gmail troca pelo admin@.
    email_remetente: str
    nome_remetente: str
    cor_tema: str                   # barra do navegador / splash do PWA
    cor_fundo: str
    cor_botao_email: str            # botão dos e-mails
    # False = piloto: o app só é oferecido no endereço de piloto da landing (ex.: /fatia-e-piloto);
    # a landing dos anúncios e o cross-sell da Estante não o mostram. Quem comprou usa normalmente.
    publico: bool = False
    # Ícones do PWA, relativos a /static/ (192 e 512 px).
    icone_192: str = ''
    icone_512: str = ''
    # Aparelhos conectados ao mesmo tempo (None = sem limite, como o Fatia). Cada entrada nova derruba as
    # sessões mais antigas da cliente além deste número; para voltar, a derrubada pede o código, que vai para
    # o e-mail de quem comprou — o acesso não circula num grupo. A sessão é da cliente, não do app (o cookie
    # vale para /app/): o limite aplicado é o menor entre os apps de que ela tem licença, entre por onde entrar.
    max_sessoes: int | None = None
    # Frase do e-mail de aviso de vencimento (7 dias e 1 dia antes), depois de "seu acesso vence em...".
    # O botão do aviso leva para <prefixo>/acesso: todo app precisa dessa rota.
    texto_renovacao: str = ('Renovando, você continua com a trilha, as receitas, a calculadora e o controle das '
                            'suas vendas. Todo o seu progresso fica guardado.')

    @property
    def prefixo(self) -> str:
        return f'/app/{self.slug}'
