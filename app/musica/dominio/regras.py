"""Regras do produto Música que não dependem de nada externo (testáveis isoladas)."""
import re
from datetime import datetime, timedelta

from musica.dominio.modelos import PedidoGeracao
from musica.dominio.recursos import ANIMACAO, VIDEOCLIPE
from musica.dominio import quiz as _quiz
from musica.dominio.quiz import MAIS_DE_UMA, MAX_LETRAS_LEMBRANCAS, PARA_MIM, RELACOES, rotulo


def _q(quiz):
    """O quiz do idioma (dominio/quiz.Quiz); None = o do Brasil."""
    return quiz or _quiz.do_idioma()


def montar_geracao(respostas: dict, titulo: str, letra_suno: str, tabela_estilos: dict, quiz=None) -> PedidoGeracao:
    """Junta estilo + clima + voz (conteudo/estilos.json) no pedido para o gerador. O gênero vem primeiro (é o que
    mais pesa no Suno); o clima só descreve o sentimento. A voz precisa combinar com o estilo (quiz.VOZES_POR_ESTILO):
    uma resposta incoerente (ex.: dupla num samba, de antes dessa regra) vira a primeira voz permitida. `quiz`: o do
    idioma da música (a tabela também é a do idioma: conteudo/<idioma>/estilos.json)."""
    estilo = respostas.get('estilo') if respostas.get('estilo') in tabela_estilos['estilos'] else 'pop'
    permitidas = _q(quiz).vozes_para(estilo)
    chave_voz = respostas.get('voz') if respostas.get('voz') in permitidas else permitidas[0]
    voz = tabela_estilos['voz'].get(chave_voz) or next(iter(tabela_estilos['voz'].values()))
    texto_voz = tabela_estilos.get('voz_estilo', {}).get(estilo, {}).get(chave_voz) or voz['texto']
    partes = [
        tabela_estilos['estilos'][estilo],
        tabela_estilos['clima'].get(respostas.get('clima'), tabela_estilos['clima']['emocionante']),
        texto_voz,
    ]
    negativo = ', '.join(n for n in (tabela_estilos['negativo'],
                                     tabela_estilos.get('negativo_estilo', {}).get(estilo, '')) if n)
    return PedidoGeracao(titulo=titulo or 'Música de presente', letra=letra_suno, estilo=', '.join(partes),
                         genero_vocal=voz['genero_vocal'], negativo=negativo)


def juntar_nomes(nomes: list[str], e: str = ' e ') -> str:
    """['Ana', 'Bia', 'Carla'] → 'Ana, Bia e Carla' (no espanhol, e = ' y ')."""
    nomes = [n for n in nomes if n]
    return nomes[0] if len(nomes) == 1 else (', '.join(nomes[:-1]) + e + nomes[-1] if nomes else '')


