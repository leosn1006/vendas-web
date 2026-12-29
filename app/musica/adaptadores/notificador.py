"""Notificador: e-mail pelo Gmail do sistema (fluxos/_email_gmail), WhatsApp pelo número só de avisos da Música
(API oficial da Meta, templates aprovados) e alerta para a equipe.

Fora de produção o e-mail vai só para o log, como nos apps (o dev tem banco isolado, mas o envio pelo Gmail é real) —
menos para os endereços de MUSICA_EMAIL_DEV_PERMITIDOS, que recebem de verdade (a cópia para endereço fora da lista é
retirada). O WhatsApp só envia com MUSICA_WHATSAPP_ATIVO=1; no dev, mesmo ligado, o endereço da Meta é o
endereço morto do config.py (regra do projeto) e o envio falha.
"""
import html
import logging
import os

import config
from musica.portas import EmailNaoSaiu, ErroPassageiro

logger = logging.getLogger(__name__)

# Templates aprovados na conta "Canção de Presente" (WABA 1060756910314417), conferidos na Meta em 22/10/2026 e os
# com vídeo em 27/12/2026. Parâmetros posicionais ({{1}}, {{2}}...) na ordem da lista `variaveis`; idioma pt_BR;
# rodapé fixo. `video` = arquivo de VIDEOS_WHATSAPP que vai no cabeçalho de todo envio; `botao_url` = o botão de link
# "Ouvir minha música" (https://lsnlivros.com.br/musica/compra/{{1}}: o envio passa só o guid da compra).
# Os _oferta e _clipe sem v2 (R$ 14,90) continuam aprovados na Meta, mas não se usam mais.
MODELOS_WHATSAPP = {
    'musica_pronta': {'categoria': 'UTILITY', 'parametros': 3},       # quem comprou, para quem, link
    'musica_pronta_oferta_v2': {'categoria': 'MARKETING', 'parametros': 2,   # quem comprou, para quem
                                'video': 'whatsapp-oferta-clipe.mp4', 'botao_url': True},
    'musica_pronta_clipe_v2': {'categoria': 'UTILITY', 'parametros': 2,      # quem comprou, para quem
                               'video': 'whatsapp-com-clipe.mp4', 'botao_url': True},
    'clipe_liberado': {'categoria': 'UTILITY', 'parametros': 1,       # quem comprou (o clipe comprado depois)
                       'botao_url': True},
    'presente_surpresa': {'categoria': 'MARKETING', 'parametros': 2,  # quem ganha, quem mandou
                          'botao': 'Ouvir minha música'},             # resposta rápida (payload = token da música)
    'entrega_feita': {'categoria': 'MARKETING', 'parametros': 2},     # quem comprou, quem ganhou
}
# Os vídeos ficam em static/musica/ (nginx, location /static/). No domínio do botão: o mesmo endereço da compra.
VIDEOS_WHATSAPP = 'https://lsnlivros.com.br/static/musica/'



def marca_lembrete(canal: str, etapa: str) -> str:
    """'sms' + 'previa 1' -> 'sms-previa-1' (links_curtos.marca)."""
    return f"{canal}-{etapa.replace(' ', '-')}"


def _liberado_no_dev(endereco) -> bool:
    """No dev, só os endereços de MUSICA_EMAIL_DEV_PERMITIDOS recebem ("leo@gmail.com" libera "leo+x@gmail.com")."""
    from musica import config as cfg
    e = (endereco or '').strip().lower()
    if '@' not in e:
        return False
    usuario, dominio = e.split('@', 1)
    return e in cfg.EMAIL_DEV_PERMITIDOS or f"{usuario.split('+', 1)[0]}@{dominio}" in cfg.EMAIL_DEV_PERMITIDOS

