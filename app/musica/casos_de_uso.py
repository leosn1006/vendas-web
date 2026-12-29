"""Casos de uso da Música. Só falam com as portas (s: fabrica.Servicos) — nada de Flask, SQL ou provedor aqui.

Antes de pagar:  criar_musica → escrever_letra → (pedir_ajuste)* → gerar → consultar/tratar_resultado → prévia
No checkout:     musica_para_checkout + vincular_ao_pedido (uma música por pedido; preço só do plano/bumps)
Depois de pagar: liberar_do_pedido (tasks.enviar_email_entrega) → compra (QR, presente por e-mail, videoclipe)
                 → ajuste_da_compra/cliente_* (ela refaz a música uma vez, grátis)
Rotinas:         manutencao (destravar, reconciliar), enviar_presentes, enviar_lembretes, limpar_antigas
"""
import hashlib
import hmac
import html
import json
import logging
import shutil
import tempfile
import time
from pathlib import Path
from datetime import datetime, timedelta

from musica import config, idiomas, links, mensagens
from musica.portas import EmailNaoSaiu, ErroPassageiro
from musica.dominio import clipe, legenda, regras
from musica.dominio import modelos as m_
from musica.dominio import quiz as _quiz
from musica.dominio.quiz import MAX_LETRAS_LEMBRANCAS
from musica.dominio.recursos import ANIMACAO, ENTREGA_EMAIL, MUSICA, QRCODE, VIDEOCLIPE

logger = logging.getLogger(__name__)


class Recusa(Exception):
    """Pedido da cliente que não pode ser atendido; `mensagem` vai para a tela e `status` é o HTTP."""

    def __init__(self, mensagem, status=400):
        super().__init__(mensagem)
        self.mensagem, self.status = mensagem, status


def _agora():
    return datetime.now()   # o banco e os containers estão no horário de Brasília (TZ=America/Sao_Paulo)


def _idioma(musica) -> str:
    """O idioma da música (pt-BR quando não gravado: as de antes dos idiomas são do Brasil)."""
    return idiomas.valido((musica or {}).get('idioma'))


def _instrucoes_e_estilos(s, musica):
    """O que a IA da letra e o gerador recebem, no idioma da música. O Brasil vem dos serviços (os testes trocam);
    os outros idiomas, de conteudo/<idioma>/."""
    idioma = _idioma(musica)
    if idioma == idiomas.IDIOMA_PADRAO:
        return s.instrucoes_letra, s.estilos
    return idiomas.instrucoes_letra(idioma), idiomas.estilos(idioma)


def _musica(s, token):
    musica = s.repositorio.por_token(token) if token else None
    if not musica:
        raise Recusa('Não encontramos esta música.', 404)
    return musica


def _bloquear_se_comprada(musica):
    if musica['liberada_em']:
        raise Recusa('Esta música já foi comprada.')


def _bloquear_se_expirada(musica):
    """Prévia expirada (limpar_antigas apagou os arquivos): nada de gerar de novo — gastaria crédito e deixaria
    arquivos que a limpeza já não vê (aba aberta desde antes, POST direto na API)."""
    if musica.get('arquivos_apagados_em') and not musica['liberada_em']:
        raise Recusa('Esta prévia expirou. Crie uma nova música.', 410)


# ============================================================== antes de pagar

# Microfone da tela de lembranças: formatos do MediaRecorder (webm/opus no Android, mp4 no iPhone) e os que o Whisper
# aceita. Tipo → extensão do arquivo (o Whisper reconhece o formato pela extensão).
FORMATOS_DITADO = {'audio/webm': 'webm', 'audio/mp4': 'mp4', 'audio/x-m4a': 'm4a', 'audio/m4a': 'm4a',
                   'audio/mpeg': 'mp3', 'audio/ogg': 'ogg', 'audio/wav': 'wav', 'audio/x-wav': 'wav'}


def transcrever(s, audio, tipo, idioma=None, dica='') -> str:
    """O que ela falou no microfone da tela de lembranças, em texto (até MAX_LETRAS_LEMBRANCAS, o limite da caixa).
    O áudio vai para um arquivo temporário e é apagado na hora: só o texto volta (docs/MUSICA.md, o quiz)."""
    extensao = FORMATOS_DITADO.get((tipo or '').split(';')[0].strip().lower())
    if not extensao:
        raise Recusa('Formato de áudio não aceito. Escreva na caixa.')
    with tempfile.TemporaryDirectory() as pasta:
        arquivo = Path(pasta) / f'fala.{extensao}'
        with open(arquivo, 'wb') as destino:
            shutil.copyfileobj(audio, destino)
        if arquivo.stat().st_size < 1000:   # toque sem querer: menos de meio segundo
            raise Recusa('Não deu para entender o áudio. Tente de novo, falando perto do celular.')
        try:
            texto = s.ditado.texto(arquivo, idiomas.cfg(idioma)['whisper'], (dica or '')[:200])
        except Exception:
            logger.exception('[MUSICA] O ditado da tela de lembranças falhou')
            raise Recusa('Não deu para entender o áudio. Tente de novo, falando perto do celular.', 503)
    texto = ' '.join((texto or '').split())[:MAX_LETRAS_LEMBRANCAS]
    if not texto:
        raise Recusa('Não deu para entender o áudio. Tente de novo, falando perto do celular.')
    return texto


def criar_musica(s, produto_id, respostas, email, whatsapp, ip, pedido_origem_id=None, dominio=None,
                 idioma=idiomas.IDIOMA_PADRAO, origem=None):
    """`origem`: o convite que trouxe a música (recompra/indicação, regras.ORIGENS_RECOMPRA); fora da lista vira None."""
    if not respostas.get('nome') or not respostas.get('lembrancas') or not respostas.get('de'):
        raise Recusa('Faltou preencher o nome, as lembranças ou o seu nome.')
    email = regras.chave_email(email)   # gravado já normalizado: os lembretes comparam o e-mail direto (com índice)
    if '@' not in email:
        raise Recusa('Confira o seu e-mail.')
    # Cada quiz já custa uma letra na OpenAI: limite por e-mail/IP (o de gerar() só cobre a música).
    if s.repositorio.musicas_criadas_recentes(email, ip) >= config.LIMITE_LETRAS_DIA:
        raise Recusa('Você já criou várias músicas hoje. Volte amanhã para criar outra 💛', 429)
    musica = s.repositorio.criar(produto_id, respostas, email, whatsapp, ip, pedido_origem_id, dominio,
                                 idiomas.valido(idioma), origem=regras.origem_valida(origem))
    s.agenda.escrever_letra(musica['id'])
    return musica


def escrever_letra(s, musica_id, ajuste=None, devolver=False):
    """Tarefa (fila urgente: a cliente está esperando na tela). `devolver`: o ajuste contou no limite da cliente
    (cliente_pedir_ajuste); se a IA falhar, ele volta para ela."""
    musica = s.repositorio.por_id(musica_id)
    if not musica or musica['status'] != m_.ESCREVENDO:
        return
    anterior = musica['letra_suno'] if ajuste else None
    try:
        instrucoes, _ = _instrucoes_e_estilos(s, musica)
        letra = s.escritor.escrever(instrucoes, musica['respostas'], anterior, ajuste, idioma=_idioma(musica))
    except m_.ErroLetra as erro:
        logger.error(f"[MUSICA] Letra da música #{musica_id} falhou: {erro}")
        if anterior:
            # Ajuste que falhou: a letra anterior continua valendo (não manda a cliente refazer o quiz).
            devolve = {'ajustes_letra': musica['ajustes_letra'] - 1} \
                if devolver and musica['ajustes_letra'] > 0 else {}   # não gasta o pedido dela
            s.repositorio.atualizar(musica_id, status=m_.LETRA_PRONTA, erro=str(erro), **devolve)
            s.notificador.equipe(f'Ajuste da letra da música #{musica_id} falhou: {erro}')
            return
        s.repositorio.atualizar(musica_id, status=m_.ERRO_LETRA, erro=str(erro))
        s.notificador.equipe(f'Letra da música #{musica_id} falhou: {erro}')
        return
    s.repositorio.atualizar(musica_id, status=m_.LETRA_PRONTA, titulo=letra.titulo[:255],
                            letra_exibicao=letra.letra_exibicao, letra_suno=letra.letra_suno,
                            modelo_letra=s.escritor.modelo, erro=None)


def pedir_ajuste(s, token, ajuste):
    musica = _musica(s, token)
    _bloquear_se_expirada(musica)
    ajuste = (ajuste or '').strip()[:800]
    if musica['status'] != m_.LETRA_PRONTA or not ajuste:
        raise Recusa('Escreva o que você quer mudar na letra.')
    if musica['ajustes_letra'] >= config.LIMITE_AJUSTES_LETRA:
        raise Recusa('Você já usou todos os ajustes desta letra.')
    if not s.repositorio.trocar_status(musica['id'], m_.LETRA_PRONTA, m_.ESCREVENDO):   # clique duplo
        raise Recusa('A letra já está sendo reescrita.')
    s.repositorio.atualizar(musica['id'], ajustes_letra=musica['ajustes_letra'] + 1)
    s.agenda.escrever_letra(musica['id'], ajuste)


# ====================================================== troca automática de gerador
# docs/MUSICA.md "Troca automática de gerador". Os geradores ficam em ordem (config.GERADORES: principal, reserva).
# Toda geração começa pelo primeiro DISPONÍVEL (o disjuntor, s.saude, tira da frente o que está fora); a nova
# tentativa depois de uma falha começa por OUTRO gerador; recusa na criação passa para o próximo na hora.
# musicas.provedor = o gerador do job em andamento (quem consulta); musicas.gerador = o da prévia que ela ouve (gravado
# só quando fica pronta: a "outra versão" que falhou devolve a prévia anterior com o gerador dela). Cada geração grava
# os créditos do modelo dela (musica_geracoes).

def chave_gerador(gerador) -> str:
    """'apiframe:mureka', 'apiframe:suno', 'simulado'... (o provedor + o modelo, quando ele tem modelo)."""
    modelo = getattr(gerador, 'modelo', None)
    return f'{gerador.nome}:{modelo}' if modelo else gerador.nome


def _geradores(s) -> list:
    return list(s.geradores) or [s.gerador]


def _chave_do_job(musica) -> str | None:
    """O gerador do job desta música ('apiframe:mureka'). Job de antes da troca automática (só 'apiframe'): o modelo do
    MUSICA_APIFRAME_MODELO, que o criou — assim a nova tentativa dele também troca de gerador."""
    provedor = musica.get('provedor')
    return f'apiframe:{config.APIFRAME_MODELO}' if provedor == 'apiframe' else provedor


def _gerador_da_musica(s, musica):
    """Quem consulta o job desta música: o gerador que o criou (job antigo, só com o provedor: o 1º dele) — mesmo que
    ele tenha saído do MUSICA_GERADORES depois (s.geradores_fora), senão o job dele iria para outro provedor."""
    lista, chave = _geradores(s) + list(getattr(s, 'geradores_fora', None) or []), _chave_do_job(musica)
    return (next((g for g in lista if chave_gerador(g) == chave), None)
            or next((g for g in lista if g.nome == chave), None) or s.gerador)


# "Criar a música" roda no request (gunicorn mata aos 30 s) e a chamada à Apiframe pode levar até 23 s: só tenta o
# próximo gerador se a recusa veio rápido (5xx, conexão recusada: ~1 s). Pior caso: 3 s + 23 s.
PRAZO_TROCA_NA_CRIACAO_S = 3


def _criar_no_gerador(s, pedido, musica_id, evitar=None, no_request=True):
    """Manda compor no primeiro gerador que aceitar: (gerador, job_id). Ordem: o principal (ou, na nova tentativa, o
    principal sem `evitar`, o que acabou de falhar nesta música, que fica por último), pulando os que o disjuntor diz estarem fora — se todos
    estiverem fora, tenta assim mesmo, na ordem (é melhor que não gerar). Recusa na criação passa para o próximo; sem
    crédito (`da_conta`) pula os outros modelos do mesmo provedor. Todos recusaram: o último ErroGerador.
    `no_request` (a cliente esperando na tela; gunicorn mata aos 30 s): só tenta o próximo se a recusa veio rápida e
    para no "talvez criado" (sem resposta depois do envio: seria cobrança em dobro). No worker (nova tentativa,
    recuperação) não há pressa e a cliente vem antes: tenta todos, mesmo arriscando um job em dobro (~6 créditos)."""
    todos = _geradores(s)
    # o que acabou de falhar vai para o fim; os outros mantêm a ordem (o principal antes da reserva)
    lista = [g for g in todos if chave_gerador(g) != evitar] + [g for g in todos if chave_gerador(g) == evitar]
    saude = s.saude
    restantes, contas_sem_credito, ultimo_erro = list(lista), set(), None
    inicio = time.monotonic()
    while restantes:
        if no_request and ultimo_erro and time.monotonic() - inicio > PRAZO_TROCA_NA_CRIACAO_S:
            break   # a recusa demorou: outra chamada estouraria o request (PRAZO_TROCA_NA_CRIACAO_S)
        restantes = [g for g in restantes if g.nome not in contas_sem_credito]
        if not restantes:
            break
        gerador = next((g for g in restantes if saude is None or saude.disponivel(chave_gerador(g))), restantes[0])
        restantes.remove(gerador)
        try:
            job_id = gerador.criar(pedido, links.webhook(gerador.nome))
        except m_.ErroGerador as erro:
            ultimo_erro = erro
            logger.warning(f'[MUSICA-GERADOR] {chave_gerador(gerador)} recusou a música #{musica_id}: {erro}')
            if saude and erro.fora_do_ar:   # queda: conta para o disjuntor
                saude.falhou(chave_gerador(gerador), musica_id)
            elif saude:   # outra recusa: só devolve a vez de testar, se era desta música
                saude.liberar_sonda(chave_gerador(gerador))
            if erro.talvez_criado and no_request:
                break   # pode ter virado um job pago: outro gerador seria cobrança em dobro
            if erro.da_conta:
                contas_sem_credito.add(gerador.nome)
            continue
        if gerador is not todos[0]:
            logger.info(f'[MUSICA-GERADOR] Música #{musica_id} foi para {chave_gerador(gerador)} (reserva)')
        return gerador, job_id
    raise ultimo_erro or m_.ErroGerador('nenhum gerador configurado')


def _mandar_gerar(s, musica, motivo, evitar=None, no_request=True):
    """Pede a geração (ao gerador da vez: _criar_no_gerador). `motivo` (primeira | nova_tentativa | outra_versao |
    ajuste | recuperacao) vai para musica_geracoes, o custo no ROI, com os créditos do gerador que aceitou: só depois
    do aceite (recusa não gasta crédito). `evitar`: o gerador que acabou de falhar nesta música. `no_request`: ver
    _criar_no_gerador (False no worker e nas ferramentas)."""
    _, estilos = _instrucoes_e_estilos(s, musica)
    titulo = musica['titulo'] or idiomas.textos(_idioma(musica))['video']['titulo_padrao']   # Brasil: "Música de presente"
    pedido = regras.montar_geracao(musica['respostas'], titulo, musica['letra_suno'], estilos,
                                   _quiz.do_idioma(_idioma(musica)))
    gerador, job_id = _criar_no_gerador(s, pedido, musica['id'], evitar, no_request)
    chave = chave_gerador(gerador)
    try:   # logo depois do aceite (o crédito já foi gasto); o custo nunca pode travar a música da cliente
        s.repositorio.registrar_geracao(musica['id'], musica['produto_id'], job_id, motivo,
                                        int(getattr(gerador, 'creditos', 0) or 0), chave)
    except Exception:
        logger.exception(f"[MUSICA] Não registrou o custo da geração da música #{musica['id']} ({motivo})")
    s.repositorio.atualizar(musica['id'], status=m_.GERANDO, job_id=job_id, provedor=chave,
                            geracoes=musica['geracoes'] + 1, gerando_desde=_agora(), erro=None)
    s.agenda.consultar(musica['id'], 20)


def _anotar_resultado(s, musica, resultado):
    """O resultado do job em musica_geracoes e no disjuntor do gerador. Nunca trava a música. 'falhou' = o provedor
    disse que falhou (a Apiframe devolve os créditos: sai do custo no ROI); 'travou' e 'sem_audio' (concluído sem
    nenhuma faixa) também são falha para a música e o disjuntor, mas foram ou podem ser cobrados: contam custo."""
    chave = _chave_do_job(musica)
    falhou = resultado.status == m_.GERACAO_FALHOU
    try:
        if musica.get('job_id'):
            s.repositorio.resultado_geracao(musica['job_id'],
                                            'travou' if resultado.travou else 'sem_audio' if resultado.sem_audio
                                            else 'falhou' if falhou else 'pronta')
    except Exception:
        logger.exception(f"[MUSICA] Não gravou o resultado da geração da música #{musica['id']}")
    if s.saude and chave:
        if falhou:
            s.saude.falhou(chave, musica['id'])
        else:
            s.saude.deu_certo(chave)


def gerar(s, token, ip):
    """'Criar a música': cada geração custa crédito, então tem limite por e-mail/IP e trava contra clique duplo."""
    musica = _musica(s, token)
    _bloquear_se_expirada(musica)
    if musica['status'] != m_.LETRA_PRONTA:
        raise Recusa('Esta música já está sendo criada.')
    if s.repositorio.geracoes_recentes(musica['email'], ip) >= config.LIMITE_PREVIAS_DIA:
        raise Recusa('Você já criou várias músicas hoje. Volte amanhã para criar outra 💛', 429)
    if not s.repositorio.trocar_status(musica['id'], m_.LETRA_PRONTA, m_.GERANDO):
        raise Recusa('Esta música já está sendo criada.')
    s.repositorio.atualizar(musica['id'], job_id=None)
    try:
        _mandar_gerar(s, musica, 'primeira')
    except m_.ErroGerador as erro:
        s.repositorio.atualizar(musica['id'], status=m_.LETRA_PRONTA)
        s.notificador.equipe(f"Gerador recusou a música #{musica['id']}: {erro}")
        raise Recusa('Nosso estúdio está ocupado agora. Tente de novo em alguns minutos.', 503)


def outra_versao(s, token):
    musica = _musica(s, token)
    _bloquear_se_comprada(musica)
    _bloquear_se_expirada(musica)
    if musica['status'] != m_.PREVIA_PRONTA or musica['outras_versoes'] >= config.LIMITE_OUTRA_VERSAO:
        raise Recusa('Não dá para criar outra versão desta música.')
    if not s.repositorio.trocar_status(musica['id'], m_.PREVIA_PRONTA, m_.GERANDO):
        raise Recusa('A outra versão já está sendo criada.')
    s.repositorio.atualizar(musica['id'], job_id=None)   # para não ler o resultado da versão anterior
    try:   # contador zerado: a outra versão tem as próprias tentativas (com a troca), mesmo se a 1ª já precisou de 2
        _mandar_gerar(s, {**musica, 'geracoes': 0}, 'outra_versao')
    except m_.ErroGerador as erro:
        s.repositorio.atualizar(musica['id'], status=m_.PREVIA_PRONTA, job_id=musica['job_id'])
        s.notificador.equipe(f"Gerador recusou outra versão da música #{musica['id']}: {erro}")
        raise Recusa('Nosso estúdio está ocupado agora. Tente de novo em alguns minutos.', 503)
    s.repositorio.atualizar(musica['id'], outras_versoes=musica['outras_versoes'] + 1)   # só conta se deu certo


def consultar(s, musica_id) -> bool:
    """Tarefa: pergunta ao gerador como está. Devolve True se ainda está gerando (consultar de novo)."""
    musica = s.repositorio.por_id(musica_id)
    if not musica or musica['status'] != m_.GERANDO or not musica['job_id']:
        return False
    gerador = _gerador_da_musica(s, musica)
    # Prazo do gerador que criou o job (a kie: 3 min, para a reserva entrar logo); os outros, o MINUTOS_PARA_TRAVA.
    trava = getattr(gerador, 'minutos_para_trava', None)
    trava = trava if isinstance(trava, int) and trava > 0 else config.MINUTOS_PARA_TRAVA
    try:
        resultado = gerador.consultar(musica['job_id'])
    except Exception as erro:
        # Resposta fora do formato (ou outro erro do adaptador): conta como "ainda compondo", para a trava de
        # MINUTOS_PARA_TRAVA valer — senão a música ficaria em "gerando" para sempre, sem aviso.
        logger.exception(f"[MUSICA] Consulta ao gerador da música #{musica_id} falhou: {erro}")
        resultado = m_.ResultadoGeracao(m_.GERACAO_ANDAMENTO)
    if resultado.status == m_.GERACAO_ANDAMENTO:
        if not regras.travou(musica['gerando_desde'], _agora(), trava):
            return True
        resultado = m_.ResultadoGeracao(m_.GERACAO_FALHOU, erro=f'travou (mais de {trava} min)', travou=True)
    tratar_resultado(s, musica, resultado)
    atual = s.repositorio.por_id(musica_id)
    return bool(atual) and atual['status'] == m_.GERANDO and atual['job_id'] == musica['job_id']


