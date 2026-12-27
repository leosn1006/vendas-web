"""Configuração técnica do módulo Música (lida do .env): provedores, limites e chaves. O que é do PRODUTO fica no
banco: qual produto vende (o que tem plano de música), preços (plano e order bumps), remetente e a empresa
(configuração fiscal ligada ao produto). Ver docs/MUSICA.md."""
import logging
import os
from pathlib import Path

PASTA_MODULO = Path(__file__).resolve().parent
PASTA_CONTEUDO = PASTA_MODULO / 'conteudo'


def _int(nome, padrao):
    try:
        return int(os.getenv(nome, padrao))
    except ValueError:
        return int(padrao)


# Gerador de música (a borda que pode mudar): apiframe (MVP) | suno (conta própria, futuro) | simulado (dev/testes).
# Assinatura do "compra=" do botão do clipe (casos_de_uso.codigo_compra): a mesma SECRET_KEY dos links de oferta
SEGREDO_PADRAO = 'troque-em-producao'   # sem SECRET_KEY o checkout do clipe não preenche (o repo é público)
SEGREDO_LINKS = os.getenv('SECRET_KEY') or SEGREDO_PADRAO
GERADOR = os.getenv('MUSICA_GERADOR', 'simulado').strip().lower()
APIFRAME_API_KEY = os.getenv('APIFRAME_API_KEY', '')
SUNO_VERSAO = os.getenv('MUSICA_SUNO_VERSAO', 'V5_5')
# Modelo dentro do Apiframe: 'suno' (padrão) ou 'mureka' (metade do preço; o Suno soou um pouco melhor lado a lado).
# Só vale sem MUSICA_GERADORES (abaixo), que dá a ordem principal → reserva com troca automática.
APIFRAME_MODELO = os.getenv('MUSICA_APIFRAME_MODELO', 'suno').strip().lower() or 'suno'
if APIFRAME_MODELO not in ('suno', 'mureka'):   # erro de digitação no .env: não derruba a Música inteira
    logging.getLogger(__name__).error(f'[MUSICA] MUSICA_APIFRAME_MODELO inválido ({APIFRAME_MODELO!r}): usando suno')
    APIFRAME_MODELO = 'suno'
MUREKA_VERSAO = os.getenv('MUSICA_MUREKA_VERSAO', 'auto')
MODELOS_APIFRAME = ('suno', 'mureka')
# kie.ai (dez/2026, principal; docs/MUSICA.md "kie.ai"): o mesmo Suno por ~metade do preço, chave 'kie:suno'.
KIE_API_KEY = os.getenv('KIE_API_KEY', '')
KIE_SUNO_VERSAO = os.getenv('MUSICA_KIE_SUNO_VERSAO', 'V5_5').strip() or 'V5_5'


def _geradores():
    """Os geradores em ordem (docs/MUSICA.md "Troca automática de gerador"): o 1º é o principal, os outros a reserva,
    tentados quando ele falha. MUSICA_GERADORES=apiframe:mureka,apiframe:suno (dez/2026: Mureka principal, mais
    barato; Suno reserva; desde 23/12 kie:suno,apiframe:suno,apiframe:mureka). Sem a variável: o MUSICA_GERADOR (+ o MUSICA_APIFRAME_MODELO e o outro modelo de reserva,
    no apiframe) — o .env de antes continua valendo. Item inválido sai com aviso no log (nunca derruba a Música)."""
    log = logging.getLogger(__name__)
    validos = {f'apiframe:{m}' for m in MODELOS_APIFRAME} | {'kie:suno', 'suno', 'simulado'}
    lista = []
    for item in os.getenv('MUSICA_GERADORES', '').split(','):
        item = item.strip().lower()
        if item and item not in validos:
            log.error(f'[MUSICA] MUSICA_GERADORES: {item!r} não existe (use {", ".join(sorted(validos))}): ignorado')
        elif item and item not in lista:
            lista.append(item)
    if not lista and GERADOR == 'apiframe':
        lista = [f'apiframe:{APIFRAME_MODELO}'] + [f'apiframe:{m}' for m in MODELOS_APIFRAME if m != APIFRAME_MODELO]
    elif not lista:
        lista = [GERADOR if GERADOR in validos else 'simulado']
    if (os.getenv('AMBIENTE') or 'producao').strip().lower() in ('producao', 'produção'):   # como app/config.py
        # Produção nunca usa o simulado (a cliente ouviria um tom de teste como música dela): erro de digitação ou
        # variável faltando = os dois modelos da Apiframe, com erro no log.
        reais = [g for g in lista if g != 'simulado']
        if reais != lista or not reais:
            log.error(f'[MUSICA] Geradores {lista} em produção: o simulado não vale; usando '
                      f'{reais or ["apiframe:mureka", "apiframe:suno"]}')
        lista = reais or ['apiframe:mureka', 'apiframe:suno']
    return lista


