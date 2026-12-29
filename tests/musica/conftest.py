"""Fixtures da Música: os casos de uso rodam com adaptadores falsos (sem banco, sem Celery, sem provedor)."""
import copy
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

# Como no container (app/ copiado para /app): imports "musica", "database"...
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'app'))

from musica import config  # noqa: E402
from musica.adaptadores.arquivos import Arquivos  # noqa: E402
from musica.adaptadores.gerador_simulado import GeradorSimulado  # noqa: E402
from musica.adaptadores.imagem_simulada import GeradorImagemSimulado  # noqa: E402
from musica.adaptadores.letra_openai import LetraSimulada  # noqa: E402
from musica.adaptadores.roteirista_openai import RoteiristaSimulado  # noqa: E402
from musica.adaptadores.transcritor_openai import DitadoSimulado  # noqa: E402
from musica.fabrica import Servicos  # noqa: E402

PASTA_CONTEUDO = Path(__file__).resolve().parents[2] / 'app' / 'musica' / 'conteudo'


class RepositorioMemoria:
    """O mesmo contrato de portas.Repositorio, em memória."""

    def __init__(self):
        self.musicas, self.vinculos, self.pedidos, self.itens = {}, {}, {}, {}
        self.vinculos_em = {}   # musica_pedidos.criado_em por pedido (limpeza: pedido recente segura os arquivos)
        self.geracoes_24h = 0
        self.geracoes_registradas = []   # musica_geracoes: (musica_id, produto_id, job_id, motivo, creditos)
        self.geracoes_detalhe = []       # as mesmas, com gerador e resultado (troca automática de gerador)
        self.relatorio_vendas, self.relatorio_links = [], []   # "De onde veio a compra" (os testes preenchem)
        self.relatorio_primeiras, self.relatorio_links_recompra = {}, []   # recompra: {e-mail: 1ª compra}, links
        self.series, self.lembretes_saida = {}, {}   # lembretes por pessoa (musica_lembretes / _saida: chave -> quando)
        self.cobranca_bloqueada = set()   # produtos com o BB em falha (bb_saude): sem lembrete do checkout
        self.preco_clipe = 19.90   # plano complemento (clipe comprado depois) ativo; None = não vende
        self.agora = None   # relógio dos testes (None = o de verdade): criado_em e a janela depois da compra

    def criar(self, produto_id, respostas, email, whatsapp, ip, pedido_origem_id, dominio, idioma='pt-BR',
              origem=None):
        mid = len(self.musicas) + 1
        self.musicas[mid] = {
            'id': mid, 'token': f'{mid:032x}', 'produto_id': produto_id, 'idioma': idioma, 'pedido_id': None,
            'pedido_origem_id': pedido_origem_id, 'dominio': dominio, 'status': 'escrevendo',
            'respostas': respostas, 'email': email, 'whatsapp': whatsapp, 'ip': ip, 'titulo': None,
            'letra_exibicao': None, 'letra_suno': None, 'modelo_letra': None, 'ajustes_letra': 0, 'provedor': None,
            'gerador': None,
            'job_id': None, 'gerando_desde': None, 'geracoes': 0, 'outras_versoes': 0, 'faixas': None, 'erro': None,
            'liberada_em': None, 'video_status': None, 'video_versao': None, 'video_legenda': None, 'video_erro': None,
            'video_avisado_em': None, 'video_lembrete_em': None,
            'presente_nome': None, 'presente_email': None, 'presente_mensagem': None, 'presente_em': None,
            'presente_enviado_em': None, 'presente_tentativas': 0, 'presente_thread_id': None,
            'presente_falhou_em': None, 'checkout_aberto_em': None,
            'em_checkout': 0, 'pedido_aberto_id': None, 'pedido_aberto_plano': None, 'lembrete_etapa': None,
            'presente_whatsapp': None, 'presente_wa_msg_id': None, 'presente_wa_status': None,
            'presente_wa_entregue_em': None, 'presente_wa_link_em': None, 'comprador_wa_msg_id': None,
            'comprador_wa_em': None, 'comprador_wa_modelo': None, 'comprador_wa_status': None,
            'comprador_wa_erro': None, 'comprador_wa_reserva': 0, 'clipe_wa_msg_id': None, 'clipe_wa_em': None,
            'criado_em': self.agora or datetime.now(),
            'rascunho_de': None, 'rascunho_usado_em': None, 'refeita_em': None,
            'ajuste_cliente_em': None, 'rascunho_cliente': 0, 'ajustes_comecados_cliente': 0, 'origem': origem,
            'arquivos_apagados_em': None,
            'clipe_status': None, 'clipe_erro': None, 'clipe_pedido_id': None, 'clipe_consentimento_em': None,
            'clipe_fotos_trocadas': 0, 'clipe_pronto_em': None, 'clipe_avisado_em': None, 'clipe_lembrete_em': None,
            'clipe_gerador': None, 'clipe_versao': None, 'clipe_limpo_em': None, 'clipe_rodando_em': None,
        }
        return dict(self.musicas[mid])

    def por_id(self, musica_id):
        m = self.musicas.get(musica_id)
        return copy.deepcopy(m) if m else None

    def por_token(self, token):
        return next((self.por_id(m['id']) for m in self.musicas.values()
                     if m['token'] == token and not m['rascunho_de']), None)

    def por_job(self, job_id):
        return next((self.por_id(m['id']) for m in self.musicas.values() if m['job_id'] == job_id), None)

    def do_pedido(self, pedido_id):
        mid = self.vinculos.get(pedido_id)
        return self.por_id(mid) if mid else None

    def atualizar(self, musica_id, **campos):
        self.musicas[musica_id].update(campos)

    def mudar_de(self, musica_id, de):
        self.musicas[musica_id]['respostas'] = {**self.musicas[musica_id]['respostas'], 'de': de}

    def trocar_status(self, musica_id, de, para):
        if self.musicas[musica_id]['status'] != de:
            return False
        self.musicas[musica_id]['status'] = para
        return True

    def geracoes_recentes(self, email, ip, horas=24):
        return self.geracoes_24h

    def sms_ja_tentado(self, musica_id, etapa):
        return (musica_id, etapa) in getattr(self, 'sms_tentados', set())

    def para_recuperar(self, desde):
        """Simplificado: em erro, não paga, com e-mail e letra (os filtros de pessoa ficam no SQL)."""
        return [copy.deepcopy(m) for m in sorted(self.musicas.values(), key=lambda m: m['id'])
                if m['status'] == 'erro' and not m.get('liberada_em') and m.get('email') and m.get('letra_suno')]

    def registrar_geracao(self, musica_id, produto_id, job_id, motivo, creditos, gerador=None):
        self.geracoes_registradas.append((musica_id, produto_id, job_id, motivo, creditos))
        self.geracoes_detalhe.append({'musica_id': musica_id, 'job_id': job_id, 'motivo': motivo,
                                      'creditos': creditos, 'gerador': gerador, 'resultado': None})

    def registrar_custo(self, musica_id, produto_id, motivo, etapa, gerador, quantidade, unidade):
        if not hasattr(self, 'custos'):
            self.custos = []
        self.custos.append({'musica_id': musica_id, 'motivo': motivo, 'etapa': etapa, 'gerador': gerador,
                            'quantidade': quantidade, 'unidade': unidade})

    def resultado_geracao(self, job_id, resultado):
        for g in self.geracoes_detalhe:
            if g['job_id'] == job_id and g['resultado'] is None:
                g['resultado'] = resultado

    def geracoes_por_gerador(self, produto_id, inicio, fim):
        por = {}
        for g in self.geracoes_detalhe:
            linha = por.setdefault(g['gerador'] or '', {'gerador': g['gerador'] or '', 'geracoes': 0, 'creditos': 0,
                                                        'prontas': 0, 'falhas': 0, 'ultima_falha': None})
            linha['geracoes'] += 1
            devolvida = g['resultado'] == 'falhou' and (g['gerador'] or '').startswith('apiframe:')   # GERACAO_DEVOLVIDA
            linha['creditos'] += 0 if devolvida else g['creditos']
            linha['prontas'] += g['resultado'] == 'pronta'
            linha['falhas'] += g['resultado'] in ('falhou', 'travou', 'sem_audio')
        return list(por.values())

    def vendas_por_gerador(self, produto_id, inicio, fim):
        por = {}
        for m in self.musicas.values():
            if m['rascunho_de'] or not m['provedor']:
                continue
            linha = por.setdefault(m.get('gerador') or '', {'gerador': m.get('gerador') or '', 'com_previa': 0,
                                                            'pagas': 0, 'valor': 0.0})
            linha['com_previa'] += m['status'] == 'previa_pronta' or bool(m['liberada_em'])
            linha['pagas'] += bool(m['liberada_em'])
        return list(por.values())

    def musicas_criadas_recentes(self, email, ip, horas=24):
        return sum(1 for m in self.musicas.values() if m['email'] == email or m['ip'] == ip)

    def videos_parados(self, minutos):
        return [{'id': m['id'], 'video_erro': m['video_erro']} for m in self.musicas.values()
                if m['video_status'] == 'fazendo' and m.get('_parado')]

    def vincular_pedido(self, musica_id, pedido_id, herdar_campanha=True):
        self.vinculos[pedido_id] = musica_id
        if not herdar_campanha:
            self.sem_campanha = getattr(self, 'sem_campanha', set()) | {pedido_id}
        self.vinculos_em.setdefault(pedido_id, self.agora or datetime.now())

    def pedido_pago(self, pedido_id):
        p = self.pedidos.get(pedido_id)
        return p if p and p['estado_id'] == 1000 else None

    def pedido_por_guid(self, guid):
        return next((p for p in self.pedidos.values() if p['guid'] == guid), None)

    def recursos_do_pedido(self, pedido_id):
        return set(self.itens.get(pedido_id, ()))

    def videos_esperando_fotos(self, horas):
        agora = self.agora or datetime.now()
        limite = agora - timedelta(hours=horas)
        return [self.por_id(m['id']) for m in self.musicas.values()
                if m['liberada_em'] and agora - timedelta(days=7) <= m['liberada_em'] <= limite
                and not m['video_status'] and not m['video_lembrete_em']
                and (self.pedidos.get(m['pedido_id']) or {}).get('data_envio_ebook', 'enviado')   # sem a chave: enviado
                and not m.get('rascunho_de') and 'videoclipe' in self.itens.get(m['pedido_id'], ())]

    def marcar_medicao(self, musica_id, **campos):
        self.musicas[musica_id].update(campos)

    def comecar_clipe(self, musica_id, **campos):
        if self.musicas[musica_id].get('clipe_status') == 'fazendo':
            return False
        self.musicas[musica_id].update(campos, clipe_status='fazendo')
        return True

    def clipes_esperando_fotos(self, horas):
        """Simplificado: liberada, com item 'animacao' num pedido pago, sem clipe e sem lembrete; a hora e o e-mail da
        compra ficam no SQL (os testes marcam `_lembrar_clipe`)."""
        saida = []
        for m in self.musicas.values():
            pedidos = [p for p, mid in self.vinculos.items() if mid == m['id'] and self.pedido_pago(p)]
            if (m.get('_lembrar_clipe') and m['liberada_em'] and not m.get('clipe_status')
                    and not m.get('clipe_lembrete_em') and any('animacao' in self.itens.get(p, []) for p in pedidos)):
                saida.append(copy.deepcopy(m))
        return saida

    def clipes_para_limpar(self, dias):
        limite = (self.agora or datetime.now()) - timedelta(days=dias)
        return [{'id': m['id']} for m in self.musicas.values() if not m.get('clipe_limpo_em')
                and m.get('clipe_status') in ('pronto', 'erro') and (m.get('clipe_pronto_em') or limite) < limite]

    def reivindicar_clipe(self, musica_id, minutos):
        m = self.musicas[musica_id]
        if m.get('clipe_status') != 'fazendo' or (m.get('clipe_rodando_em') and not m.get('_rodando_velho')):
            return False
        m['clipe_rodando_em'], m['_rodando_velho'] = datetime.now(), False
        return True

    def clipes_sem_aviso(self, dias):
        return [copy.deepcopy(m) for m in self.musicas.values()
                if m.get('clipe_status') == 'pronto' and not m.get('clipe_avisado_em') and m.get('clipe_pronto_em')]

    def trocas_sem_aviso(self, dias):
        return [copy.deepcopy(m) for m in self.musicas.values()
                if m.get('clipe_status') == 'pronto' and m.get('clipe_fotos_trocadas') and m.get('clipe_avisado_em')
                and not m.get('clipe_troca_avisada_em') and not m.get('clipe_erro')
                and m.get('clipe_consentimento_em') and m['clipe_consentimento_em'] >= datetime.now() - timedelta(days=dias)]

    def clipes_parados(self, minutos, minutos_na_fila):
        return [{'id': m['id'], 'clipe_erro': m.get('clipe_erro'), 'comecou': bool(m.get('clipe_rodando_em'))}
                for m in self.musicas.values() if m.get('clipe_status') == 'fazendo' and m.get('_parado')]

    def comecar_video(self, musica_id, nunca_comecou=False, **campos):
        status = self.musicas[musica_id]['video_status']
        if status == 'fazendo' or (nunca_comecou and status):
            return False
        self.musicas[musica_id].update(campos, video_status='fazendo')
        return True

    def videos_para_recuperar(self, desde):
        agora = self.agora or datetime.now()
        return [self.por_id(m['id']) for m in self.musicas.values()
                if m['liberada_em'] and m['liberada_em'] >= desde
                and not m['video_status'] and not m.get('video_recuperacao_em')
                and m.get('video_lembrete_em') and m['video_lembrete_em'] <= agora - timedelta(hours=1)
                and (self.pedidos.get(m['pedido_id']) or {}).get('estado_id') == 1000
                and (self.pedidos.get(m['pedido_id']) or {}).get('data_envio_ebook', 'enviado')
                and not m.get('rascunho_de') and 'videoclipe' in self.itens.get(m['pedido_id'], ())]

    def recursos_da_musica(self, musica):
        pedidos = {musica.get('pedido_id')} | {pid for pid, mid in self.vinculos.items()
                                               if mid == musica['id'] and self.pedido_pago(pid)}
        return {r for pid in pedidos if pid for r in self.itens.get(pid, ())}

    def marcar_clipe_pago(self, musica_id, pedido_id):
        m = self.musicas[musica_id]
        if m.get('clipe_pedido_id'):
            return False
        m['clipe_pedido_id'] = pedido_id
        return True

    def marcar_liberada(self, musica_id, pedido_id):
        m = self.musicas[musica_id]
        if m['liberada_em']:
            return False
        m['liberada_em'], m['pedido_id'] = datetime.now(), pedido_id
        return True

    def pagas_sem_liberar(self):
        return [pid for pid, mid in self.vinculos.items()
                if self.pedido_pago(pid) and not self.musicas[mid]['liberada_em']
                and not self.musicas[mid]['arquivos_apagados_em']]

    def presentes_para_enviar(self):
        agora = datetime.now()
        def falta(m):
            return ((m['presente_email'] and not m['presente_thread_id'] and not m['presente_falhou_em'])
                    or (m['presente_whatsapp'] and not m['presente_wa_msg_id']
                        and (m['presente_wa_status'] or '') in ('', 'erro1', 'erro2')))
        return [self.por_id(m['id']) for m in self.musicas.values()
                if m['liberada_em'] and not m['presente_enviado_em'] and falta(m)
                and (m['presente_em'] is None or m['presente_em'] <= agora)]

    def por_wamid_presente(self, wamid):
        return next((self.por_id(m['id']) for m in self.musicas.values() if wamid and m['presente_wa_msg_id'] == wamid), None)

    def presente_wa_sem_wamid(self, telefone):
        return any(m['presente_whatsapp'] and not m['presente_wa_msg_id'] and m['presente_enviado_em']
                   and len(telefone) >= 8 and m['presente_whatsapp'][-8:] == telefone[-8:] for m in self.musicas.values())

    def por_wamid_comprador(self, wamid):
        return next((self.por_id(m['id']) for m in self.musicas.values() if wamid and m['comprador_wa_msg_id'] == wamid), None)

    def marcar_comprador_wa(self, musica_id, wamid, status, erro=None):
        m = self.musicas[musica_id]
        antes = {'entregue': ('enviado',), 'lido': ('enviado', 'entregue'), 'falhou': ('enviado',)}[status]
        if m['comprador_wa_msg_id'] != wamid or (m['comprador_wa_status'] not in antes and m['comprador_wa_status']):
            return False
        m['comprador_wa_status'] = status
        m['comprador_wa_erro'] = erro or m['comprador_wa_erro']
        return True

    def comprador_wa_sem_wamid(self, telefone):
        return any(not m['comprador_wa_msg_id'] and m['comprador_wa_modelo'] and m['comprador_wa_em'] and m['whatsapp']
                   and len(telefone) >= 8 and m['whatsapp'][-8:] == telefone[-8:] for m in self.musicas.values())

    def reservar_aviso_comprador(self, musica_id, reserva_lida, modelo, troca):
        m = self.musicas[musica_id]
        if m['comprador_wa_reserva'] != reserva_lida:
            return False
        m.update(comprador_wa_reserva=reserva_lida + 1, comprador_wa_msg_id=None, comprador_wa_em=datetime.now(),
                 comprador_wa_modelo=modelo)
        if not troca:
            m.update(comprador_wa_status=None, comprador_wa_erro=None)
        return True

    def preco_clipe_avulso(self, produto_id):
        return self.preco_clipe

    def marcar_presente_wa(self, musica_id, status):
        m = self.musicas[musica_id]
        if status == 'entregue':
            if m['presente_wa_status'] != 'enviado':
                return False
            m['presente_wa_status'], m['presente_wa_entregue_em'] = 'entregue', datetime.now()
            return True
        if m['presente_wa_status'] not in (None, 'enviado', 'erro1', 'erro2'):
            return False
        m['presente_wa_status'] = 'falhou'
        return True

    def numero_avisos(self, produto_id):
        return '1376511528883172'

    def marcar_presente_enviado(self, musica_id):
        if self.musicas[musica_id]['presente_enviado_em']:
            return False
        self.musicas[musica_id]['presente_enviado_em'] = datetime.now()
        return True

    def presente_por_devolucao(self, thread_id, recusados):
        for m in self.musicas.values():
            if not m['presente_falhou_em'] and ((thread_id and m['presente_thread_id'] == thread_id) or
                                                (m['presente_email'] and m['presente_email'] in (recusados or ()))):
                return self.por_id(m['id'])
        return None

    def produto_vende_musica(self, produto_id):
        return produto_id in getattr(self, 'produtos_musica', {30})

    def previa_recente_do_email(self, email, dias):
        agora = self.agora or datetime.now()
        achadas = [m for m in self.musicas.values() if m['email'] == email and not m['rascunho_de']
                   and not m['liberada_em'] and m['status'] == 'previa_pronta'
                   and agora - m['criado_em'] <= timedelta(days=dias)]
        return self.por_id(max(achadas, key=lambda m: m['id'])['id']) if achadas else None

    def musicas_pagas_do_email(self, email, limite):
        """Simplificado: liberada, com o pedido que liberou pago e o e-mail do quiz ou do pedido igual."""
        achadas = [m for m in self.musicas.values() if m['liberada_em'] and not m['rascunho_de']
                   and self.pedido_pago(m['pedido_id'])
                   and email in (m['email'], (self.pedidos[m['pedido_id']].get('email') or '').lower())]
        achadas.sort(key=lambda m: (m['liberada_em'], m['id']), reverse=True)
        return [{**self.por_id(m['id']), 'pedido_guid': self.pedidos[m['pedido_id']]['guid'],
                 'pedido_dns': self.pedidos[m['pedido_id']].get('dns_origem')} for m in achadas[:limite]]

    def pedidos_aguardando_pix_do_email(self, email, dias):
        saida = []
        for pid, p in sorted(self.pedidos.items(), reverse=True):
            if p['estado_id'] == 1002 and (p.get('email') or '').lower() == email and pid in self.vinculos:
                m = self.musicas[self.vinculos[pid]]
                quando = p.get('data_pedido') or datetime.now()
                if m['liberada_em'] and (quando <= m['liberada_em'] or m.get('clipe_pedido_id')):
                    continue   # Pix abandonado: a música (ou o clipe) foi paga por outro checkout
                saida.append({'id': pid, 'data_pedido': quando,
                              'respostas': m['respostas'], 'idioma': m['idioma']})
        return saida[:5]

    def do_presente_thread(self, thread_id):
        return next((self.por_id(m['id']) for m in self.musicas.values()
                     if thread_id and m['presente_thread_id'] == thread_id and not m['rascunho_de']), None)

    def presentes_sem_confirmacao(self, minutos):
        return [self.por_id(m['id']) for m in self.musicas.values() if m.get('_envio_interrompido')]

    def cobranca_liberada(self, produto_id):
        return produto_id not in self.cobranca_bloqueada

    def candidatas_lembrete(self):
        """Como o SQL: não pagas, com e-mail, na letra ou na prévia, de pessoas sem "não quero mais" e sem compra
        depois desta música, nas LEMBRETES_HORAS_DEPOIS_DA_COMPRA horas antes dela ou nas últimas 24 h;
        `em_checkout` = o checkout desta música abriu (`checkout_aberto_em`) ou o teste marcou um pedido esperando
        pagamento."""
        from musica.dominio.regras import chave_email
        saida, agora = [], self.agora or datetime.now()
        for m in self.musicas.values():
            compras = [o['liberada_em'] for o in self.musicas.values()
                       if o['liberada_em'] and chave_email(o['email']) == chave_email(m['email'])]
            if (m['liberada_em'] or not m['email'] or m['status'] not in ('letra_pronta', 'previa_pronta')
                    or agora - m['criado_em'] > timedelta(days=5)
                    or agora - self.lembretes_saida.get(chave_email(m['email']), agora - timedelta(days=91))
                    <= timedelta(days=90)
                    or any(c >= m['criado_em'] - timedelta(hours=config.LEMBRETES_HORAS_DEPOIS_DA_COMPRA)
                           or c >= agora - timedelta(days=1) for c in compras)):
                continue
            copia = self.por_id(m['id'])
            copia['em_checkout'] = int(bool(m['em_checkout'] or m['checkout_aberto_em']))
            saida.append(copia)
        return saida

    def series_lembrete(self):
        """Como o SQL: as séries com início nos últimos 8 dias, com o status da música da vez."""
        agora = self.agora or datetime.now()
        return {k: {**v, 'musica_status': (self.musicas.get(v['musica_id']) or {}).get('status')}
                for k, v in copy.deepcopy(self.series).items() if agora - v['inicio'] <= timedelta(days=8)}

    def salvar_serie(self, chave_email, etapa, inicio, desde, enviados, ultimo_em, musica_id):
        anterior = self.series.get((chave_email, etapa)) or {}
        self.series[(chave_email, etapa)] = {'inicio': inicio, 'desde': desde, 'enviados': enviados,
                                             'ultimo_em': ultimo_em, 'musica_id': musica_id,
                                             'sms_guardado': anterior.get('sms_guardado')   # como o UPSERT: só
                                             if anterior.get('musica_id') == musica_id else None}   # na mesma música

    def guardar_sms(self, chave_email, etapa, numero):
        if (chave_email, etapa) in self.series:
            self.series[(chave_email, etapa)]['sms_guardado'] = numero

    def tirar_sms_guardado(self, chave_email, etapa, numero):
        serie = self.series.get((chave_email, etapa))
        if not serie or serie.get('sms_guardado') != numero:
            return False
        serie['sms_guardado'] = None
        return True

    def vendas_do_periodo(self, produto_id, inicio, fim):
        return [v for v in self.relatorio_vendas if inicio <= v['pago_em'] <= fim]

    def links_de_lembrete(self, produto_id, inicio, fim):
        return [l for l in self.relatorio_links if inicio <= l['criado_em'] <= fim]

    def primeira_compra_por_email(self, produto_id, emails):
        """Como o SQL: a 1ª compra de cada e-mail entre as vendas do relatório (+ relatorio_primeiras, compras de
        antes que o teste quer contar)."""
        primeiras = dict(self.relatorio_primeiras)
        for v in self.relatorio_vendas:
            if v.get('email') and (v['email'] not in primeiras or v['pago_em'] < primeiras[v['email']]):
                primeiras[v['email']] = v['pago_em']
        return {e: q for e, q in primeiras.items() if e in set(emails)}

    def musicas_por_origem(self, produto_id, inicio, fim):
        contagem = {}
        for m in self.musicas.values():
            if m.get('origem') and not m['rascunho_de'] and inicio <= m['criado_em'] <= fim:
                contagem[m['origem']] = contagem.get(m['origem'], 0) + 1
        return contagem

    def links_de_recompra(self, produto_id, inicio, fim):
        return [l for l in self.relatorio_links_recompra if inicio <= l['criado_em'] <= fim]

    def sms_guardados(self):
        return [{'email_chave': c, 'etapa': e, 'numero': v['sms_guardado'], 'musica_id': v['musica_id'],
                 'inicio': v['inicio']} for (c, e), v in self.series.items() if v.get('sms_guardado') is not None]

    def rascunho_ativo(self, musica_id):
        return next((self.por_id(m['id']) for m in sorted(self.musicas.values(), key=lambda m: m['id'])
                     if m['rascunho_de'] == musica_id and not m['rascunho_usado_em']), None)

    def rascunhos_ativos(self, musica_id):
        return sorted(m['id'] for m in self.musicas.values()
                      if m['rascunho_de'] == musica_id and not m['rascunho_usado_em'])

    def marcar_rascunho_usado(self, rascunho_id, usado=True):
        if usado and self.musicas[rascunho_id]['rascunho_usado_em']:
            return False
        self.musicas[rascunho_id]['rascunho_usado_em'] = datetime.now() if usado else None
        return True

    def marcar_ajuste_cliente(self, musica_id):
        m = self.musicas[musica_id]
        if not m['ajuste_cliente_em']:
            m['ajuste_cliente_em'] = self.agora or datetime.now()

    def parar_lembretes_email(self, chave_email):
        self.lembretes_saida[chave_email] = self.agora or datetime.now()

    def paradas(self, status, minutos):
        return []

    def nao_pagas_antigas(self, dias):
        return []

    def arquivos_para_apagar(self, dias, limite=500):
        agora = self.agora or datetime.now()
        limite_data = agora - timedelta(days=dias)

        def segura(m):   # pedido pago ou ligado à música nos últimos `dias`
            return any(mid == m['id'] and ((self.pedidos.get(pid) or {}).get('estado_id') == 1000
                                           or self.vinculos_em.get(pid, agora) >= limite_data)
                       for pid, mid in self.vinculos.items())
        return [{'id': m['id'], 'token': m['token']} for m in sorted(self.musicas.values(), key=lambda m: m['id'])
                if not m['liberada_em'] and not m['arquivos_apagados_em']
                and max(m['criado_em'], m['gerando_desde'] or m['criado_em']) < limite_data
                and m['status'] not in ('escrevendo', 'gerando', 'processando')
                and (not m['rascunho_de'] or m['rascunho_usado_em']) and not segura(m)][:limite]

    def marcar_arquivos_apagados(self, musica_id):
        if not self.musicas[musica_id]['liberada_em']:
            self.musicas[musica_id]['arquivos_apagados_em'] = self.agora or datetime.now()

    def apagar(self, musica_id):
        self.musicas.pop(musica_id, None)

    def remetente_do_produto(self, produto_id):
        return {}


