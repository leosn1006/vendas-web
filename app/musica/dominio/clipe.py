"""Clipe animado 3D (docs/MUSICA.md "Clipe animado"): as regras puras — quantas imagens e em que tempo, o que pedir ao
roteirista e ao gerador de imagem, e como ler o roteiro. Sem rede e sem disco: os adaptadores fazem o resto.

O caminho (casos_de_uso.fazer_clipe):
1. retrato: as fotos dela viram as pessoas em animação 3D (uma imagem, referência de todas as cenas);
2. o tempo de cada linha da letra (transcrição + legenda.encaixar);
3. planejar_cenas: uma imagem por linha, juntando frases muito curtas e quebrando trechos longos;
4. o roteiro: a descrição de cada imagem (pedido_do_roteiro → roteirista → cenas_do_roteiro);
5. as cenas, cada uma com prompt_da_cena e o retrato como referência;
6. a montagem.
"""
import json
import math

# Nunca o nome de um estúdio de verdade: "animação 3D".
ESTILO = ("Stylized 3D animated feature film style: soft rounded shapes, big expressive eyes, warm cinematic lighting, "
          "rich colors, emotional family movie look. No text, no letters, no logos, no watermark.")

# Teste de 22/12/2026 (Muse): sem isto, ~15 de 39 cenas repetiam a pose e a roupa do retrato.
VARIEDADE = ("Change the clothes, the place, the pose and the camera angle from the reference image to fit THIS scene: "
             "never copy the reference pose or outfit.")

JUNTAR_SEGUNDOS = 2.0    # linha que começa menos de 2 s depois da anterior vira a mesma imagem
MAX_CENA = 6.0           # no máximo 6 s na mesma imagem (trechos longos e instrumentais ganham mais imagens)
MAX_CENAS = 50           # teto do custo: música longa espalha as imagens em vez de passar disso

PAPEIS_FOTO = ('quem_recebe', 'voce', 'mais_alguem')


def personagens(papeis: list[str], para: str, de: str) -> str:
    """Quem aparece, na ordem das fotos que ela mandou, para o retrato e o roteiro."""
    partes = []
    for n, papel in enumerate(papeis, 1):
        if papel == 'quem_recebe':
            partes.append(f'{para} (reference photo {n})')
        elif papel == 'voce':
            partes.append(f'{de or "the person giving the gift"} — or the couple — (reference photo {n})')
        elif papel == 'mais_alguem':
            partes.append(f'the other people or pets in reference photo {n} (children, grandchildren, family or pets: '
                          f'appear only when the story or the line is about them)')
    return '; '.join(partes)


def prompt_do_retrato(quem: str) -> str:
    return ("Vertical image. Group portrait of the people from the reference photos turned into 3D animated movie "
            f"characters, together and smiling: {quem}. Keep every person clearly recognizable: same face shape, "
            "hairstyle, hair color, skin tone, eyebrows and smile. Pets keep their breed, colors and markings. "
            "Simple warm background with soft bokeh lights. " + ESTILO)


def prompt_da_cena(descricao: str) -> str:
    return (descricao.strip() + " Same characters as the reference image: keep exactly the same faces, hairstyles, "
            "hair colors, eyebrows and skin tones (adjust age only if the scene asks). " + VARIEDADE + " Vertical frame, "
            "characters well framed with some space above their heads. " + ESTILO)


def distribuir_por_igual(linhas: list[str], duracao: float) -> list[tuple]:
    """Sem o tempo das linhas (a transcrição falhou ou não ouviu): as linhas espalhadas por igual entre ~8% e ~95% da
    música (a introdução e o final instrumentais). O clipe sai, só menos sincronizado."""
    if not linhas:
        return []
    inicio, fim = duracao * 0.08, duracao * 0.95
    passo = (fim - inicio) / len(linhas)
    return [(inicio + i * passo, inicio + (i + 1) * passo, linha) for i, linha in enumerate(linhas)]


def _blocos(frases: list[tuple], juntar: float) -> list[dict]:
    blocos = []
    for inicio, _, texto in frases:
        if blocos and inicio - blocos[-1]['inicio'] < juntar:
            blocos[-1]['texto'] += ' / ' + texto
            continue
        blocos.append({'inicio': float(inicio), 'texto': texto})
    return blocos