GERADORES = _geradores()
# Disjuntor por gerador (adaptadores/saude_gerador.py): N falhas seguidas, de músicas diferentes, sem nenhum sucesso no
# meio, tiram o gerador da frente por M minutos; depois, uma música por vez testa se ele voltou.
DISJUNTOR_FALHAS = _int('MUSICA_DISJUNTOR_FALHAS', 3)
DISJUNTOR_MINUTOS = _int('MUSICA_DISJUNTOR_MINUTOS', 15)

# Letra: a nossa integração com a OpenAI (OPENAI_API_KEY, a mesma dos agentes). Sem chave: letra simulada.
MODELO_LETRA = os.getenv('MUSICA_MODELO_LETRA', 'gpt-6.1-sol')
ESFORCO_LETRA = os.getenv('MUSICA_ESFORCO_LETRA', 'medium')   # low | medium | high (modelos com raciocínio)
LETRA_SIMULADA = os.getenv('MUSICA_LETRA_SIMULADA', '0') == '1' or not os.getenv('OPENAI_API_KEY')

# Microfone da tela de lembranças (fala → texto pela OpenAI; simulado quando a letra é simulada).
MODELO_DITADO = os.getenv('MUSICA_MODELO_DITADO', 'whisper-1')
DITADO_POR_HORA = _int('MUSICA_DITADO_POR_HORA', 15)     # gravações por IP por hora
DITADO_POR_DIA = _int('MUSICA_DITADO_POR_DIA', 1500)     # teto de todas as gravações do dia (protege o custo)

# Endereço público (para o webhook do gerador e os links dos e-mails). Vazio: o host da requisição.
URL_PUBLICA = os.getenv('MUSICA_URL_PUBLICA', '').rstrip('/')

# Regras do funil.
LIMITE_PREVIAS_DIA = _int('MUSICA_LIMITE_PREVIAS_DIA', 3)       # gerações grátis por e-mail ou IP em 24 h
LIMITE_LETRAS_DIA = _int('MUSICA_LIMITE_LETRAS_DIA', 5)         # quizzes (letras na OpenAI) por e-mail ou IP em 24 h
LIMITE_AJUSTES_LETRA = _int('MUSICA_LIMITE_AJUSTES_LETRA', 2)
LIMITE_OUTRA_VERSAO = _int('MUSICA_LIMITE_OUTRA_VERSAO', 1)
PREVIA_SEGUNDOS = _int('MUSICA_PREVIA_SEGUNDOS', 40)
MAX_TENTATIVAS_GERACAO = 3      # se o gerador falhar, tenta de novo até este total
MINUTOS_PARA_TRAVA = 6          # geração que passa disso é tratada como falha (e tenta de novo)
DIAS_GUARDAR_NAO_PAGAS = 90     # promessa da política de privacidade
# Limpeza em dois tempos (docs/MUSICA.md "Limpeza"): aos N dias saem os ARQUIVOS da não paga (a prévia expira; dez/2026:
# 99,8% das compras até o 7º dia, os lembretes param no 3º); a linha só sai aos DIAS_GUARDAR_NAO_PAGAS (funil e origem).
DIAS_GUARDAR_ARQUIVOS_NAO_PAGAS = _int('MUSICA_DIAS_ARQUIVOS_NAO_PAGAS', 7)
LIMPEZA_MAX_POR_RODADA = _int('MUSICA_LIMPEZA_MAX_POR_RODADA', 10000)   # teto da rodada diária (lotes de 500)

# A cliente ajusta a música já paga (docs/MUSICA.md "A cliente ajusta a música"): uma vez grátis, nos dias depois da
# compra; até N pedidos de ajuste da letra antes de criar; e novas tentativas se o gerador falhar de vez.
DIAS_AJUSTE_CLIENTE = _int('MUSICA_DIAS_AJUSTE_CLIENTE', 7)
LIMITE_AJUSTES_CLIENTE = _int('MUSICA_LIMITE_AJUSTES_CLIENTE', 3)
TENTATIVAS_AJUSTE_CLIENTE = 3
RECOMECOS_AJUSTE_CLIENTE = 5   # quantas vezes ela pode começar um ajuste (desistir e recomeçar custa letra da OpenAI)