def tratar_resultado(s, musica, resultado):
    if not s.repositorio.trocar_status(musica['id'], m_.GERANDO, m_.PROCESSANDO):
        return   # outro processo já está cuidando desta música
    _anotar_resultado(s, musica, resultado)

    if resultado.status == m_.GERACAO_FALHOU:
        logger.warning(f"[MUSICA] Gerador falhou na música #{musica['id']} ({_chave_do_job(musica)}): "
                       f"{resultado.erro}")
        if musica['geracoes'] < config.MAX_TENTATIVAS_GERACAO:
            try:   # a nova tentativa começa por outro gerador (troca automática)
                _mandar_gerar(s, musica, 'nova_tentativa', evitar=_chave_do_job(musica), no_request=False)
                return
            except m_.ErroGerador as erro:
                resultado = m_.ResultadoGeracao(m_.GERACAO_FALHOU, erro=str(erro))
        if musica['faixas']:
            # "Outra versão" que não saiu: a prévia anterior (arquivos intactos) continua à venda.
            s.repositorio.atualizar(musica['id'], status=m_.PREVIA_PRONTA, erro=resultado.erro)
            s.notificador.equipe(f"Outra versão da música #{musica['id']} não gerou (mantida a anterior): {resultado.erro}")
            return
        s.repositorio.atualizar(musica['id'], status=m_.ERRO, erro=resultado.erro)
        s.notificador.equipe(f"Música #{musica['id']} não gerou: {resultado.erro}")
        return

    try:
        faixas = []
        for numero, faixa in enumerate(resultado.faixas[:2], start=1):
            completa = s.arquivos.completa(musica['token'], numero)
            s.audio.baixar(faixa.url, completa)
            inicio = regras.inicio_previa(faixa.duracao, config.PREVIA_SEGUNDOS)
            s.audio.cortar_previa(completa, s.arquivos.previa(musica['token'], numero), inicio, config.PREVIA_SEGUNDOS)
            faixas.append({'numero': numero, 'duracao': faixa.duracao})
        if not faixas:
            raise RuntimeError('o gerador não devolveu nenhuma faixa')
    except Exception as erro:   # download ou corte falhou
        logger.exception(f"[MUSICA] Falha ao baixar/cortar a música #{musica['id']}")
        if regras.travou(musica['gerando_desde'], _agora(), 3 * config.MINUTOS_PARA_TRAVA):
            # Falha que persiste (ex.: link do provedor expirou): para de tentar e avisa a equipe.
            s.repositorio.atualizar(musica['id'], status=m_.ERRO, erro=str(erro)[:500])
            s.notificador.equipe(f"Música #{musica['id']} gerou, mas não deu para baixar/cortar: {erro}")
            return
        # Volta para "gerando": consultar() devolve True e a própria tarefa agenda a próxima tentativa
        # (agendar aqui também duplicaria a cadeia de consultas a cada falha).
        s.repositorio.atualizar(musica['id'], status=m_.GERANDO, erro=str(erro)[:500])
        return
    s.repositorio.atualizar(musica['id'], status=m_.PREVIA_PRONTA, faixas=faixas, erro=None,
                            gerador=_chave_do_job(musica))   # o gerador da prévia que ela vai ouvir


def aviso_do_gerador(s, provedor, corpo, cabecalhos) -> bool:
    """Webhook: o gerador avisa que terminou. Só dispara a consulta (que confere tudo de novo). O provedor da URL
    (/musica/webhook/apiframe) vale para todos os modelos dele."""
    todos = _geradores(s) + list(getattr(s, 'geradores_fora', None) or [])
    gerador = next((g for g in todos if g.nome == provedor), None)
    if not gerador:
        return False
    job_id = gerador.webhook_valido(corpo, cabecalhos)
    if not job_id:
        return False
    musica = s.repositorio.por_job(job_id)
    if musica and musica['status'] == m_.GERANDO:
        s.agenda.consultar(musica['id'])
    return True


# ================================================================== checkout

def musica_para_checkout(s, token, produto_id):
    """A música que este checkout vai vender: precisa ser do produto, estar com a prévia pronta e não comprada."""
    musica = s.repositorio.por_token(token) if token else None
    if not musica or musica['produto_id'] != produto_id:
        raise Recusa('Não encontramos a sua música. Volte para a página da prévia e clique em comprar de novo.')
    if musica['liberada_em']:
        raise Recusa('Esta música já foi comprada. Veja o seu e-mail.')
    _bloquear_se_expirada(musica)   # limpar_antigas apagou os arquivos: não há o que vender
    if musica['status'] != m_.PREVIA_PRONTA:
        raise Recusa('A sua música ainda não ficou pronta. Volte para a página da prévia.')
    return musica


def musica_para_complemento(s, token, produto_id):
    """A música do botão "transformar em clipe" (plano complemento): já comprada, deste produto e ainda sem clipe
    nenhum (nem o animado, nem o de fotos) — um clipe por música."""
    musica = s.repositorio.por_token(token) if token else None
    if not musica or musica['produto_id'] != produto_id or not musica['liberada_em']:
        raise Recusa('Não encontramos a sua música. Volte para a página da sua compra.')
    recursos = s.repositorio.recursos_da_musica(musica)
    if musica.get('clipe_pedido_id') or ANIMACAO in recursos or VIDEOCLIPE in recursos:
        raise Recusa('Esta música já tem o clipe. Veja a página da sua compra.')
    return musica


VALIDADE_CODIGO_COMPRA = 3 * 24 * 3600   # o botão gera um novo a cada visita à área da compra


def _assinatura_compra(token, expira) -> str:
    msg = f'compra:{token}:{int(expira)}'.encode()
    return hmac.new(config.SEGREDO_LINKS.encode(), msg, hashlib.sha256).hexdigest()[:24]


def codigo_compra(token, agora=None) -> str:
    """O `compra=` que o botão do clipe da área da compra põe no link do checkout: prova que o link saiu da área de
    quem comprou (só quem tem o guid a abre) sem levar o guid, que abriria a área inteira. Vale 3 dias."""
    expira = int((agora or time.time()) + VALIDADE_CODIGO_COMPRA)
    return f'{expira}.{_assinatura_compra(token, expira)}'


def comprador_para_checkout(s, codigo, token, agora=None) -> dict:
    """Nome, e-mail e WhatsApp de QUEM COMPROU a música, para o checkout do clipe comprado depois já abrir preenchido.
    Só com o `codigo_compra` desta música, ainda válido: o token sozinho não basta, porque ele vai também para quem
    ganhou o presente (página do presente, QR). Os dados são do pedido que pagou a música — nunca os de quem ganhou
    (presente_*). Não confere = {} (o checkout abre em branco). Só leitura."""
    expira, _, assinatura = (codigo or '').partition('.')
    if (config.SEGREDO_LINKS == config.SEGREDO_PADRAO   # segredo conhecido (repo público): qualquer um assinaria
            or not token or not expira.isdigit() or int(expira) < (agora or time.time())
            or not hmac.compare_digest(assinatura, _assinatura_compra(token, int(expira)))):
        return {}
    musica = s.repositorio.por_token(token)
    pedido = s.repositorio.pedido_pago(musica['pedido_id']) if musica and musica['liberada_em'] else None
    if not pedido:
        return {}
    return {'nome': pedido.get('contact_name') or '', 'email': pedido.get('email') or musica.get('email') or '',
            'whatsapp': regras.celular_br(musica.get('whatsapp'))}


def vincular_complemento(s, token, pedido_id, produto_id):
    """Liga o pedido do clipe à música já comprada (musica_pedidos: uma música pode ter vários pedidos)."""
    musica = musica_para_complemento(s, token, produto_id)
    s.repositorio.vincular_pedido(musica['id'], pedido_id, herdar_campanha=False)
    return musica


def vincular_ao_pedido(s, token, pedido_id, produto_id, whatsapp=None, ddi='55'):
    """Grava qual música o pedido compra e o WhatsApp do checkout (é para ele que vai o "música pronta"):
    - número válido: é o que vale;
    - campo vazio: apaga o gravado só se o checkout o mostrou preenchido (celular_br) e ela o tirou — pode não querer
      mensagens. Um número que o campo não mostra (de outro país) não some por isso;
    - número que não serve para WhatsApp (fixo, incompleto) ou o campo ausente (None): fica o que estava."""
    musica = musica_para_checkout(s, token, produto_id)
    s.repositorio.vincular_pedido(musica['id'], pedido_id)
    if whatsapp is None:
        return musica
    numero = regras.telefone_whatsapp(whatsapp, ddi)
    if numero:
        s.repositorio.atualizar(musica['id'], whatsapp=numero)
    elif not str(whatsapp).strip() and regras.celular_br(musica['whatsapp']):
        s.repositorio.atualizar(musica['id'], whatsapp=None)
    return musica


# ============================================================ depois de pagar

def _liberar_clipe_avulso(s, musica, pedido_id) -> bool:
    """Pedido do botão "transformar em clipe" (só o clipe, de uma música já comprada): marca o clipe como pago por
    ele. Não mexe na liberação da música (marcar_liberada: seria o falso "paga de novo"). A área da compra mostra o
    clipe pelos itens dos pedidos pagos da música (recursos_da_musica), com ou sem esta marca."""
    if not musica['liberada_em']:
        s.notificador.equipe(f"Pedido #{pedido_id} pagou o clipe da música #{musica['id']}, que não está paga: conferir")
        return False
    if s.repositorio.marcar_clipe_pago(musica['id'], pedido_id):
        logger.info(f"[MUSICA] Clipe animado da música #{musica['id']} liberado pelo pedido #{pedido_id}")
        if config.WHATSAPP_CLIPE_LIBERADO and regras.telefone_whatsapp(musica['whatsapp']):
            s.agenda.whatsapp_clipe(musica['id'], pedido_id)   # clipe_liberado, em tarefa própria
        return True
    if musica.get('clipe_pedido_id') and musica['clipe_pedido_id'] != pedido_id:
        s.notificador.equipe(f"Clipe da música #{musica['id']} pago de novo pelo pedido #{pedido_id} "
                             f"(já pago pelo #{musica['clipe_pedido_id']}): avaliar devolução")
    return False


def liberar_do_pedido(s, pedido_id) -> bool:
    """Ponto único (tasks.enviar_email_entrega + reconciliação): pedido pago com item de música libera a música.
    Idempotente. Devolve True se liberou agora."""
    recursos = s.repositorio.recursos_do_pedido(pedido_id)
    musica = s.repositorio.do_pedido(pedido_id)
    if not recursos & {MUSICA, ANIMACAO, VIDEOCLIPE} and not musica:
        return False   # pedido de e-book (o pedido do clipe comprado depois só tem 'animacao')
    pedido = s.repositorio.pedido_pago(pedido_id)
    if not pedido:
        return False
    if not musica:
        s.notificador.equipe(f'Pedido #{pedido_id} pago com música, mas sem música ligada a ele')
        return False
    if ANIMACAO in recursos and MUSICA not in recursos:
        return _liberar_clipe_avulso(s, musica, pedido_id)
    if musica.get('arquivos_apagados_em') and not musica['liberada_em']:
        # Pagou depois que a limpeza apagou os arquivos (PIX estático pago tarde, raro): liberar mandaria uma área da
        # compra sem áudio. Fica sem liberar (fora da reconciliação: pagas_sem_liberar) para o atendimento refazer
        # pelo admin ou devolver.
        s.notificador.equipe(f"Pedido #{pedido_id} pago depois que a prévia da música #{musica['id']} expirou "
                             f"(arquivos apagados): refazer pelo admin ou devolver")
        return False
    if not s.repositorio.marcar_liberada(musica['id'], pedido_id):
        if musica['liberada_em'] and musica['pedido_id'] != pedido_id:
            s.notificador.equipe(f"Música #{musica['id']} paga de novo pelo pedido #{pedido_id} "
                                 f"(já liberada pelo #{musica['pedido_id']}): avaliar devolução")
        return False
    logger.info(f"[MUSICA] Música #{musica['id']} liberada pelo pedido #{pedido_id} ({sorted(recursos)})")
    if ANIMACAO in recursos:
        s.repositorio.marcar_clipe_pago(musica['id'], pedido_id)   # um clipe por música (o botão some)
    if MUSICA not in recursos:
        # O checkout gravou a música do pedido (musica_pedidos), mas não os itens (falha no criar_itens_pedido_web):
        # a música sai mesmo assim; videoclipe/QR/presente dependem dos itens — o atendimento confere.
        s.notificador.equipe(f"Pedido #{pedido_id} pago sem os itens gravados: música #{musica['id']} liberada, "
                             "mas conferir videoclipe/QR/entrega comprados")
    if regras.telefone_whatsapp(musica['whatsapp']):
        s.agenda.whatsapp_comprador(musica['id'])   # musica_pronta, em tarefa própria (com novas tentativas)
    return True


def _ja_mandou(musica) -> bool:
    """O aviso de quem comprou saiu e não há troca a fazer: tem wamid e não é um com vídeo que a Meta disse que falhou
    (o musica_pronta que falhou não tem troca: fica o e-mail)."""
    return bool(musica['comprador_wa_msg_id']) and not (
        musica.get('comprador_wa_status') == 'falhou'
        and (musica.get('comprador_wa_modelo') or regras.MUSICA_PRONTA) != regras.MUSICA_PRONTA)


def whatsapp_comprador(s, musica_id):
    """Tarefa: o aviso de "música pronta" para quem comprou (o WhatsApp do checkout), assim que a música é liberada.
    O template sai do que a música tem (regras.modelo_musica_pronta): com vídeo (oferta do clipe ou como criar o
    clipe) e botão para a área da compra, ou o `musica_pronta` só texto ({{3}} = o link). {{1}} primeiro nome de quem
    pagou, {{2}} para quem ("sua mãe Helena"). Se a Meta avisar que o com vídeo falhou (webhook_whatsapp), esta
    mesma tarefa roda de novo e manda o `musica_pronta`: ela nunca fica sem o link.
    Status 'falhou' = troca: ele fica até o musica_pronta sair (wamid gravado), então a nova tentativa da tarefa (erro
    passageiro) continua na troca e nunca volta ao com vídeo.
    Idempotente: não manda duas vezes (reservar_aviso_comprador barra duas tarefas ao mesmo tempo). Erro transitório
    sobe para a tarefa tentar de novo."""
    musica = s.repositorio.por_id(musica_id)
    # Normaliza na leitura: músicas do quiz antigo gravaram o WhatsApp só com DDD (sem o 55)
    telefone = regras.telefone_whatsapp(musica['whatsapp']) if musica else ''
    if not musica or not musica['liberada_em'] or not telefone or _ja_mandou(musica):
        return
    if not idiomas.whatsapp_ativo(_idioma(musica)):
        return   # o template é em português: fora do Brasil, só quando houver o do idioma (Fase 2, passo 2)
    troca = musica.get('comprador_wa_status') == 'falhou'
    pedido = s.repositorio.pedido_pago(musica['pedido_id']) or {}
    nome = regras.primeiro_nome(pedido.get('contact_name'), musica['respostas'].get('de')) or 'tudo bem'
    para_quem = regras.para_quem_com_relacao(musica['respostas'])
    if troca or not pedido.get('guid'):
        modelo = regras.MUSICA_PRONTA
    else:
        recursos = s.repositorio.recursos_da_musica(musica)
        preco = None if ANIMACAO in recursos else s.repositorio.preco_clipe_avulso(musica['produto_id'])
        modelo = regras.modelo_musica_pronta(recursos, bool(musica.get('clipe_pedido_id')), preco)
    if modelo == regras.MUSICA_PRONTA:
        link = links.compra(pedido.get('guid'), pedido.get('dns_origem') or musica['dominio'], _idioma(musica))
        variaveis, botao_url = [nome, para_quem, link], None
    else:
        variaveis, botao_url = [nome, para_quem], pedido['guid']
    # Antes do envio: reserva (só uma tarefa passa) e deixa o envio em andamento visível (sem wamid, com a hora) para o
    # aviso da Meta que chegar antes de o wamid ser gravado (comprador_wa_sem_wamid → segunda leitura em 1 min).
    if not s.repositorio.reservar_aviso_comprador(musica_id, musica.get('comprador_wa_reserva') or 0, modelo, troca):
        logger.info(f"[MUSICA] Aviso de quem comprou da música #{musica_id} já está saindo por outra tarefa")
        return
    try:
        wamid = s.notificador.whatsapp(telefone, modelo, variaveis, produto_id=musica['produto_id'],
                                       botao_url=botao_url)
    except ErroPassageiro:
        raise   # a tarefa tenta de novo (o mesmo modelo; na troca, o 'falhou' ficou e continua na troca)
    except Exception as erro:
        if modelo == regras.MUSICA_PRONTA:
            raise
        # A Meta recusou o com vídeo já no envio (4xx: parâmetro, cabeçalho, template pausado...): o musica_pronta sai
        # agora, nesta mesma execução — antes desta mudança ela sempre recebia o só texto; nunca fica sem nada.
        logger.warning(f"[MUSICA] {modelo} da música #{musica_id} recusado no envio ({erro}); vai o musica_pronta")
        s.repositorio.atualizar(musica_id, comprador_wa_status='falhou', comprador_wa_erro=f'envio: {erro}'[:255])
        return whatsapp_comprador(s, musica_id)
    if wamid:
        s.repositorio.atualizar(musica_id, comprador_wa_msg_id=wamid, comprador_wa_status='enviado')
        if troca:
            logger.info(f"[MUSICA] musica_pronta da música #{musica_id} saiu no lugar do aviso com vídeo que falhou")


def whatsapp_clipe(s, musica_id, pedido_id):
    """Tarefa: o `clipe_liberado` para quem comprou o clipe depois (pedido do plano complemento, já pago e marcado em
    _liberar_clipe_avulso). {{1}} primeiro nome; botão para a área da compra pelo guid do pedido do clipe (ela abre pelo
    guid de qualquer pedido pago da música). Só com MUSICA_WA_CLIPE_LIBERADO=1 (template aprovado). Idempotente."""
    if not config.WHATSAPP_CLIPE_LIBERADO:
        return
    musica = s.repositorio.por_id(musica_id)
    telefone = regras.telefone_whatsapp(musica['whatsapp']) if musica else ''
    if not musica or not telefone or musica.get('clipe_wa_msg_id') or musica.get('clipe_pedido_id') != pedido_id:
        return
    if not idiomas.whatsapp_ativo(_idioma(musica)):
        return
    pedido = s.repositorio.pedido_pago(pedido_id)
    if not pedido or not pedido.get('guid'):
        return
    compra_musica = s.repositorio.pedido_pago(musica['pedido_id']) or {}
    nome = regras.primeiro_nome(pedido.get('contact_name') or compra_musica.get('contact_name'),
                                musica['respostas'].get('de')) or 'tudo bem'
    wamid = s.notificador.whatsapp(telefone, 'clipe_liberado', [nome], produto_id=musica['produto_id'],
                                   botao_url=pedido['guid'])
    if wamid:
        s.repositorio.atualizar(musica_id, clipe_wa_msg_id=wamid, clipe_wa_em=_agora())


class Aguardando(Recusa):
    """O pedido da página da música ainda espera o Pix (1002): a página mostra a espera (sem nada da música) e confere
    sozinha até o banco confirmar."""

    def __init__(self, pedido, musica):
        super().__init__('Aguardando a confirmação do pagamento.', 402)
        self.pedido, self.musica = pedido, musica


ESTADO_AGUARDANDO_PIX = 1002


def compra(s, guid):
    """(pedido, música, recursos) da área de quem comprou; Recusa se o pedido não está pago ou não tem música, e
    Aguardando se ele ainda espera o Pix (a tela do Pix leva para cá depois de 8 min sem confirmação)."""
    pedido = s.repositorio.pedido_por_guid(guid) if guid else None
    if pedido and pedido['estado_id'] == ESTADO_AGUARDANDO_PIX:
        musica = s.repositorio.do_pedido(pedido['id'])
        if musica:
            raise Aguardando(pedido, musica)
    if not pedido or pedido['estado_id'] != 1000:
        raise Recusa('Não encontramos esta compra.', 404)
    musica = s.repositorio.do_pedido(pedido['id'])
    if not musica:
        raise Recusa('Não encontramos esta compra.', 404)
    if not musica['liberada_em']:
        liberar_do_pedido(s, pedido['id'])   # rede de segurança: pagou e a liberação ainda não rodou
        musica = s.repositorio.do_pedido(pedido['id'])
        if not musica['liberada_em']:
            raise Recusa('A sua música está sendo liberada. Tente de novo em alguns minutos.', 409)
    # Os itens da música, não só os deste pedido: o clipe comprado depois (outro pedido) aparece pelos dois links
    return pedido, musica, s.repositorio.recursos_da_musica(musica)


def musica_liberada(s, token):
    """A música da página do presente (/musica/m/<token>) e o que o pedido comprou."""
    musica = s.repositorio.por_token(token) if token else None
    if not musica or not musica['liberada_em'] or not musica['pedido_id']:
        raise Recusa('Não encontramos esta música.', 404)
    return musica, s.repositorio.recursos_da_musica(musica)


def pode_mudar_de(musica) -> bool:
    """Quem comprou pode corrigir o "Seu nome" ao agendar a entrega: fora do "Para mim" (lá é a própria pessoa) e só
    antes de algum canal sair — senão o e-mail e o WhatsApp do mesmo presente diriam remetentes diferentes."""
    algum_saiu = musica['presente_thread_id'] or musica['presente_wa_status'] in ('enviado', 'entregue')
    return not algum_saiu and musica['respostas'].get('para_quem') != _quiz.do_idioma(_idioma(musica)).PARA_MIM


def pode_qrcode(recursos):
    return QRCODE in recursos


