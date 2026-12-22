"""Recupera as músicas que ficaram em erro numa queda do gerador (ex.: Suno na Apiframe, 08/12/2026 21h04): gera de
novo (pelo gerador principal, com a troca automática para a reserva — docs/MUSICA.md "Troca automática de gerador")
e, quando a prévia fica pronta, manda o e-mail "ficou pronta, desculpe
a espera" (+ SMS com celular do Brasil), que leva à PRÉVIA — ela paga se amar, como todo mundo. O aviso conta como o
1º lembrete da prévia; o 2º sai no tempo normal. Quem entra: musicas.para_recuperar (uma por pessoa, sem compra nem
outra música pronta). docs/MUSICA.md "Recuperar músicas que não geraram".

Uso (no container app; sem --executar só lista, não gasta crédito nem manda nada — --sms também; --avisar manda na hora):
    docker compose exec app python -m musica.ferramentas.recuperar_erros --desde "2026-12-08 21:00" --fora 6280
    docker compose exec app python -m musica.ferramentas.recuperar_erros --desde "2026-12-08 21:00" --fora 6280 --executar

Gera de LOTE em LOTE (padrão 5) e para de começar novas depois de 3 falhas seguidas (o gerador ainda fora): quem não
gerou não recebe nada e pode entrar numa rodada seguinte. A que passar de 30 min gerando sai como SEM AVISO: quando
ficar pronta, `--avisar <ids>` manda só o e-mail. Aviso que saiu fora do horário do SMS (8h–22h): `--sms <ids>` manda
só o SMS depois, dentro do horário:
    docker compose exec app python -m musica.ferramentas.recuperar_erros --sms 6221,6227 [--executar]
"""
import argparse
import sys
import time
from datetime import datetime

import celery_app  # noqa: F401 — a agenda manda as consultas pelo Celery (sem isso: "Connection refused")
from musica import casos_de_uso
from musica.dominio import modelos as m_
from musica.dominio import regras
from musica.fabrica import servicos

ESPERA_SEGUNDOS = 10
LIMITE_MINUTOS = 30   # o próprio fluxo trava a geração em MINUTOS_PARA_TRAVA; isto é só a rede de segurança


