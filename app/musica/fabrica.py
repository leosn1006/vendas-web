"""Monta os serviços (adaptadores das portas) a partir do .env. É o único lugar que conhece os provedores.

Geradores (config.GERADORES, em ordem: principal e reserva): apiframe:mureka | apiframe:suno | suno (conta própria,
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


def criar_gerador(nome: str) -> portas.GeradorMusica:
    """`nome` = um item de config.GERADORES ('apiframe:mureka'...); 'apiframe' sozinho = o MUSICA_APIFRAME_MODELO."""
    if nome == 'apiframe' or nome.startswith('apiframe:'):
        from musica.adaptadores.gerador_apiframe import GeradorApiframe
        modelo = nome.partition(':')[2] or config.APIFRAME_MODELO
        return GeradorApiframe(config.APIFRAME_API_KEY, config.SUNO_VERSAO, modelo, config.MUREKA_VERSAO,
                               config.creditos_do_gerador(f'apiframe:{modelo}'))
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


@lru_cache(maxsize=1)
def servicos() -> Servicos:
    from musica.adaptadores.agenda_celery import AgendaCelery
    from musica.adaptadores.arquivos import Arquivos
    from musica.adaptadores.audio_ffmpeg import AudioFfmpeg
    from musica.adaptadores.notificador import Notificador
    from musica.adaptadores.repositorio_mysql import RepositorioMysql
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
        saude=SaudeGerador(config.DISJUNTOR_FALHAS, config.DISJUNTOR_MINUTOS),
    )