def agendar_presente(s, guid, nome, email, mensagem, quando, whatsapp=None, confirmo=False, de=None):
    """Entrega para quem recebe (order bump), por e-mail e/ou WhatsApp. `quando` None = enviar agora. `de`: o nome de
    quem dá o presente, corrigível aqui (vai na mensagem: "<de> fez uma música para você"); vazio mantém o do quiz."""
    _, musica, recursos = compra(s, guid)
    if ENTREGA_EMAIL not in recursos:
        raise Recusa('A entrega para quem vai receber não faz parte desta compra.', 403)
    ja_foi = musica['presente_enviado_em'] and not musica['presente_falhou_em'] and musica['presente_wa_status'] != 'falhou'
    if ja_foi:
        raise Recusa('Esta música já foi enviada.')   # depois de não chegar, ela pode corrigir e tentar de novo
    nome, email = (nome or '').strip()[:120], (email or '').strip()[:200]
    digitado = (whatsapp or '').strip() if idiomas.whatsapp_ativo(_idioma(musica)) else ''
    whatsapp = regras.telefone_whatsapp(digitado)
    if digitado and not whatsapp:
        raise Recusa('Confira o WhatsApp de quem vai receber (com DDD).')
    erro = regras.validar_presente(nome, email, quando, _agora(), whatsapp=whatsapp)
    if erro:
        raise Recusa(erro)
    if whatsapp and not confirmo:
        raise Recusa('Confirme que o WhatsApp é de quem vai receber.')
    campos = dict(presente_nome=nome, presente_mensagem=(mensagem or '').strip()[:500] or None, presente_em=quando,
                  presente_enviado_em=None)
    de = ' '.join((de or '').split())[:80]
    if de and ('@' in de or any(c.isdigit() for c in de)):
        raise Recusa('Confira o seu nome.')
    if de and de != musica['respostas'].get('de') and pode_mudar_de(musica):
        s.repositorio.mudar_de(musica['id'], de)   # só o campo (JSON_SET): não desfaz uma troca do admin ao mesmo tempo
        # A mensagem da entrega sai certa; a letra foi escrita com o nome antigo e pode citá-lo ("Com amor, Rose"):
        # a equipe confere e, se for o caso, refaz pelo admin (Músicas vendidas).
        s.notificador.equipe(f"Música #{musica['id']}: quem comprou corrigiu o \"Seu nome\" de "
                             f"\"{musica['respostas'].get('de') or '—'}\" para \"{de}\" ao agendar a entrega. "
                             "Conferir se a letra cita o nome antigo.")
    # Depois de um canal não chegar, ela corrige e tenta de novo: o canal que já saiu não sai outra vez
    # (_nao_chegou limpa o thread do e-mail devolvido; o WhatsApp só fica 'enviado'/'entregue' depois de sair)
    if not (musica['presente_thread_id'] and not musica['presente_falhou_em']):
        campos.update(presente_email=email or None, presente_tentativas=0, presente_thread_id=None,
                      presente_falhou_em=None)
    if musica['presente_wa_status'] not in ('enviado', 'entregue'):
        campos.update(presente_whatsapp=whatsapp or None, presente_wa_msg_id=None, presente_wa_status=None,
                      presente_wa_entregue_em=None, presente_wa_link_em=None)
    s.repositorio.atualizar(musica['id'], **campos)
    if not quando:
        s.agenda.enviar_presentes()


def _email_de_quem_comprou(s, musica):
    pedido = s.repositorio.pedido_pago(musica['pedido_id']) if musica['pedido_id'] else None
    return (pedido or {}).get('email') or musica['email']


def enviar_presentes(s) -> int:
    """Tarefa (beat a cada 5 min e logo após 'enviar agora'): presentes cujo horário chegou, por e-mail (com cópia
    para quem comprou e as novas tentativas de _nao_chegou) e/ou WhatsApp (template presente_surpresa, uma vez).
    Cada canal só sai se ainda não saiu: a nova tentativa do e-mail nunca reenvia o WhatsApp."""
    enviados = 0
    for musica in s.repositorio.presentes_para_enviar():
        if not s.repositorio.marcar_presente_enviado(musica['id']):
            continue   # outra execução pegou este
        if musica['presente_whatsapp'] and not musica['presente_wa_msg_id'] and _wa_por_sair(musica):
            enviados += _presente_whatsapp(s, musica)
        if not musica['presente_email'] or musica['presente_thread_id'] or musica['presente_falhou_em']:
            continue
        tentativa = (musica['presente_tentativas'] or 0) + 1
        idioma = _idioma(musica)
        assunto, corpo = mensagens.presente(musica['presente_nome'],
                                            musica['respostas'].get('de') or idiomas.texto(idioma, 'emails.alguem_especial'),
                                            musica['titulo'] or idiomas.texto(idioma, 'emails.sua_musica'),
                                            musica['presente_mensagem'], links.presente(musica), idioma,
                                            link_outra=(convite := link_outra_musica(s, musica, 'email-presente'))['endereco'])
        try:
            thread_id = s.notificador.email(musica['produto_id'], musica['presente_email'], assunto, corpo,
                                            cc=_email_de_quem_comprou(s, musica))
        except Exception as erro:
            _apagar_link_se(s, convite)
            logger.exception(f"[MUSICA] Falha ao enviar o presente da música #{musica['id']} (envio {tentativa})")
            s.repositorio.atualizar(musica['id'], presente_tentativas=tentativa)
            _nao_chegou(s, s.repositorio.por_id(musica['id']), f'erro no envio: {erro}')
            continue
        s.repositorio.atualizar(musica['id'], presente_tentativas=tentativa, presente_thread_id=thread_id)
        enviados += 1
    return enviados


def _wa_por_sair(musica):
    """WhatsApp do presente ainda por sair: nunca tentado ou com erro passageiro ('erro1'..'erro3')."""
    status = musica['presente_wa_status'] or ''
    return not status or status.startswith('erro')


WA_TENTATIVAS = 3   # erro passageiro da Meta no presente_surpresa: tenta de novo nas próximas rodadas (5 em 5 min)


def _presente_whatsapp(s, musica) -> int:
    """Template `presente_surpresa` para quem ganha: {{1}} quem ganha, {{2}} quem mandou, e no botão "Ouvir minha
    música" a etiqueta (payload) = token da música — é por ela que o toque no botão acha a música certa.
    Não chegou (erro ou WhatsApp desligado, no geral ou no idioma da música): quem comprou recebe o botão para mandar
    pelo WhatsApp dela."""
    if not idiomas.whatsapp_ativo(_idioma(musica)):
        _presente_whatsapp_falhou(s, musica, 'WhatsApp da Música desligado no idioma da música')
        return 0
    try:
        wamid = s.notificador.whatsapp(musica['presente_whatsapp'], 'presente_surpresa',
                                       [musica['presente_nome'], musica['respostas'].get('de')
                                        or idiomas.texto(_idioma(musica), 'emails.alguem_especial')],
                                       payload_botao=musica['token'], produto_id=musica['produto_id'])
    except ErroPassageiro as erro:
        feitas = int((musica['presente_wa_status'] or 'erro0')[4:] or 0) + 1
        if feitas < WA_TENTATIVAS:
            logger.warning(f"[MUSICA] WhatsApp do presente da música #{musica['id']}: erro passageiro ({erro}); "
                           f"tentativa {feitas + 1} de {WA_TENTATIVAS} na próxima rodada")
            s.repositorio.atualizar(musica['id'], presente_wa_status=f'erro{feitas}', presente_enviado_em=None)
            return 0
        _presente_whatsapp_falhou(s, musica, f'erro passageiro {feitas} vezes: {erro}')
        return 0
    except Exception as erro:
        logger.exception(f"[MUSICA] WhatsApp do presente da música #{musica['id']} não saiu")
        _presente_whatsapp_falhou(s, musica, f'erro no envio: {erro}')
        return 0
    if not wamid:
        _presente_whatsapp_falhou(s, musica, 'WhatsApp da Música desligado')
        return 0
    s.repositorio.atualizar(musica['id'], presente_wa_msg_id=wamid, presente_wa_status='enviado')
    return 1


def link_outra_musica(s, musica, origem, dominio=None) -> dict:
    """O link do P.S. "faça uma para outra pessoa" (docs/MUSICA.md "Recompra e indicação"): {'endereco', 'id'} do link
    curto marcado `recompra-<origem>` (conta o envio e o clique) para a landing com ?origem=. Se o link curto falhar,
    o link direto (id None): o e-mail nunca depende da medição. Sem domínio (o link não abriria), endereco ''
    e o e-mail sai sem o P.S. Quem envia apaga o link se o e-mail não sair (`_apagar_link_se`)."""
    dominio = dominio or musica.get('dominio')
    destino = links.outra_musica(dominio, _idioma(musica), origem)
    if not destino.startswith('http'):
        return {'endereco': '', 'id': None}
    try:
        link = s.notificador.link_recompra(destino, links.base(dominio), origem, musica['id'])
        return {'endereco': link['endereco'], 'id': link['id']}
    except Exception as erro:
        logger.warning(f"[MUSICA] Link curto do convite ({origem}) da música #{musica['id']} falhou: {erro}")
        return {'endereco': destino, 'id': None}


def _apagar_link_se(s, link):
    """O e-mail com o P.S. não saiu: o link do convite não conta como envio."""
    if link and link.get('id'):
        try:
            s.notificador.apagar_link(link['id'])
        except Exception:
            logger.exception(f"[MUSICA] Não apagou o link do convite #{link['id']}")


def _presente_whatsapp_falhou(s, musica, motivo):
    if not s.repositorio.marcar_presente_wa(musica['id'], 'falhou'):
        return   # já tratado (o aviso da Meta pode chegar repetido)
    pedido = s.repositorio.pedido_pago(musica['pedido_id']) if musica['pedido_id'] else None
    link = (links.compra((pedido or {}).get('guid'), (pedido or {}).get('dns_origem') or musica['dominio'],
                         _idioma(musica)) + '/enviar') if pedido else links.presente(musica)
    assunto, corpo = mensagens.presente_whatsapp_nao_chegou(musica['presente_nome'], link, _idioma(musica))
    try:
        s.notificador.email(musica['produto_id'], _email_de_quem_comprou(s, musica), assunto, corpo)
    except Exception:
        logger.exception(f"[MUSICA] Falha ao avisar quem comprou a música #{musica['id']}")
    s.notificador.equipe(f"WhatsApp do presente da música #{musica['id']} não chegou ({motivo}); quem comprou foi avisado")


def _presente_whatsapp_chegou(s, musica):
    if not s.repositorio.marcar_presente_wa(musica['id'], 'entregue'):
        return   # já avisado (a Meta manda "entregue" e depois "lido")
    de, para = musica['respostas'].get('de') or '', musica['presente_nome'] or ''
    pedido = s.repositorio.pedido_pago(musica['pedido_id']) if musica['pedido_id'] else None
    nome = regras.primeiro_nome((pedido or {}).get('contact_name'), de) or de
    telefone = regras.telefone_whatsapp(musica['whatsapp'])
    if telefone and idiomas.whatsapp_ativo(_idioma(musica)):
        try:
            if s.notificador.whatsapp(telefone, 'entrega_feita', [nome, para], produto_id=musica['produto_id']):
                return
        except Exception:
            logger.exception(f"[MUSICA] entrega_feita da música #{musica['id']} não saiu; vai por e-mail")
    convite = None
    try:
        convite = link_outra_musica(s, musica, 'email-presente-chegou', (pedido or {}).get('dns_origem'))
        assunto, corpo = mensagens.presente_chegou(nome, para, _idioma(musica), link_outra=convite['endereco'])
        s.notificador.email(musica['produto_id'], _email_de_quem_comprou(s, musica), assunto, corpo)
    except Exception:
        _apagar_link_se(s, convite)
        logger.exception(f"[MUSICA] Falha ao avisar quem comprou que o presente da música #{musica['id']} chegou")


def webhook_whatsapp(s, valor, ultima_tentativa=False) -> None:
    """O que chegou no número só de avisos da Música (o orquestrador desvia para cá; nunca vira lead):
    - status do presente_surpresa: entregue/lido → avisa quem comprou (uma vez); falhou → botão para ela mandar;
    - status do "música pronta" de quem comprou: grava; o com vídeo que falhou dá lugar ao musica_pronta;
    - toque em "Ouvir minha música" (payload = token) vindo de quem ganhou → manda o link (no máximo 1 vez por hora);
    - qualquer outra mensagem é ignorada: o número não responde (o próprio template diz isso).
    O aviso da Meta pode chegar antes de o wamid ser gravado (o "failed" vem logo depois do envio): o que não achou
    música é lido de novo daqui a 1 min, uma vez só (`ultima_tentativa`)."""
    reler = []
    for st in valor.get('statuses') or []:
        musica = s.repositorio.por_wamid_presente(st.get('id') or '')
        if not musica:
            comprador = s.repositorio.por_wamid_comprador(st.get('id') or '')
            if comprador:
                _status_whatsapp_comprador(s, comprador, st)
            elif (ultima_tentativa and st.get('status') == 'failed'
                    and s.repositorio.comprador_wa_sem_wamid(st.get('recipient_id') or '')):
                logger.warning(f"[MUSICA] Falha da Meta para ...{(st.get('recipient_id') or '')[-4:]} chegou antes do "
                               "wamid do aviso de quem comprou, também na segunda leitura: a troca pelo musica_pronta "
                               "não sai sozinha — conferir comprador_wa_* em musicas")
            elif (not ultima_tentativa and st.get('status') in ('delivered', 'read', 'failed')
                    and (s.repositorio.presente_wa_sem_wamid(st.get('recipient_id') or '')
                         or s.repositorio.comprador_wa_sem_wamid(st.get('recipient_id') or ''))):
                reler.append(st)
            continue
        if st.get('status') in ('delivered', 'read'):
            _presente_whatsapp_chegou(s, musica)
        elif st.get('status') == 'failed':
            erros = '; '.join(str(e.get('title') or e.get('code')) for e in st.get('errors') or [])
            _presente_whatsapp_falhou(s, musica, f'a Meta não entregou ({erros or "sem detalhe"})')
    if reler:
        s.agenda.reler_status_whatsapp(reler, 60)
    for msg in valor.get('messages') or []:
        payload = ((msg.get('button') or {}).get('payload')
                   or ((msg.get('interactive') or {}).get('button_reply') or {}).get('id') or '')
        musica = s.repositorio.por_token(payload) if payload else None
        de = msg.get('from') or ''
        if not musica or not musica['presente_whatsapp'] or not regras.mesmo_telefone(de, musica['presente_whatsapp']):
            logger.info(f"[MUSICA] Mensagem no número de avisos ignorada (tipo {msg.get('type')}, de {de[-4:]})")
            continue
        ultimo = musica['presente_wa_link_em']
        if ultimo and _agora() - ultimo < timedelta(hours=1):
            continue
        try:
            s.notificador.whatsapp_texto(de, mensagens.link_do_presente(
                musica['presente_nome'], musica['respostas'].get('de') or '', links.presente(musica), _idioma(musica)),
                produto_id=musica['produto_id'])
            s.repositorio.atualizar(musica['id'], presente_wa_link_em=_agora())
        except Exception:
            logger.exception(f"[MUSICA] Falha ao mandar o link do presente da música #{musica['id']}")


_STATUS_COMPRADOR = {'delivered': 'entregue', 'read': 'lido', 'failed': 'falhou'}


def _status_whatsapp_comprador(s, musica, st):
    """Aviso da Meta sobre o "música pronta" de quem comprou: grava o status; a falha de um aviso com vídeo (limite de
    marketing, vídeo que a Meta não baixou, bloqueio...) manda o musica_pronta no lugar — uma vez (marcar_comprador_wa
    só muda o status do wamid do último envio)."""
    status = _STATUS_COMPRADOR.get(st.get('status'))
    if not status:
        return
    erro = None
    if status == 'falhou':
        erro = '; '.join(f"{e.get('code')} {e.get('title') or ''}".strip() for e in st.get('errors') or [])[:255] or None
    if not s.repositorio.marcar_comprador_wa(musica['id'], st.get('id'), status, erro):
        return
    if status == 'falhou':
        modelo = musica.get('comprador_wa_modelo') or regras.MUSICA_PRONTA
        logger.warning(f"[MUSICA] {modelo} da música #{musica['id']} não foi entregue pela Meta ({erro or 'sem detalhe'})")
        if modelo != regras.MUSICA_PRONTA:
            s.agenda.whatsapp_comprador(musica['id'])   # sai o musica_pronta (só texto, utilidade)


def presente_devolvido(s, thread_id, recusados) -> bool:
    """A leitura da caixa do admin@ (fluxo_email_conversas) achou uma devolução (mailer-daemon). Se for de um
    presente da Música, agenda a próxima tentativa. `recusados` = endereços que a devolução diz que recusaram
    (vazio: ela não disse). True se a devolução era nossa."""
    recusados = {e.strip().lower() for e in recusados or ()}
    musica = s.repositorio.presente_por_devolucao(thread_id, sorted(recusados))
    if not musica or not musica['presente_enviado_em']:
        return False
    if recusados and musica['presente_email'].lower() not in recusados:
        # Quem recusou não foi quem recebe: foi a cópia de quem comprou que voltou (ela vai no mesmo thread).
        # O presente em si chegou — nada a reenviar.
        logger.info(f"[MUSICA] Devolução no thread do presente #{musica['id']} é da cópia de quem comprou; ignorada")
        return True
    _nao_chegou(s, musica, 'devolvido pelo servidor de quem recebe (caixa lotada ou endereço com problema)')
    return True


def _nao_chegou(s, musica, motivo):
    """Até PRESENTE_MAX_TENTATIVAS envios, com as esperas de PRESENTE_ESPERAS_HORAS; depois, avisa quem comprou."""
    feitas = musica['presente_tentativas'] or 0
    if feitas < config.PRESENTE_MAX_TENTATIVAS:
        espera = config.PRESENTE_ESPERAS_HORAS[min(max(feitas, 1), len(config.PRESENTE_ESPERAS_HORAS)) - 1]
        s.repositorio.atualizar(musica['id'], presente_enviado_em=None, presente_thread_id=None,
                                presente_em=_agora() + timedelta(hours=espera))
        logger.warning(f"[MUSICA] Presente da música #{musica['id']} não chegou ({motivo}); "
                       f"envio {feitas + 1} de {config.PRESENTE_MAX_TENTATIVAS} em {espera} h")
        return
    s.repositorio.atualizar(musica['id'], presente_falhou_em=_agora())
    assunto, corpo = mensagens.presente_nao_entregue(musica['presente_nome'], musica['presente_email'],
                                                     links.presente(musica), feitas, _idioma(musica))
    try:
        s.notificador.email(musica['produto_id'], _email_de_quem_comprou(s, musica), assunto, corpo)
    except Exception:
        logger.exception(f"[MUSICA] Falha ao avisar quem comprou a música #{musica['id']}")
    s.notificador.equipe(f"Presente da música #{musica['id']} não chegou para {musica['presente_email']} depois de "
                         f"{feitas} envios ({motivo}); quem comprou foi avisado")


def _compra_com_video(s, guid):
    _, musica, recursos = compra(s, guid)
    if VIDEOCLIPE not in recursos:
        raise Recusa('O videoclipe não faz parte desta compra.', 403)
    if musica['video_status'] == 'fazendo':
        raise Recusa('O vídeo já está sendo feito.', 409)   # não é problema da foto: a página só pula foto em 413/422
    return musica


def receber_foto(s, guid, arquivo, primeira):
    """Videoclipe (plano com vídeo): UMA foto por requisição (cada uma fica bem abaixo do limite de 1 MB do nginx;
    o navegador reduz antes de enviar). `primeira` recomeça a seleção. Devolve quantas fotos já estão guardadas."""
    musica = _compra_com_video(s, guid)
    pasta = s.arquivos.pasta_video(musica['token']) / 'fotos'
    if primeira:
        shutil.rmtree(pasta, ignore_errors=True)
    pasta.mkdir(parents=True, exist_ok=True)
    guardadas = len(list(pasta.glob('*.jpg')))
    if guardadas >= s.video.max_fotos:
        raise Recusa(f'Escolha até {s.video.max_fotos} fotos.')
    destino = pasta / f'{guardadas:02d}.jpg'
    try:
        s.video.preparar_foto(arquivo, destino)
    except Exception as erro:
        destino.unlink(missing_ok=True)   # meio arquivo entraria na contagem e na montagem
        if isinstance(erro, OSError) and erro.errno:
            raise   # disco cheio, permissão: problema nosso (500), não da foto dela
        logger.warning(f"[MUSICA] Foto {guardadas} da música #{musica['id']} não abriu")
        # 422 = só ESTA foto: a página deixa a foto de fora e segue com as outras (400 é erro de verdade)
        raise Recusa('Não conseguimos abrir uma das fotos. Use fotos em JPG ou PNG.', 422)
    return guardadas + 1


def iniciar_video(s, guid, versao, com_legenda):
    """Depois das fotos: agenda a montagem (fila baixa: ocupa o processador ~2 min)."""
    musica = _compra_com_video(s, guid)
    if not list((s.arquivos.pasta_video(musica['token']) / 'fotos').glob('*.jpg')):
        raise Recusa('Escolha pelo menos uma foto.')
    # Troca condicional: duas montagens ao mesmo tempo (outra aba, a recuperação) estragariam o mesmo arquivo.
    if not s.repositorio.comecar_video(musica['id'], video_versao=2 if versao == 2 else 1,
                                       video_legenda=1 if com_legenda else 0, video_erro=None):
        raise Recusa('O vídeo já está sendo feito.', 409)
    s.agenda.fazer_video(musica['id'])


def fotos_guardadas(s, musica) -> int:
    """Fotos que ela já mandou para um vídeo que nunca começou (saiu da página no meio do envio, uma foto travou):
    a área da compra oferece "criar o vídeo com essas fotos" sem escolher de novo. Zero se o vídeo já foi feito,
    está sendo feito ou deu erro (aí ela escolhe de novo)."""
    if musica.get('video_status'):
        return 0
    return s.arquivos.quantas_fotos(musica['token'])


# Medição do que só o navegador dela vê (docs/MUSICA.md "Videoclipe" e "Vídeo explicativo do clipe"), por alvo:
# a 1ª vez de cada marca (DATETIME) e o último erro (VARCHAR 300). 'abriu' vale para qualquer compra.
EVENTOS_DO_ALVO = {
    'video': {'abriu': 'compra_aberta_em', 'escolheu': 'video_escolheu_em', 'erro': 'video_erro_navegador'},
    'clipe': {'abriu': 'compra_aberta_em', 'escolheu': 'clipe_escolheu_em', 'como': 'clipe_como_em',
              'erro': 'clipe_erro_navegador'},
    'oferta': {'abriu': 'compra_aberta_em', 'como': 'oferta_video_em'},
}