# Lembretes para quem parou na letra, na prévia ou no checkout (docs/MUSICA.md "Lembretes"): minutos depois de entrar
# na etapa, por etapa (dez/2026: 92% compram em 30 min e 98% em 24 h — o de 24 h saiu; o checkout espera 30 min, porque
# muita gente ainda está pagando aos 15) e por quantos dias a série vale. O e-mail sai a qualquer hora (a Música vende
# 24 h); o SMS do 1º lembrete também. Do 2º em diante, o SMS só sai na janela (hora do país dela): fora dela fica
# guardado e sai na abertura da janela, se ela ainda não pagou.
LEMBRETES_MINUTOS = {'letra': (15, 180), 'previa': (15, 180), 'checkout': (30, 180)}
LEMBRETES_JANELA = (8, 22)
LEMBRETES_SMS_SEM_HORARIO_ATE = 1   # SMS dos lembretes até este número saem a qualquer hora
LEMBRETES_DIAS = 3
# Lembretes que levam SMS, por etapa (docs/SMS.md); a letra não leva. O 2º da prévia saiu em 08/12/2026: de 20/11 a
# 06/12, R$ 0,10 de venda por R$ 1 de SMS; em 06–07/12, já nos tempos novos, 279 enviados, 3 cliques e nenhuma venda.
LEMBRETES_SMS = {'previa': (1,), 'checkout': (1, 2)}
# Música criada até N horas depois de uma compra (com o mesmo e-mail) nunca recebe lembrete: é ela refazendo ou
# testando, não outra venda (dez/2026: pagou, fez outra 17 min depois e, 24 h depois, recebeu 3 lembretes dela — "já
# está pago"). Música começada mais tarde (outra pessoa, outra ocasião) recebe os lembretes normalmente.
LEMBRETES_HORAS_DEPOIS_DA_COMPRA = _int('MUSICA_LEMBRETES_HORAS_DEPOIS_DA_COMPRA', 12)
# Venda primeiro (dez/2026: os lembretes esgotavam a cota do Gmail e a entrega de quem pagou falhava — cota_email.py):
# teto de lembretes por e-mail por dia (0 = desligados) e por rodada de 5 min (espalha o pico das 8h).
LEMBRETES_EMAIL_POR_DIA = _int('MUSICA_LEMBRETES_EMAIL_POR_DIA', 300)
LEMBRETES_POR_RODADA = _int('MUSICA_LEMBRETES_POR_RODADA', 20)
# O 2º lembrete em diante só usa e-mail até esta fração do teto do dia: o resto fica para o 1º, que vende mais.
LEMBRETES_RESERVA_DO_1O = 0.8
LEMBRETES_INTERVALO_EMAIL = 120   # minutos mínimos entre dois lembretes para o mesmo e-mail (de qualquer música)

# Presente por e-mail que não chegou (erro no envio ou devolução, quase sempre caixa lotada): até 4 envios no mesmo
# dia, esperando 1 h, 2 h e 4 h entre eles. Depois disso, quem comprou é avisado para mandar o link por conta própria.
PRESENTE_MAX_TENTATIVAS = 4
PRESENTE_ESPERAS_HORAS = (1, 2, 4)

# Videoclipe: letra como legenda (transcrição da OpenAI, uns R$ 0,10 por música). 0 desliga.
LEGENDA_VIDEO = os.getenv('MUSICA_LEGENDA_VIDEO', '1') == '1'
# Quem comprou o videoclipe e não fez o vídeo recebe "seu vídeo está esperando as suas fotos" N horas depois da compra,
# a qualquer hora (dez/2026: quem não faz o vídeo logo não volta; antes eram 24 h).
VIDEO_LEMBRETE_FOTOS_HORAS = _int('MUSICA_VIDEO_LEMBRETE_FOTOS_HORAS', 2)

# Clipe animado 3D (docs/MUSICA.md "Clipe animado"): geradores de imagem em ordem (principal, reserva). Fora da
# produção, só 'simulado' — a não ser com MUSICA_CLIPE_PERMITIR_REAL=1 (o servidor de teste): o Mac de dev não pode
# chamar serviços de IA (o antivírus da empresa derruba o Docker). Com 'simulado', o roteiro também é simulado e a
# transcrição não roda (as linhas ficam espalhadas por igual).
def _geradores_clipe() -> list[str]:
    validos = {'fal:muse-image-2', 'fal:gpt-image-2', 'simulado'}
    padrao = 'fal:muse-image-2,fal:gpt-image-2' if _eh_producao() else 'simulado'
    lista = [g.strip().lower() for g in (os.getenv('MUSICA_CLIPE_GERADORES') or padrao).split(',') if g.strip()]
    invalidos = [g for g in lista if g not in validos]
    if invalidos:
        logging.getLogger(__name__).error(f'[MUSICA] MUSICA_CLIPE_GERADORES com nome inválido ({invalidos}): ignorados')
    lista = [g for g in lista if g in validos] or ['simulado']
    if not _eh_producao() and os.getenv('MUSICA_CLIPE_PERMITIR_REAL', '0') != '1' and lista != ['simulado']:
        logging.getLogger(__name__).warning('[MUSICA] Clipe animado fora da produção: só o simulado '
                                            '(MUSICA_CLIPE_PERMITIR_REAL=1 libera)')
        lista = ['simulado']
    return lista