class AgendaMemoria:
    def __init__(self):
        self.chamadas = []

    def escrever_letra(self, musica_id, ajuste=None, devolver=False):
        self.chamadas.append(('letra', musica_id, ajuste))
        self.devolver = devolver

    def consultar(self, musica_id, depois_de_segundos=0):
        self.chamadas.append(('consultar', musica_id, depois_de_segundos))

    def fazer_video(self, musica_id):
        self.chamadas.append(('video', musica_id))

    def fazer_clipe(self, musica_id):
        self.chamadas.append(('clipe', musica_id))

    def enviar_presentes(self):
        self.chamadas.append(('presentes',))

    def whatsapp_comprador(self, musica_id):
        self.chamadas.append(('whatsapp_comprador', musica_id))

    def whatsapp_clipe(self, musica_id, pedido_id):
        self.chamadas.append(('whatsapp_clipe', musica_id, pedido_id))

    def reler_status_whatsapp(self, statuses, depois_de_segundos):
        self.chamadas.append(('reler_status_whatsapp', statuses, depois_de_segundos))


class NotificadorMemoria:
    def __init__(self):
        self.emails, self.whatsapps, self.alertas, self.smss = [], [], [], []
        self.botoes_url = []   # o botao_url de cada whatsapp (None = sem botão de link)
        self.falhar_sms = self.falhar_link = self.falhar_email = False
        self.links = []   # links curtos dos lembretes por e-mail
        self.cota, self.lembretes_no_dia = True, 0   # cota do Gmail livre; lembretes contados no "dia"

    def cota_livre(self):
        return self.cota

    def lembrete_cabe_no_dia(self, maximo):
        return maximo > 0 and self.lembretes_no_dia < maximo

    def contar_lembrete(self):
        self.lembretes_no_dia += 1

    def email(self, produto_id, destino, assunto, html, cc=None):
        if self.falhar_email:
            raise self.falhar_email if isinstance(self.falhar_email, Exception) else RuntimeError('Gmail fora')
        self.emails.append({'produto_id': produto_id, 'destino': destino, 'assunto': assunto, 'html': html, 'cc': cc})
        return f'thread-{len(self.emails)}'

    def whatsapp(self, telefone, modelo, variaveis, payload_botao=None, produto_id=None, botao_url=None):
        self.whatsapps.append((telefone, modelo, variaveis, payload_botao))
        self.botoes_url.append(botao_url)
        return f'wamid-{len(self.whatsapps)}'

    def whatsapp_texto(self, telefone, texto, produto_id=None):
        self.whatsapps.append((telefone, 'texto', [texto], None))
        self.botoes_url.append(None)
        return f'wamid-{len(self.whatsapps)}'

    def link_lembrete(self, url_destino, dominio_base, etapa, musica_id):
        if self.falhar_link:
            raise RuntimeError('banco fora')
        link = {'id': len(self.links) + 1, 'destino': url_destino, 'marca': f"email-{etapa.replace(' ', '-')}",
                'musica_id': musica_id}
        self.links.append(link)
        return {'id': link['id'], 'endereco': f"https://lsnlivros.com.br/m/E{link['id']}"}

    def link_recompra(self, url_destino, dominio_base, origem, musica_id):
        if self.falhar_link:
            raise RuntimeError('banco fora')
        link = {'id': len(self.links) + 1, 'destino': url_destino, 'marca': f'recompra-{origem}', 'musica_id': musica_id}
        self.links.append(link)
        return {'id': link['id'], 'endereco': f"https://lsnlivros.com.br/m/R{link['id']}"}

    def link_video(self, url_destino, dominio_base, marca, musica_id):
        if self.falhar_link:
            raise RuntimeError('banco fora')
        link = next((l for l in self.links if (l['musica_id'], l['marca'], l['destino']) == (musica_id, marca, url_destino)),
                    None)   # um por música e marca (o adaptador reaproveita)
        if not link:
            link = {'id': len(self.links) + 1, 'destino': url_destino, 'marca': marca, 'musica_id': musica_id}
            self.links.append(link)
        return {'id': link['id'], 'endereco': f"https://lsnlivros.com.br/m/V{link['id']}"}

    def apagar_link(self, link_id):
        self.links = [l for l in self.links if l['id'] != link_id]

    def sms(self, produto_id, telefone, montar_texto, url_destino, dominio_base, etapa, musica_id):
        if self.falhar_sms:
            raise RuntimeError('Comtele fora')
        self.smss.append({'telefone': telefone, 'texto': montar_texto('https://lsnlivros.com.br/m/Ab3dEf9'),
                          'destino': url_destino, 'etapa': etapa, 'musica_id': musica_id})
        return len(self.smss)

    def equipe(self, mensagem):
        self.alertas.append(mensagem)