def montar_respostas(bruto: dict, chaves_validas: set, max_pessoas: int, quiz=None, e: str = ' e ',
                     se_fala: str = ' se fala ') -> dict:
    """Respostas do quiz como a IA e o resto do sistema esperam, a partir do que o navegador mandou:
    `pessoas` (1 a max_pessoas, cada uma com nome/apelido/pronuncia) vira nome, apelido e pronuncia juntos
    ("Ana, Bia e Carla"), e a lista fica para a IA tratar o plural. `lembrancas` é o texto livre da caixa única
    (desde 20/11/2026, até MAX_LETRAS_LEMBRANCAS: a fala do microfone sai longa); `lembrancas_partes` (pergunta guiada +
    resposta, o quiz de 3 caixas — rascunhos e abas antigas) vira o texto de `lembrancas`. "Para mim": quem dá o presente é a própria pessoa. `quiz`, `e` (" e " / " y ") e
    `se_fala` (" se fala " / " se dice ", a pronúncia que a IA lê): os do idioma."""
    respostas = {k: str(v).strip()[:MAX_LETRAS_LEMBRANCAS if k == 'lembrancas' else 1500]
                 for k, v in bruto.items() if k in chaves_validas and isinstance(v, (str, int))}
    pessoas = []
    lista_pessoas = bruto.get('pessoas') if isinstance(bruto.get('pessoas'), list) else []
    for p in lista_pessoas[:max_pessoas]:
        if isinstance(p, dict) and str(p.get('nome') or '').strip():
            pessoas.append({k: str(p.get(k) or '').strip()[:80] for k in ('nome', 'apelido', 'pronuncia')})
    if pessoas:
        respostas['nome'] = juntar_nomes([p['nome'] for p in pessoas], e)
        if any(p['apelido'] for p in pessoas):
            respostas['apelido'] = juntar_nomes([p['apelido'] or p['nome'] for p in pessoas], e)
        if any(p['pronuncia'] for p in pessoas):
            respostas['pronuncia'] = '; '.join(f"{p['nome']}{se_fala}{p['pronuncia']}" for p in pessoas if p['pronuncia'])
        if len(pessoas) > 1:
            respostas['pessoas'] = pessoas
    lista_partes = bruto.get('lembrancas_partes') if isinstance(bruto.get('lembrancas_partes'), list) else []
    partes = [p for p in lista_partes[:3] if isinstance(p, dict)]
    textos = [f"{str(p.get('pergunta') or '').strip()[:150]}: {str(p.get('resposta') or '').strip()[:1200]}"
              for p in partes if str(p.get('resposta') or '').strip()]
    if textos:
        respostas['lembrancas'] = '\n'.join(textos)
    if respostas.get('para_quem') == _q(quiz).PARA_MIM and not respostas.get('de'):
        respostas['de'] = respostas.get('nome', '')
    return respostas_atuais(respostas, quiz)


def pessoas_para_o_quiz(respostas: dict, se_fala: str = ' se fala ') -> list[dict]:
    """O contrário de montar_respostas, para o quiz vir preenchido (a cliente ajustando a música paga): a lista de
    pessoas (nome, apelido, pronúncia de cada uma). Grupo: a lista guardada. Uma pessoa: a pronúncia gravada é
    "<nome><se_fala><como se fala>"; se não segue esse formato (quiz antigo, admin editou à mão), vai o texto inteiro."""
    if respostas.get('pessoas'):
        return [{k: str(p.get(k) or '') for k in ('nome', 'apelido', 'pronuncia')} for p in respostas['pessoas']]
    nome = str(respostas.get('nome') or '')
    pronuncia = str(respostas.get('pronuncia') or '')
    prefixo = f'{nome}{se_fala}'
    if nome and pronuncia.startswith(prefixo) and ';' not in pronuncia:
        pronuncia = pronuncia[len(prefixo):]
    return [{'nome': nome, 'apelido': str(respostas.get('apelido') or ''), 'pronuncia': pronuncia}]


_CAMPOS_DAS_PESSOAS = ('nome', 'apelido', 'pronuncia', 'pessoas')


def manter_pessoas_sem_mudanca(montadas: dict, pessoas_do_quiz, original: dict, se_fala: str = ' se fala ') -> dict:
    """Ajuste da música paga: se as pessoas que o quiz mandou são as mesmas que vieram preenchidas
    (pessoas_para_o_quiz), valem nome/apelido/pronúncia/pessoas como estão gravados. Sem isso, uma pronúncia fora do
    formato "<nome> se fala ..." (admin editou à mão) ou um grupo com apelido editado voltariam remontados e
    contariam como mudança que ela não fez."""
    def _limpas(lista):
        return [{k: ' '.join(str((p or {}).get(k) or '').split()) for k in ('nome', 'apelido', 'pronuncia')}
                for p in (lista if isinstance(lista, list) else []) if isinstance(p, dict)]
    if _limpas(pessoas_do_quiz) != _limpas(pessoas_para_o_quiz(original, se_fala)):
        return montadas
    for campo in _CAMPOS_DAS_PESSOAS:
        if original.get(campo):
            montadas[campo] = original[campo]
        else:
            montadas.pop(campo, None)
    return montadas


def respostas_atuais(respostas: dict, quiz=None) -> dict:
    """Respostas com valores que saíram do quiz trocados pelos de hoje (ex.: estilo "arrocha" → "sertanejo"). Roda
    na criação (montar_respostas) e na leitura do banco (repositório): letra, música e admin veem o mesmo estilo."""
    if isinstance(respostas, dict) and respostas.get('estilo'):
        respostas['estilo'] = _q(quiz).estilo_atual(respostas['estilo'])
    return respostas