def _linha(m):
    para = regras.para_quem(m['respostas'], '-')
    celular = 'sim' if regras.celular_br(m.get('whatsapp')) else 'não'
    return (f"#{m['id']}  {m['criado_em']:%d/%m %H:%M}  {m.get('idioma') or 'pt-BR':5}  celular: {celular:3}  "
            f"{m['email']}  → {para}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--desde', help='criadas a partir de (hora de Brasília), ex.: "2026-12-08 21:00"')
    p.add_argument('--fora', default='', help='ids que não entram, separados por vírgula (ex.: música de teste)')
    p.add_argument('--so', default='', help='só estes ids (para testar com uma música antes)')
    p.add_argument('--lote', type=int, default=5)
    p.add_argument('--executar', action='store_true', help='sem isto, só lista')
    p.add_argument('--avisar', default='', help='só manda o aviso destas (já com a prévia pronta), sem gerar')
    p.add_argument('--sms', default='', help='só o SMS da recuperação destas (o aviso saiu fora do horário do SMS)')
    a = p.parse_args(argv)
    fora = {int(x) for x in a.fora.split(',') if x.strip()}
    so = {int(x) for x in a.so.split(',') if x.strip()}

    s = servicos()
    if a.sms:
        resultado = casos_de_uso.sms_das_recuperadas(s, [int(x) for x in a.sms.split(',') if x.strip()],
                                                     enviar=a.executar)
        for musica_id, situacao in resultado.items():
            print(f'#{musica_id}: {situacao}')
        contagem = {}
        for situacao in resultado.values():
            contagem[situacao] = contagem.get(situacao, 0) + 1
        print(f'\nResumo: {contagem}  (fora = pagou, comprou outra, pediu para parar ou abriu o checkout; '
              f'sem_aviso = não recebeu o e-mail da recuperação; ja_saiu = este SMS já foi)')
        if not a.executar:
            print('Só listei. Para mandar os SMS "vai_sair", rode de novo com --executar.')
        return 0
    if not a.avisar and not a.desde:
        p.error('--desde é obrigatório (menos com --sms ou --avisar)')
    if a.avisar:
        for musica_id in [int(x) for x in a.avisar.split(',') if x.strip()]:
            print(f'#{musica_id}: {casos_de_uso.avisar_recuperada(s, musica_id)}')
        return 0
    desde = datetime.strptime(a.desde, '%Y-%m-%d %H:%M')
    musicas = [m for m in s.repositorio.para_recuperar(desde) if m['id'] not in fora and (not so or m['id'] in so)]
    ordem = ' → '.join(casos_de_uso.chave_gerador(g) + (' (fora agora)' if s.saude and s.saude.estado(
        casos_de_uso.chave_gerador(g))['aberto_desde'] else '') for g in (s.geradores or [s.gerador]))
    print(f'{len(musicas)} música(s) para recuperar (geradores: {ordem}):')
    for m in musicas:
        print('  ' + _linha(m))
    if not a.executar or not musicas:
        print('\nSó listei. Para gerar e avisar, rode de novo com --executar.')
        return 0

    pendentes, andando, falhas_seguidas = [m['id'] for m in musicas], {}, 0
    avisadas, falharam, sem_aviso, fora = [], [], [], []
    while pendentes or andando:
        while pendentes and len(andando) < a.lote and falhas_seguidas < 3:
            musica_id = pendentes.pop(0)
            try:
                situacao = casos_de_uso.regerar_recuperacao(s, musica_id)
            except Exception as erro:   # uma música com problema não derruba as outras
                situacao = 'recusou'
                print(f'#{musica_id}: erro ao gerar ({erro}) — confira o status dela no admin')
            if situacao == 'gerando':
                andando[musica_id] = time.monotonic()
                print(f'#{musica_id}: gerando')
            elif situacao == 'fora':
                fora.append(musica_id)
                print(f'#{musica_id}: não está mais em erro (refez, pagou ou outra rodada pegou) — pulada')
            else:
                falharam.append(musica_id)
                falhas_seguidas += 1
                print(f'#{musica_id}: o gerador recusou')
        if falhas_seguidas >= 3 and pendentes:
            print(f'3 falhas seguidas: não começo as {len(pendentes)} que faltam (o gerador parece fora).')
            falharam.extend(pendentes)
            pendentes = []
        if not andando:
            break
        time.sleep(ESPERA_SEGUNDOS)
        for musica_id, inicio in list(andando.items()):
            status = (s.repositorio.por_id(musica_id) or {}).get('status')
            if status == m_.PREVIA_PRONTA:
                del andando[musica_id]
                falhas_seguidas = 0
                try:
                    enviado = casos_de_uso.avisar_recuperada(s, musica_id)
                except Exception as erro:
                    enviado = {'email': False, 'sms': False}
                    print(f'#{musica_id}: erro no aviso ({erro})')
                (avisadas if enviado['email'] or enviado['sms'] else sem_aviso).append(musica_id)
                print(f"#{musica_id}: prévia pronta — e-mail {'ok' if enviado['email'] else 'NÃO saiu'}, "
                      f"SMS {'ok' if enviado['sms'] else 'não'}")
            elif status == m_.ERRO:
                del andando[musica_id]
                falharam.append(musica_id)
                falhas_seguidas += 1
                print(f'#{musica_id}: não gerou')
            elif time.monotonic() - inicio > LIMITE_MINUTOS * 60:
                del andando[musica_id]
                sem_aviso.append(musica_id)
                print(f'#{musica_id}: ainda gerando depois de {LIMITE_MINUTOS} min — sem aviso (ver abaixo)')

    print(f'\nAvisadas ({len(avisadas)}): {",".join(map(str, avisadas)) or "-"}')
    print(f'Não geraram ({len(falharam)}): {",".join(map(str, falharam)) or "-"}')
    print(f'Puladas (não estavam mais em erro) ({len(fora)}): {",".join(map(str, fora)) or "-"}')
    if sem_aviso:
        print(f'SEM AVISO ({len(sem_aviso)}): {",".join(map(str, sem_aviso))} — prontas (ou ainda gerando) sem o '
              f'e-mail; quando estiverem com a prévia pronta: --avisar {",".join(map(str, sem_aviso))}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