class AudioFalso:
    """Grava arquivos de mentira no lugar do download e do corte."""
    def __init__(self):
        self.falhar = False

    def baixar(self, url, destino):
        if self.falhar:
            raise OSError('download falhou')
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(b'mp3')

    def cortar_previa(self, origem, destino, inicio, segundos):
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(f'{inicio}:{segundos}'.encode())


class VideoFalso:
    max_fotos = 20

    def __init__(self):
        self.montados = []

    def preparar_foto(self, origem, destino):
        destino.write_bytes(origem.read())

    def montar(self, fotos, musica, saida, titulo, para, de, legenda_ass=None, textos=None):
        self.montados.append((len(fotos), titulo, para, de))
        self.textos = textos
        saida.parent.mkdir(parents=True, exist_ok=True)
        saida.write_bytes(b'mp4')


class MontadorClipeFalso:
    """Montagem do clipe sem ffmpeg: guarda o que recebeu e escreve um mp4 de mentira."""

    def __init__(self, duracao=150.0):
        self._duracao, self.montados, self.falhar = duracao, [], False

    def preparar_foto(self, origem, destino):
        destino.write_bytes(origem.read())

    def duracao(self, mp3):
        return self._duracao

    def montar(self, cenas, mp3, duracao, saida, titulo):
        if self.falhar:
            raise RuntimeError('ffmpeg falhou')
        self.montados.append({'cenas': list(cenas), 'mp3': mp3, 'duracao': duracao, 'titulo': titulo})
        saida.parent.mkdir(parents=True, exist_ok=True)
        saida.write_bytes(b'mp4')

    def capa(self, origem, destino):
        destino.write_bytes(b'jpg')