def para_fuso(quando: datetime | None, de: str, para: str) -> datetime | None:
    """Um horário sem fuso (como o banco guarda) do fuso `de` para o fuso `para` (nomes do zoneinfo), sem fuso de
    volta. Ex.: o presente agendado, gravado no horário de Brasília, mostrado no horário da Cidade do México."""
    if not quando or de == para:
        return quando
    from zoneinfo import ZoneInfo
    return quando.replace(tzinfo=ZoneInfo(de)).astimezone(ZoneInfo(para)).replace(tzinfo=None)


def para_quem(respostas: dict, sem_nome: str = 'quem você ama') -> str:
    """Como chamar quem recebe: o apelido, se tiver; senão o nome (em grupo, os nomes juntos: "Ana, Bia e Carla").
    `sem_nome`: o texto do idioma para quando não há nome."""
    return (respostas or {}).get('apelido') or (respostas or {}).get('nome') or sem_nome


def para_leitura(letra_texto: str, refrao: str = '(Refrão)') -> str:
    """Tira as marcações do Suno ([Verse 1], [Chorus]...) para a cliente ler; o refrão vira a linha '(Refrão)' (no
    espanhol, '(Coro)': o texto do idioma, que a tela usa para destacar o refrão)."""
    linhas = []
    for linha in (letra_texto or '').splitlines():
        marcacao = re.fullmatch(r'\s*\[([^\]]+)\]\s*', linha)
        if not marcacao:
            linhas.append(linha)
        elif 'chorus' in marcacao.group(1).lower() and 'pre' not in marcacao.group(1).lower():
            linhas.append(refrao)
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(linhas)).strip()


def inicio_previa(duracao_total: float | None, segundos: int) -> float:
    """A prévia começa perto do primeiro refrão (35 s); em música curta, termina no fim."""
    duracao_total = duracao_total or 0
    return 35 if duracao_total >= 35 + segundos else max(0, duracao_total - segundos)


def travou(gerando_desde: datetime | None, agora: datetime, minutos: int) -> bool:
    return bool(gerando_desde) and agora - gerando_desde > timedelta(minutes=minutos)


def validar_presente(nome: str, email: str, quando: datetime | None, agora: datetime,
                     whatsapp: str = '') -> str | None:
    """Erro (texto para a cliente) da entrega para quem recebe (e-mail e/ou WhatsApp), ou None.
    `quando` None = enviar agora. `whatsapp` já normalizado por telefone_whatsapp ('' = não informado ou inválido)."""
    if not nome:
        return 'Coloque o nome de quem vai receber.'
    if not email and not whatsapp:
        return 'Coloque o e-mail ou o WhatsApp (com DDD) de quem vai receber.'
    if email and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
        return 'Confira o e-mail de quem vai receber.'
    if quando and (quando < agora - timedelta(minutes=5) or quando > agora + timedelta(days=90)):
        return 'Escolha um horário a partir de agora, em até 90 dias.'
    return None


def telefone_whatsapp(texto, ddi: str = '55') -> str:
    """REGRA ÚNICA do número de WhatsApp (quiz, checkout, presente, envio): só dígitos, com o DDI, como a Meta pede.
    '' = não serve para WhatsApp. Brasil: celular com DDD e o 9 (fixo e número sem o 9 não têm WhatsApp); aceita o
    número com +55 ou com o 0 da operadora ("(061) 9..."). Outro DDI (seletor do checkout): entra o número dele. Um
    número já gravado com DDI de fora (12 a 15 dígitos, sem o 55) passa igual."""
    digitos = re.sub(r'\D', '', str(texto or ''))
    ddi = re.sub(r'\D', '', str(ddi or '')) or '55'
    if ddi != '55':
        if digitos and not digitos.startswith(ddi):
            digitos = ddi + digitos
        return digitos if len(ddi) + 6 <= len(digitos) <= 15 else ''
    digitos = digitos.lstrip('0')   # 0 da operadora / 00 internacional
    if len(digitos) in (12, 13) and digitos.startswith('55'):
        digitos = digitos[2:]
    elif 12 <= len(digitos) <= 15:
        return digitos   # já com o DDI de outro país
    return '55' + digitos if len(digitos) == 11 and digitos[2] == '9' else ''


