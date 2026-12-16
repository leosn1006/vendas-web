"""Sobe (ou atualiza) os capítulos de uma novela — roda DENTRO do container do app (tem ffmpeg e o banco):

    docker compose exec app python -m novelas.publicar --slug marmiteira --entrada /app/storage/novelas/_entrada/marmiteira

`--entrada`: a pasta com os mp4 finais da produção ("A Marmiteira - Capitulo 01.mp4", ...) e, ao lado, as legendas
.srt de mesmo nome. O número do capítulo é o último número do nome do arquivo.

Para cada capítulo: compacta (720p vertical, H.264/AAC, faststart: ~1,3 Mbps, toca bem no 4G e no iPhone), converte a
legenda para WebVTT e grava em storage/novelas/<slug>/capNN.mp4|.vtt; depois grava a ficha em novela_capitulos.
A novela (linha em `novelas`) tem que existir antes (migration). `--sem-compactar` só copia o mp4.
Republicar o mesmo capítulo substitui o arquivo (o nginx manda o novo; quem estiver no meio do vídeo recomeça).
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

PASTA_NOVELAS = Path('/app/storage/novelas')
COMPACTAR = ['-c:v', 'libx264', '-preset', 'slow', '-crf', '27', '-maxrate', '1400k', '-bufsize', '2800k',
             '-profile:v', 'high', '-level', '4.0', '-pix_fmt', 'yuv420p',
             '-vf', "scale='min(720,iw)':-2", '-c:a', 'aac', '-b:a', '96k', '-ac', '2', '-movflags', '+faststart']


def numero_do_arquivo(nome: str) -> int | None:
    numeros = re.findall(r'\d+', Path(nome).stem)
    return int(numeros[-1]) if numeros else None


def srt_para_vtt(texto: str) -> str:
    """SRT → WebVTT: cabeçalho, sem os números de bloco, vírgula → ponto nos tempos."""
    texto = texto.replace('﻿', '').replace('\r\n', '\n').strip()
    blocos = []
    for bloco in re.split(r'\n\s*\n', texto):
        linhas = [l for l in bloco.split('\n') if l.strip()]
        if linhas and re.fullmatch(r'\d+', linhas[0].strip()):
            linhas = linhas[1:]
        if not linhas or '-->' not in linhas[0]:
            continue
        linhas[0] = re.sub(r'(\d{2}:\d{2}:\d{2}),(\d{3})', r'\1.\2', linhas[0])
        blocos.append('\n'.join(linhas))
    return 'WEBVTT\n\n' + '\n\n'.join(blocos) + '\n'


def duracao(arquivo: Path) -> int | None:
    try:
        saida = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', str(arquivo)],
                               capture_output=True, text=True, check=True).stdout
        return round(float(json.loads(saida)['format']['duration']))
    except Exception:
        return None


def publicar(slug: str, entrada: Path, compactar: bool = True, so: set | None = None) -> int:
    from novelas import dados
    novela = dados.novela_por_slug_qualquer(slug)
    if not novela:
        print(f'Novela "{slug}" não existe no banco (rode a migration dela antes).')
        return 1
    destino = PASTA_NOVELAS / slug
    destino.mkdir(parents=True, exist_ok=True)
    videos = sorted((p for p in entrada.glob('*.mp4')), key=lambda p: numero_do_arquivo(p.name) or 0)
    if not videos:
        print(f'Nenhum mp4 em {entrada}')
        return 1
    for video in videos:
        numero = numero_do_arquivo(video.name)
        if not numero or (so and numero not in so):
            continue
        final = destino / f'cap{numero:02d}.mp4'
        temporario = destino / f'.cap{numero:02d}.tmp.mp4'
        if compactar:
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(video), *COMPACTAR, str(temporario)], check=True)
        else:
            shutil.copyfile(video, temporario)
        temporario.replace(final)   # troca de uma vez: o nginx nunca manda um arquivo pela metade
        srt = video.with_suffix('.srt')
        legenda = srt.exists()
        if legenda:
            (destino / f'cap{numero:02d}.vtt').write_text(srt_para_vtt(srt.read_text(encoding='utf-8')), encoding='utf-8')
        mb = round(final.stat().st_size / 1_048_576, 2)
        seg = duracao(final)
        dados.gravar_capitulo(novela['id'], numero, final.name, legenda, seg, mb)
        print(f'Capítulo {numero:2d}: {mb:5.1f} MB · {seg}s · legenda {"sim" if legenda else "NÃO"}')
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description='Publica os capítulos de uma novela (docs/NOVELAS.md).')
    ap.add_argument('--slug', required=True)
    ap.add_argument('--entrada', required=True, type=Path)
    ap.add_argument('--sem-compactar', action='store_true')
    ap.add_argument('--so', help='Só estes capítulos, ex.: 3,7')
    args = ap.parse_args(argv)
    so = {int(x) for x in args.so.split(',')} if args.so else None
    return publicar(args.slug, args.entrada, not args.sem_compactar, so)


if __name__ == '__main__':
    sys.exit(main())