def planejar_cenas(frases: list[tuple], duracao: float, max_cena: float = MAX_CENA,
                   max_cenas: int = MAX_CENAS) -> tuple[list[dict], int]:
    """`frases` = [(inicio, fim cantado, texto)] em ordem. Devolve (blocos, imagens da introdução), em que cada bloco
    = {inicio, fim, texto, imagens}: vai do começo da linha até o começo da próxima (o instrumental depois dela é dela)
    e ganha uma imagem a cada `max_cena` segundos; linhas que começam a menos de JUNTAR_SEGUNDOS do bloco viram a
    mesma imagem. A introdução (até a 1ª linha) tem a 1ª imagem = o retrato com o título. Passou de `max_cenas`
    (música longa ou de muitas linhas curtas): o tempo por imagem e a junção crescem até caber."""
    juntar = JUNTAR_SEGUNDOS
    while True:
        blocos = _blocos(frases, juntar)
        if not blocos:   # sem letra nenhuma: o retrato + imagens a cada max_cena, como se fosse uma introdução só
            return [], min(max(1, math.ceil(duracao / max_cena)), max_cenas)
        fins = [b['inicio'] for b in blocos[1:]] + [duracao]
        for b, fim in zip(blocos, fins):
            b['fim'] = max(fim, b['inicio'] + 0.5)
        intro = max(1, math.ceil(blocos[0]['inicio'] / max_cena))
        for b in blocos:
            b['imagens'] = max(1, math.ceil((b['fim'] - b['inicio']) / max_cena))
        if intro + sum(b['imagens'] for b in blocos) <= max_cenas or (max_cena > duracao and juntar > duracao):
            return blocos, intro
        max_cena *= 1.25
        juntar *= 1.25


def pedido_do_roteiro(historia: str, letra: str, blocos: list[dict], intro: int, quem: str) -> str:
    """O texto para o roteirista (JSON na volta: {"lines": [{"n", "images": [...]}], "intro": [...]})."""
    linhas = '\n'.join(f'#{i} {b["inicio"]:.1f}s-{b["fim"]:.1f}s ({b["imagens"]} images): {b["texto"]}'
                       for i, b in enumerate(blocos))
    return f"""You are directing a music video made only of still illustrations in a 3D animated movie style.
It is a personalized gift song. What the customer told us about the story:
{historia}

Written lyrics:
{letra}

Sung lines with time span and HOW MANY images each needs. Long spans include the instrumental part after the line:
{linhas}

Characters (they all come from one reference image): {quem}.

For EVERY line number, write exactly the requested number of images, in order. The first image of a line literally
shows what that line says (place, object, moment, people): concrete, visual, specific. Extra images of the same line
continue that moment from another angle or show a related memory from the story. Every image must have a DIFFERENT
place, outfit and pose from the previous ones; repeated choruses get NEW images each time, never repeat. Name the
characters in each description. Vertical framing.
Also write {intro - 1} extra intro image(s) for the instrumental intro (moments of the characters together) — the
first intro image is already the title portrait.
Return JSON: {{"lines": [{{"n": line_number, "images": ["English image description, 1-2 sentences", ...]}}],
"intro": ["..."]}}"""


RESERVA = 'The characters together in a tender, happy moment, in a new place.'


def cenas_do_roteiro(resposta: dict | str, blocos: list[dict], intro: int, duracao: float) -> list[dict]:
    """[{inicio, prompt, linha}] na ordem do clipe; a 1ª (prompt None) é o retrato com o título. O que faltar ou vier
    torto no roteiro vira uma cena genérica (RESERVA): o clipe nunca para por um roteiro incompleto."""
    if isinstance(resposta, str):
        try:
            resposta = json.loads(resposta)
        except ValueError:
            resposta = {}
    resposta = resposta if isinstance(resposta, dict) else {}
    por_linha = {}
    for item in resposta.get('lines') or []:
        try:
            imagens = [str(x) for x in item.get('images') or [] if str(x).strip()]
            por_linha[int(item.get('n'))] = imagens
        except (TypeError, ValueError, AttributeError):
            continue
    cenas = [{'inicio': 0.0, 'prompt': None, 'linha': '(introdução)'}]
    fim_intro = blocos[0]['inicio'] if blocos else duracao
    extras = [str(x) for x in (resposta.get('intro') or []) if str(x).strip()][: intro - 1]
    extras += [RESERVA] * (intro - 1 - len(extras))
    for k, prompt in enumerate(extras):
        cenas.append({'inicio': round(fim_intro * (k + 1) / intro, 2), 'prompt': prompt, 'linha': '(introdução)'})
    for i, b in enumerate(blocos):
        imagens = (por_linha.get(i) or [])[: b['imagens']]
        imagens += [RESERVA] * (b['imagens'] - len(imagens))
        passo = (b['fim'] - b['inicio']) / len(imagens)
        for k, prompt in enumerate(imagens):
            cenas.append({'inicio': round(b['inicio'] + k * passo, 2), 'prompt': prompt,
                          'linha': b['texto'] if k == 0 else '(…)'})
    return cenas