def nomes_quem_recebe(respostas: dict) -> list[str]:
    """Nomes e apelidos de quem recebe (uma pessoa ou o grupo), para o aviso de "Seu nome" igual (static/nomes.js)."""
    pessoas = respostas.get('pessoas') or [respostas]
    return [n for p in pessoas for n in (p.get('nome'), p.get('apelido')) if n]


def primeiro_nome(*nomes: str) -> str:
    """O primeiro nome que pareça nome (sem @ nem dígitos), com inicial maiúscula; '' se nenhum servir."""
    for nome in nomes:
        palavra = (nome or '').strip().split(' ')[0]
        if palavra and '@' not in palavra and not any(c.isdigit() for c in palavra):
            return palavra.capitalize()
    return ''


def celular_br(texto) -> str:
    """Só o celular brasileiro de telefone_whatsapp ('55' + DDD + 9 + 8 dígitos): o quiz não tem seletor de país e o
    campo do checkout abre com o +55. '' para fixo, número de fora ou inválido."""
    numero = telefone_whatsapp(texto)
    return numero if len(numero) == 13 and numero.startswith('55') else ''


def celular_mx(texto) -> str:
    """Celular do México com o DDI 52 e 10 dígitos ('52' + 10), como a Meta pede. Aceita os 10 dígitos, com +52 e
    com o "1" antigo de celular (52 1 + 10, como o WhatsApp ainda mostra alguns números). '' se não servir."""
    digitos = re.sub(r'\D', '', str(texto or '')).lstrip('0')
    if len(digitos) == 13 and digitos.startswith('521'):
        digitos = digitos[3:]
    elif len(digitos) == 12 and digitos.startswith('52'):
        digitos = digitos[2:]
    return '52' + digitos if len(digitos) == 10 else ''


def celular_do_idioma(texto, telefone: str) -> str:
    """O celular do quiz conforme o país do idioma (musica/idiomas.py: 'br' ou 'mx')."""
    return celular_mx(texto) if telefone == 'mx' else celular_br(texto)


def mesmo_telefone(a: str, b: str) -> bool:
    """Mesmo celular? A Meta às vezes devolve o número sem o 9 da frente (55 61 8269-6770 x 55 61 98269-6770):
    compara DDI+DDD e os 8 últimos dígitos."""
    a, b = re.sub(r'\D', '', a or ''), re.sub(r'\D', '', b or '')
    return len(a) >= 12 and len(b) >= 12 and a[:4] == b[:4] and a[-8:] == b[-8:]


def para_quem_com_relacao(respostas: dict) -> str:
    """{{2}} do template musica_pronta ("a música para ___ ficou pronta"): "sua mãe Helena", "seu amigo Celo",
    "Ana, Bia e Carla" (grupo), "você" (Para mim), só o nome (Outra pessoa)."""
    respostas = respostas or {}
    relacao, nome = respostas.get('para_quem') or '', para_quem(respostas)
    if relacao == PARA_MIM:
        return 'você'
    if relacao == MAIS_DE_UMA:
        return nome
    genero = next((r['genero'] for r in RELACOES if r['valor'] == relacao), 'x')
    if genero == 'f':
        return f'sua {rotulo(relacao)} {nome}'
    if genero == 'm':
        return f'seu {rotulo(relacao)} {nome}'
    return nome


# ------------------------------------------------------------------ lembretes (docs/MUSICA.md "Lembretes")
# A série de cada etapa é DA PESSOA (o e-mail), guardada fora da música (repositorio.series_lembrete): uma música
# nova, uma "outra versão" ou uma música que muda de etapa não recomeçam nem duplicam a série — no máximo os lembretes
# da etapa (config.LEMBRETES_MINUTOS: hoje 2), faça quantas músicas fizer.

ORDEM_ETAPAS = {'letra': 0, 'previa': 1, 'checkout': 2}


def etapa_lembrete(musica: dict) -> str | None:
    """Em que etapa do funil a música parou: 'checkout' (o checkout dela abriu ou tem pedido esperando pagamento —
    `em_checkout`, calculado pelo repositório), 'previa', 'letra' ou None (paga, gerando ou sem e-mail)."""
    if musica.get('liberada_em') or not musica.get('email'):
        return None
    if musica.get('em_checkout'):
        return 'checkout'
    return {'previa_pronta': 'previa', 'letra_pronta': 'letra'}.get(musica.get('status'))