def evento_do_video(s, guid, tipo, detalhe='', alvo='video'):
    """Medição do que só o navegador dela vê. `alvo`:
    - 'video' (videoclipe de fotos) e 'clipe' (clipe animado): 'abriu' (a área da compra, no navegador — robô que só
      baixa o link, como antivírus e prévia de link, não conta), 'escolheu' (escolheu as fotos), cada um a 1ª vez, e
      'erro' (foto que não deu para usar, internet que caiu, autorização esquecida; fica o último); no clipe também
      'como' (tocou no vídeo de como fazer);
    - 'oferta' (comprou só a música): 'como' (tocou no vídeo da oferta do clipe).
    Evento de um item que a compra não tem é ignorado ('abriu' vale para qualquer compra)."""
    eventos = EVENTOS_DO_ALVO.get(alvo)
    if not eventos or tipo not in eventos:
        raise Recusa('Evento inválido.')
    _, musica, recursos = compra(s, guid)
    if tipo != 'abriu':
        if alvo == 'video' and VIDEOCLIPE not in recursos:
            return
        if alvo == 'clipe' and ANIMACAO not in recursos:
            return
        if alvo == 'oferta' and (ANIMACAO in recursos or VIDEOCLIPE in recursos):
            return
    coluna = eventos[tipo]
    # marcar_medicao não mexe no atualizado_em: a manutenção usa para achar montagem parada
    if tipo != 'erro':
        if not musica.get(coluna):
            s.repositorio.marcar_medicao(musica['id'], **{coluna: _agora()})
        return
    detalhe = ' '.join(str(detalhe or '').split())[:300] or '?'   # uma linha: vai para o log
    if detalhe == musica.get(coluna):
        return   # o mesmo erro de novo (ela tentou outra vez): nem grava nem enche o log
    s.repositorio.marcar_medicao(musica['id'], **{coluna: detalhe})
    nome = 'Vídeo' if alvo == 'video' else 'Clipe animado'
    logger.warning(f"[MUSICA] {nome} da música #{musica['id']}: erro no celular dela: {detalhe}")


def _video_falhou(s, musica, motivo, alertar_equipe=True):
    """Montagem que não deu: a página mostra "não conseguimos montar, tente com outras fotos". Se a montagem era da
    recuperação (ela não estava na página), sem o e-mail ela nunca saberia."""
    s.repositorio.atualizar(musica['id'], video_status='erro', video_erro=motivo[:500])
    if alertar_equipe:
        s.notificador.equipe(f"Videoclipe da música #{musica['id']} falhou: {motivo}")
    if musica.get('video_erro') in (MONTAGEM_DA_RECUPERACAO, 'retomado-recuperacao'):
        try:
            _avisar_video(s, musica, 'recuperacao')
        except Exception:
            logger.exception(f"[MUSICA] Aviso da recuperação do vídeo #{musica['id']} (montagem falhou) não saiu")


def fazer_video(s, musica_id):
    """Tarefa (fila baixa)."""
    musica = s.repositorio.por_id(musica_id)
    if not musica or musica['video_status'] != 'fazendo':
        return
    token = musica['token']
    pasta = s.arquivos.pasta_video(token)
    fotos = sorted((pasta / 'fotos').glob('*.jpg'))
    if not fotos:   # pasta apagada (limpeza, à mão) depois de agendar: as fotos dela recomeçam pela página
        _video_falhou(s, musica, 'sem fotos (a escolha recomeçou)', alertar_equipe=False)
        return
    # A espera na fila não conta como "parada": a manutenção (20 min sem mudança) mede a partir daqui. Sem isso,
    # várias montagens da recuperação na fila baixa seriam retomadas em dobro ou viravam erro sem ter rodado.
    s.repositorio.atualizar(musica_id, atualizado_em=_agora())
    mp3 = s.arquivos.completa(token, musica['video_versao'] or 1)
    arquivo_legenda = None
    idioma = _idioma(musica)
    if musica['video_legenda'] and s.transcritor:
        try:   # se a legenda falhar, o vídeo sai sem ela
            linhas = legenda.linhas_da_letra(musica['letra_suno'])
            tempos = legenda.alinhar(linhas, s.transcritor.palavras(mp3, ' '.join(linhas),
                                                                    idiomas.cfg(idioma)['whisper']))
            if tempos:
                arquivo_legenda = pasta / 'letra.ass'
                legenda.gerar_ass(tempos, arquivo_legenda)
        except Exception:
            logger.exception(f'[MUSICA] Legenda do videoclipe #{musica_id} falhou; seguindo sem legenda')
    respostas = musica['respostas']
    try:
        s.video.montar(fotos, mp3, s.arquivos.videoclipe(token),
                       musica['titulo'] or idiomas.textos(idioma)['video']['titulo_padrao'],
                       regras.para_quem(respostas, idiomas.texto(idioma, 'geral.sem_nome')), respostas.get('de') or '',
                       legenda_ass=arquivo_legenda, textos=idiomas.textos(idioma)['video'])
    except Exception as erro:
        logger.exception(f'[MUSICA] Videoclipe #{musica_id} falhou')
        _video_falhou(s, musica, str(erro))
        return
    s.repositorio.atualizar(musica_id, video_status='pronto', video_erro=None)
    if not musica.get('video_avisado_em'):
        try:
            _avisar_video(s, musica, 'pronto')
        except Exception:
            logger.exception(f'[MUSICA] Aviso de vídeo pronto da música #{musica_id} falhou')


def _avisar_video(s, musica, qual) -> bool:
    """E-mail para quem comprou: 'pronto' (o videoclipe ficou pronto) ou 'fotos' (o vídeo está esperando as fotos
    dela). Uma vez cada (video_avisado_em / video_lembrete_em). O link leva direto ao vídeo da área da compra."""
    marca = {'pronto': 'video_avisado_em', 'fotos': 'video_lembrete_em', 'recuperacao': 'video_recuperacao_em'}[qual]
    if not s.notificador.cota_livre():
        return False   # cota do Gmail estourada: não marca; o lembrete das fotos sai numa rodada seguinte
    pedido = s.repositorio.pedido_pago(musica['pedido_id']) if musica.get('pedido_id') else None
    if not pedido:   # devolvido, por exemplo: marca e não manda (não volta toda rodada)
        s.repositorio.atualizar(musica['id'], **{marca: _agora()})
        return False
    idioma, respostas = _idioma(musica), musica['respostas']
    link = links.compra(pedido.get('guid'), pedido.get('dns_origem') or musica['dominio'], idioma) + '#video'
    nome = regras.primeiro_nome(pedido.get('contact_name'), respostas.get('de'))
    para = regras.para_quem(respostas, idiomas.texto(idioma, 'geral.sem_nome'))
    convite = None
    if qual == 'pronto':
        convite = link_outra_musica(s, musica, 'email-video', pedido.get('dns_origem'))
        assunto, corpo = mensagens.video_pronto(nome, para, link, idioma, link_outra=convite['endereco'])
    elif qual == 'recuperacao':
        assunto, corpo = mensagens.video_recuperacao(nome, para, link, s.video.max_fotos, idioma)
    else:
        assunto, corpo = mensagens.video_esperando_fotos(nome, para, link, s.video.max_fotos, idioma)
    s.repositorio.atualizar(musica['id'], **{marca: _agora()})   # antes de enviar: uma falha nunca vira e-mail repetido
    try:
        s.notificador.email(musica['produto_id'], _email_de_quem_comprou(s, musica), assunto, corpo)
        return True
    except Exception:
        logger.exception(f"[MUSICA] Aviso do videoclipe ({qual}) da música #{musica['id']} não saiu")
        _apagar_link_se(s, convite)
        s.repositorio.atualizar(musica['id'], **{marca: None})   # não saiu: tenta numa rodada seguinte
        return False


MONTAGEM_DA_RECUPERACAO = 'recuperacao'


def recuperar_video(s, musica_id, executar=False) -> str:
    """Recuperação (dez/2026) de quem pagou o videoclipe e não fez. Com fotos guardadas (travou no meio do envio):
    monta com elas — o aviso "ficou pronto" sai sozinho no fim, e na página ela pode trocar as fotos. Sem fotos: o
    e-mail único "o videoclipe ainda está esperando você". Sem `executar`, só diz o que faria.
    Devolve 'montar' | 'email' | 'sem_cota' | 'nao_saiu' | 'fotos_recentes' (mandou foto há menos de 1 h: pode estar
    escolhendo agora) | 'sem_fotos' (as fotos sumiram no meio: ela recomeçou a escolha) | 'pulada' (já fez, já entrou, ou o pedido não está pago)."""
    musica = s.repositorio.por_id(musica_id)
    if not musica or musica['video_status'] or musica.get('video_recuperacao_em') or not musica.get('pedido_id') \
            or not s.repositorio.pedido_pago(musica['pedido_id']) \
            or VIDEOCLIPE not in s.repositorio.recursos_do_pedido(musica['pedido_id']):
        return 'pulada'
    if not s.notificador.cota_livre():   # também na montagem: o aviso "ficou pronto" não tem segunda chance
        return 'sem_cota'
    paradas = s.arquivos.fotos_paradas_ha_minutos(musica['token'])
    if paradas is not None:
        if paradas < 60:
            return 'fotos_recentes'
        if executar:
            # Versão 1 (a página não guarda qual ela preferia; na página ela refaz com a outra). Só se o vídeo ainda
            # não começou (ela pode estar criando agora) e com as fotos ainda lá (uma escolha nova apaga as antigas).
            # video_erro = 'recuperacao' marca ESTA montagem (iniciar_video zera): se falhar, fazer_video avisa por e-mail
            if not s.repositorio.comecar_video(musica_id, nunca_comecou=True, video_recuperacao_em=_agora(),
                                               video_versao=1, video_legenda=1 if config.LEGENDA_VIDEO else 0,
                                               video_erro=MONTAGEM_DA_RECUPERACAO):
                return 'pulada'
            agora_paradas = s.arquivos.fotos_paradas_ha_minutos(musica['token'])
            if agora_paradas is None or agora_paradas < 60:   # ela recomeçou a escolha agora mesmo: devolve para ela
                s.repositorio.atualizar(musica_id, video_status=None, video_recuperacao_em=None, video_erro=None)
                return 'sem_fotos'
            s.agenda.fazer_video(musica_id)
        return 'montar'
    if not executar:
        return 'email'
    return 'email' if _avisar_video(s, musica, 'recuperacao') else 'nao_saiu'


def lembrar_fotos_do_video(s) -> int:
    """Na manutenção: quem comprou o videoclipe há mais de config.VIDEO_LEMBRETE_FOTOS_HORAS, já recebeu o e-mail da
    compra e ainda não fez o vídeo recebe, uma vez, "seu vídeo está esperando as suas fotos" — a qualquer hora (é
    e-mail; ela acabou de comprar)."""
    enviados = 0
    if not s.notificador.cota_livre():
        return 0
    for musica in s.repositorio.videos_esperando_fotos(config.VIDEO_LEMBRETE_FOTOS_HORAS):
        try:
            enviados += _avisar_video(s, musica, 'fotos')
        except Exception:
            logger.exception(f"[MUSICA] Lembrete das fotos do vídeo da música #{musica['id']} falhou")
    return enviados


# ============================================================ clipe animado
# docs/MUSICA.md "Clipe animado": retrato 3D das fotos dela → tempo das linhas → roteiro → uma imagem por cena (em
# paralelo, com o gerador de reserva) → montagem. Na fila baixa (a montagem ocupa o processador ~3,5 min).
# Retomada sem pagar de novo: o retrato, o roteiro e cada cena ficam no disco até o clipe ficar pronto; a tarefa pula
# o que já existe.

CLIPE_PARADO_MINUTOS = 30   # tarefa que começou e está sem batimento há 30 min (o retrato bate entre as tentativas)
CLIPE_NA_FILA_MINUTOS = 45  # tarefa que nunca começou: talvez sumiu da fila (deploy, worker reiniciado) — vai de novo
                            # para a fila, sem contar como tentativa: se a de antes ainda estava lá, a 2ª que rodar
                            # sai sem gastar (reivindicar_clipe)


def _batimento(s, musica_id):
    """A tarefa está viva: renova clipe_rodando_em (a manutenção só retoma o clipe parado há CLIPE_PARADO_MINUTOS, e
    outra tarefa do mesmo clipe não o reivindica)."""
    try:
        s.repositorio.atualizar(musica_id, clipe_rodando_em=_agora())
    except Exception:
        logger.exception(f'[MUSICA] Batimento do clipe #{musica_id} falhou')


def _custo_clipe(s, musica, motivo, etapa, gerador, quantidade, unidade):
    """musica_geracoes (custo no ROI). Nunca derruba o clipe: sem a linha, só o ROI fica menor."""
    try:
        s.repositorio.registrar_custo(musica['id'], musica['produto_id'], motivo, etapa, gerador, quantidade, unidade)
    except Exception:
        logger.exception(f"[MUSICA] Custo do clipe #{musica['id']} ({etapa}) não foi gravado")


def _imagem_com_reserva(s, prompt, referencias, destino, retrato=False, batimento=None):
    """Cada gerador em ordem (principal, reserva), config.CLIPE_TENTATIVAS vezes cada. Devolve o nome do gerador que
    fez a imagem, ou None se nenhum conseguiu (fora do ar, conteúdo recusado). Nunca levanta (roda em threads).
    `batimento`: chamado antes de cada tentativa (só na thread principal — o retrato: 4 tentativas lentas passam
    dos CLIPE_PARADO_MINUTOS)."""
    for gerador in s.imagens:
        for tentativa in range(1, config.CLIPE_TENTATIVAS + 1):
            if batimento:
                batimento()
            try:
                gerador.imagem(prompt, referencias, destino, retrato=retrato)
                return gerador.nome
            except Exception as erro:
                logger.warning(f'[MUSICA] Imagem do clipe ({gerador.nome}, tentativa {tentativa}) falhou: '
                               f'{str(erro)[:200]}')
    return None


def _clipe_falhou(s, musica, motivo, alertar_equipe=True):
    """Clipe que não saiu. Se ela já tinha um clipe pronto (troca de fotos, música ajustada), ele continua no ar: volta
    para 'pronto' com o clipe de antes (o mp4 só é trocado no fim de uma montagem que deu certo) e, se era a troca de
    fotos (fotos novas na pasta), a troca grátis volta para ela."""
    if musica.get('clipe_pronto_em') and s.arquivos.clipe(musica['token']).exists():
        campos = {'clipe_status': 'pronto', 'clipe_erro': motivo[:500], 'clipe_rodando_em': None}
        # As fotos saem assim que um clipe fica pronto: com clipe pronto antes, foto na pasta = troca em andamento
        # (a música ajustada refaz pelo retrato, sem fotos, e não devolve troca nenhuma).
        if any((s.arquivos.pasta_clipe(musica['token']) / 'fotos').glob('*.jpg')):
            campos['clipe_fotos_trocadas'] = 0
        s.repositorio.atualizar(musica['id'], **campos)
    else:
        s.repositorio.atualizar(musica['id'], clipe_status='erro', clipe_erro=motivo[:500], clipe_rodando_em=None)
    logger.warning(f"[MUSICA] Clipe animado da música #{musica['id']} falhou: {motivo}")
    if alertar_equipe:
        s.notificador.equipe(f"Clipe animado da música #{musica['id']} falhou: {motivo}")


def _roteiro_do_clipe(s, musica, motivo, mp3, quem):
    """Etapas 2–4: o tempo das linhas, o plano das cenas e a descrição de cada uma. Devolve {duracao, cenas}."""
    idioma = _idioma(musica)
    duracao = s.montador_clipe.duracao(mp3)
    linhas = legenda.linhas_da_letra(musica['letra_suno'])
    frases = []
    if s.transcritor_clipe:
        try:
            palavras = s.transcritor_clipe.palavras(mp3, ' '.join(linhas), idiomas.cfg(idioma)['whisper'])
            _custo_clipe(s, musica, motivo, 'whisper', 'openai:whisper-1', round(duracao / 60, 3), 'minuto')
            frases = legenda.encaixar(linhas, palavras)
        except Exception:
            logger.exception(f"[MUSICA] Transcrição do clipe #{musica['id']} falhou")
        if len(frases) < len(linhas) / 2:
            s.notificador.equipe(f"Clipe animado da música #{musica['id']}: só {len(frases)} de {len(linhas)} linhas "
                                 "com tempo; as imagens foram espalhadas por igual (conferir a sincronia)")
    if len(frases) < len(linhas) / 2:
        frases = clipe.distribuir_por_igual(linhas, duracao)
    blocos, intro = clipe.planejar_cenas(frases, duracao)
    historia = json.dumps({k: v for k, v in (musica['respostas'] or {}).items() if isinstance(v, str)},
                          ensure_ascii=False)
    pedido = clipe.pedido_do_roteiro(historia, musica.get('letra_exibicao') or musica['letra_suno'], blocos, intro,
                                     quem)
    ultimo_erro = None
    for _ in range(2):
        try:
            resposta, entrada, saida = s.roteirista.roteiro(pedido, blocos, intro)
        except Exception as erro:
            ultimo_erro = erro
            logger.exception(f"[MUSICA] Roteiro do clipe #{musica['id']} falhou")
            continue
        _custo_clipe(s, musica, motivo, 'roteiro', s.roteirista.nome, entrada, 'token_entrada')
        _custo_clipe(s, musica, motivo, 'roteiro', s.roteirista.nome, saida, 'token_saida')
        return {'duracao': duracao, 'cenas': clipe.cenas_do_roteiro(resposta, blocos, intro, duracao)}
    raise m_.ErroVideo(f'roteiro: {ultimo_erro}')


def fazer_clipe(s, musica_id):
    """Tarefa (fila baixa): o clipe animado inteiro da música em clipe_status 'fazendo'."""
    musica = s.repositorio.por_id(musica_id)
    if not musica or musica.get('clipe_status') != 'fazendo':
        return
    if not s.imagens or not s.montador_clipe or not s.roteirista:
        _clipe_falhou(s, musica, 'clipe animado sem gerador configurado')
        return
    # Reivindica o clipe: se outra tarefa dele está viva (a retomada de um que esperou na fila), esta sai sem gastar.
    # Cada etapa e cada cena renovam o batimento (clipe_rodando_em).
    if not s.repositorio.reivindicar_clipe(musica_id, CLIPE_PARADO_MINUTOS):
        logger.info(f'[MUSICA] Clipe #{musica_id} já está sendo feito por outra tarefa')
        return
    token, idioma, respostas = musica['token'], _idioma(musica), musica['respostas']
    motivo = 'clipe_refeito' if musica.get('clipe_pronto_em') else 'clipe'
    pasta = s.arquivos.pasta_clipe(token)
    para = regras.para_quem(respostas, idiomas.texto(idioma, 'geral.sem_nome'))
    # Troca de fotos nesta rodada: ela começou a troca (iniciar_clipe marca clipe_fotos_trocadas e limpa o aviso), já
    # havia um clipe pronto e as fotos novas estão na pasta (elas saem quando um clipe fica pronto; a música ajustada
    # refaz pelo retrato). Foto que sobrou de um envio que não chegou a começar não conta.
    troca_agora = (bool(musica.get('clipe_fotos_trocadas')) and not musica.get('clipe_troca_avisada_em')
                   and bool(musica.get('clipe_pronto_em')) and any((pasta / 'fotos').glob('*.jpg')))

    # 1. retrato (referência de todas as cenas)
    retrato, arquivo_quem = pasta / 'retrato.jpg', pasta / 'personagens.txt'
    if not retrato.exists():
        fotos = [(papel, pasta / 'fotos' / f'{papel}.jpg') for papel in clipe.PAPEIS_FOTO]
        fotos = [(papel, foto) for papel, foto in fotos if foto.exists()]
        if not fotos:   # pasta apagada depois de agendar: ela manda as fotos de novo pela página
            _clipe_falhou(s, musica, 'sem fotos', alertar_equipe=False)
            return
        quem = clipe.personagens([papel for papel, _ in fotos], para, respostas.get('de') or '')
        feito = _imagem_com_reserva(s, clipe.prompt_do_retrato(quem), [foto for _, foto in fotos], retrato,
                                    retrato=True, batimento=lambda: _batimento(s, musica_id))
        if not feito:
            _clipe_falhou(s, musica, 'o retrato não saiu em nenhum gerador (fora do ar ou foto recusada)')
            return
        _custo_clipe(s, musica, motivo, 'retrato', feito, 1, 'imagem')
        arquivo_quem.write_text(quem, encoding='utf-8')
        _batimento(s, musica_id)
    quem = arquivo_quem.read_text(encoding='utf-8') if arquivo_quem.exists() else para

    # 2–4. tempo das linhas + roteiro (guardado: a retomada não paga de novo)
    mp3 = s.arquivos.completa(token, musica.get('clipe_versao') or 1)
    arquivo_roteiro = pasta / 'roteiro.json'
    try:
        if arquivo_roteiro.exists():
            plano = json.loads(arquivo_roteiro.read_text(encoding='utf-8'))
        else:
            plano = _roteiro_do_clipe(s, musica, motivo, mp3, quem)
            arquivo_roteiro.write_text(json.dumps(plano, ensure_ascii=False, indent=1), encoding='utf-8')
    except Exception as erro:
        logger.exception(f'[MUSICA] Roteiro do clipe #{musica_id} falhou')
        _clipe_falhou(s, musica, f'roteiro: {erro}')
        return
    cenas, duracao = plano['cenas'], plano['duracao']
    _batimento(s, musica_id)

    # 5. cenas em paralelo; o custo é gravado aqui (thread principal), conforme cada uma termina
    pasta_cenas = pasta / 'cenas'
    pendentes = [(i, c) for i, c in enumerate(cenas) if i and not (pasta_cenas / f'{i:02d}.jpg').exists()]
    usados, falhas = {}, 0
    if pendentes:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max(1, min(config.CLIPE_PARALELO, len(pendentes)))) as execucao:
            futuros = [execucao.submit(_imagem_com_reserva, s, clipe.prompt_da_cena(c['prompt']), [retrato],
                                       pasta_cenas / f'{i:02d}.jpg') for i, c in pendentes]
            for futuro in as_completed(futuros):
                nome = futuro.result()
                _batimento(s, musica_id)
                if nome:
                    _custo_clipe(s, musica, motivo, 'cena', nome, 1, 'imagem')
                    usados[nome] = usados.get(nome, 0) + 1
                else:
                    falhas += 1
    if falhas * 2 > len(cenas) - 1:   # gerador fora do ar: um clipe de imagens repetidas não serve (as feitas ficam)
        _clipe_falhou(s, musica, f'{falhas} de {len(cenas) - 1} cenas não saíram')
        return

    # 6. montagem: cena que falhou repete a anterior
    arquivos, anterior = [], retrato
    for i, c in enumerate(cenas):
        imagem = retrato if i == 0 else pasta_cenas / f'{i:02d}.jpg'
        anterior = imagem if imagem.exists() else anterior
        arquivos.append((anterior, float(c['inicio'])))
    _batimento(s, musica_id)
    try:
        s.montador_clipe.montar(arquivos, mp3, duracao, s.arquivos.clipe(token),
                                idiomas.texto(idioma, 'clipe.titulo', para=para))
        s.montador_clipe.capa(retrato, s.arquivos.capa_clipe(token))
    except Exception as erro:
        logger.exception(f'[MUSICA] Montagem do clipe #{musica_id} falhou')
        _clipe_falhou(s, musica, f'montagem: {erro}')
        return
    gerador = max(usados, key=usados.get) if usados else musica.get('clipe_gerador')
    # O 1º clipe avisa "ficou pronto"; a troca de fotos avisa uma vez "o clipe novo ficou pronto" (a tela da troca diz
    # "pode fechar: avisamos por e-mail" — dez/2026, a música 13818 trocou e ninguém avisou). O refeito pela música
    # ajustada não avisa: o e-mail da música atualizada já disse que o clipe estava sendo refeito.
    qual = None
    if not musica.get('clipe_avisado_em'):
        qual = 'pronto'
    elif troca_agora and not musica.get('clipe_troca_avisada_em'):
        qual = 'troca'
    campos = {}
    if musica.get('clipe_fotos_trocadas') and not musica.get('clipe_troca_avisada_em') and qual != 'troca':
        # Troca já usada sem nada a avisar dela (o "pronto" cobre, ou o refeito não tem fotos novas): fecha, senão a
        # manutenção (trocas_sem_aviso) mandaria "o clipe novo, com as fotos novas" depois
        campos['clipe_troca_avisada_em'] = _agora()
    s.repositorio.atualizar(musica_id, clipe_status='pronto', clipe_erro=None, clipe_gerador=gerador,
                            clipe_pronto_em=musica.get('clipe_pronto_em') or _agora(), clipe_rodando_em=None, **campos)
    # Só o mp4, a capa, o retrato e o roteiro ficam (o retrato sai aos DIAS_TROCAR_FOTOS_CLIPE: limpeza)
    shutil.rmtree(pasta / 'fotos', ignore_errors=True)
    shutil.rmtree(pasta_cenas, ignore_errors=True)
    if qual:
        try:
            _avisar_clipe(s, musica, qual)
        except Exception:
            logger.exception(f'[MUSICA] Aviso de clipe pronto ({qual}) da música #{musica_id} falhou')