class Notificador:
    def __init__(self, repositorio, whatsapp_ativo: bool = False):
        self.repositorio, self.whatsapp_ativo = repositorio, whatsapp_ativo

    def email(self, produto_id, destino, assunto, html_corpo, cc=None):
        if not config.EH_PRODUCAO:
            if not _liberado_no_dev(destino):
                logger.info(f'[MUSICA][DEV] E-mail NÃO enviado para {destino} (cc {cc}): {assunto}')
                return 'dev-sem-envio'   # "enviado" no dev: a manutenção não o reenvia como envio interrompido
            if cc and not _liberado_no_dev(cc):
                logger.info(f'[MUSICA][DEV] Cópia para {cc} retirada (fora de MUSICA_EMAIL_DEV_PERMITIDOS)')
                cc = None
            logger.info(f'[MUSICA][DEV] E-mail liberado (MUSICA_EMAIL_DEV_PERMITIDOS) para {destino}: {assunto}')
        try:   # tudo antes do Gmail: se falhar aqui, é certo que o e-mail não saiu (o lembrete apaga o link curto)
            from fluxos._email_gmail import enviar, wrapper_html
            produto = self.repositorio.remetente_do_produto(produto_id)
            from musica.idiomas import cfg, texto
            idioma = produto.get('idioma')   # o produto de cada idioma escreve no idioma dele (rodapé e marca padrão)
            nome = produto.get('email_nome_remetente') or produto.get('nome') or texto(idioma, 'geral.marca_padrao')
            remetente = produto.get('email_remetente') or os.getenv('EMAIL_FROM', '')
            cor = produto.get('email_cor_primaria') or '#E11D48'
            pagina = wrapper_html(titulo_header=html.escape(nome), corpo_interno_html=html_corpo, nome_remetente=nome,
                                  cor_primaria=cor, cor_secundaria=produto.get('email_cor_secundaria') or cor,
                                  rodape=texto(idioma, 'email.rodape', marca=html.escape(nome)),
                                  lang=cfg(idioma)['html_lang'])
        except Exception as erro:
            raise EmailNaoSaiu(f'{type(erro).__name__}: {erro}') from erro
        resultado = enviar(destinatario=destino, remetente=remetente, nome_remetente=nome, subject=assunto, html=pagina,
                           cc=cc) or {}
        return resultado.get('threadId')

    def _numero(self, produto_id=None):
        """O número de avisos do produto da música (pausado ou não); sem produto, o da Música à venda."""
        if not produto_id:
            produto_id = (self.repositorio.produto_musica() or {}).get('id')
        numero = self.repositorio.numero_avisos(produto_id) if produto_id else None
        if not numero:
            raise RuntimeError('Produto Música sem número só de avisos cadastrado (telefones_produto, responde_mensagens = 0)')
        return numero

    def whatsapp(self, telefone, modelo, variaveis, payload_botao=None, produto_id=None, botao_url=None):
        """Template aprovado; devolve o wamid. None = WhatsApp da Música desligado (MUSICA_WHATSAPP_ATIVO)."""
        if not self.whatsapp_ativo:
            logger.info(f'[MUSICA] WhatsApp desligado: {modelo} para ...{str(telefone)[-4:]} não enviado')
            return None
        info = MODELOS_WHATSAPP[modelo]
        if len(variaveis) != info['parametros']:
            raise ValueError(f'{modelo} pede {info["parametros"]} parâmetros, vieram {len(variaveis)}')
        if info.get('botao_url') and not botao_url:
            raise ValueError(f'{modelo} pede o final do endereço do botão (botao_url)')
        from whatsapp import ErroTransienteWhatsApp, enviar_template
        # A Meta recusa parâmetro vazio ou com quebra de linha: garante texto curto de uma linha.
        parametros = [(' '.join(str(v or '-').split()) or '-')[:300] for v in variaveis]
        try:
            return enviar_template(self._numero(produto_id), telefone, modelo, parametros,
                                   payload_botao=payload_botao if info.get('botao') else None,
                                   video_link=f"{VIDEOS_WHATSAPP}{info['video']}" if info.get('video') else None,
                                   botao_url=botao_url if info.get('botao_url') else None)
        except ErroTransienteWhatsApp as e:
            raise ErroPassageiro(str(e)) from e

    def cota_livre(self):
        import cota_email
        return not cota_email.estourada()

    def lembrete_cabe_no_dia(self, maximo):
        import cota_email
        return cota_email.cabe_no_dia('musica_lembrete', maximo)

    def contar_lembrete(self):
        import cota_email
        cota_email.contar('musica_lembrete')

    def whatsapp_texto(self, telefone, texto, produto_id=None):
        """Texto livre pelo número de avisos (vale dentro da janela de 24 h que a pessoa abriu ao tocar no botão)."""
        if not self.whatsapp_ativo:
            logger.info(f'[MUSICA] WhatsApp desligado: texto para ...{str(telefone)[-4:]} não enviado')
            return None
        from whatsapp import enviar_mensagem
        return enviar_mensagem({'phone_number_id': self._numero(produto_id), 'contact_phone': telefone}, texto)

    def sms(self, produto_id, telefone, montar_texto, url_destino, dominio_base, etapa, musica_id):
        """SMS pelo módulo do sistema (Comtele; trava do dev e registro em sms_envios ficam lá — docs/SMS.md)."""
        from musica import config as cfg
        from sms import servico
        # O intervalo mínimo dos e-mails (2 h) vale também por CELULAR: duas músicas com e-mails diferentes e o mesmo
        # número não somam SMS.
        return servico.enviar(produto_id, telefone, montar_texto, url_destino, dominio_base, 'musica_lembrete',
                              etapa=etapa, ref_tipo='musica', ref_id=musica_id,
                              minimo_minutos=cfg.LEMBRETES_INTERVALO_EMAIL, marca=marca_lembrete('sms', etapa))

    def link_lembrete(self, url_destino, dominio_base, etapa, musica_id):
        """Link curto do botão do lembrete por e-mail, marcado (docs/MUSICA.md "De onde veio a compra")."""
        import links_curtos
        links_curtos.endereco(dominio_base, 'teste')   # sem domínio levanta antes de gravar (o link não abriria)
        link = links_curtos.criar(url_destino, 'musica_lembrete', 'musica', musica_id,
                                  marca=marca_lembrete('email', etapa))
        return {'id': link['id'], 'endereco': links_curtos.endereco(dominio_base, link['codigo'])}

    def link_recompra(self, url_destino, dominio_base, origem, musica_id):
        """Link curto do P.S. "faça outra música" de um e-mail que já sai (docs/MUSICA.md "Recompra e indicação"),
        marcado `recompra-<origem>`: fora dos lembretes (links_de_lembrete só lê email-% e SMS)."""
        import links_curtos
        from musica.dominio.regras import MARCA_RECOMPRA
        links_curtos.endereco(dominio_base, 'teste')   # sem domínio levanta antes de gravar (o link não abriria)
        link = links_curtos.criar(url_destino, 'musica_recompra', 'musica', musica_id, marca=MARCA_RECOMPRA + origem)
        return {'id': link['id'], 'endereco': links_curtos.endereco(dominio_base, link['codigo'])}

    def link_video(self, url_destino, dominio_base, marca, musica_id):
        """Link curto do vídeo explicativo num e-mail (docs/MUSICA.md "Vídeo explicativo do clipe"): a marca começa
        por `video-`, fora dos lembretes (email-%) e da recompra (recompra-%).
        Um link por música e marca: o reenvio do e-mail de entrega (ou outra resposta do atendimento) reaproveita o
        que já existe — a conta é de músicas que receberam × clicaram, sem inflar com reenvios."""
        import links_curtos
        from database import db
        links_curtos.endereco(dominio_base, 'teste')   # sem domínio levanta antes de gravar (o link não abriria)
        link = db.execute_query("SELECT id, codigo FROM links_curtos WHERE ref_tipo = 'musica' AND ref_id = %s "
                                "AND marca = %s AND url_destino = %s ORDER BY id DESC LIMIT 1",
                                (musica_id, marca, url_destino), fetch_one=True)
        if not link:
            link = links_curtos.criar(url_destino, 'musica_video', 'musica', musica_id, marca=marca)
        return {'id': link['id'], 'endereco': links_curtos.endereco(dominio_base, link['codigo'])}

    def apagar_link(self, link_id):
        import links_curtos
        links_curtos.apagar(link_id)

    def equipe(self, mensagem):
        logger.error(f'[MUSICA][ALERTA] {mensagem}')
        try:
            from whatsapp import notificar_admin_erro_sistema
            notificar_admin_erro_sistema(f'MUSICA | {mensagem}'[:300], log='log_worker')
        except Exception as e:
            logger.error(f'[MUSICA] Falha ao avisar a equipe: {e}')