def chave_email(email) -> str:
    """A pessoa dos lembretes: o e-mail sem espaços nas pontas e sem diferença de maiúsculas (= LOWER(TRIM()) no SQL;
    o e-mail do quiz já chega sem espaços e em minúsculas — rotas.api_criar)."""
    return str(email or '').strip(' ').lower()


def minutos_da_etapa(minutos, etapa: str) -> tuple:
    """Os tempos dos lembretes da etapa (config.LEMBRETES_MINUTOS é por etapa; uma tupla vale para todas)."""
    return minutos[etapa] if isinstance(minutos, dict) else minutos


def serie_acabou(serie: dict | None, agora: datetime, minutos: tuple, dias: int) -> bool:
    """A série de uma etapa já mandou todos os lembretes ou passou da validade (contada do início da série, não do
    relógio — trocar de música não estica a validade)."""
    return bool(serie) and (serie['enviados'] >= len(minutos) or agora - serie['inicio'] > timedelta(days=dias))


EM_PRODUCAO = ('escrevendo', 'gerando', 'processando')   # a música volta sozinha para a letra/prévia


def escolher_lembretes(musicas: list[dict], series: dict, agora: datetime, minutos, dias: int) -> list[tuple]:
    """Uma música por pessoa: [(música, etapa, série ou None, último lembrete da pessoa)]. `series`:
    {(chave_email, etapa): {'inicio', 'desde', 'enviados', 'ultimo_em', 'musica_id', 'musica_status'}}.
    - Escolhida: entre as músicas cuja série da etapa ainda tem lembrete pela frente, a que chegou mais longe no funil
      e, empatando, a mais recente.
    - A CONTAGEM é da pessoa, o RELÓGIO é da música: se outra música assumiu a série, ela continua no próximo
      lembrete, contado de agora ('trocou') — nunca dispara de uma vez o que venceu para a anterior.
    - Se a música da vez é mais nova e está em produção ("outra versão", `EM_PRODUCAO`), aquela etapa espera ela
      voltar (o relógio não vai e volta) e tenta-se a próxima opção da pessoa; parada em erro, paga ou em outra etapa,
      a escolhida assume.
    - Uma música não volta a receber lembrete de uma etapa anterior à mais avançada em que já recebeu
      (`musicas.lembrete_etapa`, por música — ex.: o PIX venceu e ela voltou à prévia).
    - Uma série que acabou recomeça só para uma música criada depois de a janela dela fechar: ela voltou dias depois
      (uma nova visita, uma nova série)."""
    por_pessoa = {}
    for (chave, etapa), serie in series.items():
        por_pessoa.setdefault(chave, {})[etapa] = serie
    pessoas = {}
    for musica in musicas:
        etapa = etapa_lembrete(musica)
        if etapa and ORDEM_ETAPAS.get(musica.get('lembrete_etapa'), -1) <= ORDEM_ETAPAS[etapa]:
            pessoas.setdefault(chave_email(musica['email']), []).append((musica, etapa))
    escolhidas = []
    for chave, grupo in pessoas.items():
        dela = por_pessoa.get(chave, {})
        aptas = []
        for musica, etapa in grupo:
            serie = dela.get(etapa)
            if serie_acabou(serie, agora, minutos_da_etapa(minutos, etapa), dias):
                criada = musica.get('criado_em')
                if not (criada and criada > serie['inicio'] + timedelta(days=dias)):
                    continue
                serie = None   # voltou dias depois: série nova
            if serie and (serie.get('musica_id') or 0) > musica['id'] and serie.get('musica_status') in EM_PRODUCAO:
                continue   # a música da vez (mais nova) está em produção: esta etapa espera ela voltar
            if serie and serie.get('musica_id') not in (None, musica['id']):
                serie = {**serie, 'desde': agora, 'trocou': True}   # outra música assumiu: relógio novo, mesma contagem
            aptas.append((musica, etapa, serie))
        if aptas:
            ultimo = max((s['ultimo_em'] for s in dela.values() if s.get('ultimo_em')), default=None)
            escolhidas.append((*max(aptas, key=lambda t: (ORDEM_ETAPAS[t[1]], t[0]['id'])), ultimo))
    return escolhidas


