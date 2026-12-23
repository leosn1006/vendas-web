"""Monta os serviços (adaptadores das portas) a partir do .env. É o único lugar que conhece os provedores.

Geradores (config.GERADORES, em ordem: principal e reserva): kie:suno | apiframe:mureka | apiframe:suno | suno (conta própria,
quando existir) | simulado (dev e testes). Sem MUSICA_GERADORES, vale o MUSICA_GERADOR de antes.
"""
from dataclasses import dataclass, field
from functools import lru_cache

from musica import config, idiomas, portas


@dataclass
class Servicos:
    gerador: portas.GeradorMusica
    escritor: portas.EscritorLetra
    transcritor: portas.Transcritor | None
    ditado: portas.Ditado
    audio: portas.Audio
    video: portas.Video
    repositorio: portas.Repositorio
    notificador: portas.Notificador
    agenda: portas.Agenda
    arquivos: object
    instrucoes_letra: str
    estilos: dict
    # A troca automática (casos_de_uso): os geradores em ordem e o disjuntor. Vazios (testes antigos): só `gerador`.
    geradores: list = field(default_factory=list)
    saude: portas.SaudeGerador | None = None
    # Geradores reais fora da ordem: só para consultar o job (e receber o aviso) de música criada por um gerador que
    # acabou de sair do MUSICA_GERADORES (ex.: tiraram a kie com músicas gerando nela). Nunca criam música.
    geradores_fora: list = field(default_factory=list)
    # Clipe animado: geradores de imagem em ordem (principal, reserva), roteirista, montagem e a transcrição (None
    # quando o clipe é simulado: o Mac de dev não chama IA). Vazios nos testes antigos.
    imagens: list = field(default_factory=list)
    roteirista: portas.Roteirista | None = None
    montador_clipe: portas.MontadorClipe | None = None
    transcritor_clipe: portas.Transcritor | None = None


GERADORES_REAIS = ('kie:suno', 'apiframe:suno', 'apiframe:mureka')


def criar_gerador(nome: str) -> portas.GeradorMusica:
    """`nome` = um item de config.GERADORES ('apiframe:mureka'...); 'apiframe' sozinho = o MUSICA_APIFRAME_MODELO."""
    if nome == 'apiframe' or nome.startswith('apiframe:'):
        from musica.adaptadores.gerador_apiframe import GeradorApiframe
        modelo = nome.partition(':')[2] or config.APIFRAME_MODELO
        return GeradorApiframe(config.APIFRAME_API_KEY, config.SUNO_VERSAO, modelo, config.MUREKA_VERSAO,
                               config.creditos_do_gerador(f'apiframe:{modelo}'))
    if nome == 'kie:suno':
        from musica.adaptadores.gerador_kie import GeradorKie
        return GeradorKie(config.KIE_API_KEY, config.KIE_SUNO_VERSAO, config.creditos_do_gerador(nome))
    if nome == 'suno':
        from musica.adaptadores.gerador_suno import GeradorSuno
        return GeradorSuno()
    from musica.adaptadores.gerador_simulado import GeradorSimulado
    return GeradorSimulado()


def criar_escritor() -> portas.EscritorLetra:
    if config.LETRA_SIMULADA:
        from musica.adaptadores.letra_openai import LetraSimulada
        return LetraSimulada()
    from musica.adaptadores.letra_openai import LetraOpenAI
    return LetraOpenAI(config.MODELO_LETRA, config.ESFORCO_LETRA)


def criar_gerador_imagem(nome: str) -> portas.GeradorImagem:
    if nome.startswith('fal:'):
        from musica.adaptadores.imagem_fal import GeradorImagemFal
        return GeradorImagemFal(nome, config.FAL_API_KEY)
    from musica.adaptadores.imagem_simulada import GeradorImagemSimulado
    return GeradorImagemSimulado()


def criar_roteirista() -> portas.Roteirista:
    from musica.adaptadores.roteirista_openai import RoteiristaOpenAI, RoteiristaSimulado
    if config.CLIPE_REAL and not config.LETRA_SIMULADA:
        return RoteiristaOpenAI(config.MODELO_ROTEIRO)
    return RoteiristaSimulado()


def _transcritor_clipe() -> portas.Transcritor | None:
    """O tempo das linhas do clipe (independe da legenda do vídeo de fotos). Só com o clipe real."""
    if config.CLIPE_REAL and not config.LETRA_SIMULADA:
        from musica.adaptadores.transcritor_openai import TranscritorOpenAI
        return TranscritorOpenAI()
    return None


@lru_cache(maxsize=1)
def servicos() -> Servicos:
    from musica.adaptadores.agenda_celery import AgendaCelery
    from musica.adaptadores.arquivos import Arquivos
    from musica.adaptadores.audio_ffmpeg import AudioFfmpeg
    from musica.adaptadores.notificador import Notificador
    from musica.adaptadores.repositorio_mysql import RepositorioMysql
    from musica.adaptadores.clipe_ffmpeg import ClipeFfmpeg
    from musica.adaptadores.video_ffmpeg import VideoFfmpeg

    transcritor = None
    if config.LEGENDA_VIDEO and not config.LETRA_SIMULADA:
        from musica.adaptadores.transcritor_openai import TranscritorOpenAI
        transcritor = TranscritorOpenAI()
    if config.LETRA_SIMULADA:
        from musica.adaptadores.transcritor_openai import DitadoSimulado
        ditado = DitadoSimulado()
    else:
        from musica.adaptadores.transcritor_openai import DitadoOpenAI
        ditado = DitadoOpenAI(config.MODELO_DITADO)
    from musica.adaptadores.saude_gerador import SaudeGerador
    repositorio = RepositorioMysql()
    geradores = [criar_gerador(nome) for nome in config.GERADORES]
    return Servicos(
        gerador=geradores[0],
        escritor=criar_escritor(),
        transcritor=transcritor,
        ditado=ditado,
        audio=AudioFfmpeg(),
        video=VideoFfmpeg(),
        repositorio=repositorio,
        notificador=Notificador(repositorio, config.WHATSAPP_ATIVO),
        agenda=AgendaCelery(),
        arquivos=Arquivos(config.PASTA_ARQUIVOS),
        # Conteúdo do Brasil (o padrão). Música de outro idioma lê o dela em musica/idiomas.py (casos_de_uso).
        instrucoes_letra=idiomas.instrucoes_letra(idiomas.IDIOMA_PADRAO),
        estilos=idiomas.estilos(idiomas.IDIOMA_PADRAO),
        geradores=geradores,
        geradores_fora=[criar_gerador(nome) for nome in GERADORES_REAIS if nome not in config.GERADORES],
        saude=SaudeGerador(config.DISJUNTOR_FALHAS, config.DISJUNTOR_MINUTOS),
        imagens=[criar_gerador_imagem(nome) for nome in config.CLIPE_GERADORES],
        roteirista=criar_roteirista(),
        montador_clipe=ClipeFfmpeg(),
        transcritor_clipe=_transcritor_clipe(),
    )
