"""Legenda do videoclipe: encaixa as linhas da NOSSA letra (que está certa) nos tempos das palavras que a
transcrição ouviu, sempre em ordem na música, e gera o arquivo .ass que o ffmpeg queima no vídeo.

A transcrição em si é um adaptador (adaptadores/transcritor_openai.py); aqui só a regra.
"""
import difflib
import re
import unicodedata


def _normalizar(palavra):
    sem_acento = unicodedata.normalize("NFD", palavra.lower())
    sem_acento = "".join(c for c in sem_acento if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", sem_acento)


def linhas_da_letra(letra_suno):
    """Linhas cantadas, sem as marcações [Verse], sem linhas vazias e sem parênteses de coro."""
    linhas = []
    for linha in (letra_suno or "").splitlines():
        linha = linha.strip()
        if not linha or re.fullmatch(r"\[[^\]]*\]", linha):
            continue
        linha = re.sub(r"\(([^)]*)\)", r"\1", linha).strip()   # coro entre parênteses vira texto normal
        if linha:
            linhas.append(linha)
    return linhas


def _chave(palavra):
    """Palavra comparada pelas 5 primeiras letras sem acento: "Daniella" = "Daniela", "cantar" = "cantando"."""
    return _normalizar(palavra)[:5]


def encaixar(linhas, palavras, minimo=0.4):
    """Encaixa a letra INTEIRA de uma vez: a sequência de palavras da nossa letra contra a sequência de palavras que a
    transcrição ouviu, sempre em ordem (difflib nas palavras). Uma linha que ela não ouviu fica sem tempo e não
    arrasta as seguintes (o encaixe antigo, por janela, pulava para um trecho falso à frente e perdia o resto).
    Linha com tempo = pelo menos `minimo` das palavras dela casadas. Devolve [(inicio, fim cantado, texto)]."""
    letra = [(n, _chave(w)) for n, linha in enumerate(linhas) for w in linha.split() if _chave(w)]
    ouvidas = [p for p in palavras if _chave(p["palavra"])]
    casou = {}
    blocos = difflib.SequenceMatcher(None, [w for _, w in letra], [_chave(p["palavra"]) for p in ouvidas],
                                     autojunk=False).get_matching_blocks()
    for a, b, tamanho in blocos:
        for k in range(tamanho):
            casou[a + k] = b + k
    da_linha = {}
    for k, (n, _) in enumerate(letra):
        da_linha.setdefault(n, []).append(k)
    resultado = []
    for n, linha in enumerate(linhas):
        indices = da_linha.get(n, [])
        achadas = [casou[k] for k in indices if k in casou]
        if not indices or len(achadas) < max(1, round(len(indices) * minimo)):
            continue   # não achou com segurança: essa linha fica sem tempo
        resultado.append((ouvidas[achadas[0]]["inicio"], ouvidas[achadas[-1]]["fim"], linha))
    return resultado


def alinhar(linhas, palavras):
    """Legenda: as linhas encaixadas (encaixar), cada uma na tela até a próxima começar (no máximo 2 s depois do fim
    cantado, no mínimo 0,8 s). Devolve [(inicio, fim, texto)]."""
    resultado = [list(x) for x in encaixar(linhas, palavras)]
    for i, item in enumerate(resultado):
        proximo = resultado[i + 1][0] if i + 1 < len(resultado) else item[1] + 2
        item[1] = max(item[0] + 0.8, min(proximo - 0.05, item[1] + 2.0))
    return [tuple(x) for x in resultado]


def _tempo_ass(segundos):
    h, resto = divmod(max(0, segundos), 3600)
    m, s = divmod(resto, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def gerar_ass(legendas, destino, deslocamento=0.0, largura=720, altura=1280):
    """Arquivo .ass: letra branca, em negrito, com contorno e sombra, na parte de baixo do vídeo."""
    cabecalho = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {largura}
PlayResY: {altura}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Letra,Figtree,60,&H00FFFFFF,&H00FFFFFF,&H50000000,&H96000000,-1,0,0,0,100,100,0,0,1,4,2,2,50,50,250,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    eventos = "".join(
        f"Dialogue: 0,{_tempo_ass(a + deslocamento)},{_tempo_ass(b + deslocamento)},Letra,,0,0,0,,{{\\fad(150,150)}}{texto.replace('{', '').replace('}', '')}\n"
        for a, b, texto in legendas
    )
    with open(destino, "w", encoding="utf-8") as f:
        f.write(cabecalho + eventos)
