"""Montagem do clipe animado (porta MontadorClipe) com Pillow + ffmpeg: cada cena fica na tela do seu início até o da
próxima, com fusão de 0,3 s e um movimento leve (o recorte anda devagar), o título "Para <nome>" na introdução e o fim
com fade. 1080×1920, H.264 + AAC, faststart (toca enquanto baixa). Em produção leva ~3,5 min de processador para
uma música de 2min30 (teste de 22/12/2026).
"""
import re
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageFont, ImageOps

from musica.adaptadores.audio_ffmpeg import FFMPEG
from musica.dominio.modelos import ErroVideo

LARGURA, ALTURA, FPS, FUSAO = 1080, 1920, 30, 0.3
FOTO_MAX = 1536   # lado maior da foto que vai de referência para o gerador de imagem
FONTES = (Path('/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf'),
          Path(__file__).resolve().parent.parent / 'static' / 'fonts' / 'Figtree.ttf')
# Movimento de cada cena, em rodízio: (x, y) do recorte em função do tempo t e da duração d da cena.
MOVIMENTOS = (('0', '(ih-oh)*t/{d}'), ('iw-ow', '(ih-oh)*(1-t/{d})'), ('(iw-ow)*t/{d}', '(ih-oh)/2'),
              ('(iw-ow)*(1-t/{d})', '(ih-oh)/2'))


def fonte() -> Path:
    for f in FONTES:
        if f.exists():
            return f
    raise ErroVideo('fonte do título não encontrada')


def linhas_do_titulo(titulo: str, arquivo_fonte: Path, largura=LARGURA, altura=ALTURA) -> tuple[list[str], int]:
    """(linhas, tamanho da fonte) para o título caber na largura: o drawtext não quebra nem encolhe sozinho ("Para Dona
    Lena" a 140 px já passa de 1080). Encolhe até 2/3 do tamanho; se ainda não couber (um grupo de nomes), quebra em
    duas linhas no espaço mais perto do meio."""
    cabe = largura * 0.88
    maior, menor = altura * 140 // 1920, altura * 92 // 1920

    def largura_de(texto, tamanho):
        return ImageFont.truetype(str(arquivo_fonte), tamanho).getlength(texto)

    for tamanho in range(maior, menor - 1, -4):
        if largura_de(titulo, tamanho) <= cabe:
            return [titulo], tamanho
    espacos = [i for i, c in enumerate(titulo) if c == ' ']
    if not espacos:
        linhas = [titulo]
    else:
        meio = min(espacos, key=lambda i: abs(i - len(titulo) / 2))
        linhas = [titulo[:meio], titulo[meio + 1:]]
    tamanho = menor
    while tamanho > altura * 48 // 1920 and max(largura_de(l, tamanho) for l in linhas) > cabe:
        tamanho -= 4
    return linhas, tamanho


