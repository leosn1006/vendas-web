"""Recupera quem pagou o videoclipe e não fez o vídeo (dez/2026: metade de quem pagou, 35 de 69 em 08–11/12). Rodar
DEPOIS do deploy do vídeo em cima na área da compra (migration 118), para elas caírem na página nova:
- com fotos guardadas (travou no meio do envio): monta o vídeo com elas; o aviso "ficou pronto" sai sozinho no fim, e
  na página ela pode trocar as fotos;
- sem fotos: um e-mail, uma vez só, "o videoclipe ainda está esperando você", com o link direto para o vídeo.
Quem entra: musicas.videos_para_recuperar (pago, e-mail da compra enviado, vídeo nunca começado, ainda não recuperada,
lembrete normal das fotos há mais de 1 h). Fotos mandadas há menos de 1 h: fica para outra rodada (fotos_recentes).
docs/MUSICA.md "Videoclipe".

Uso (no container app; sem --executar só lista, não monta nem manda nada):
    docker compose exec app python -m musica.ferramentas.recuperar_videos --desde 2026-12-08
    docker compose exec app python -m musica.ferramentas.recuperar_videos --desde 2026-12-08 --executar
"""
import argparse
from datetime import datetime

import celery_app  # noqa: F401 — a montagem do vídeo vai pelo Celery (sem isso: "Connection refused")
from musica import casos_de_uso
from musica.dominio import regras
from musica.fabrica import servicos


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--desde', required=True, help='compras liberadas a partir deste dia, ex.: 2026-12-08')
    p.add_argument('--so', default='', help='só estes ids (para testar com uma antes)')
    p.add_argument('--executar', action='store_true', help='sem isto, só lista')
    p.add_argument('--max-montagens', type=int, default=4,
                   help='montagens por rodada (padrão 4): a fila baixa faz 2 por vez; esperando mais de 20 min, a '
                        'manutenção acharia que travou')
    a = p.parse_args(argv)
    so = {int(x) for x in a.so.split(',') if x.strip()}

    s = servicos()
    desde = datetime.strptime(a.desde, '%Y-%m-%d')
    musicas = [m for m in s.repositorio.videos_para_recuperar(desde) if not so or m['id'] in so]
    print(f'{len(musicas)} compra(s) com o videoclipe sem vídeo desde {desde:%d/%m}:')
    contagem, montagens = {}, 0
    for m in musicas:
        try:
            executar = a.executar
            if executar and montagens >= a.max_montagens \
                    and casos_de_uso.recuperar_video(s, m['id']) == 'montar':
                executar = False   # fica para a próxima rodada (só lista, não monta nem manda)
            situacao = casos_de_uso.recuperar_video(s, m['id'], executar=executar)
            if situacao == 'montar' and a.executar:
                if executar:
                    montagens += 1
                else:
                    situacao = 'montar_depois'
        except Exception as erro:   # uma que deu erro não para as outras; a manutenção destrava a que ficou "fazendo"
            situacao = f'falhou ({erro.__class__.__name__}: {str(erro)[:80]})'
        contagem[situacao] = contagem.get(situacao, 0) + 1
        fotos = s.arquivos.quantas_fotos(m['token'])
        print(f"  #{m['id']}  liberada {m['liberada_em']:%d/%m %H:%M}  {m.get('idioma') or 'pt-BR':5}  "
              f"fotos: {fotos:2}  → {regras.para_quem(m['respostas'], '-')}: {situacao}")
    print(f'\nResumo: {contagem}  (montar = tinha fotos, o vídeo é feito com elas; email = "ainda está esperando você";'
          ' sem_cota = Gmail sem cota hoje, rode amanhã; fotos_recentes = mandou foto há menos de 1 h, rode depois;'
          ' sem_fotos = ela recomeçou a escolha agora mesmo, rode depois;'
          ' montar_depois = passou do --max-montagens, rode de novo daqui a ~15 min;'
          ' nao_saiu = o e-mail falhou, pode rodar de novo; falhou = erro, veja a linha e rode de novo)')
    if not a.executar:
        print('Só listei. Para montar e mandar, rode de novo com --executar.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
