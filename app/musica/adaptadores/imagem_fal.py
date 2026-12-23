"""Gerador de imagem do clipe animado pelo fal (fila REST: queue.fal.run), adaptador da porta GeradorImagem.

Dez/2026 (teste na música #11963): Muse 2 (meta/muse-image-2/edit, US$ 0,01 a imagem) é o principal — mais bonito e
mais barato; GPT Image 2 (openai/gpt-image-2/edit, ~US$ 0,017 a cena em low) é a reserva. As referências vão como data
URI (o retrato guardado no disco serve também numa retomada dias depois, quando a URL do fal já expirou).
"""
import base64
import time
from pathlib import Path

import requests

from musica.dominio.modelos import ErroImagem

FILA = 'https://queue.fal.run'
LARGURA, ALTURA = 1024, 1536

# nome (musica_geracoes.gerador) → endpoint e parâmetros a mais (retrato, cena)
MODELOS = {
    'fal:muse-image-2': ('meta/muse-image-2/edit', {}, {}),
    'fal:gpt-image-2': ('openai/gpt-image-2/edit', {'quality': 'medium'}, {'quality': 'low'}),
}


def _data_uri(caminho: Path) -> str:
    return 'data:image/jpeg;base64,' + base64.b64encode(Path(caminho).read_bytes()).decode()


class GeradorImagemFal:
    def __init__(self, nome: str, chave: str, prazo_segundos: int = 240, intervalo: float = 2.0):
        if nome not in MODELOS:
            raise ValueError(f'modelo de imagem desconhecido: {nome}')
        self.nome, self._chave = nome, chave
        self._endpoint, self._extras_retrato, self._extras_cena = MODELOS[nome]
        self._prazo, self._intervalo = prazo_segundos, intervalo

    def _pedir(self, metodo, url, **kw):
        try:
            r = requests.request(metodo, url, headers={'Authorization': f'Key {self._chave}'}, timeout=60, **kw)
        except requests.RequestException as erro:
            raise ErroImagem(f'{self.nome}: sem resposta do fal ({erro.__class__.__name__})') from erro
        if r.status_code >= 400:
            # 422 = conteúdo recusado ou entrada inválida; 5xx = fora do ar. O texto vai para o log da equipe.
            raise ErroImagem(f'{self.nome}: fal respondeu {r.status_code}: {r.text[:300]}')
        return r.json()

    def imagem(self, prompt, referencias, destino, retrato=False):
        if not self._chave:
            raise ErroImagem('FAL_API_KEY ausente')
        corpo = {'prompt': prompt, 'image_urls': [_data_uri(r) for r in referencias],
                 'image_size': {'width': LARGURA, 'height': ALTURA}, 'output_format': 'jpeg',
                 **(self._extras_retrato if retrato else self._extras_cena)}
        pedido = self._pedir('POST', f'{FILA}/{self._endpoint}', json=corpo)
        limite = time.monotonic() + self._prazo
        while True:
            situacao = self._pedir('GET', pedido['status_url']).get('status')
            if situacao == 'COMPLETED':
                break
            if time.monotonic() > limite:
                raise ErroImagem(f'{self.nome}: passou de {self._prazo} s ({situacao})')
            time.sleep(self._intervalo)
        resultado = self._pedir('GET', pedido['response_url'])
        try:
            url = resultado['images'][0]['url']
        except (KeyError, IndexError, TypeError) as erro:
            raise ErroImagem(f'{self.nome}: resposta sem imagem') from erro
        try:
            r = requests.get(url, timeout=60)
            r.raise_for_status()
        except requests.RequestException as erro:
            raise ErroImagem(f'{self.nome}: não baixou a imagem ({erro.__class__.__name__})') from erro
        destino = Path(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        temporario = destino.with_suffix('.tmp')
        temporario.write_bytes(r.content)
        temporario.replace(destino)   # retomada: um arquivo no lugar é sempre uma cena inteira