@pytest.fixture
def s(tmp_path):
    return Servicos(
        gerador=GeradorSimulado(segundos_ate_pronta=0),
        escritor=LetraSimulada(),
        transcritor=None,
        ditado=DitadoSimulado(),
        audio=AudioFalso(),
        video=VideoFalso(),
        repositorio=RepositorioMemoria(),
        notificador=NotificadorMemoria(),
        agenda=AgendaMemoria(),
        arquivos=Arquivos(tmp_path),
        instrucoes_letra='instruções',
        estilos=json.loads((PASTA_CONTEUDO / 'pt-BR' / 'estilos.json').read_text(encoding='utf-8')),
        imagens=[GeradorImagemSimulado()],
        roteirista=RoteiristaSimulado(),
        montador_clipe=MontadorClipeFalso(),
    )


RESPOSTAS = {'para_quem': 'Mãe', 'nome': 'Helena', 'apelido': 'Dona Lena', 'lembrancas': 'Bolo de fubá aos domingos',
             'de': 'Patrícia', 'estilo': 'sertanejo', 'clima': 'emocionante', 'voz': 'feminina'}


@pytest.fixture(autouse=True)
def _sem_dns(monkeypatch):
    """A checagem de e-mail (web/email_validacao.py) consulta o DNS de domínios fora da lista: nos testes, nada de
    rede — domínio desconhecido conta como "não deu para confirmar" (= aceito). Quem quiser testar o DNS troca."""
    import web.email_validacao
    monkeypatch.setattr(web.email_validacao, '_dominio_existe', lambda dominio: None)