def refazer_clipe(s, musica_id, manter_retrato=True) -> bool:
    """Admin, música refeita/ajustada ou troca de fotos: apaga o roteiro e as cenas (e o retrato, sem
    `manter_retrato`) e agenda de novo. False se já está sendo feito ou se não há como (sem retrato e sem fotos)."""
    musica = s.repositorio.por_id(musica_id)
    if not musica:
        return False
    pasta = s.arquivos.pasta_clipe(musica['token'])
    tem_fotos = any((pasta / 'fotos').glob('*.jpg'))
    if not tem_fotos and not (manter_retrato and (pasta / 'retrato.jpg').exists()):
        return False   # nada apagado: o clipe pronto continua refazível pelo retrato
    # Antes de apagar qualquer coisa: com outro clipe em andamento, o retrato dele não pode sumir no meio
    if not s.repositorio.comecar_clipe(musica_id, clipe_erro=None, clipe_limpo_em=None, clipe_rodando_em=None):
        return False
    if not manter_retrato:
        (pasta / 'retrato.jpg').unlink(missing_ok=True)
        (pasta / 'personagens.txt').unlink(missing_ok=True)
    (pasta / 'roteiro.json').unlink(missing_ok=True)
    shutil.rmtree(pasta / 'cenas', ignore_errors=True)
    s.agenda.fazer_clipe(musica_id)
    return True


def limpar_clipes(s) -> int:
    """Limpeza diária (LGPD: as fotos são só para o clipe): DIAS_TROCAR_FOTOS_CLIPE depois do clipe pronto (ou do
    erro), saem as fotos, o retrato, as cenas e o roteiro — fica só o mp4 e a capa. Depois disso, trocar as fotos ou
    refazer o clipe pede as fotos de novo."""
    limpos = 0
    for item in s.repositorio.clipes_para_limpar(config.DIAS_TROCAR_FOTOS_CLIPE):
        musica = s.repositorio.por_id(item['id'])
        if not musica or musica.get('clipe_status') not in ('pronto', 'erro'):
            continue   # voltou a ser feito entre a consulta e agora
        pasta = s.arquivos.pasta_clipe(musica['token'])
        for nome in ('fotos', 'cenas'):
            shutil.rmtree(pasta / nome, ignore_errors=True)
        for nome in ('retrato.jpg', 'personagens.txt', 'roteiro.json'):
            (pasta / nome).unlink(missing_ok=True)
        s.repositorio.atualizar(musica['id'], clipe_limpo_em=_agora())
        limpos += 1
    return limpos


# ------------------------------------------------------------ clipe animado: a área da compra

def _para_mim(musica) -> bool:
    return musica['respostas'].get('para_quem') == _quiz.do_idioma(_idioma(musica)).PARA_MIM


def papeis_do_clipe(musica) -> tuple:
    """As fotos que a tela pede: "Para mim" só a dela; senão quem recebe + você/o casal + mais alguém."""
    return clipe.PAPEIS_FOTO[:1] if _para_mim(musica) else clipe.PAPEIS_FOTO


def prazo_troca_clipe(musica):
    pronto = musica.get('clipe_pronto_em')
    return pronto + timedelta(days=config.DIAS_TROCAR_FOTOS_CLIPE) if pronto else None


def tem_clipe_pronto(s, musica) -> bool:
    """Ela tem um clipe para ver: um já ficou pronto e o arquivo está lá. Vale também durante a troca de fotos ou a
    música ajustada (o clipe novo só substitui o antigo no fim)."""
    return bool(musica.get('clipe_pronto_em')) and s.arquivos.clipe(musica['token']).exists()


def pode_trocar_fotos_clipe(musica) -> bool:
    """Uma troca de fotos grátis, até DIAS_TROCAR_FOTOS_CLIPE dias depois de pronto (depois disso a limpeza já
    apagou as fotos e o retrato: fica só o clipe)."""
    prazo = prazo_troca_clipe(musica)
    return (musica.get('clipe_status') == 'pronto' and not musica.get('clipe_fotos_trocadas')
            and not musica.get('clipe_limpo_em') and prazo is not None and _agora() < prazo)


def _compra_com_clipe(s, guid):
    _, musica, recursos = compra(s, guid)
    if ANIMACAO not in recursos:
        raise Recusa('O clipe animado não faz parte desta compra.', 403)
    if musica.get('clipe_status') == 'fazendo':
        raise Recusa('O clipe já está sendo feito.', 409)
    if musica.get('clipe_status') == 'pronto' and not pode_trocar_fotos_clipe(musica):
        raise Recusa('Este clipe já está pronto.', 409)
    return musica


def fotos_guardadas_clipe(s, musica) -> int:
    return sum(1 for _ in (s.arquivos.pasta_clipe(musica['token']) / 'fotos').glob('*.jpg'))


def receber_foto_clipe(s, guid, papel, arquivo, primeira):
    """Uma foto do clipe por requisição, no seu espaço (quem_recebe | voce | mais_alguem). `primeira` recomeça a
    escolha (as fotos de uma tentativa anterior saem). Devolve quantas fotos estão guardadas."""
    musica = _compra_com_clipe(s, guid)
    if papel not in papeis_do_clipe(musica):
        raise Recusa('Foto inválida.')
    pasta = s.arquivos.pasta_clipe(musica['token']) / 'fotos'
    if primeira:
        shutil.rmtree(pasta, ignore_errors=True)
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f'{papel}.jpg'
    try:
        s.montador_clipe.preparar_foto(arquivo, destino)
    except Exception as erro:
        destino.unlink(missing_ok=True)
        if isinstance(erro, OSError) and erro.errno:
            raise   # disco cheio, permissão: problema nosso (500)
        logger.warning(f"[MUSICA] Foto {papel} do clipe da música #{musica['id']} não abriu: "
                       f"{type(erro).__name__}: {str(erro)[:200]}")
        raise Recusa('Não conseguimos abrir esta foto. Use uma foto em JPG ou PNG.', 422)
    return fotos_guardadas_clipe(s, musica)


def iniciar_clipe(s, guid, versao, consentimento):
    """Depois das fotos: confere a autorização e a foto de quem recebe e agenda o clipe. Num clipe pronto, é a troca
    de fotos (uma vez): o retrato é refeito com as fotos novas."""
    musica = _compra_com_clipe(s, guid)
    if not consentimento:
        raise Recusa('Marque a autorização das fotos.')
    pasta = s.arquivos.pasta_clipe(musica['token'])
    if not (pasta / 'fotos' / 'quem_recebe.jpg').exists():
        raise Recusa('Escolha a foto de quem recebe.')
    troca = musica.get('clipe_status') == 'pronto'
    campos = {'clipe_erro': None, 'clipe_limpo_em': None, 'clipe_consentimento_em': _agora(), 'clipe_rodando_em': None,
              'clipe_versao': 2 if versao == 2 and len(musica.get('faixas') or []) > 1 else 1}
    if troca:
        campos['clipe_fotos_trocadas'] = 1
        campos['clipe_troca_avisada_em'] = None   # o aviso "o clipe novo ficou pronto" sai no fim (fazer_clipe)
    if not s.repositorio.comecar_clipe(musica['id'], **campos):
        raise Recusa('O clipe já está sendo feito.', 409)
    # Fotos novas = retrato novo (e roteiro e cenas novos). "Tentar de novo com as mesmas fotos" (fotos mais velhas
    # que o retrato) reaproveita o que já foi pago. Só depois de garantir que nenhum outro está rodando.
    if _fotos_mais_novas_que_o_retrato(pasta):
        for nome in ('retrato.jpg', 'personagens.txt', 'roteiro.json'):
            (pasta / nome).unlink(missing_ok=True)
        shutil.rmtree(pasta / 'cenas', ignore_errors=True)
    elif campos['clipe_versao'] != (musica.get('clipe_versao') or 1):
        # Outra versão da música: outros tempos e outra duração — o retrato serve, o roteiro e as cenas não
        (pasta / 'roteiro.json').unlink(missing_ok=True)
        shutil.rmtree(pasta / 'cenas', ignore_errors=True)
    s.agenda.fazer_clipe(musica['id'])


def _fotos_mais_novas_que_o_retrato(pasta) -> bool:
    retrato = pasta / 'retrato.jpg'
    if not retrato.exists():
        return True
    feito = retrato.stat().st_mtime
    return any(f.stat().st_mtime >= feito for f in (pasta / 'fotos').glob('*.jpg'))


def link_do_video_clipe(s, musica, link_compra, dominio, origem) -> dict | None:
    """O vídeo explicativo de como fazer o clipe num e-mail (docs/MUSICA.md "Vídeo explicativo do clipe"):
    {'endereco', 'id', 'capa'} — o link curto marcado `video-como-clipe-<origem>` leva à área da compra com o vídeo já
    aberto (?como=1#clipe) e a capa é a imagem com ▶ (endereço absoluto, nunca anexo). Se o link curto falhar, o
    link direto (id None): o e-mail nunca depende da medição. None se o idioma não tem o vídeo ou não há domínio.
    Quem envia apaga o link se o e-mail não sair (`_apagar_link_se`)."""
    video = idiomas.video(_idioma(musica), 'como_fazer_clipe')
    base = links.base(dominio)
    if not video or not base or not link_compra:
        return None
    destino = f"{link_compra.split('#', 1)[0]}?como=1#clipe"
    capa = f"{base}{video['capa']}"
    try:
        link = s.notificador.link_video(destino, base, f'video-como-clipe-{origem}', musica['id'])
        return {'endereco': link['endereco'], 'id': link['id'], 'capa': capa}
    except Exception as erro:
        logger.warning(f"[MUSICA] Link curto do vídeo do clipe ({origem}) da música #{musica['id']} falhou: {erro}")
        return {'endereco': destino, 'id': None, 'capa': capa}


def _avisar_clipe(s, musica, qual) -> bool:
    """E-mail para quem comprou: 'pronto' (uma vez, clipe_avisado_em), 'troca' (o clipe com as fotos trocadas ficou
    pronto, uma vez, clipe_troca_avisada_em) ou 'fotos' (o clipe está esperando as fotos, uma vez, clipe_lembrete_em,
    com o vídeo de como fazer). O link leva direto ao clipe na área da compra."""
    marca = {'pronto': 'clipe_avisado_em', 'troca': 'clipe_troca_avisada_em', 'fotos': 'clipe_lembrete_em'}[qual]
    if not s.notificador.cota_livre():
        return False
    pedido_id = musica.get('clipe_pedido_id') or musica.get('pedido_id')
    pedido = s.repositorio.pedido_pago(pedido_id) if pedido_id else None
    if not pedido:   # devolvido: marca e não manda
        s.repositorio.atualizar(musica['id'], **{marca: _agora()})
        return False
    idioma, respostas = _idioma(musica), musica['respostas']
    link = links.compra(pedido.get('guid'), pedido.get('dns_origem') or musica['dominio'], idioma) + '#clipe'
    nome = regras.primeiro_nome(pedido.get('contact_name'), respostas.get('de'))
    para = regras.para_quem(respostas, idiomas.texto(idioma, 'geral.sem_nome'))
    convite = video = None
    if qual == 'pronto':
        convite = link_outra_musica(s, musica, 'email-clipe', pedido.get('dns_origem'))
        assunto, corpo = mensagens.clipe_pronto(nome, para, link, idioma, link_outra=convite['endereco'])
    elif qual == 'troca':
        assunto, corpo = mensagens.clipe_trocado(nome, para, link, idioma)
    else:
        video = link_do_video_clipe(s, musica, link, pedido.get('dns_origem') or musica['dominio'], 'lembrete')
        assunto, corpo = mensagens.clipe_esperando_fotos(nome, para, link, idioma, video=video)
    s.repositorio.atualizar(musica['id'], **{marca: _agora()})   # antes de enviar: nunca vira e-mail repetido
    try:
        s.notificador.email(musica['produto_id'], pedido.get('email') or musica['email'], assunto, corpo)
        return True
    except Exception:
        logger.exception(f"[MUSICA] Aviso do clipe ({qual}) da música #{musica['id']} não saiu")
        _apagar_link_se(s, convite)
        _apagar_link_se(s, video)
        s.repositorio.atualizar(musica['id'], **{marca: None})
        return False


def avisar_clipes_prontos(s) -> int:
    """Manutenção: o "seu clipe ficou pronto" (e o da troca de fotos) que não saiu na hora (cota do Gmail cheia, erro
    no envio) — até 2 dias."""
    enviados = 0
    for qual, musicas in (('pronto', s.repositorio.clipes_sem_aviso(2)), ('troca', s.repositorio.trocas_sem_aviso(2))):
        for musica in musicas:
            if not s.notificador.cota_livre():
                return enviados
            try:
                enviados += _avisar_clipe(s, musica, qual)
            except Exception:
                logger.exception(f"[MUSICA] Aviso de clipe pronto ({qual}) da música #{musica['id']} falhou de novo")
    return enviados


def lembrar_fotos_do_clipe(s) -> int:
    """Manutenção: quem comprou o clipe há mais de VIDEO_LEMBRETE_FOTOS_HORAS (e até 7 dias), com o e-mail da compra
    já enviado, e ainda não mandou as fotos recebe "seu clipe está esperando as suas fotos", uma vez."""
    if not s.notificador.cota_livre():
        return 0
    enviados = 0
    for musica in s.repositorio.clipes_esperando_fotos(config.VIDEO_LEMBRETE_FOTOS_HORAS):
        try:
            enviados += _avisar_clipe(s, musica, 'fotos')
        except Exception:
            logger.exception(f"[MUSICA] Lembrete das fotos do clipe da música #{musica['id']} falhou")
    return enviados


def _retomar_clipes(s) -> int:
    """Manutenção: clipe em 'fazendo' parado (worker reiniciado no meio) — retoma uma vez, do ponto em que parou; se
    parar de novo, erro e aviso à equipe."""
    retomados = 0
    for musica in s.repositorio.clipes_parados(CLIPE_PARADO_MINUTOS, CLIPE_NA_FILA_MINUTOS):
        if not musica.get('comecou'):
            logger.warning(f"[MUSICA] Clipe #{musica['id']} esperando há {CLIPE_NA_FILA_MINUTOS} min sem começar: "
                           "agendado de novo (fila cheia ou tarefa perdida)")
            s.repositorio.atualizar(musica['id'], clipe_agendado_em=_agora())
            s.agenda.fazer_clipe(musica['id'])
        elif musica.get('clipe_erro') != 'retomado':
            # Sem batimento = a tarefa nova conta como "na fila" (CLIPE_NA_FILA_MINUTOS). Uma tarefa antiga ainda viva
            # (só lenta) é rara: toda etapa bate (o retrato entre as tentativas, cada cena) — e o batimento dela impede
            # a nova de reivindicar o clipe enquanto bater.
            s.repositorio.atualizar(musica['id'], clipe_erro='retomado', clipe_rodando_em=None,
                                    clipe_agendado_em=_agora())
            s.agenda.fazer_clipe(musica['id'])
        else:
            _clipe_falhou(s, s.repositorio.por_id(musica['id']) or musica, 'o clipe parou duas vezes')
        retomados += 1
    return retomados


# =================================================================== rotinas

def manutencao(s) -> dict:
    """Beat a cada 5 min: destrava o que uma tarefa perdida (worker reiniciado) deixou parado e reconcilia pagos."""
    letras = 0
    for musica_id in s.repositorio.paradas(m_.ESCREVENDO, 10):
        musica = s.repositorio.por_id(musica_id)
        if musica and musica['letra_suno']:
            # Era um ajuste: volta para a letra que ela já tinha (e devolve o ajuste que não saiu).
            s.repositorio.atualizar(musica_id, status=m_.LETRA_PRONTA, erro='ajuste parado (tarefa perdida)',
                                    ajustes_letra=max(0, musica['ajustes_letra'] - 1))
        else:
            s.repositorio.atualizar(musica_id, status=m_.ERRO_LETRA, erro='letra parada (tarefa perdida)')
        letras += 1
    videos = 0
    for musica in s.repositorio.videos_parados(20):
        # Montagem perdida (worker reiniciado no meio): as fotos continuam no disco — retoma uma vez; se parar de
        # novo, libera para ela tentar outra vez e avisa a equipe.
        if not (musica['video_erro'] or '').startswith('retomado'):
            # 'retomado-recuperacao' guarda que a montagem é da recuperação (se falhar, ela é avisada por e-mail)
            s.repositorio.atualizar(musica['id'], video_erro='retomado-recuperacao'
                                    if musica['video_erro'] == MONTAGEM_DA_RECUPERACAO else 'retomado')
            s.agenda.fazer_video(musica['id'])
        else:
            # videos_parados só traz id e video_erro; o aviso da recuperação precisa da música inteira
            _video_falhou(s, s.repositorio.por_id(musica['id']) or musica, 'a montagem parou duas vezes')
        videos += 1
    consultas = 0
    # Só música parada além do tempo de trava: antes disso a própria cadeia de consultas resolve (e uma segunda
    # cadeia em paralelo dobraria as chamadas ao gerador).
    for musica_id in s.repositorio.paradas(m_.GERANDO, config.MINUTOS_PARA_TRAVA + 2):
        s.agenda.consultar(musica_id)
        consultas += 1
    for musica in s.repositorio.presentes_sem_confirmacao(30):
        # Marcado como enviado, mas o envio não terminou (worker caiu entre a marcação e o Gmail/Meta): a próxima
        # rodada manda só o canal que faltou.
        logger.warning(f"[MUSICA] Presente da música #{musica['id']} ficou sem confirmação de envio; reenviando")
        s.repositorio.atualizar(musica['id'], presente_enviado_em=None)
    liberadas = sum(1 for pedido_id in s.repositorio.pagas_sem_liberar() if liberar_do_pedido(s, pedido_id))
    if liberadas:
        s.notificador.equipe(f'{liberadas} música(s) paga(s) só foram liberadas pela reconciliação')
    return {'letras_destravadas': letras, 'videos_destravados': videos, 'consultas': consultas, 'liberadas': liberadas,
            'presentes': enviar_presentes(s), 'lembretes_fotos': _sem_derrubar(lembrar_fotos_do_video, s),
            'clipes_retomados': _sem_derrubar(_retomar_clipes, s),
            'lembretes_fotos_clipe': _sem_derrubar(lembrar_fotos_do_clipe, s),
            'avisos_clipe_pronto': _sem_derrubar(avisar_clipes_prontos, s)}