def comando(cenas: list[tuple[Path, float]], mp3: Path, duracao: float, saida: Path, arquivo_titulo,
            arquivo_fonte: Path, largura=LARGURA, altura=ALTURA, fps=FPS, ffmpeg=FFMPEG,
            tamanho_fonte: int | None = None) -> list[str]:
    """O comando do ffmpeg (função pura, testada sem rodar). `cenas` = [(imagem, início)] em ordem, a 1ª em 0.
    `arquivo_titulo`: um arquivo por linha do título (linhas_do_titulo), cada uma centralizada."""
    inicios = [inicio for _, inicio in cenas] + [duracao]
    grande_l, grande_a = int(largura * 1.10) // 2 * 2, int(altura * 1.10) // 2 * 2
    args, filtros = [], []
    for i, (imagem, _) in enumerate(cenas):
        d = max(0.1, inicios[i + 1] - inicios[i]) + (FUSAO if i < len(cenas) - 1 else 0)
        args += ['-loop', '1', '-framerate', str(fps), '-t', f'{d:.3f}', '-i', str(imagem)]
        x, y = (m.format(d=f'{d:.3f}') for m in MOVIMENTOS[i % len(MOVIMENTOS)])
        filtros.append(f"[{i}:v]scale={grande_l}:{grande_a}:force_original_aspect_ratio=increase,"
                       f"crop={grande_l}:{grande_a},crop={largura}:{altura}:x='{x}':y='{y}',"
                       f"setsar=1,fps={fps},settb=AVTB,format=yuv420p[s{i}]")
    anterior, acumulado = '[s0]', 0.0
    for i in range(1, len(cenas)):
        acumulado += max(0.1, inicios[i] - inicios[i - 1])
        filtros.append(f'{anterior}[s{i}]xfade=transition=fade:duration={FUSAO}:offset={acumulado:.3f}[x{i}]')
        anterior = f'[x{i}]'
    fim_titulo = max(3.0, inicios[1] - 0.3) if len(cenas) > 1 else min(6.0, duracao)
    some = max(0.0, fim_titulo - 0.7)
    fade_final = max(0.0, duracao - 2.5)
    arquivos = arquivo_titulo if isinstance(arquivo_titulo, (list, tuple)) else [arquivo_titulo]
    tamanho = tamanho_fonte or altura * 140 // 1920
    textos = [
        f"drawtext=fontfile='{arquivo_fonte}':textfile='{arquivo}':fontsize={tamanho}:"
        f"fontcolor=white:borderw=6:bordercolor=black@0.35:shadowx=0:shadowy=6:shadowcolor=black@0.4:"
        f"x=(w-text_w)/2:y=h*0.13+{int(n * tamanho * 1.2)}:"
        f"alpha='if(lt(t,0.6),t/0.6,if(lt(t,{some:.2f}),1,max(0,1-(t-{some:.2f})/0.7)))':"
        f"enable='lt(t,{fim_titulo:.2f})'" for n, arquivo in enumerate(arquivos)]
    filtros.append(f"{anterior}{','.join(textos)},fade=t=out:st={fade_final:.2f}:d=2.5[v]")
    return [ffmpeg, '-y', '-loglevel', 'error', *args, '-i', str(mp3), '-filter_complex', ';'.join(filtros),
            '-map', '[v]', '-map', f'{len(cenas)}:a', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '22',
            '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k', '-af', f'afade=t=out:st={fade_final:.2f}:d=2.5',
            '-shortest', '-movflags', '+faststart', str(saida)]


class ClipeFfmpeg:
    def __init__(self, largura=LARGURA, altura=ALTURA, fps=FPS):
        self.largura, self.altura, self.fps = largura, altura, fps

    def preparar_foto(self, origem, destino):
        """A foto dela como referência do retrato: gira conforme o celular, no máximo 1536 px, JPEG."""
        with Image.open(origem) as img:
            img = ImageOps.exif_transpose(img).convert('RGB')
            img.thumbnail((FOTO_MAX, FOTO_MAX), Image.LANCZOS)
            img.save(destino, 'JPEG', quality=90)

    def duracao(self, mp3):
        r = subprocess.run([FFMPEG, '-hide_banner', '-i', str(mp3)], capture_output=True, text=True)
        achou = re.search(r'Duration: (\d+):(\d+):(\d+(?:\.\d+)?)', r.stderr)
        if not achou:
            raise ErroVideo('não deu para ler a duração da música')
        h, m, s = achou.groups()
        return int(h) * 3600 + int(m) * 60 + float(s)

    def montar(self, cenas, mp3, duracao, saida, titulo):
        if not cenas:
            raise ErroVideo('clipe sem cenas')
        saida = Path(saida)
        saida.parent.mkdir(parents=True, exist_ok=True)
        temporario = saida.with_name(saida.stem + '.novo.mp4')
        arquivo_fonte = fonte()
        linhas, tamanho = linhas_do_titulo(titulo, arquivo_fonte, self.largura, self.altura)
        with tempfile.TemporaryDirectory() as pasta:
            arquivos = []   # textfile: nome com ' ou : nunca quebra o filtro
            for n, linha in enumerate(linhas):
                arquivos.append(Path(pasta) / f'titulo{n}.txt')
                arquivos[-1].write_text(linha, encoding='utf-8')
            r = subprocess.run(comando(cenas, mp3, duracao, temporario, arquivos, arquivo_fonte, self.largura,
                                       self.altura, self.fps, tamanho_fonte=tamanho), capture_output=True, text=True)
        if r.returncode:
            temporario.unlink(missing_ok=True)
            raise ErroVideo(f'ffmpeg: {r.stderr[-1500:]}')
        temporario.replace(saida)   # quem estiver assistindo o clipe antigo nunca pega um arquivo pela metade

    def capa(self, origem, destino):
        with Image.open(origem) as img:
            img = ImageOps.fit(img.convert('RGB'), (720, 1280), method=Image.LANCZOS, centering=(0.5, 0.4))
            img.save(destino, 'JPEG', quality=85)