def _eh_producao() -> bool:
    return (os.getenv('AMBIENTE') or 'producao').strip().lower() in ('producao', 'produção')


CLIPE_GERADORES = _geradores_clipe()
CLIPE_REAL = CLIPE_GERADORES != ['simulado']
FAL_API_KEY = os.getenv('FAL_API_KEY', '')
MODELO_ROTEIRO = os.getenv('MUSICA_MODELO_ROTEIRO', 'gpt-5.4-mini')
CLIPE_PARALELO = _int('MUSICA_CLIPE_PARALELO', 25)        # cenas pedidas ao mesmo tempo
CLIPE_TENTATIVAS = 2                                       # por cena em cada gerador, antes da reserva
DIAS_TROCAR_FOTOS_CLIPE = _int('MUSICA_DIAS_TROCAR_FOTOS_CLIPE', 7)   # troca grátis e retrato guardado
# Vitrine da prévia: o trecho de exemplo do clipe animado (static/vitrine/, autorizado) no cartão do plano com clipe.
# MUSICA_VITRINE_CLIPE=0 tira o vídeo sem deploy (se atrapalhar a venda); sem o arquivo, o cartão fica sem vídeo.
VITRINE_CLIPE = os.getenv('MUSICA_VITRINE_CLIPE', '1') == '1'
VITRINE_CLIPE_ARQUIVO = 'vitrine/clipe-exemplo'   # + .mp4 (10–15 s, ~1,5 MB, sem som) e .jpg (a capa)

# Anti-robô (Cloudflare Turnstile, opcional).
TURNSTILE_SITE_KEY = os.getenv('TURNSTILE_SITE_KEY', '')
TURNSTILE_SECRET = os.getenv('TURNSTILE_SECRET', '')

# WhatsApp: preparado, desligado até haver número para o produto.
WHATSAPP_ATIVO = os.getenv('MUSICA_WHATSAPP_ATIVO', '0') == '1'
# Aviso clipe_liberado para quem compra o clipe depois: ligar só com o template aprovado na Meta ({{1}} = quem
# comprou; botão de link com o guid do pedido do clipe).
WHATSAPP_CLIPE_LIBERADO = os.getenv('MUSICA_WA_CLIPE_LIBERADO', '0') == '1'

# Dev: os e-mails da Música (presente, avisos, lembretes) só saem para estes endereços (vírgula; "leo@gmail.com" libera
# também "leo+teste@gmail.com"). Vazio = nenhum sai, só vai para o log. Produção ignora.
EMAIL_DEV_PERMITIDOS = {e.strip().lower() for e in os.getenv('MUSICA_EMAIL_DEV_PERMITIDOS', '').split(',') if e.strip()}

# Créditos do gerador gastos por geração (o par de músicas), POR MODELO: cada linha de musica_geracoes grava os do
# modelo que aceitou aquela tentativa (custos_variaveis.py converte créditos em US$/R$). ApiFrame em dez/2026: Suno 11,
# Mureka 6. O antigo MUSICA_APIFRAME_CREDITOS_GERACAO (um valor só) não vale mais: com a troca automática, um valor fixo
# erraria o custo de metade das gerações.
CREDITOS_APIFRAME = {'suno': _int('MUSICA_APIFRAME_CREDITOS_SUNO', 11),
                     'mureka': _int('MUSICA_APIFRAME_CREDITOS_MUREKA', 6)}
if os.getenv('MUSICA_APIFRAME_CREDITOS_GERACAO'):
    logging.getLogger(__name__).warning('[MUSICA] MUSICA_APIFRAME_CREDITOS_GERACAO não é mais usado (créditos por '
                                        'modelo: MUSICA_APIFRAME_CREDITOS_SUNO / _MUREKA): tire do .env')


# kie.ai: Suno V5_5 = 12 créditos (o crédito dela vale outro preço: custos_variaveis.usd_por_credito_kie).
CREDITOS_KIE = {'suno': _int('MUSICA_KIE_CREDITOS_SUNO', 12)}


def creditos_do_gerador(chave: str | None) -> int:
    """Créditos de uma geração no gerador `chave` ('apiframe:mureka', 'kie:suno'...); 0 nos que não gastam
    (simulado). Créditos de provedores diferentes têm preços diferentes: nunca somar sem separar por provedor."""
    provedor, _, modelo = (chave or '').partition(':')
    if provedor == 'apiframe':
        return CREDITOS_APIFRAME.get(modelo, 0)
    if provedor == 'kie':
        return CREDITOS_KIE.get(modelo, 0)
    return 0

# Arquivos (privados; o volume ./storage é compartilhado entre o app e os workers).
PASTA_ARQUIVOS = Path(os.getenv('MUSICA_PASTA_ARQUIVOS', PASTA_MODULO.parent / 'storage' / 'musica'))