def _sem_derrubar(rotina, s, *args):
    """Uma rotina secundária que falhe não derruba o resto (o retorno vira None)."""
    try:
        return rotina(s, *args)
    except Exception:
        logger.exception(f'[MUSICA] {rotina.__name__} falhou na manutenção')
        return None


def _hora_local(idioma, agora):
    """A hora no país do idioma (a janela dos lembretes é a de quem recebe); None = Brasil, a do relógio do servidor."""
    if idioma == idiomas.IDIOMA_PADRAO:
        return None
    from zoneinfo import ZoneInfo
    servidor = agora.replace(tzinfo=ZoneInfo(idiomas.cfg(idiomas.IDIOMA_PADRAO)['fuso']))
    return servidor.astimezone(ZoneInfo(idiomas.cfg(idioma)['fuso'])).hour


class _CobrancaLiberada:
    """repositorio.cobranca_liberada por produto, uma consulta por rodada. Falha ao consultar = liberada (como antes
    da regra: um problema no Redis/banco não pode calar os lembretes)."""

    def __init__(self, s):
        self.s, self.cache = s, {}

    def __call__(self, produto_id):
        if produto_id not in self.cache:
            try:
                self.cache[produto_id] = self.s.repositorio.cobranca_liberada(produto_id)
            except Exception:
                logger.exception(f'[MUSICA] Não deu para saber se a cobrança do produto {produto_id} está liberada')
                self.cache[produto_id] = True
            if not self.cache[produto_id]:
                logger.info(f'[MUSICA] Lembretes do checkout do produto {produto_id} esperando o BB '
                            '(falha recente, sem reserva completa depois)')
        return self.cache[produto_id]


def enviar_lembretes(s) -> int:
    """Tarefa (a cada 5 min): lembretes para quem parou na letra, na prévia ou no checkout, nos tempos da etapa
    (config.LEMBRETES_MINUTOS: 15 min/30 min e 3 h depois de a pessoa entrar nela) — uma série por pessoa e etapa,
    de uma música só, no mínimo 2 h entre dois (regras.escolher_lembretes / proximo_lembrete; docs/MUSICA.md
    "Lembretes"). Grava antes de enviar: uma falha no Gmail não vira e-mail repetido na próxima rodada.
    O e-mail sai a qualquer hora; o SMS que o acompanha (config.LEMBRETES_SMS: o 1º da prévia, o 1º e o 2º do
    checkout) também no 1º lembrete — do 2º em diante, fora da janela de horário, fica guardado e sai na abertura dela
    (enviar_sms_guardados).
    Venda primeiro (cota_email.py): com a cota do Gmail estourada na última hora ou o teto do dia atingido, o
    lembrete sai só por SMS (o e-mail fica de fora; o SMS é pela Comtele). Do 2º lembrete em diante, o e-mail só usa
    até LEMBRETES_RESERVA_DO_1O do teto: o resto fica para o 1º, que vende mais. O teto por rodada adia o resto para a
    rodada seguinte (5 min), sem gravar nada."""
    agora, enviados, na_rodada = _agora(), 0, 0
    # Fora do Brasil o pagamento é na Hotmart (que tem a própria recuperação): lá não existe a etapa checkout — a
    # música conta como prévia (o lembrete leva à prévia, nunca ao nosso checkout em reais). Idioma que ainda não
    # vende (idiomas.py, 'vende'): nenhum lembrete.
    candidatas = [m if _idioma(m) == idiomas.IDIOMA_PADRAO else dict(m, em_checkout=0)
                  for m in s.repositorio.candidatas_lembrete() if idiomas.cfg(_idioma(m)).get('vende', True)]
    _sem_derrubar(enviar_sms_guardados, s, candidatas, agora)
    escolhidas = regras.escolher_lembretes(candidatas, s.repositorio.series_lembrete(), agora,
                                           config.LEMBRETES_MINUTOS, config.LEMBRETES_DIAS)
    cobranca = _CobrancaLiberada(s)
    for musica, etapa, serie, ultimo in escolhidas:
        idioma = _idioma(musica)
        chave = regras.chave_email(musica['email'])
        acao, numero = regras.proximo_lembrete(serie, ultimo, agora,
                                               regras.minutos_da_etapa(config.LEMBRETES_MINUTOS, etapa),
                                               config.LEMBRETES_DIAS, config.LEMBRETES_INTERVALO_EMAIL)
        email_livre = False
        if acao == 'enviar' and etapa == 'checkout' and not cobranca(musica['produto_id']):
            continue   # BB com problema: quem pagou ainda não foi confirmado — nada de "falta pagar" (sai depois)
        if acao == 'enviar':
            if na_rodada >= config.LEMBRETES_POR_RODADA:
                break   # o resto fica para a próxima rodada (nada foi gravado para eles)
            tem_sms = _leva_sms(etapa, numero) and bool(regras.celular_br(musica.get('whatsapp')))
            teto = config.LEMBRETES_EMAIL_POR_DIA
            if numero > 1 and tem_sms and teto > 0:   # a reserva só vale para quem tem o SMS no lugar do e-mail
                teto = max(1, int(teto * config.LEMBRETES_RESERVA_DO_1O))
            email_livre = s.notificador.cota_livre() and s.notificador.lembrete_cabe_no_dia(teto)
            if not email_livre and not tem_sms:
                continue   # sem e-mail agora e sem SMS possível: não gasta a série, sai depois
            na_rodada += 1
        if acao == 'zerar':
            s.repositorio.salvar_serie(chave, etapa, inicio=agora, desde=agora, enviados=0, ultimo_em=None,
                                       musica_id=musica['id'])
        elif acao == 'enviar':
            s.repositorio.salvar_serie(chave, etapa, inicio=serie['inicio'], desde=serie['desde'], enviados=numero,
                                       ultimo_em=agora, musica_id=musica['id'])
        elif serie.get('trocou'):   # outra música assumiu a série: grava o relógio novo dela
            s.repositorio.salvar_serie(chave, etapa, inicio=serie['inicio'], desde=serie['desde'],
                                       enviados=serie['enviados'], ultimo_em=serie.get('ultimo_em'), musica_id=musica['id'])
        if acao != 'enviar':
            continue
        if regras.ORDEM_ETAPAS[etapa] > regras.ORDEM_ETAPAS.get(musica.get('lembrete_etapa'), -1):
            s.repositorio.atualizar(musica['id'], lembrete_etapa=etapa)   # recebeu lembrete nesta etapa: não volta
        respostas = musica['respostas']
        de = regras.primeiro_nome(respostas.get('de'))
        destino = links.checkout(musica) if etapa == 'checkout' else links.previa(musica)
        sms_agora = tem_sms and _sms_agora(musica, numero, agora)
        if not email_livre:
            logger.info(f"[MUSICA] Lembrete {numero} ({etapa}) da música #{musica['id']} só por SMS "
                        f"({'agora' if sms_agora else 'guardado até a janela'}; cota/teto do e-mail)")
        else:
            link = _link_do_lembrete(s, musica, etapa, numero, destino)
            saiu = False
            try:
                assunto, corpo = mensagens.lembrete(
                    etapa, numero, de, regras.para_quem(respostas, idiomas.texto(idioma, 'geral.sem_nome')),
                    link['endereco'] if link else destino, links.sem_lembretes(musica), idioma)
            except Exception:
                logger.exception(f"[MUSICA] Lembrete {numero} ({etapa}) da música #{musica['id']} não foi montado")
                assunto = None
            try:
                if assunto is not None:
                    saiu = (s.notificador.email(musica['produto_id'], musica['email'], assunto, corpo)
                            != 'dev-sem-envio')
            except Exception as erro:
                logger.exception(f"[MUSICA] Lembrete {numero} ({etapa}) da música #{musica['id']} falhou")
                # Apagar o link de um e-mail entregue deixa o botão morto (perde a venda); manter o de um que não saiu
                # só soma 1 em "enviados". Por isso só apaga quando é certo que não saiu.
                saiu = _talvez_saiu(erro)
            else:
                if assunto is not None:
                    enviados += 1
                    try:
                        s.notificador.contar_lembrete()
                    except Exception:
                        logger.exception(f"[MUSICA] Lembrete {numero} ({etapa}) da música #{musica['id']} saiu, mas "
                                         "não foi contado na cota")
            if link and not saiu:
                try:
                    s.notificador.apagar_link(link['id'])   # não saiu (falha, ou dev): não conta como envio
                except Exception:
                    logger.exception(f"[MUSICA] Link {link['id']} do lembrete que não saiu não foi apagado")
        if sms_agora:
            _lembrete_sms(s, musica, etapa, numero, de, destino)
        elif tem_sms:
            try:
                s.repositorio.guardar_sms(chave, etapa, numero)   # fora do horário: sai na abertura da janela
            except Exception:
                logger.exception(f"[MUSICA] SMS do lembrete {numero} ({etapa}) da música #{musica['id']} "
                                 "não foi guardado")
    return enviados


# ======================================================= recuperação (queda do gerador)
# ferramentas/recuperar_erros.py: quem ficou com a música em erro numa queda do gerador recebe a música gerada de novo
# e um e-mail (+ SMS) "ficou pronta, desculpe a espera" que leva à PRÉVIA (paga se amar, como todo mundo).

def regerar_recuperacao(s, musica_id) -> str:
    """Gera de novo uma música parada em erro: 'gerando' (o gerador aceitou; o resto segue o caminho normal:
    consultar → prévia pronta), 'recusou' (ErroGerador: volta a erro) ou 'fora' (não está mais em erro, foi paga ou
    está sem letra). O contador de gerações volta a zero (como no rascunho do admin): as novas tentativas automáticas
    valem de novo. Custo no ROI com motivo 'recuperacao'."""
    musica = s.repositorio.por_id(musica_id)
    if (not musica or musica['status'] != m_.ERRO or musica['liberada_em'] or not musica['letra_suno']
            or not s.repositorio.trocar_status(musica_id, m_.ERRO, m_.GERANDO)):
        return 'fora'
    s.repositorio.atualizar(musica_id, job_id=None)
    try:
        _mandar_gerar(s, {**musica, 'geracoes': 0}, 'recuperacao', no_request=False)
    except m_.ErroGerador as erro:
        s.repositorio.atualizar(musica_id, status=m_.ERRO, erro=str(erro)[:500])
        logger.warning(f"[MUSICA] Recuperação: o gerador recusou a música #{musica_id}: {erro}")
        return 'recusou'
    return 'gerando'


def avisar_recuperada(s, musica_id) -> dict:
    """O e-mail (e o SMS, com celular do Brasil e dentro da janela de horário — ela saiu do site há horas) da música
    recuperada, para a prévia. Conta como o 1º lembrete da prévia (grava a série antes de enviar, como
    enviar_lembretes): o automático de 15 min não sai junto e o 2º (3 h) segue normal. Sem e-mail (cota/teto) nem
    SMS possível agora, não grava nada: o lembrete normal cuida dela. {'email': saiu?, 'sms': saiu?}."""
    resultado = {'email': False, 'sms': False}
    musica = s.repositorio.por_id(musica_id)
    if not musica or musica['status'] != m_.PREVIA_PRONTA or musica['liberada_em'] or not musica['email']:
        return resultado
    agora, idioma, respostas = _agora(), _idioma(musica), musica['respostas']
    telefone = regras.celular_br(musica.get('whatsapp'))
    sms_agora = bool(telefone) and _sms_agora(musica, 2, agora)   # 2 = respeita a janela (não é "acabou de sair")
    email_livre = (s.notificador.cota_livre()
                   and s.notificador.lembrete_cabe_no_dia(config.LEMBRETES_EMAIL_POR_DIA))
    if not email_livre and not sms_agora:
        return resultado
    s.repositorio.salvar_serie(regras.chave_email(musica['email']), 'previa', inicio=agora, desde=agora, enviados=1,
                               ultimo_em=agora, musica_id=musica_id)
    if regras.ORDEM_ETAPAS['previa'] > regras.ORDEM_ETAPAS.get(musica.get('lembrete_etapa'), -1):
        s.repositorio.atualizar(musica_id, lembrete_etapa='previa')
    de = regras.primeiro_nome(respostas.get('de'))
    destino = links.previa(musica)
    if email_livre:
        try:
            assunto, corpo = mensagens.recuperacao(
                de, regras.para_quem(respostas, idiomas.texto(idioma, 'geral.sem_nome')), '{LINK}',
                links.sem_lembretes(musica), idioma)
        except Exception:
            logger.exception(f"[MUSICA] Recuperação: o e-mail da música #{musica_id} não foi montado")
            assunto = None
        if assunto is not None:
            link = _link_do_lembrete(s, musica, 'recuperacao', 1, destino)
            corpo = corpo.replace('{LINK}', html.escape(link['endereco'] if link else destino))
            saiu = False
            try:
                saiu = s.notificador.email(musica['produto_id'], musica['email'], assunto, corpo) != 'dev-sem-envio'
                resultado['email'] = saiu
                s.notificador.contar_lembrete()
            except Exception as erro:
                logger.exception(f"[MUSICA] Recuperação: o e-mail da música #{musica_id} falhou")
                saiu = _talvez_saiu(erro)
            if link and not saiu:
                try:
                    s.notificador.apagar_link(link['id'])
                except Exception:
                    logger.exception(f"[MUSICA] Link {link['id']} da recuperação que não saiu não foi apagado")
    if sms_agora:
        try:
            marca = (s.repositorio.remetente_do_produto(musica['produto_id']) or {}).get('email_nome_remetente')
            resultado['sms'] = bool(s.notificador.sms(
                musica['produto_id'], telefone, lambda l: mensagens.lembrete_sms(de, respostas, l, marca, 0),
                destino, links.base(musica.get('dominio')), 'recuperacao 1', musica_id))
        except Exception:
            logger.exception(f"[MUSICA] Recuperação: o SMS da música #{musica_id} falhou")
    return resultado


def sms_das_recuperadas(s, ids, enviar=True) -> dict:
    """Só o SMS da recuperação, depois (o aviso saiu fora da janela de horário e o SMS ficou de fora). Vai só para
    quem recebeu o aviso (a série da prévia é desta música), ainda está na prévia (não pagou, não abriu o checkout,
    não pediu para parar), tem celular do Brasil, não recebeu este SMS antes e está dentro da janela.
    `enviar=False`: só diz o que faria. {id: 'ok' | 'vai_sair' | 'nao_saiu' | 'fora' | 'sem_aviso' | 'ja_saiu' |
    'sem_celular' | 'fora_do_horario'}."""
    agora = _agora()
    candidatas = {m['id']: m for m in s.repositorio.candidatas_lembrete()}
    series = s.repositorio.series_lembrete()
    resultado = {}
    for musica_id in ids:
        musica = candidatas.get(musica_id)
        if not musica or regras.etapa_lembrete(musica) != 'previa':
            resultado[musica_id] = 'fora'
            continue
        serie = series.get((regras.chave_email(musica['email']), 'previa'))
        if not serie or serie.get('musica_id') != musica_id:
            resultado[musica_id] = 'sem_aviso'
            continue
        telefone = regras.celular_br(musica.get('whatsapp'))
        if not telefone:
            resultado[musica_id] = 'sem_celular'
            continue
        if s.repositorio.sms_ja_tentado(musica_id, 'recuperacao 1'):
            resultado[musica_id] = 'ja_saiu'
            continue
        if not _sms_agora(musica, 2, agora):
            resultado[musica_id] = 'fora_do_horario'
            continue
        if not enviar:
            resultado[musica_id] = 'vai_sair'
            continue
        de, respostas = regras.primeiro_nome(musica['respostas'].get('de')), musica['respostas']
        try:
            marca = (s.repositorio.remetente_do_produto(musica['produto_id']) or {}).get('email_nome_remetente')
            saiu = s.notificador.sms(musica['produto_id'], telefone,
                                     lambda l: mensagens.lembrete_sms(de, respostas, l, marca, 0),
                                     links.previa(musica), links.base(musica.get('dominio')), 'recuperacao 1',
                                     musica_id)
        except Exception:
            logger.exception(f"[MUSICA] Recuperação: o SMS da música #{musica_id} falhou")
            saiu = False
        resultado[musica_id] = 'ok' if saiu else 'nao_saiu'
    return resultado


def _leva_sms(etapa, numero) -> bool:
    """Este lembrete leva SMS? (config.LEMBRETES_SMS: o 1º da prévia e o 1º e o 2º do checkout; a letra não leva.)"""
    return numero in config.LEMBRETES_SMS.get(etapa, ())


def _talvez_saiu(erro) -> bool:
    """O e-mail pode ter sido entregue apesar do erro? Não só quando a falha foi antes do Gmail (EmailNaoSaiu) ou o
    Gmail recusou (HTTP 4xx); tempo esgotado, conexão caída, 5xx e erro desconhecido podem ter entregado."""
    if isinstance(erro, EmailNaoSaiu):
        return False
    status = getattr(getattr(erro, 'resp', None), 'status', None)
    return not (isinstance(status, int) and 400 <= status < 500)


def _link_do_lembrete(s, musica, etapa, numero, destino):
    """O link curto marcado do botão do e-mail (docs/MUSICA.md "De onde veio a compra"). Se falhar, o e-mail sai com o
    link direto: a venda não depende da medição."""
    try:
        return s.notificador.link_lembrete(destino, links.base(musica.get('dominio')), f'{etapa} {numero}',
                                           musica['id'])
    except Exception:
        logger.exception(f"[MUSICA] Link curto do lembrete {numero} ({etapa}) da música #{musica['id']} falhou; "
                         "vai o link direto")
        return None


def _sms_agora(musica, numero, agora) -> bool:
    hora = _hora_local(_idioma(musica), agora)
    return regras.sms_agora(numero, agora.hour if hora is None else hora, config.LEMBRETES_JANELA,
                            config.LEMBRETES_SMS_SEM_HORARIO_ATE)


def enviar_sms_guardados(s, candidatas, agora) -> int:
    """O SMS de um lembrete que caiu fora do horário (guardado por enviar_lembretes) sai quando a janela abre — se a
    música ainda é candidata a lembrete (não paga, sem pedido de parar, sem compra recente da pessoa) e continua na
    mesma etapa, dentro da validade da série. Fora disso, é descartado. Fica guardado enquanto a janela não abre.
    No máximo LEMBRETES_POR_RODADA por rodada: os da noite saem espalhados pela manhã, não todos às 8h."""
    por_id = {m['id']: m for m in candidatas}
    enviados = tentados = 0
    cobranca = _CobrancaLiberada(s)
    for guardado in s.repositorio.sms_guardados():
        if tentados >= config.LEMBRETES_POR_RODADA:
            break   # o resto continua guardado para a rodada seguinte
        musica, etapa, numero = por_id.get(guardado['musica_id']), guardado['etapa'], guardado['numero']
        vale = (musica is not None and regras.etapa_lembrete(musica) == etapa and _leva_sms(etapa, numero)
                and agora - guardado['inicio'] <= timedelta(days=config.LEMBRETES_DIAS))
        if vale and not _sms_agora(musica, numero, agora):
            continue   # ainda fora do horário
        if vale and etapa == 'checkout' and not cobranca(musica['produto_id']):
            continue   # BB com problema: continua guardado até a cobrança ser liberada
        if not s.repositorio.tirar_sms_guardado(guardado['email_chave'], etapa, numero) or not vale:
            continue   # outra rodada já tirou (e mandou), ou não vale mais: descartado
        de = regras.primeiro_nome(musica['respostas'].get('de'))
        destino = links.checkout(musica) if etapa == 'checkout' else links.previa(musica)
        tentados += 1
        enviados += _lembrete_sms(s, musica, etapa, numero, de, destino)
    if tentados:
        logger.info(f'[MUSICA] SMS guardados da noite: {enviados} de {tentados} enviados nesta rodada')
    return enviados


def _lembrete_sms(s, musica, etapa, numero, de, destino) -> bool:
    """O SMS que acompanha o e-mail do lembrete (docs/SMS.md): só nos lembretes de config.LEMBRETES_SMS e com celular
    brasileiro (o WhatsApp do quiz ou do checkout). Uma falha aqui nunca afeta o e-mail. True = saiu (None do
    módulo de SMS = não saiu: celular que recebeu SMS há menos de 2 h, dev, desligado)."""
    telefone = regras.celular_br(musica.get('whatsapp'))
    if not _leva_sms(etapa, numero) or not telefone:
        return False
    try:
        marca = (s.repositorio.remetente_do_produto(musica['produto_id']) or {}).get('email_nome_remetente')
        return bool(s.notificador.sms(musica['produto_id'], telefone,
                          lambda link: mensagens.lembrete_sms(de, musica['respostas'], link, marca, numero),
                          destino, links.base(musica.get('dominio')), f'{etapa} {numero}', musica['id']))
    except Exception:
        logger.exception(f"[MUSICA] SMS do lembrete {numero} ({etapa}) da música #{musica['id']} falhou")
        return False


ORIGEM_DIAS_ANTES = 30   # lembretes e compras de antes do período que ainda contam para atribuir (a série vale 3 dias)
_GRUPOS_ORIGEM = (('site', 'Site (fluxo normal)', 'pagou antes de qualquer lembrete sair'),
                  ('lembrete', 'Lembrete', 'clicou num lembrete e pagou — vai para o último que ela clicou'),
                  ('sem_clique', 'Recebeu lembrete e pagou sem clicar',
                   'voltou por conta própria depois de um lembrete'),
                  ('recompra', 'Recompra / indicação (convite)',
                   'a música nasceu de um convite nosso: área da compra, página do presente ou P.S. de um e-mail'),
                  ('cliente_antiga', 'Já tinha comprado (sem convite)',
                   'o mesmo e-mail já tinha pago outra música e voltou sem o link do convite'))


NOMES_GERADOR = {'kie:suno': 'Suno (kie)', 'apiframe:mureka': 'Mureka', 'apiframe:suno': 'Suno',
                 'suno': 'Suno (conta própria)',
                 'simulado': 'Simulado', 'apiframe': 'Apiframe', '': 'Não gravado'}