def proximo_lembrete(serie: dict | None, ultimo_da_pessoa, agora: datetime, minutos: tuple, dias: int,
                     intervalo_email: int = 0):
    """O que fazer agora com a série escolhida (`minutos` = os tempos da etapa dela): ('zerar', 0) quando ela ainda
    não existe (o relógio começa agora); ('enviar', n) com n = o lembrete mais recente já vencido (se dois venceram —
    rodada atrasada, troca de música —, sai só o último, nunca dois seguidos); (None, 0) para esperar.
    `intervalo_email`: minutos mínimos desde o último lembrete para esta pessoa, de qualquer etapa. Sem janela de
    horário: o e-mail sai a qualquer hora (a do SMS é `sms_agora`)."""
    if not serie:
        return 'zerar', 0
    if serie_acabou(serie, agora, minutos, dias):
        return None, 0
    vencidos = sum(1 for m in minutos if agora - serie['desde'] >= timedelta(minutes=m))
    if vencidos <= serie['enviados']:
        return None, 0
    if ultimo_da_pessoa and agora - ultimo_da_pessoa < timedelta(minutes=intervalo_email):
        return None, 0   # acabou de receber outro
    return 'enviar', vencidos


def sms_agora(numero: int, hora: int, janela: tuple, sem_horario_ate: int) -> bool:
    """O SMS do lembrete nº `numero` pode sair agora (`hora` = a hora no país dela)? Até o nº `sem_horario_ate`, a
    qualquer hora (ela acabou de sair do site); depois, só dentro da janela — fora dela fica guardado."""
    return numero <= sem_horario_ate or janela[0] <= hora < janela[1]


# --------------------------------------------- de onde veio a compra (docs/MUSICA.md "De onde veio a compra")
# Cada lembrete sai com um link curto marcado ('canal-etapa-n'). A venda é do lembrete cujo link a pessoa clicou por
# último antes de pagar; sem clique, "recebeu lembrete e pagou sem clicar" (se algum saiu antes) ou "site".

FAIXAS_HORARIO = ((0, 'madrugada'), (6, 'manhã'), (12, 'tarde'), (18, 'noite'))
# Clique antes disso, depois do envio, é verificador de e-mail/antivírus. O link curto já não conta esses desde a
# migration 115; aqui vale também para os cliques gravados antes dela. Um número só, o de links_curtos.
from links_curtos import CLIQUE_MINIMO_SEGUNDOS  # noqa: E402


def faixa_horario(quando: datetime) -> str:
    return [nome for inicio, nome in FAIXAS_HORARIO if quando.hour >= inicio][-1]


def partes_da_marca(marca: str) -> tuple:
    """'sms-previa-1' -> ('sms', 'previa', 1). Marca fora do formato: (marca, '', 0)."""
    pedacos = (marca or '').split('-')
    if len(pedacos) == 3 and pedacos[2].isdigit():
        return pedacos[0], pedacos[1], int(pedacos[2])
    return marca, '', 0


def clique_antes(link: dict, pago_em: datetime):
    """O clique de pessoa mais recente deste link antes do pagamento (None = não clicou antes). Do link guardamos o
    primeiro e o último clique: se o último foi depois de pagar, vale o primeiro."""
    minimo = link['criado_em'] + timedelta(seconds=CLIQUE_MINIMO_SEGUNDOS)
    for quando in (link.get('ultimo_clique_em'), link.get('primeiro_clique_em')):
        if quando and minimo <= quando <= pago_em:
            return quando
    return None


