"""Gerador de imagem de mentira (dev e testes): uma imagem colorida com o começo do texto, sem rede.
É o padrão fora da produção — este Mac não pode chamar serviços de IA (docs/MUSICA.md "Clipe animado")."""
import hashlib
from pathlib import Path

from PIL import Image, ImageDraw

from musica.dominio.modelos import ErroImagem


class GeradorImagemSimulado:
    nome = 'simulado'

    def __init__(self, falhar_com: str | None = None, tamanho=(256, 384)):
        self.falhar_com = falhar_com   # testes: prompt que contém isto falha (como a recusa de conteúdo do fal)
        self.tamanho = tamanho
        self.pedidos = []

    def imagem(self, prompt, referencias, destino, retrato=False):
        self.pedidos.append({'prompt': prompt, 'referencias': list(referencias), 'retrato': retrato})
        if self.falhar_com and self.falhar_com in prompt:
            raise ErroImagem('simulado: recusou')
        cor = tuple(hashlib.md5(prompt.encode()).digest()[:3])
        img = Image.new('RGB', self.tamanho, cor)
        ImageDraw.Draw(img).text((10, 10), ('RETRATO ' if retrato else '') + prompt[:40], fill=(255, 255, 255))
        destino = Path(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        img.save(destino, 'JPEG', quality=80)