def nome_gerador(chave: str | None) -> str:
    """Nome para o admin: 'apiframe:mureka' → 'Mureka' (o desconhecido aparece como está)."""
    return NOMES_GERADOR.get(chave or '', chave)


def painel_geradores(s, produto_id, inicio, fim) -> dict:
    """O quadro "Gerador da música" da Analytics Web (docs/MUSICA.md "Troca automática de gerador"), sem alarme: por
    gerador, as gerações do período (créditos, prontas, falhas e a última falha), as músicas criadas no período que
    ficaram com a prévia dele, quantas venderam e o R$, e o estado do disjuntor (fora desde, última troca, voltou em).
    Os geradores do .env vêm primeiro, na ordem (principal, reserva); depois os que só aparecem no histórico."""
    ordem = [chave_gerador(g) for g in _geradores(s)]
    geracoes = {l['gerador']: l for l in s.repositorio.geracoes_por_gerador(produto_id, inicio, fim)}
    vendas = {l['gerador']: l for l in s.repositorio.vendas_por_gerador(produto_id, inicio, fim)}
    linhas = []
    for chave in ordem + sorted(k for k in set(geracoes) | set(vendas) if k not in ordem):
        g, v = geracoes.get(chave) or {}, vendas.get(chave) or {}
        estado = s.saude.estado(chave) if s.saude and chave in ordem else {}
        n_geracoes, falhas = int(g.get('geracoes') or 0), int(g.get('falhas') or 0)
        com_previa, pagas = int(v.get('com_previa') or 0), int(v.get('pagas') or 0)
        linhas.append({
            'gerador': chave, 'nome': nome_gerador(chave), 'principal': bool(ordem) and chave == ordem[0],
            'reserva': chave in ordem[1:], 'geracoes': n_geracoes, 'creditos': int(g.get('creditos') or 0),
            'prontas': int(g.get('prontas') or 0), 'falhas': falhas, 'ultima_falha': g.get('ultima_falha'),
            'pct_falha': 100.0 * falhas / n_geracoes if n_geracoes else None,
            'com_previa': com_previa, 'pagas': pagas, 'valor': float(v.get('valor') or 0),
            'conversao': 100.0 * pagas / com_previa if com_previa else None,
            'fora_desde': estado.get('aberto_desde'), 'ultima_troca': estado.get('ultima_troca'),
            'voltou_em': estado.get('voltou_em'),
        })
    return {'geradores': linhas}


def origem_das_vendas(s, produto_id, inicio, fim, custo_sms: float) -> dict:
    """O quadro "De onde veio a compra" da Analytics Web (docs/MUSICA.md): cada venda paga no período vai para um
    grupo (regras.origem_da_venda) e, se veio de lembrete, para a marca dele (canal, etapa, nº) e a faixa de horário
    do envio. Por marca: enviados e cliques no período, vendas, R$ e o custo do SMS. Lembretes e compras de até
    ORIGEM_DIAS_ANTES antes do período entram só para atribuir: o lembrete de antes traz a compra do começo do período,
    e a compra de antes "gasta" os lembretes que a trouxeram."""
    desde = inicio - timedelta(days=ORIGEM_DIAS_ANTES)
    links = s.repositorio.links_de_lembrete(produto_id, desde, fim)
    por_pessoa = {}
    for link in links:
        if link.get('email'):   # sem e-mail não há pessoa: não atribui a ninguém
            por_pessoa.setdefault(link['email'], []).append(link)
    grupos = {chave: {'chave': chave, 'nome': nome, 'explica': explica, 'vendas': 0, 'valor': 0.0}
              for chave, nome, explica in _GRUPOS_ORIGEM}
    marcas, faixas, voltas = {}, {nome: {'faixa': nome, 'enviados': 0, 'vendas': 0, 'valor': 0.0}
                                      for _, nome in regras.FAIXAS_HORARIO}, []

    def marca(nome):
        canal, etapa, numero = regras.partes_da_marca(nome)
        return marcas.setdefault(nome, {'marca': nome, 'canal': canal, 'etapa': etapa, 'numero': numero,
                                        'enviados': 0, 'clicaram': 0, 'cliques': 0, 'vendas': 0, 'valor': 0.0,
                                        'custo': 0.0})
    for link in links:
        if not inicio <= link['criado_em'] <= fim:
            continue   # dos ORIGEM_DIAS_ANTES dias antes: só para atribuir venda
        m = marca(link['marca'])
        m['enviados'] += 1
        m['cliques'] += int(link.get('cliques_humanos') or 0)
        m['clicaram'] += bool(regras.clique_antes(link, datetime.max))
        m['custo'] += int(link.get('sms_partes') or 0) * custo_sms
        faixas[regras.faixa_horario(link['criado_em'])]['enviados'] += 1
    todas = sorted(s.repositorio.vendas_do_periodo(produto_id, desde, fim), key=lambda v: v['pago_em'])
    vendas = [v for v in todas if v['pago_em'] >= inicio]
    primeiras = s.repositorio.primeira_compra_por_email(produto_id, [v.get('email') for v in vendas])
    recompra = {o: {'origem': o, 'nome': nome, 'enviados': 0, 'clicaram': 0, 'cliques': 0, 'criadas': 0,
                    'vendas': 0, 'valor': 0.0} for o, nome in regras.ORIGENS_RECOMPRA.items()}
    for origem, criadas in s.repositorio.musicas_por_origem(produto_id, inicio, fim).items():
        if origem in recompra:
            recompra[origem]['criadas'] = criadas
    # Um e-mail por música e convite: o reenvio da entrega e as novas tentativas do presente criam outro link curto
    # para o mesmo e-mail — contam uma vez (clicou = algum dos links dela foi clicado).
    por_email = {}
    for link in s.repositorio.links_de_recompra(produto_id, inicio, fim):
        origem = (link.get('marca') or '')[len(regras.MARCA_RECOMPRA):]
        if origem in recompra:
            por_email.setdefault((origem, link.get('ref_id') or link['id']), []).append(link)
    for (origem, _), links_do_email in por_email.items():
        r = recompra[origem]
        r['enviados'] += 1
        r['cliques'] += sum(int(l.get('cliques_humanos') or 0) for l in links_do_email)
        r['clicaram'] += any(regras.clique_antes(l, datetime.max) for l in links_do_email)
    compra_anterior = {}
    for venda in todas:
        email = venda.get('email')
        # Um lembrete só traz a compra seguinte a ele: na 2ª compra da mesma pessoa, valem os enviados depois da 1ª.
        anterior = compra_anterior.get(email)
        links_dela = [l for l in por_pessoa.get(email, []) if anterior is None or l['criado_em'] > anterior]
        if email:
            compra_anterior[email] = venda['pago_em']
        if venda['pago_em'] < inicio:
            continue   # compra de antes do período: só marca até onde os lembretes já trouxeram compra
        valor = float(venda.get('valor') or 0)
        primeira = primeiras.get(email)
        origem = regras.origem_da_venda(venda['pago_em'], links_dela, venda.get('origem'),
                                        ja_comprou=bool(primeira and primeira < venda['pago_em']))
        if origem['grupo'] == 'recompra':
            recompra[regras.origem_valida(venda.get('origem'))]['vendas'] += 1
            recompra[regras.origem_valida(venda.get('origem'))]['valor'] += valor
        grupos[origem['grupo']]['vendas'] += 1
        grupos[origem['grupo']]['valor'] += valor
        if origem['link']:
            m = marca(origem['link']['marca'])
            m['vendas'] += 1
            m['valor'] += valor
            faixa = faixas[regras.faixa_horario(origem['link']['criado_em'])]
            faixa['vendas'] += 1
            faixa['valor'] += valor
            voltas.append(origem['voltas'])
    total = len(vendas)
    for grupo in grupos.values():
        grupo['pct'] = round(100 * grupo['vendas'] / total, 1) if total else 0.0
    for m in marcas.values():
        m['retorno'] = round(m['valor'] / m['custo'], 1) if m['custo'] else None   # R$ de venda por R$ 1 de SMS
    ordem = {'letra': 0, 'previa': 1, 'checkout': 2}
    return {'total': total, 'valor': sum(float(v.get('valor') or 0) for v in vendas),
            'grupos': list(grupos.values()),
            'lembretes': sorted(marcas.values(), key=lambda m: (m['canal'], ordem.get(m['etapa'], 9), m['numero'])),
            'faixas': list(faixas.values()),
            'recompra': [r for r in recompra.values() if r['enviados'] or r['criadas'] or r['vendas']],
            'voltas_media': round(sum(voltas) / len(voltas), 1) if voltas else None}


def checkout_aberto(s, token) -> None:
    """O checkout desta música abriu (/pay?musica=): ela passa para a etapa checkout dos lembretes. Grava só a 1ª vez."""
    musica = s.repositorio.por_token(token) if token else None
    if musica and not musica.get('checkout_aberto_em') and not musica['liberada_em']:
        s.repositorio.atualizar(musica['id'], checkout_aberto_em=_agora())


def parar_lembretes(s, token) -> bool:
    """O link do rodapé: esta pessoa (o e-mail) não quer mais lembretes, de nenhuma música, por 90 dias."""
    musica = _musica(s, token)
    if musica['email']:
        s.repositorio.parar_lembretes_email(regras.chave_email(musica['email']))
    return True


def limpar_antigas(s) -> dict:
    """Limpeza diária das não compradas, em dois tempos (docs/MUSICA.md "Limpeza"):
    1. aos DIAS_GUARDAR_ARQUIVOS_NAO_PAGAS (7): só os ARQUIVOS saem e a música fica marcada como expirada (a página da
       prévia avisa, o checkout recusa). Em lotes, até acabar ou bater o teto da rodada: o acumulado de quando o prazo
       era 90 dias (~6 mil) sai de uma vez, e um dia sem rodar (worker parado) é recuperado no seguinte;
    2. aos DIAS_GUARDAR_NAO_PAGAS (90): a linha sai do banco (promessa da política de privacidade).
    Cada música é relida antes de apagar: a que foi paga entre a consulta e o apagamento fica."""
    arquivos = 0
    vistas = set()
    while arquivos < config.LIMPEZA_MAX_POR_RODADA:
        lote = [m for m in s.repositorio.arquivos_para_apagar(config.DIAS_GUARDAR_ARQUIVOS_NAO_PAGAS) if m['id'] not in vistas]
        if not lote:
            break
        for item in lote:
            vistas.add(item['id'])
            musica = s.repositorio.por_id(item['id'])
            if not musica or musica['liberada_em'] or musica.get('arquivos_apagados_em'):
                continue
            s.arquivos.apagar(musica['token'])
            s.repositorio.marcar_arquivos_apagados(musica['id'])
            arquivos += 1
            if arquivos >= config.LIMPEZA_MAX_POR_RODADA:
                break
    linhas = 0
    for musica in s.repositorio.nao_pagas_antigas(config.DIAS_GUARDAR_NAO_PAGAS):
        s.arquivos.apagar(musica['token'])
        s.repositorio.apagar(musica['id'])
        linhas += 1
    resultado = {'arquivos_apagados': arquivos, 'linhas_apagadas': linhas,
                 'clipes_limpos': _sem_derrubar(limpar_clipes, s)}
    if arquivos or linhas:
        logger.info(f'[MUSICA] Limpeza: {resultado}')
    return resultado



# ============================================================ admin: refazer a música de uma compra
# docs/MUSICA.md "Refazer a música de uma compra". O admin trabalha num RASCUNHO (uma música nova, sem e-mail nem
# pedido: fora dos lembretes, dos limites e de qualquer aviso à cliente) e só no fim troca o conteúdo da música dela —
# o token, o link, o QR code, o pedido e o presente não mudam. Até a troca, a música dela não é tocada.

# O que o admin pode mudar (a música). E-mail/WhatsApp de quem comprou, pedido, plano, entrega e fotos ficam travados.
CAMPOS_EDITAVEIS = ('para_quem', 'nome', 'apelido', 'pronuncia', 'ocasiao', 'ocasiao_outra', 'lembrancas',
                    'frase_obrigatoria', 'clima', 'estilo', 'voz', 'de')
_EM_ANDAMENTO = (m_.ESCREVENDO, m_.GERANDO, m_.PROCESSANDO)
_NOMES_CAMPOS = {'para_quem': 'pra quem é', 'ocasiao': 'ocasião', 'clima': 'tom', 'estilo': 'estilo', 'voz': 'voz'}


def _original_paga(s, musica_id):
    musica = s.repositorio.por_id(musica_id)
    if not musica or not musica['liberada_em'] or musica.get('rascunho_de'):
        raise Recusa('Só dá para refazer uma música já paga.', 404)
    return musica


def _rascunho(s, rascunho_id, livre=True):
    """O rascunho ainda não usado. `livre`: recusa se ele está escrevendo ou gerando agora."""
    rascunho = s.repositorio.por_id(rascunho_id)
    if not rascunho or not rascunho.get('rascunho_de') or rascunho.get('rascunho_usado_em'):
        raise Recusa('Este rascunho não existe ou já foi usado.', 404)
    if livre and rascunho['status'] in _EM_ANDAMENTO:
        raise Recusa('Espere terminar o que está em andamento (letra ou música).')
    return rascunho


def respostas_editadas(base: dict, formulario, idioma=None) -> dict:
    """As escolhas do formulário do admin sobre as `base`: só CAMPOS_EDITAVEIS (qualquer outro campo enviado é
    ignorado) e só combinações que o quiz aceita (mesmas regras da cliente: quiz.relacao_invalida e estilo_voz_invalido),
    no quiz do idioma da música."""
    quiz = _quiz.do_idioma(idioma)
    respostas = dict(base)
    for campo in CAMPOS_EDITAVEIS:
        if campo in formulario:
            valor = str(formulario.get(campo) or '').strip()[:MAX_LETRAS_LEMBRANCAS if campo == 'lembrancas' else 1500]
            if valor:
                respostas[campo] = valor
            else:
                respostas.pop(campo, None)
    if respostas.get('nome') != base.get('nome'):
        respostas.pop('pessoas', None)   # grupo com os nomes editados à mão: vale o "nome" (a IA trata o plural)
    respostas = regras.respostas_atuais(respostas, quiz)
    if not respostas.get('nome') or not respostas.get('lembrancas') or not respostas.get('de'):
        raise Recusa('Preencha o nome, as lembranças e a dedicatória ("de").')
    # Confere só o grupo que o admin mexeu, com as regras do quiz: relação/ocasião/tom entre si e estilo/voz entre si.
    # Uma música de uma versão antiga do quiz (ex.: sem ocasião) pode trocar a voz ou corrigir o nome sem travar por
    # algo que já era assim.
    def mexeu(*campos):
        return any(respostas.get(c) != base.get(c) for c in campos)
    erro = ((mexeu('para_quem', 'ocasiao', 'clima') and quiz.relacao_invalida(respostas))
            or (mexeu('estilo', 'voz') and quiz.estilo_voz_invalido(respostas)))
    if erro:
        raise Recusa(f"Essa escolha de {_NOMES_CAMPOS.get(erro, erro)} não combina com as outras (o quiz não deixaria).")
    return respostas


def criar_rascunho(s, musica_id, formulario, letra_nova=False, cliente=False, pedido=None, respostas=None):
    """"Refazer a música": rascunho com as escolhas (editadas) e, de partida, a LETRA ATUAL dela — para ajustar só o
    que ela pediu. `letra_nova`: escreve outra do zero com as escolhas (quando mudou relação, lembranças, tom...), com
    o `pedido` junto, se houver. `cliente`: foi ela quem começou (a página de ajuste dela; o admin vê um selo).
    `respostas`: já conferidas (o ajuste da cliente vem do quiz, não do formulário do admin)."""
    original = _original_paga(s, musica_id)
    if s.repositorio.rascunho_ativo(original['id']):
        raise Recusa('Já existe um rascunho para esta música: use ou descarte antes de começar outro.')
    if respostas is None:
        respostas = respostas_editadas(original['respostas'], formulario, _idioma(original))
    rascunho = s.repositorio.criar(original['produto_id'], respostas, None, None, None, None, original['dominio'],
                                   _idioma(original))
    campos = {'rascunho_de': original['id'], 'rascunho_cliente': 1 if cliente else 0}
    if not letra_nova:
        campos.update(status=m_.LETRA_PRONTA, titulo=original['titulo'], letra_exibicao=original['letra_exibicao'],
                      letra_suno=original['letra_suno'], modelo_letra=original['modelo_letra'])
    s.repositorio.atualizar(rascunho['id'], **campos)
    if s.repositorio.rascunhos_ativos(original['id']) != [rascunho['id']]:   # clique duplo / dois admins
        s.repositorio.apagar(rascunho['id'])   # quem vê outro desiste (no pior caso os dois: é só clicar de novo)
        raise Recusa('Outro rascunho foi criado ao mesmo tempo para esta música. Recarregue a página.')
    if letra_nova:
        s.agenda.escrever_letra(rascunho['id'], pedido or None)
    logger.info(f"[MUSICA] Rascunho #{rascunho['id']} criado para refazer a música #{original['id']}"
                f"{' (pela cliente)' if cliente else ''}")
    return s.repositorio.por_id(rascunho['id'])


def editar_escolhas_rascunho(s, rascunho_id, formulario, letra_nova=False):
    rascunho = _rascunho(s, rascunho_id)
    respostas = respostas_editadas(rascunho['respostas'], formulario, _idioma(rascunho))
    campos = {'respostas': respostas}
    if respostas != rascunho['respostas'] and rascunho['status'] == m_.PREVIA_PRONTA:
        campos['status'] = rascunho['status'] = m_.LETRA_PRONTA   # a música gerada era das escolhas antigas
    s.repositorio.atualizar(rascunho['id'], **campos)
    if letra_nova:
        _escrever_rascunho(s, rascunho)


def _escrever_rascunho(s, rascunho, instrucao=None, contar=False):
    """`contar`: o ajuste é um dos LIMITE_AJUSTES_CLIENTE dela — conta ANTES de agendar (a tarefa pode falhar e
    devolver antes de esta requisição terminar)."""
    if not s.repositorio.trocar_status(rascunho['id'], rascunho['status'], m_.ESCREVENDO):   # clique duplo
        raise Recusa('A letra já está sendo escrita.')
    if contar:
        s.repositorio.atualizar(rascunho['id'], ajustes_letra=rascunho['ajustes_letra'] + 1)
        s.agenda.escrever_letra(rascunho['id'], instrucao, devolver=True)
    else:
        s.agenda.escrever_letra(rascunho['id'], instrucao)


def ajustar_rascunho(s, rascunho_id, instrucao):
    """Ajuste da letra pela IA (sem o limite de ajustes da cliente), a partir da letra atual do rascunho."""
    rascunho = _rascunho(s, rascunho_id)
    instrucao = (instrucao or '').strip()[:800]
    if not instrucao:
        raise Recusa('Escreva o que mudar na letra.')
    if not rascunho['letra_suno']:
        raise Recusa('O rascunho ainda não tem letra.')
    _escrever_rascunho(s, rascunho, instrucao)


def editar_letra_rascunho(s, rascunho_id, titulo, exibicao, cantada):
    """Letra à mão: a que a cliente lê e a cantada (vai para o gerador: [Verse], [Chorus]... e o nome escrito como se
    fala). Volta para "letra pronta": precisa criar a música de novo."""
    rascunho = _rascunho(s, rascunho_id)
    titulo, exibicao, cantada = (titulo or '').strip()[:255], (exibicao or '').strip(), (cantada or '').strip()
    if not titulo or not exibicao or not cantada:
        raise Recusa('Preencha o título e as duas letras.')
    if len(cantada) > 3000:
        raise Recusa('A letra cantada está longa demais para o gerador (até 3.000 caracteres).')
    s.repositorio.atualizar(rascunho['id'], status=m_.LETRA_PRONTA, titulo=titulo, letra_exibicao=exibicao,
                            letra_suno=cantada)


def gerar_rascunho(s, rascunho_id):
    """Cria (ou recria) a música do rascunho — sem o limite diário da cliente; cada geração custa crédito."""
    rascunho = _rascunho(s, rascunho_id)
    if rascunho['status'] not in (m_.LETRA_PRONTA, m_.PREVIA_PRONTA, m_.ERRO) or not rascunho['letra_suno']:
        raise Recusa('O rascunho precisa ter a letra pronta para criar a música.')
    if not s.repositorio.trocar_status(rascunho['id'], rascunho['status'], m_.GERANDO):
        raise Recusa('A música já está sendo criada.')
    s.repositorio.atualizar(rascunho['id'], job_id=None, geracoes=0)   # as novas tentativas automáticas valem de novo
    try:
        _mandar_gerar(s, s.repositorio.por_id(rascunho['id']), 'ajuste')
    except m_.ErroGerador as erro:
        s.repositorio.atualizar(rascunho['id'], status=rascunho['status'], job_id=rascunho['job_id'],
                                geracoes=rascunho['geracoes'])
        raise Recusa(f'O gerador recusou agora: {erro}. Tente de novo em alguns minutos.', 503)
    if rascunho.get('rascunho_cliente'):   # o ajuste grátis dela é usado quando a música nova vai ao gerador
        s.repositorio.marcar_ajuste_cliente(rascunho['rascunho_de'])   # (por ela ou pelo admin no rascunho dela)


