"""E-mail único para quem pagou, teve o Pix confirmado só pela reserva de 15 min e ficou sem saber se deu certo
(dez/2026: as 3 contestações de Pix da Música vieram desse grupo; nenhuma falou com a gente antes). Diz que a
confirmação demorou, que deu certo, e leva o link da área da compra (e o cartão com QR, se ela comprou).
Não cita contestação. Só Brasil (pt-BR): os pedidos de hoje são todos daqui; outro idioma é recusado.

Uso (no container app; sem --enviar só mostra o e-mail, não manda):
    docker compose exec app python -m musica.ferramentas.avisar_pix_demorado --pedidos 526027,537142,500530
    docker compose exec app python -m musica.ferramentas.avisar_pix_demorado --pedidos 526027,537142,500530 --enviar
"""
import argparse
import html
import re

from musica import links, mensagens
from musica.dominio import regras
from musica.dominio.recursos import QRCODE
from musica.fabrica import servicos


def montar(nome, para, link, tem_qr):
    nome_html, para_html = html.escape(nome or ''), html.escape(para)
    corpo = mensagens._p(f'Olá, {nome_html}! Tudo bem?' if nome else 'Olá! Tudo bem?')
    corpo += mensagens._p('Percebemos que, quando você pagou, a confirmação do seu Pix demorou alguns minutos para '
                          'aparecer, e talvez você tenha ficado sem saber se tinha dado certo. Pedimos desculpas por isso.')
    corpo += mensagens._p(f'<b>Deu certo, sim!</b> A sua música para {para_html} está pronta, com as duas versões, '
                          'para ouvir, baixar e enviar quando quiser:')
    corpo += mensagens._botao('🎵 Ouvir a minha música', link)
    if tem_qr:
        corpo += mensagens._p('Lá também está o seu <b>cartão com QR code</b>, para imprimir ou mandar junto com o '
                              'presente.')
    corpo += mensagens._p('Se tiver qualquer dificuldade, é só responder este e-mail que a gente ajuda.')
    corpo += mensagens._p('Com carinho,<br>Canção de Presente')
    return f'Sua música para {para} está pronta 🎵', corpo


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--pedidos', required=True, help='nºs dos pedidos, separados por vírgula')
    p.add_argument('--enviar', action='store_true', help='sem isto, só mostra')
    a = p.parse_args(argv)
    s = servicos()
    for pedido_id in [int(x) for x in a.pedidos.split(',') if x.strip()]:
        pedido = s.repositorio.pedido_pago(pedido_id)
        musica = s.repositorio.do_pedido(pedido_id)
        if not pedido or not musica or not musica.get('liberada_em'):
            print(f'#{pedido_id}: pulado (pedido não pago ou música não liberada)')
            continue
        if (musica.get('idioma') or 'pt-BR') != 'pt-BR':
            print(f'#{pedido_id}: pulado (idioma {musica.get("idioma")}: o texto deste aviso é só em português)')
            continue
        respostas = musica['respostas']
        nome = regras.primeiro_nome(pedido.get('contact_name'), respostas.get('de'))
        para = regras.para_quem(respostas, 'quem você ama')
        link = links.compra(pedido['guid'], pedido.get('dns_origem') or musica['dominio'], 'pt-BR')
        tem_qr = QRCODE in s.repositorio.recursos_do_pedido(pedido_id)
        email = pedido.get('email') or musica['email']
        assunto, corpo = montar(nome, para, link, tem_qr)
        print(f'#{pedido_id} → {email}  |  {assunto}  |  QR: {"sim" if tem_qr else "não"}')
        print('   ' + re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', corpo)).strip()[:600])
        if a.enviar:
            try:
                s.notificador.email(musica['produto_id'], email, assunto, corpo)
                print('   ✅ enviado')
            except Exception as erro:
                print(f'   ❌ não saiu: {erro.__class__.__name__}: {str(erro)[:100]}')
    if not a.enviar:
        print('\nSó mostrei. Para mandar, rode de novo com --enviar.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
