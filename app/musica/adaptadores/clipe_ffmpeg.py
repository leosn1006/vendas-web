"""Montagem do clipe animado (porta MontadorClipe) com Pillow + ffmpeg: cada cena fica na tela do seu início até o da
próxima, com fusão de 0,3 s e um movimento leve (o recorte anda devagar), o título "Para <nome>" na introdução e o fim
com fade. 1080×1920, H.264 + AAC, faststart (toca enquanto baixa). Em produção leva ~3,5 min de processador para
uma música de 2min30 (teste de 22/12/2026).
"""
import re
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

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


def comando(cenas: list[tuple[Path, float]], mp3: Path, duracao: float, saida: Path, arquivo_titulo: Path,
            arquivo_fonte: Path, largura=LARGURA, altura=ALTURA, fps=FPS, ffmpeg=FFMPEG) -> list[str]:
    """O comando do ffmpeg (função pura, testada sem rodar). `cenas` = [(imagem, início)] em ordem, a 1ª em 0."""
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
    filtros.append(
        f"{anterior}drawtext=fontfile='{arquivo_fonte}':textfile='{arquivo_titulo}':fontsize={altura * 140 // 1920}:"
        f"fontcolor=white:borderw=6:bordercolor=black@0.35:shadowx=0:shadowy=6:shadowcolor=black@0.4:"
        f"x=(w-text_w)/2:y=h*0.13:alpha='if(lt(t,0.6),t/0.6,if(lt(t,{some:.2f}),1,max(0,1-(t-{some:.2f})/0.7)))':"
        f"enable='lt(t,{fim_titulo:.2f})',fade=t=out:st={fade_final:.2f}:d=2.5[v]")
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
        with tempfile.TemporaryDirectory() as pasta:
            arquivo_titulo = Path(pasta) / 'titulo.txt'   # textfile: nome com ' ou : nunca quebra o filtro
            arquivo_titulo.write_text(titulo, encoding='utf-8')
            r = subprocess.run(comando(cenas, mp3, duracao, temporario, arquivo_titulo, fonte(), self.largura,
                                       self.altura, self.fps), capture_output=True, text=True)
        if r.returncode:
            temporario.unlink(missing_ok=True)
            raise ErroVideo(f'ffmpeg: {r.stderr[-1500:]}')
        temporario.replace(saida)   # quem estiver assistindo o clipe antigo nunca pega um arquivo pela metade

    def capa(self, origem, destino):
        with Image.open(origem) as img:
            img = ImageOps.fit(img.convert('RGB'), (720, 1280), method=Image.LANCZOS, centering=(0.5, 0.4))
            img.save(destino, 'JPEG', quality=85)