def usar_rascunho(s, rascunho_id, avisar=True) -> dict:
    """"Usar esta na compra da cliente": o conteúdo do rascunho entra na música dela (mesmo token, link, QR, pedido
    e presente). Áudios trocados sem janela quebrada (arquivos.copiar_audios); se ela tinha mandado fotos para o
    videoclipe, ele é refeito com as mesmas fotos, versão e legenda; e-mail para ela se `avisar`."""
    rascunho = _rascunho(s, rascunho_id)
    if rascunho['status'] != m_.PREVIA_PRONTA or not rascunho['faixas']:
        raise Recusa('Crie a música do rascunho e ouça antes de usar.')
    original = _original_paga(s, rascunho['rascunho_de'])
    if original['video_status'] == 'fazendo':   # o vídeo em andamento sairia com o áudio novo e a letra antiga
        raise Recusa('O videoclipe dela está sendo feito agora. Espere uns minutos e tente de novo.')
    if original.get('clipe_status') == 'fazendo':   # idem o clipe animado
        raise Recusa('O clipe animado dela está sendo feito agora. Espere uns minutos e tente de novo.')
    if not s.repositorio.marcar_rascunho_usado(rascunho['id']):   # clique duplo / dois admins
        raise Recusa('Este rascunho não existe ou já foi usado.', 404)
    numeros = [f['numero'] for f in rascunho['faixas']]
    try:
        s.arquivos.copiar_audios(rascunho['token'], original['token'], numeros)
    except OSError as erro:
        s.repositorio.marcar_rascunho_usado(rascunho['id'], usado=False)   # copiar de novo refaz tudo
        logger.exception(f"[MUSICA] Cópia dos áudios do rascunho #{rascunho['id']} falhou")
        if getattr(erro, 'troca_parcial', False):
            s.notificador.equipe(f"Música #{original['id']}: troca dos áudios ficou pela metade ({erro})")
            raise Recusa(f'A troca dos arquivos parou no meio ({erro}). Clique em "Usar esta na compra" de novo '
                         'para completar.', 500)
        raise Recusa(f'Não deu para copiar os arquivos do rascunho ({erro}). A música dela não mudou.', 500)
    s.repositorio.atualizar(original['id'], titulo=rascunho['titulo'], letra_exibicao=rascunho['letra_exibicao'],
                            letra_suno=rascunho['letra_suno'], respostas=rascunho['respostas'],
                            faixas=rascunho['faixas'], modelo_letra=rascunho['modelo_letra'], refeita_em=_agora(),
                            gerador=rascunho.get('gerador') or original.get('gerador'))
    # Refaz só o vídeo que ela já pediu (pronto ou que falhou), com a versão e a legenda que ela escolheu.
    video = (original['video_status'] in ('pronto', 'erro') and s.arquivos.tem_fotos(original['token'])
             and VIDEOCLIPE in s.repositorio.recursos_do_pedido(original['pedido_id']))
    if video:
        versao = original['video_versao'] if original['video_versao'] in numeros else numeros[0]
        s.repositorio.atualizar(original['id'], video_status='fazendo', video_versao=versao, video_erro=None,
                                video_avisado_em=original.get('video_avisado_em') or _agora())   # sem "ficou pronto"
        s.agenda.fazer_video(original['id'])
    clipe = _clipe_com_a_musica_nova(s, original, numeros)
    avisada = False
    pedido = s.repositorio.pedido_pago(original['pedido_id']) if avisar else None
    if avisar and not pedido:   # pedido fora de "pago" (ex.: devolvido): sem link da compra para mandar
        logger.warning(f"[MUSICA] Música #{original['id']} refeita sem aviso: o pedido não está como pago")
    if pedido:
        respostas = rascunho['respostas']
        idioma = _idioma(original)
        assunto, corpo = mensagens.musica_atualizada(
            regras.primeiro_nome(pedido.get('contact_name'), respostas.get('de')),
            regras.para_quem(respostas, idiomas.texto(idioma, 'geral.sem_nome')),
            links.compra(pedido.get('guid'), pedido.get('dns_origem') or original['dominio'], idioma), video, idioma,
            clipe=clipe)
        try:
            s.notificador.email(original['produto_id'], pedido.get('email') or original['email'], assunto, corpo)
            avisada = True
        except Exception:
            logger.exception(f"[MUSICA] Aviso da música refeita #{original['id']} não saiu")
            s.notificador.equipe(f"Música #{original['id']} refeita, mas o e-mail para a cliente não saiu")
    logger.info(f"[MUSICA] Música #{original['id']} refeita com o rascunho #{rascunho['id']} "
                f"(vídeo refeito: {video}, clipe: {clipe}, cliente avisada: {avisada})")
    return {'video': video, 'clipe': clipe, 'avisada': avisada}


def _clipe_com_a_musica_nova(s, original, numeros) -> str | None:
    """A música mudou (refeita pelo admin ou ajustada pela cliente): o clipe animado que ela já tinha (pronto ou com
    erro) é refeito sem cobrar, com a letra e o áudio novos — 'refeito' com o retrato guardado (até
    DIAS_TROCAR_FOTOS_CLIPE) ou as fotos; sem eles (a limpeza apagou), 'fotos': a área da compra volta a pedir as
    fotos (sem gastar a troca grátis) e o clipe antigo continua lá até o novo ficar pronto. None = não tinha clipe."""
    if original.get('clipe_status') not in ('pronto', 'erro') or ANIMACAO not in s.repositorio.recursos_da_musica(original):
        return None
    if original.get('clipe_versao') not in numeros:
        s.repositorio.atualizar(original['id'], clipe_versao=numeros[0])
    if refazer_clipe(s, original['id'], manter_retrato=True):
        return 'refeito'
    agora = s.repositorio.por_id(original['id'])
    if agora.get('clipe_status') == 'fazendo':
        # Ela tocou em "trocar as fotos"/"tentar de novo" neste instante. Tarefa ainda na fila: o roteiro e as cenas
        # da música antiga saem (o retrato serve) e a versão volta a valer — o clipe sai com a música nova.
        if not agora.get('clipe_rodando_em'):
            pasta = s.arquivos.pasta_clipe(original['token'])
            (pasta / 'roteiro.json').unlink(missing_ok=True)
            shutil.rmtree(pasta / 'cenas', ignore_errors=True)
            if agora.get('clipe_versao') not in numeros:
                s.repositorio.atualizar(original['id'], clipe_versao=numeros[0])
        else:   # já rodando (raríssimo): pode ter usado o roteiro da música antiga
            s.notificador.equipe(f"Música #{original['id']} refeita com o clipe animado rodando: conferir o clipe "
                                 "quando ficar pronto (pode ter saído com a letra antiga)")
        return 'refeito'
    s.repositorio.atualizar(original['id'], clipe_status=None, clipe_erro=None)
    return 'fotos'



def descartar_rascunho(s, rascunho_id) -> int:
    """Apaga o rascunho (e os arquivos dele). Devolve o id da música original, para voltar à página dela."""
    rascunho = _rascunho(s, rascunho_id, livre=False)
    if rascunho['status'] in (m_.GERANDO, m_.PROCESSANDO) and rascunho.get('gerando_desde') \
            and _agora() - rascunho['gerando_desde'] < timedelta(minutes=30):   # o download recriaria a pasta
        raise Recusa('A música do rascunho está sendo criada. Espere terminar para descartar.')
    s.arquivos.apagar(rascunho['token'])
    s.repositorio.apagar(rascunho['id'])
    return rascunho['rascunho_de']


# ============================================================ a cliente ajusta a música já paga
# docs/MUSICA.md "A cliente ajusta a música". O mesmo rascunho do admin (rascunho_cliente=1), pela página
# /compra/<guid>/ajustar: uma vez grátis por compra, até DIAS_AJUSTE_CLIENTE dias depois da liberação. O ajuste é
# usado quando ela manda criar a música nova (é o que custa crédito); até lá ela pode desistir e começar de novo. No
# fim ela escolhe entre a nova ("usar": entra na música dela, mesmo link/QR/presente) e a antiga ("manter").

PODE, ANDAMENTO, EQUIPE, USADO, PRAZO = 'pode', 'andamento', 'equipe', 'usado', 'prazo'
# O que pede letra nova (o resto ajusta a letra atual; só a voz não mexe na letra). O estilo também: um rap ou um
# mariachi pedem outra métrica (decisão do Leo, 02/12/2026).
_PEDEM_LETRA_NOVA = ('para_quem', 'ocasiao', 'ocasiao_outra', 'lembrancas', 'clima', 'estilo')
NOVA, AJUSTE, IGUAL = 'nova', 'ajuste', 'igual'


def ajuste_da_compra(s, guid) -> dict:
    """O que a página de ajuste mostra: `situacao` = pode (começar) / andamento (o rascunho dela) / equipe (o admin
    está refazendo) / usado / prazo; mais o pedido, a música, os recursos e o rascunho (no andamento)."""
    pedido, musica, recursos = compra(s, guid)
    situacao, rascunho = situacao_do_ajuste(s, musica)
    return {'situacao': situacao, 'pedido': pedido, 'musica': musica, 'recursos': recursos,
            'rascunho': rascunho if situacao == ANDAMENTO else None,
            'ajustes_restantes': max(0, config.LIMITE_AJUSTES_CLIENTE - rascunho['ajustes_letra'])
            if situacao == ANDAMENTO else config.LIMITE_AJUSTES_CLIENTE}


def situacao_do_ajuste(s, musica) -> tuple[str, dict | None]:
    """(situação, rascunho ativo) de uma música paga — também decide o link na área da compra."""
    rascunho = s.repositorio.rascunho_ativo(musica['id'])
    if rascunho and not rascunho.get('rascunho_cliente'):
        return EQUIPE, rascunho
    if rascunho:
        return ANDAMENTO, rascunho
    if musica.get('ajuste_cliente_em'):
        return USADO, None
    if _agora() - musica['liberada_em'] > timedelta(days=config.DIAS_AJUSTE_CLIENTE):
        return PRAZO, None
    return PODE, None


def _ajuste_em_andamento(s, guid) -> dict:
    ajuste = ajuste_da_compra(s, guid)
    if ajuste['situacao'] != ANDAMENTO:
        raise Recusa('Este ajuste já terminou. Volte para a sua música.', 409)
    return ajuste


def _pedido_de_ajuste(idioma, antes: dict, depois: dict, pedido: str) -> str:
    """O que a IA recebe para ajustar a letra atual: as trocas de nome, apelido, pronúncia, frase e dedicatória que
    ela fez no formulário (no idioma da letra) e o pedido escrito por ela."""
    partes = []
    for campo in ('nome', 'apelido', 'pronuncia', 'frase_obrigatoria', 'de'):
        a, d = (antes.get(campo) or '').strip(), (depois.get(campo) or '').strip()
        if a != d:
            chave = f'letra.troca_{campo}' if d else f'letra.tira_{campo}'
            partes.append(idiomas.texto(idioma, chave, antes=a, depois=d))
    if pedido:
        partes.append(pedido)
    return ' '.join(p for p in partes if p and not p.startswith('letra.'))[:1500]


def prazo_do_ajuste(musica) -> datetime:
    """Até quando ela pode começar o ajuste grátis (horário de Brasília)."""
    return musica['liberada_em'] + timedelta(days=config.DIAS_AJUSTE_CLIENTE)


def _normal(valor) -> str:
    return ' '.join(str(valor or '').split())


def mudancas(antes: dict, depois: dict) -> list[str]:
    """Os campos que mudaram (CAMPOS_EDITAVEIS, sem contar espaços e quebras de linha). A mesma regra para o resumo
    que ela vê e para o que o servidor faz depois."""
    return [c for c in CAMPOS_EDITAVEIS if _normal(antes.get(c)) != _normal(depois.get(c))]


def caminho_da_letra(mudou, pedido='') -> str:
    """nova (do zero) / ajuste (da letra atual) / igual (só a voz mudou)."""
    if set(mudou) & set(_PEDEM_LETRA_NOVA):
        return NOVA
    return AJUSTE if (set(mudou) - {'voz'} or _normal(pedido)) else IGUAL


def _pode_comecar(ajuste):
    situacao = ajuste['situacao']
    if situacao == EQUIPE:
        raise Recusa('Nossa equipe já está cuidando da sua música. Você recebe um e-mail quando ficar pronta.', 409)
    if situacao == ANDAMENTO:
        raise Recusa('Você já começou um ajuste. Recarregue a página.', 409)
    if situacao == USADO:
        raise Recusa('Você já usou o ajuste grátis desta música.', 409)
    if situacao == PRAZO:
        raise Recusa(f'O ajuste grátis vale por {config.DIAS_AJUSTE_CLIENTE} dias depois da compra.', 409)


def _respostas_do_quiz(original, montadas: dict) -> dict:
    """As respostas novas a partir do quiz em modo ajuste (já montadas como no quiz normal: regras.montar_respostas).
    Campo que não veio = ela apagou (ex.: tirou o apelido). Confere as combinações como o admin; as mensagens são as
    dela."""
    formulario = {c: montadas.get(c) or '' for c in CAMPOS_EDITAVEIS}
    try:
        respostas = respostas_editadas(original['respostas'], formulario, _idioma(original))
    except Recusa:
        if not all(_normal(formulario.get(c)) for c in ('nome', 'lembrancas', 'de')):
            raise Recusa('Faltou preencher o nome, as lembranças ou o seu nome.')
        raise Recusa('Essas escolhas não combinam entre si. Confira e tente de novo.')
    antigas = original['respostas'].get('lembrancas') or ''
    if len(antigas) > MAX_LETRAS_LEMBRANCAS and _normal(montadas.get('lembrancas')) == _normal(antigas[:MAX_LETRAS_LEMBRANCAS]):
        respostas['lembrancas'] = antigas   # quiz antigo (3 caixas) passava do limite de hoje: a caixa cortou, não ela
    if montadas.get('pessoas'):
        respostas['pessoas'] = montadas['pessoas']   # grupo: a lista com o nome/apelido/pronúncia de cada uma
    else:
        respostas.pop('pessoas', None)
    return respostas


def cliente_resumo_ajuste(s, guid, montadas: dict) -> dict:
    """A tela de resumo, antes de gastar qualquer coisa: o que mudou, antes e depois, e o caminho da letra. Nada é
    gravado (se ela não mudou nada, nada acontece)."""
    ajuste = ajuste_da_compra(s, guid)
    _pode_comecar(ajuste)
    original = ajuste['musica']
    depois = _respostas_do_quiz(original, montadas)
    mudou = mudancas(original['respostas'], depois)
    return {'mudou': mudou, 'antes': original['respostas'], 'depois': depois, 'letra': caminho_da_letra(mudou),
            'musica': original}


def cliente_comecar_ajuste(s, guid, montadas: dict, pedido=''):
    """Depois do resumo: cria o rascunho dela com as respostas novas. Letra nova, ajuste da letra atual (com as trocas
    de nome/apelido/pronúncia/frase/"de" e o pedido escrito) ou a mesma letra (só a voz)."""
    ajuste = ajuste_da_compra(s, guid)
    _pode_comecar(ajuste)
    original = ajuste['musica']
    idioma = _idioma(original)
    pedido = _normal(pedido)[:800]
    respostas = _respostas_do_quiz(original, montadas)
    mudou = mudancas(original['respostas'], respostas)
    if not mudou and not pedido:
        raise Recusa('Mude alguma escolha ou escreva o que você quer mudar na letra.')
    caminho = caminho_da_letra(mudou, pedido)
    comecados = original.get('ajustes_comecados_cliente') or 0
    if comecados >= config.RECOMECOS_AJUSTE_CLIENTE:
        raise Recusa('Você já começou o ajuste muitas vezes. Responda o e-mail da sua compra que a nossa equipe ajuda.', 409)
    try:
        rascunho = criar_rascunho(s, original['id'], {}, letra_nova=caminho == NOVA, cliente=True,
                                  pedido=pedido if caminho == NOVA else None, respostas=respostas)
    except Recusa:   # outro rascunho ao mesmo tempo (clique duplo, ou o admin começou agora)
        raise Recusa('Você já começou um ajuste. Recarregue a página.', 409)
    s.repositorio.atualizar(original['id'], ajustes_comecados_cliente=comecados + 1)
    instrucao = _pedido_de_ajuste(idioma, original['respostas'], respostas, pedido) if caminho == AJUSTE else ''
    if instrucao:   # vazio (ex.: só tirou a pronúncia) = a letra atual serve; sem isso a IA escreveria outra do zero
        _escrever_rascunho(s, rascunho, instrucao)
    return s.repositorio.por_id(rascunho['id'])


def cliente_pedir_ajuste(s, guid, pedido):
    """Passo 2: mais um ajuste na letra nova (até LIMITE_AJUSTES_CLIENTE), antes de criar a música."""
    ajuste = _ajuste_em_andamento(s, guid)
    rascunho = ajuste['rascunho']
    pedido = ' '.join((pedido or '').split())[:800]
    if not pedido:
        raise Recusa('Escreva o que você quer mudar na letra.')
    if rascunho['status'] == m_.ESCREVENDO:   # clique duplo
        raise Recusa('A letra já está sendo reescrita.')
    if rascunho['status'] == m_.ERRO_LETRA:
        raise Recusa('Não deu para escrever a letra nova. Volte para a sua música e comece de novo.', 409)
    if ajuste['musica'].get('ajuste_cliente_em') or rascunho['status'] != m_.LETRA_PRONTA:
        raise Recusa('A letra não pode mais mudar: a música nova já foi criada.', 409)
    if rascunho['ajustes_letra'] >= config.LIMITE_AJUSTES_CLIENTE:
        raise Recusa('Você já usou todos os ajustes desta letra.')
    _escrever_rascunho(s, rascunho, pedido, contar=True)   # trocar_status antes = só uma requisição conta


def cliente_criar_musica(s, guid):
    """Passo 3: cria a música nova — aqui o ajuste grátis é usado (quando o gerador aceita; recusado na hora, nada
    muda e ela tenta de novo). Se o gerador falhar de vez (erro), ela tenta de novo até TENTATIVAS_AJUSTE_CLIENTE."""
    ajuste = _ajuste_em_andamento(s, guid)
    rascunho, original = ajuste['rascunho'], ajuste['musica']
    if rascunho['status'] == m_.ERRO_LETRA:
        raise Recusa('Não deu para escrever a letra nova. Volte para a sua música e comece de novo.', 409)
    de_novo = rascunho['status'] == m_.ERRO
    if de_novo and rascunho['outras_versoes'] >= config.TENTATIVAS_AJUSTE_CLIENTE:   # a equipe já foi avisada
        raise Recusa('Não deu para criar a música nova. Nossa equipe já foi avisada e vai cuidar dela.', 503)
    if not de_novo and (rascunho['status'] != m_.LETRA_PRONTA or not rascunho['letra_suno']):
        raise Recusa('Esta música já está sendo criada.')
    try:
        gerar_rascunho(s, rascunho['id'])   # marca o ajuste como usado, se o gerador aceitou
    except Recusa as recusa:
        if recusa.status == 503:
            s.notificador.equipe(f"Gerador recusou o ajuste da cliente na música #{original['id']}: {recusa.mensagem}")
            raise Recusa('Nosso estúdio está ocupado agora. Tente de novo em alguns minutos.', 503)
        raise Recusa('Esta música já está sendo criada.')
    if de_novo:
        s.repositorio.atualizar(rascunho['id'], outras_versoes=rascunho['outras_versoes'] + 1)
        if rascunho['outras_versoes'] + 1 >= config.TENTATIVAS_AJUSTE_CLIENTE:   # última tentativa: avisa uma vez só
            s.notificador.equipe(f"Ajuste da cliente na música #{original['id']}: última tentativa do gerador "
                                 f"(rascunho #{rascunho['id']}). Se falhar de novo, refazer pelo admin.")
    logger.info(f"[MUSICA] A cliente mandou criar a música nova do ajuste da música #{original['id']} "
                f"(rascunho #{rascunho['id']})")


def cliente_usar(s, guid) -> dict:
    """Passo 4: "Usar a nova" — entra na música dela (mesmo link, QR code e presente; o vídeo é refeito)."""
    ajuste = _ajuste_em_andamento(s, guid)
    rascunho, original = ajuste['rascunho'], ajuste['musica']
    if rascunho['status'] != m_.PREVIA_PRONTA or not rascunho['faixas']:
        raise Recusa('Espere a música nova ficar pronta.', 409)
    if original['video_status'] == 'fazendo':
        raise Recusa('O seu videoclipe está sendo feito agora. Espere uns minutos e tente de novo.', 409)
    if original.get('clipe_status') == 'fazendo':
        raise Recusa('O seu clipe animado está sendo feito agora. Espere uns minutos e tente de novo.', 409)
    try:
        resultado = usar_rascunho(s, rascunho['id'], avisar=False)
    except Recusa as recusa:
        if recusa.status == 404:
            raise Recusa('Este ajuste já terminou. Volte para a sua música.', 409)
        s.notificador.equipe(f"Música #{original['id']}: a troca pela música nova da cliente falhou ({recusa.mensagem})")
        raise Recusa('Não deu para trocar a música agora. Tente de novo em alguns minutos.', recusa.status)
    logger.info(f"[MUSICA] A cliente trocou a música #{original['id']} pela nova (rascunho #{rascunho['id']})")
    return resultado


def cliente_manter(s, guid) -> bool:
    """"Manter a minha" (depois de ouvir) ou "Desistir": apaga o rascunho. Se ela desistiu antes de criar a música
    nova, o ajuste grátis volta para ela. Devolve se ele foi usado."""
    ajuste = _ajuste_em_andamento(s, guid)
    rascunho, original = ajuste['rascunho'], ajuste['musica']
    try:
        descartar_rascunho(s, rascunho['id'])
    except Recusa as recusa:
        if recusa.status == 404:
            raise Recusa('Este ajuste já terminou. Volte para a sua música.', 409)
        raise Recusa('Espere a música nova ficar pronta.', 409)
    # O ajuste só é marcado quando o gerador aceita (gerar_rascunho): desistir antes de criar não gasta nada.
    usado = bool(original.get('ajuste_cliente_em')) or bool(rascunho['faixas']) or rascunho['geracoes'] > 0
    logger.info(f"[MUSICA] A cliente manteve a música #{original['id']} (rascunho #{rascunho['id']} descartado, "
                f"ajuste usado: {usado})")
    return usado