def origem_da_venda(pago_em: datetime, links_da_pessoa: list[dict], origem: str | None = None,
                    ja_comprou: bool = False) -> dict:
    """{'grupo': 'recompra' | 'lembrete' | 'cliente_antiga' | 'sem_clique' | 'site', 'link': o link do último clique
    (grupo lembrete), 'voltas': cliques em lembretes enviados antes de pagar}. `links_da_pessoa`: os links de lembrete
    do e-mail de quem pagou (de qualquer música dela — o lembrete pode ser da música A e a compra, da B). `origem`: o
    convite que trouxe a música paga (musicas.origem); `ja_comprou`: o mesmo e-mail já tinha pago outra música.
    Ordem: o convite vence (é como a música nasceu); depois o lembrete clicado; depois "já tinha comprado" (voltou
    sem link); depois os de hoje."""
    antes = [l for l in links_da_pessoa if l['criado_em'] <= pago_em]
    clicados = [(quando, l) for l in antes if (quando := clique_antes(l, pago_em))]
    voltas = sum(int(l.get('cliques_humanos') or 0) for l in antes)
    if origem_valida(origem):
        return {'grupo': 'recompra', 'link': None, 'voltas': voltas}
    if clicados:
        return {'grupo': 'lembrete', 'link': max(clicados, key=lambda t: t[0])[1], 'voltas': voltas}
    if ja_comprou:
        return {'grupo': 'cliente_antiga', 'link': None, 'voltas': voltas}
    return {'grupo': 'sem_clique' if antes else 'site', 'link': None, 'voltas': voltas}


# --------------------------------------------- recompra e indicação (docs/MUSICA.md "Recompra e indicação")
# O convite para fazer outra música, no fim do que já sai depois da compra. O link leva ?origem=<uma destas>; a
# música nova grava a origem (musicas.origem). Lista fechada: valor de fora é ignorado (não suja a medida).
ORIGENS_RECOMPRA = {
    'compra-fim': 'Área da compra',
    'presente-fim': 'Página do presente',
    'email-entrega': 'E-mail de entrega',
    'email-video': 'E-mail do vídeo pronto',
    'email-clipe': 'E-mail do clipe animado pronto',
    'email-presente-chegou': 'E-mail "o presente chegou"',
    'email-presente': 'E-mail do presente (quem recebeu)',
}
MARCA_RECOMPRA = 'recompra-'   # prefixo da marca do link curto dos e-mails (fora dos lembretes: links_de_lembrete)


def origem_valida(valor) -> str | None:
    """A origem, se for uma da lista; senão None."""
    valor = str(valor or '').strip().lower()
    return valor if valor in ORIGENS_RECOMPRA else None


# WhatsApp de quem comprou: qual aviso de "música pronta" sai (docs/MUSICA.md, seção WhatsApp)
MUSICA_PRONTA = 'musica_pronta'                     # só texto, com o link (utilidade; o reserva de todos)
MUSICA_PRONTA_OFERTA = 'musica_pronta_oferta_v2'    # vídeo + oferta do clipe (marketing)
MUSICA_PRONTA_CLIPE = 'musica_pronta_clipe_v2'      # vídeo + como criar o clipe já comprado (utilidade)
PRECO_CLIPE_NO_WHATSAPP = 19.90   # falado no vídeo e escrito no texto aprovado do _oferta_v2: outro preço = sem a oferta


def preco_do_video_oferta(preco_clipe_avulso) -> bool:
    """O vídeo da oferta do clipe (whatsapp-oferta-clipe.mp4, no WhatsApp e na área da compra) fala o preço do clipe
    avulso: só vale enquanto o plano cobra esse preço (31/12/2026: o avulso voltou a R$ 14,90 e o vídeo sai)."""
    return preco_clipe_avulso is not None and round(float(preco_clipe_avulso), 2) == PRECO_CLIPE_NO_WHATSAPP


def modelo_musica_pronta(recursos: set, ja_tem_clipe: bool, preco_clipe_avulso: float | None) -> str:
    """O template para quem comprou, pelo que a música tem:
    - clipe animado na compra → o de criar o clipe;
    - videoclipe de fotos (plano antigo) ou clipe já pago → o só texto;
    - só a música → a oferta, se a área da compra mostrar o botão do clipe pelo preço escrito no template
      (`preco_clipe_avulso` None = o produto não vende o clipe agora); senão o só texto."""
    if ANIMACAO in recursos:
        return MUSICA_PRONTA_CLIPE
    if VIDEOCLIPE in recursos or ja_tem_clipe:
        return MUSICA_PRONTA
    if preco_do_video_oferta(preco_clipe_avulso):
        return MUSICA_PRONTA_OFERTA
    return MUSICA_PRONTA
