"""Compara a letra de hoje com a das instruções PROPOSTAS (conteudo/<idioma>/instrucoes_letra_proposta.md), com
histórias reais de clientes, antes de trocar as instruções do site (docs/MUSICA.md "Qualidade da letra").
Só roda quando existe uma proposta: crie o arquivo (cópia da oficial + mudanças), compare e, se ganhar, ela vira o
instrucoes_letra.md e o arquivo da proposta sai (foi assim com a versão 3, em 24/12/2026).

Uso (no servidor, dentro do container; custa duas letras da OpenAI por música):
    docker compose exec app python -m musica.ferramentas.comparar_letras --ids 10960,12311
    docker compose exec app python -m musica.ferramentas.comparar_letras --ids 10960,12311 --por-ocasiao 2

Para cada música: lê as respostas do quiz e escreve, na hora e com o mesmo modelo, uma letra com as instruções de
hoje e outra com as propostas (a letra guardada pode ser de um modelo antigo ou já ajustada pela cliente). Grava, em
storage/musica/comparacao_letras/<data-hora>.txt, o quiz (sem e-mail e telefone) e as duas letras como "A" e "B" em
ordem sorteada; qual é qual fica só em <data-hora>-chave.txt (para a leitura ser às cegas).
NUNCA grava no banco nem mexe na música: a cliente não vê nada. Não roda com a letra simulada nem fora do servidor
(este Mac não chama IA).
"""
import argparse
import json
import random
import sys
import time
from datetime import datetime

from musica import config, idiomas

ARQUIVO_PROPOSTA = 'instrucoes_letra_proposta.md'
FORA_DO_QUIZ = ('email', 'whatsapp', 'telefone', 'ajuste')   # nada de contato no arquivo; a comparação é sem ajuste


def arquivo_proposta(idioma: str):
    return idiomas.pasta(idioma) / ARQUIVO_PROPOSTA


def instrucoes_propostas(idioma: str) -> str:
    return arquivo_proposta(idioma).read_text(encoding='utf-8')


def quiz_sem_contato(respostas: dict) -> dict:
    return {k: v for k, v in (respostas or {}).items() if k not in FORA_DO_QUIZ}


def comparar(musicas, escritor, instrucoes_hoje, instrucoes_proposta, sorteio=None):
    """(texto às cegas, chave): `musicas` = dicts com id, respostas e idioma; `instrucoes_*(idioma)` = o texto de
    cada lado. Uma música que falha não perde as outras."""
    sorteio = sorteio or random.Random()
    blocos, chaves = [], []
    for n, musica in enumerate(musicas, 1):
        idioma = idiomas.valido(musica.get('idioma'))
        respostas = quiz_sem_contato(musica['respostas'])
        try:
            inicio = time.time()
            hoje = escritor.escrever(instrucoes_hoje(idioma), respostas, idioma=idioma)
            meio = time.time()
            nova = escritor.escrever(instrucoes_proposta(idioma), respostas, idioma=idioma)
        except Exception as e:
            print(f"[#{musica['id']}] uma das letras falhou: {e}", flush=True)
            continue
        tempos = f'hoje {round(meio - inicio)} s, proposta {round(time.time() - meio)} s'
        letras = [('hoje', hoje.letra_exibicao), ('proposta', nova.letra_exibicao)]
        sorteio.shuffle(letras)
        blocos.append('\n'.join([
            f"{'=' * 70}\nMÚSICA {n} (#{musica['id']})",
            'QUIZ: ' + json.dumps(respostas, ensure_ascii=False),
            f"\n--- A ---\n{letras[0][1]}", f"\n--- B ---\n{letras[1][1]}", '']))
        chaves.append(f"MÚSICA {n} (#{musica['id']}): A = {letras[0][0]}, B = {letras[1][0]} "
                      f"({tempos}{'; observação da proposta: ' + nova.observacao if nova.observacao else ''})")
        print(f"[#{musica['id']}] pronta ({tempos})", flush=True)
    return '\n'.join(blocos), '\n'.join(chaves) + '\n'


def _ids_por_ocasiao(n: int, idioma: str, ja: set) -> list[int]:
    """As N músicas mais recentes de cada ocasião (para não testar só um tipo de pedido), com letra e sem rascunho."""
    from database import db
    linhas = db.execute_query(
        "SELECT id, JSON_UNQUOTE(JSON_EXTRACT(respostas, '$.ocasiao')) AS ocasiao FROM musicas "
        "WHERE rascunho_de IS NULL AND letra_exibicao IS NOT NULL AND COALESCE(idioma, %s) = %s "
        "ORDER BY id DESC LIMIT 3000", (idiomas.IDIOMA_PADRAO, idioma), fetch_all=True) or []
    contagem, ids = {}, []
    for linha in linhas:
        ocasiao = linha['ocasiao'] or '?'
        if linha['id'] not in ja and contagem.get(ocasiao, 0) < n:
            contagem[ocasiao] = contagem.get(ocasiao, 0) + 1
            ids.append(linha['id'])
    return ids


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--ids', default='', help='ids das músicas, separados por vírgula')
    parser.add_argument('--por-ocasiao', type=int, default=0, help='mais N músicas recentes de cada ocasião')
    parser.add_argument('--idioma', default=idiomas.IDIOMA_PADRAO, help='idioma das músicas do --por-ocasiao')
    args = parser.parse_args()
    if config.LETRA_SIMULADA:
        sys.exit('Precisa da IA de verdade (OPENAI_API_KEY no .env e MUSICA_LETRA_SIMULADA=0): rode no servidor.')
    ids = [int(i) for i in args.ids.replace(' ', '').split(',') if i]
    if args.por_ocasiao:
        ids += _ids_por_ocasiao(args.por_ocasiao, args.idioma, set(ids))
    if not ids:
        sys.exit('Diga as músicas: --ids 10960,12311 e/ou --por-ocasiao 2')

    from musica.adaptadores.letra_openai import LetraOpenAI
    from musica.adaptadores.repositorio_mysql import RepositorioMysql
    repositorio = RepositorioMysql()
    musicas = [m for m in (repositorio.por_id(i) for i in ids) if m and m.get('respostas')]
    sem_proposta = sorted({idiomas.valido(m.get('idioma')) for m in musicas}
                          - {i for i in idiomas.IDIOMAS if arquivo_proposta(i).exists()})
    if sem_proposta:   # antes de qualquer chamada paga: cada música usa a proposta do próprio idioma
        sys.exit('Não há proposta para comparar em ' + ', '.join(sem_proposta) + ': crie '
                 + ', '.join(str(arquivo_proposta(i)) for i in sem_proposta) + ' (cópia da oficial + mudanças).')
    print(f'Comparando {len(musicas)} história(s): duas letras da OpenAI cada, modelo {config.MODELO_LETRA}.', flush=True)
    texto, chave = comparar(musicas, LetraOpenAI(config.MODELO_LETRA, config.ESFORCO_LETRA), idiomas.instrucoes_letra,
                            instrucoes_propostas)

    pasta = config.PASTA_ARQUIVOS / 'comparacao_letras'
    pasta.mkdir(parents=True, exist_ok=True)
    nome = datetime.now().strftime('%Y-%m-%d-%H%M')
    (pasta / f'{nome}.txt').write_text(texto, encoding='utf-8')
    (pasta / f'{nome}-chave.txt').write_text(chave, encoding='utf-8')
    print(f'Pronto: {pasta / nome}.txt (às cegas) e {nome}-chave.txt (qual é qual).', flush=True)


if __name__ == '__main__':
    main()
