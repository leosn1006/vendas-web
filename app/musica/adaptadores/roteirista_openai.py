"""Roteirista do clipe animado (porta Roteirista): a descrição de cada imagem, pela OpenAI direto (mais barata que
pelo fal), com a OPENAI_API_KEY do sistema. O pedido é montado no domínio (dominio/clipe.pedido_do_roteiro)."""
import json

from openai import OpenAI


class RoteiristaOpenAI:
    def __init__(self, modelo: str):
        self.modelo = modelo
        self.nome = f'openai:{modelo}'

    def roteiro(self, pedido, blocos, intro):
        r = OpenAI(timeout=180).chat.completions.create(
            model=self.modelo, messages=[{'role': 'user', 'content': pedido}], response_format={'type': 'json_object'})
        try:
            dados = json.loads(r.choices[0].message.content or '{}')
        except ValueError:
            dados = {}   # cenas_do_roteiro completa o que faltar
        uso = r.usage
        return dados, int(getattr(uso, 'prompt_tokens', 0) or 0), int(getattr(uso, 'completion_tokens', 0) or 0)


class RoteiristaSimulado:
    """Dev e testes: uma descrição por imagem pedida, sem rede."""
    nome = 'simulado'

    def roteiro(self, pedido, blocos, intro):
        return ({'lines': [{'n': i, 'images': [f'Cena {i}.{k}: {b["texto"][:60]}' for k in range(b['imagens'])]}
                           for i, b in enumerate(blocos)],
                 'intro': [f'Introdução {k}' for k in range(intro - 1)]}, 0, 0)
