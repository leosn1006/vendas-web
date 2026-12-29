"""Repositorio no MySQL do sistema (database.db). Todo o SQL do módulo Música fica aqui."""
import json
import logging
import secrets

from database import db
from musica import config
from musica.dominio import quiz as _quiz
from musica.dominio.regras import respostas_atuais
from musica.idiomas import IDIOMA_PADRAO

logger = logging.getLogger(__name__)

_CAMPOS_JSON = ('respostas', 'faixas')
_ESTADO_PAGO = 1000   # pedido web pago


def _musica(linha):
    if not linha:
        return None
    m = dict(linha)
    for campo in _CAMPOS_JSON:
        if isinstance(m.get(campo), (str, bytes)):
            m[campo] = json.loads(m[campo])
    # estilo que saiu do quiz → o de hoje (letra e música iguais), no quiz do idioma da música
    respostas_atuais(m.get('respostas'), _quiz.do_idioma(m.get('idioma')))
    return m


class RepositorioMysql:
    def criar(self, produto_id, respostas, email, whatsapp, ip, pedido_origem_id, dominio, idioma=IDIOMA_PADRAO,
              origem=None):
        token = secrets.token_hex(16)
        musica_id = db.execute_query(
            """INSERT INTO musicas (token, produto_id, idioma, pedido_origem_id, dominio, status, respostas, email,
                                    whatsapp, ip, origem)
               VALUES (%s, %s, %s, %s, %s, 'escrevendo', %s, %s, %s, %s, %s)""",
            (token, produto_id, idioma, pedido_origem_id, dominio or None, json.dumps(respostas, ensure_ascii=False),
             email or None, whatsapp or None, ip or None, origem or None))
        return self.por_id(musica_id)

    def por_id(self, musica_id):
        return _musica(db.execute_query("SELECT * FROM musicas WHERE id = %s", (musica_id,), fetch_one=True))

    def por_token(self, token):
        """Os caminhos públicos (página, checkout, presente) chegam pelo token: rascunho do admin não aparece."""
        return _musica(db.execute_query("SELECT * FROM musicas WHERE token = %s AND rascunho_de IS NULL", (token,),
                                        fetch_one=True))

    def por_job(self, job_id):
        return _musica(db.execute_query("SELECT * FROM musicas WHERE job_id = %s", (job_id,), fetch_one=True))

    def do_pedido(self, pedido_id):
        """A música que este pedido do checkout compra (musica_pedidos)."""
        return _musica(db.execute_query("SELECT m.* FROM musica_pedidos mp JOIN musicas m ON m.id = mp.musica_id "
                                        "WHERE mp.pedido_id = %s", (pedido_id,), fetch_one=True))

    def atualizar(self, musica_id, **campos):
        if not campos:
            return
        for campo in set(_CAMPOS_JSON) & campos.keys():
            if campos[campo] is not None:
                campos[campo] = json.dumps(campos[campo], ensure_ascii=False)
        colunas = ', '.join(f'{nome} = %s' for nome in campos)   # nomes vêm do código, nunca do usuário
        db.execute_query(f"UPDATE musicas SET {colunas} WHERE id = %s", (*campos.values(), musica_id))

    def mudar_de(self, musica_id, de):
        """Só o "Seu nome" (respostas.de), sem regravar as outras respostas."""
        db.execute_query("UPDATE musicas SET respostas = JSON_SET(respostas, '$.de', %s) WHERE id = %s", (de, musica_id))

    def trocar_status(self, musica_id, de, para):
        """Troca só se ainda estiver no status esperado (evita processar ou gastar crédito em dobro)."""
        return db.execute_query("UPDATE musicas SET status = %s WHERE id = %s AND status = %s",
                                (para, musica_id, de), return_rowcount=True) == 1

    def marcar_medicao(self, musica_id, **campos):
        """Marcas de medição (área da compra aberta, fotos escolhidas, erro no navegador) sem mexer no atualizado_em —
        a manutenção usa essa data para achar montagem de vídeo parada."""
        colunas = ''.join(f'{nome} = %s, ' for nome in campos)   # nomes vêm do código, nunca do usuário
        db.execute_query(f"UPDATE musicas SET {colunas}atualizado_em = atualizado_em WHERE id = %s",
                         (*campos.values(), musica_id))

    def comecar_video(self, musica_id, nunca_comecou=False, **campos):
        """video_status = 'fazendo' (+ campos) só se não houver uma montagem em andamento — ou, com `nunca_comecou`
        (a recuperação), só se o vídeo nunca começou. Duas montagens ao mesmo tempo estragariam o mesmo arquivo."""
        colunas = ''.join(f', {nome} = %s' for nome in campos)   # nomes vêm do código, nunca do usuário
        condicao = 'video_status IS NULL' if nunca_comecou else "(video_status IS NULL OR video_status <> 'fazendo')"
        return db.execute_query(f"UPDATE musicas SET video_status = 'fazendo'{colunas} WHERE id = %s AND {condicao}",
                                (*campos.values(), musica_id), return_rowcount=True) == 1

    def comecar_clipe(self, musica_id, **campos):
        """clipe_status = 'fazendo' (+ campos) só se o clipe não estiver sendo feito: duas tarefas ao mesmo tempo
        pagariam as cenas em dobro e estragariam o mesmo arquivo."""
        colunas = ''.join(f', {nome} = %s' for nome in campos)   # nomes vêm do código, nunca do usuário
        return db.execute_query(f"UPDATE musicas SET clipe_status = 'fazendo', clipe_agendado_em = NOW(){colunas} WHERE id = %s "
                                "AND (clipe_status IS NULL OR clipe_status <> 'fazendo')",
                                (*campos.values(), musica_id), return_rowcount=True) == 1

    def clipes_parados(self, minutos, minutos_na_fila):
        """Clipes animados em 'fazendo' parados, com `comecou`: a tarefa começou e está sem batimento há mais de
        `minutos` (comecou=1), ou nunca começou e foi para a fila há mais de `minutos_na_fila` (comecou=0; conta de
        clipe_agendado_em — atualizado_em muda com qualquer escrita na música)."""
        linhas = db.execute_query(
            """SELECT id, clipe_erro, clipe_rodando_em IS NOT NULL AS comecou FROM musicas WHERE clipe_status = 'fazendo'
               AND ((clipe_rodando_em IS NOT NULL AND clipe_rodando_em < NOW() - INTERVAL %s MINUTE)
                 OR (clipe_rodando_em IS NULL AND COALESCE(clipe_agendado_em, atualizado_em) < NOW() - INTERVAL %s MINUTE))
               LIMIT 50""", (minutos, minutos_na_fila), fetch_all=True) or []
        return [{**l, 'comecou': bool(l['comecou'])} for l in linhas]

    def reivindicar_clipe(self, musica_id, minutos):
        """A tarefa pega o clipe para si (troca atômica): só se ele está em 'fazendo' e nenhuma outra tarefa deu
        batimento nos últimos `minutos`. Duas tarefas do mesmo clipe (retomada de um que esperou na fila) nunca rodam
        juntas — a segunda sai sem gastar nada."""
        return db.execute_query("UPDATE musicas SET clipe_rodando_em = NOW() WHERE id = %s AND clipe_status = 'fazendo' "
                                "AND (clipe_rodando_em IS NULL OR clipe_rodando_em < NOW() - INTERVAL %s MINUTE)",
                                (musica_id, minutos), return_rowcount=True) == 1

    def clipes_sem_aviso(self, dias):
        """Clipes prontos nos últimos `dias` cujo e-mail "ficou pronto" ainda não saiu (cota do Gmail cheia na hora)."""
        linhas = db.execute_query("SELECT * FROM musicas WHERE clipe_status = 'pronto' AND clipe_avisado_em IS NULL "
                                  "AND clipe_pronto_em >= NOW() - INTERVAL %s DAY LIMIT 50", (dias,), fetch_all=True) or []
        return [_musica(l) for l in linhas]

    def trocas_sem_aviso(self, dias):
        """Trocas de fotos com o clipe novo pronto, começadas nos últimos `dias`, cujo e-mail "o clipe novo ficou
        pronto" ainda não saiu. A troca que falhou volta clipe_fotos_trocadas a 0 (fica de fora). A janela é pelo
        clipe_consentimento_em (gravado só quando ela começa o clipe ou a troca): o atualizado_em muda a cada UPDATE
        e reabriria a janela para sempre."""
        linhas = db.execute_query("SELECT * FROM musicas WHERE clipe_status = 'pronto' AND clipe_fotos_trocadas = 1 "
                                  "AND clipe_avisado_em IS NOT NULL AND clipe_troca_avisada_em IS NULL "
                                  "AND clipe_erro IS NULL AND clipe_consentimento_em >= NOW() - INTERVAL %s DAY "
                                  "LIMIT 50",
                                  (dias,), fetch_all=True) or []
        return [_musica(l) for l in linhas]

    def clipes_esperando_fotos(self, horas):
        """Clipes animados pagos há mais de `horas` (e até 7 dias), com o e-mail da compra já enviado, que nunca
        começaram e ainda não receberam o lembrete. Pelo pedido que tem o item do clipe (o da música ou o do botão
        "transformar em clipe"), por musica_pedidos."""
        linhas = db.execute_query(
            """SELECT DISTINCT m.* FROM musicas m
               JOIN musica_pedidos mp ON mp.musica_id = m.id
               JOIN pedidos p ON p.id = mp.pedido_id AND p.estado_id = 1000 AND p.data_envio_ebook IS NOT NULL
               JOIN pedido_itens i ON i.pedido_id = p.id AND i.recurso = 'animacao'
               WHERE p.data_pagamento <= NOW() - INTERVAL %s HOUR AND p.data_pagamento >= NOW() - INTERVAL 7 DAY
                 AND m.liberada_em IS NOT NULL AND m.clipe_status IS NULL AND m.clipe_lembrete_em IS NULL
                 AND m.rascunho_de IS NULL
               ORDER BY m.liberada_em LIMIT 50""", (horas,), fetch_all=True) or []
        return [_musica(l) for l in linhas]

    def clipes_para_limpar(self, dias):
        """Clipes prontos (ou com erro) há mais de `dias`, cujas fotos e retrato ainda não saíram."""
        linhas = db.execute_query(
            """SELECT id FROM musicas WHERE clipe_limpo_em IS NULL
                 AND ((clipe_status = 'pronto' AND clipe_pronto_em < NOW() - INTERVAL %s DAY)
                   OR (clipe_status = 'erro' AND atualizado_em < NOW() - INTERVAL %s DAY))
               LIMIT 500""", (dias, dias), fetch_all=True) or []
        return [dict(l) for l in linhas]

    def registrar_geracao(self, musica_id, produto_id, job_id, motivo, creditos, gerador=None):
        """Um pedido de geração ao gerador (custo no ROI; sem FK: a música pode ser apagada, o custo fica), com o
        gerador que aceitou ('apiframe:mureka'...) e os créditos dele."""
        db.execute_query("INSERT INTO musica_geracoes (musica_id, produto_id, job_id, motivo, etapa, creditos, "
                         "quantidade, unidade, gerador) VALUES (%s, %s, %s, %s, 'musica', %s, %s, 'credito', %s)",
                         (musica_id, produto_id, job_id, motivo, creditos, creditos, gerador))

    def registrar_custo(self, musica_id, produto_id, motivo, etapa, gerador, quantidade, unidade):
        """Uma chamada paga do clipe animado (etapa retrato | roteiro | cena | whisper): quantidade × unidade (imagem,
        token_entrada, token_saida, minuto) do gerador ('fal:muse-image-2', 'openai:whisper-1'...). O preço fica na
        configuração (custos_variaveis.PRECOS_IA_USD): nada gravado em dinheiro."""
        db.execute_query("INSERT INTO musica_geracoes (musica_id, produto_id, motivo, etapa, creditos, quantidade, "
                         "unidade, gerador) VALUES (%s, %s, %s, %s, 0, %s, %s, %s)",
                         (musica_id, produto_id, motivo, etapa, quantidade, unidade, gerador))

    def resultado_geracao(self, job_id, resultado):
        """pronta | falhou | travou | sem_audio, uma vez por job (a consulta repetida depois de um download que falhou não muda)."""
        db.execute_query("UPDATE musica_geracoes SET resultado = %s WHERE job_id = %s AND resultado IS NULL",
                         (resultado, job_id))

    def geracoes_por_gerador(self, produto_id, inicio, fim):
        """Gerações do período por gerador: quantas, créditos cobrados (sem os devolvidos:
        custos_variaveis.GERACAO_DEVOLVIDA), prontas e falhas (falhou, travou e sem_audio) (Analytics Web, "Gerador
        da música")."""
        from custos_variaveis import GERACAO_DEVOLVIDA
        return db.execute_query(
            f"""SELECT COALESCE(gerador, '') AS gerador, COUNT(*) AS geracoes,
                      SUM(IF({GERACAO_DEVOLVIDA}, 0, creditos)) AS creditos,
                      SUM(resultado = 'pronta') AS prontas, SUM(resultado IN ('falhou', 'travou', 'sem_audio')) AS falhas,
                      MAX(IF(resultado IN ('falhou', 'travou', 'sem_audio'), criado_em, NULL)) AS ultima_falha
               FROM musica_geracoes WHERE etapa = 'musica' AND produto_id = %s AND criado_em BETWEEN %s AND %s
               GROUP BY COALESCE(gerador, '') ORDER BY geracoes DESC""", (produto_id, inicio, fim),
            fetch_all=True) or []

    def vendas_por_gerador(self, produto_id, inicio, fim):
        """Músicas criadas no período por gerador (o da prévia que ela ouviu): com prévia, pagas e R$."""
        return db.execute_query(
            """SELECT COALESCE(m.gerador, '') AS gerador,
                      SUM(m.status = 'previa_pronta' OR m.liberada_em IS NOT NULL) AS com_previa,
                      SUM(m.liberada_em IS NOT NULL) AS pagas, COALESCE(SUM(p.valor_pago), 0) AS valor
               FROM musicas m LEFT JOIN pedidos p ON p.id = m.pedido_id AND m.liberada_em IS NOT NULL
               WHERE m.produto_id = %s AND m.rascunho_de IS NULL AND m.criado_em BETWEEN %s AND %s
                 AND m.provedor IS NOT NULL
               GROUP BY COALESCE(m.gerador, '') ORDER BY com_previa DESC""", (produto_id, inicio, fim),
            fetch_all=True) or []

    def para_recuperar(self, desde):
        """Músicas paradas em erro criadas desde `desde` (queda do gerador), para gerar de novo e avisar: uma por
        pessoa (a mais recente), não paga, com letra e e-mail, sem pedido de parar os lembretes e sem outra música da
        pessoa criada desde a véspera em andamento, pronta ou paga (ela já refez ou comprou)."""
        linhas = db.execute_query(
            """SELECT m.* FROM musicas m
               WHERE m.status = 'erro' AND m.criado_em >= %s AND m.email IS NOT NULL AND m.liberada_em IS NULL
                 AND m.rascunho_de IS NULL AND COALESCE(m.letra_suno, '') <> ''
                 AND NOT EXISTS (SELECT 1 FROM musica_lembretes_saida x WHERE x.email_chave = m.email)
                 AND NOT EXISTS (SELECT 1 FROM musicas o WHERE o.email = m.email AND o.id <> m.id
                                 AND o.criado_em >= %s - INTERVAL 1 DAY
                                 AND (o.liberada_em IS NOT NULL
                                      OR o.status IN ('escrevendo', 'letra_pronta', 'previa_pronta', 'gerando', 'processando')))
                 AND m.id = (SELECT MAX(o2.id) FROM musicas o2 WHERE o2.email = m.email AND o2.status = 'erro'
                             AND o2.criado_em >= %s AND o2.rascunho_de IS NULL)
               ORDER BY m.id""", (desde, desde, desde), fetch_all=True) or []
        return [_musica(l) for l in linhas]

    def sms_ja_tentado(self, musica_id, etapa):
        """Já existe um SMS desta etapa para esta música (saído, pendente ou recusado pela operadora)?"""
        return bool(db.execute_query("SELECT 1 FROM sms_envios WHERE ref_tipo = 'musica' AND ref_id = %s AND etapa = %s "
                                     "LIMIT 1", (musica_id, etapa), fetch_one=True))

    def geracoes_recentes(self, email, ip, horas=24):
        """Gerações que a CLIENTE pediu ('criar a música' + 'outra versão'). As novas tentativas automáticas
        depois de uma falha do gerador são nossas e não contam no limite dela."""
        linha = db.execute_query(
            """SELECT COALESCE(SUM(CASE WHEN geracoes > 0 THEN 1 + outras_versoes ELSE 0 END), 0) AS total FROM musicas
               WHERE criado_em >= NOW() - INTERVAL %s HOUR AND (email = %s OR ip = %s)""",
            (horas, email or '', ip or ''), fetch_one=True)
        return int(linha['total']) if linha else 0

    def musicas_criadas_recentes(self, email, ip, horas=24):
        linha = db.execute_query("SELECT COUNT(*) AS total FROM musicas WHERE criado_em >= NOW() - INTERVAL %s HOUR "
                                 "AND (email = %s OR ip = %s)", (horas, email or '', ip or ''), fetch_one=True)
        return int(linha['total']) if linha else 0

    def videos_parados(self, minutos):
        """Videoclipes em 'fazendo' sem mudança há mais de `minutos` (a montagem leva de 1 a 4 min)."""
        linhas = db.execute_query("SELECT id, video_erro FROM musicas WHERE video_status = 'fazendo' "
                                  "AND atualizado_em < NOW() - INTERVAL %s MINUTE LIMIT 50", (minutos,), fetch_all=True) or []
        return [dict(l) for l in linhas]

    def vincular_pedido(self, musica_id, pedido_id, herdar_campanha=True):
        """Uma música por pedido (o mesmo rascunho reaproveitado para outra música troca o vínculo); uma música
        pode estar em vários pedidos (mais de um PIX gerado) — o primeiro pago libera. `herdar_campanha=False`: o
        pedido do clipe comprado depois (o clique do anúncio já virou a conversão da música; não conta 2x)."""
        db.execute_query("INSERT INTO musica_pedidos (pedido_id, musica_id) VALUES (%s, %s) "
                         "ON DUPLICATE KEY UPDATE musica_id = VALUES(musica_id)", (pedido_id, musica_id))
        if not herdar_campanha:
            return
        # Atribuição do Google Ads e da Meta: a campanha (gclid/wbraid/gbraid ou fbc) ficou no rascunho da landing em que
        # a música nasceu.
        # O fbclid é opcional, então um anúncio da Meta sem fbc se reconhece pela campanha.
        # Se a compra criou um pedido novo (ex.: voltou pelo e-mail de lembrete), ele herda a campanha.
        db.execute_query(
            """UPDATE pedidos p JOIN musicas m ON m.id = %s JOIN pedidos o ON o.id = m.pedido_origem_id
               SET p.gclid = o.gclid, p.wbraid = o.wbraid, p.gbraid = o.gbraid, p.fbc = o.fbc,
                   p.campaignid = o.campaignid, p.adgroupid = o.adgroupid,
                   p.creative = o.creative, p.matchtype = o.matchtype, p.device = o.device,
                   p.placement = o.placement, p.video_id = o.video_id
               WHERE p.id = %s AND o.id <> p.id AND COALESCE(p.fbc, '') = ''
                 AND CONCAT(COALESCE(p.gclid, ''), COALESCE(p.wbraid, ''), COALESCE(p.gbraid, '')) = ''
                 AND NOT EXISTS (SELECT 1 FROM campanhas cp
                                 WHERE cp.produto_id = p.produto_id AND cp.campaignid = p.campaignid
                                   AND cp.plataforma = 'meta')
                 AND (CONCAT(COALESCE(o.gclid, ''), COALESCE(o.wbraid, ''), COALESCE(o.gbraid, '')) <> ''
                      OR COALESCE(o.fbc, '') <> ''
                      OR (COALESCE(p.campaignid, '') = '' AND EXISTS (
                            SELECT 1 FROM campanhas c
                            WHERE c.produto_id = o.produto_id AND c.campaignid = o.campaignid
                              AND c.plataforma = 'meta')))""",
            (musica_id, pedido_id))

    def pedido_pago(self, pedido_id):
        return db.execute_query("SELECT id, guid, email, contact_name, produto_id, dns_origem FROM pedidos "
                                "WHERE id = %s AND estado_id = %s", (pedido_id, _ESTADO_PAGO), fetch_one=True)

    def pedido_por_guid(self, guid):
        """`plano_slug`: o plano do pedido (NULL = o padrão), para a página de espera reabrir o mesmo checkout."""
        return db.execute_query("SELECT p.id, p.guid, p.email, p.contact_name, p.produto_id, p.estado_id, "
                                "IF(pp.padrao = 1, NULL, pp.slug) AS plano_slug FROM pedidos p "
                                "LEFT JOIN produto_planos pp ON pp.id = p.plano_id "
                                "WHERE p.guid = %s", (guid,), fetch_one=True)

    def videos_esperando_fotos(self, horas):
        """Compras com o videoclipe pagas há mais de `horas` (e há até 7 dias), com o e-mail da compra já enviado
        (o lembrete não chega antes da entrega que ensina a fazer o vídeo), cujo vídeo ainda não foi feito e que ainda
        não receberam o lembrete das fotos."""
        linhas = db.execute_query(
            """SELECT DISTINCT m.* FROM musicas m
               JOIN pedidos p ON p.id = m.pedido_id AND p.estado_id = 1000 AND p.data_envio_ebook IS NOT NULL
               JOIN pedido_itens i ON i.pedido_id = m.pedido_id AND i.recurso = 'videoclipe'
               WHERE m.liberada_em <= NOW() - INTERVAL %s HOUR AND m.liberada_em >= NOW() - INTERVAL 7 DAY
                 AND m.video_status IS NULL AND m.video_lembrete_em IS NULL AND m.rascunho_de IS NULL
               ORDER BY m.liberada_em LIMIT 50""", (horas,), fetch_all=True) or []
        return [_musica(l) for l in linhas]

    def videos_para_recuperar(self, desde):
        """Recuperação do vídeo (musica/ferramentas/recuperar_videos.py): compras com o videoclipe pagas desde `desde`,
        com o e-mail da compra já enviado, cujo vídeo nunca começou e que ainda não entraram na recuperação. Só quem
        já recebeu o lembrete normal das fotos há mais de 1 h: nunca quem acabou de comprar (pode estar escolhendo as
        fotos agora) nem antes do lembrete (seriam dois e-mails seguidos)."""
        linhas = db.execute_query(
            """SELECT DISTINCT m.* FROM musicas m
               JOIN pedidos p ON p.id = m.pedido_id AND p.estado_id = 1000 AND p.data_envio_ebook IS NOT NULL
               JOIN pedido_itens i ON i.pedido_id = m.pedido_id AND i.recurso = 'videoclipe'
               WHERE m.liberada_em >= %s AND m.video_status IS NULL AND m.video_recuperacao_em IS NULL
                 AND m.video_lembrete_em <= NOW() - INTERVAL 1 HOUR AND m.rascunho_de IS NULL
               ORDER BY m.liberada_em""", (desde,), fetch_all=True) or []
        return [_musica(l) for l in linhas]

    def recursos_do_pedido(self, pedido_id):
        linhas = db.execute_query("SELECT DISTINCT recurso FROM pedido_itens WHERE pedido_id = %s AND recurso IS NOT NULL",
                                  (pedido_id,), fetch_all=True) or []
        return {l['recurso'] for l in linhas}

    def recursos_da_musica(self, musica):
        """O que a música tem: os itens do pedido que a liberou (como sempre) + os dos outros pedidos PAGOS dela (o
        clipe comprado depois, pelo botão da área da compra)."""
        linhas = db.execute_query(
            """SELECT DISTINCT i.recurso FROM pedido_itens i
               WHERE i.recurso IS NOT NULL AND (i.pedido_id = %s OR i.pedido_id IN (
                   SELECT mp.pedido_id FROM musica_pedidos mp JOIN pedidos p ON p.id = mp.pedido_id
                   WHERE mp.musica_id = %s AND p.estado_id = %s))""",
            (musica.get('pedido_id') or 0, musica['id'], _ESTADO_PAGO), fetch_all=True) or []
        return {l['recurso'] for l in linhas}

    def marcar_clipe_pago(self, musica_id, pedido_id):
        """O clipe animado desta música foi pago por este pedido — uma vez (o segundo pedido pago não troca)."""
        return db.execute_query("UPDATE musicas SET clipe_pedido_id = %s WHERE id = %s AND clipe_pedido_id IS NULL",
                                (pedido_id, musica_id), return_rowcount=True) == 1

    def marcar_liberada(self, musica_id, pedido_id):
        return db.execute_query("UPDATE musicas SET liberada_em = NOW(), pedido_id = %s WHERE id = %s AND liberada_em IS NULL",
                                (pedido_id, musica_id), return_rowcount=True) == 1

    def pagas_sem_liberar(self):
        linhas = db.execute_query(
            """SELECT mp.pedido_id FROM musica_pedidos mp
               JOIN musicas m ON m.id = mp.musica_id JOIN pedidos p ON p.id = mp.pedido_id
               WHERE m.liberada_em IS NULL AND m.arquivos_apagados_em IS NULL AND p.estado_id = %s
                 AND p.data_pagamento >= NOW() - INTERVAL 30 DAY""", (_ESTADO_PAGO,), fetch_all=True) or []
        return [l['pedido_id'] for l in linhas]

    def presentes_para_enviar(self):
        """Presentes cujo horário chegou e que ainda têm um canal por sair: o e-mail (sem thread = não saiu ou é nova
        tentativa) e/ou o WhatsApp (sem wamid; sem status ou com erro passageiro 'erroN')."""
        linhas = db.execute_query(
            """SELECT * FROM musicas WHERE liberada_em IS NOT NULL AND presente_enviado_em IS NULL
               AND (presente_em IS NULL OR presente_em <= NOW())
               AND ((presente_email IS NOT NULL AND presente_thread_id IS NULL AND presente_falhou_em IS NULL)
                    OR (presente_whatsapp IS NOT NULL AND presente_wa_msg_id IS NULL
                        AND (presente_wa_status IS NULL OR presente_wa_status LIKE 'erro%%')))""",
            fetch_all=True) or []
        return [_musica(l) for l in linhas]

    def marcar_presente_enviado(self, musica_id):
        return db.execute_query("UPDATE musicas SET presente_enviado_em = NOW() WHERE id = %s AND presente_enviado_em IS NULL",
                                (musica_id,), return_rowcount=True) == 1

    def presentes_sem_confirmacao(self, minutos):
        """Marcados como enviados há mais de `minutos` com um canal sem confirmação (e-mail sem thread do Gmail,
        WhatsApp sem wamid nem status): o envio foi interrompido."""
        linhas = db.execute_query(
            """SELECT * FROM musicas WHERE presente_enviado_em < NOW() - INTERVAL %s MINUTE
               AND presente_enviado_em >= NOW() - INTERVAL 3 DAY
               AND ((presente_email IS NOT NULL AND presente_thread_id IS NULL AND presente_falhou_em IS NULL)
                    OR (presente_whatsapp IS NOT NULL AND presente_wa_msg_id IS NULL AND presente_wa_status IS NULL))
               LIMIT 50""", (minutos,), fetch_all=True) or []
        return [_musica(l) for l in linhas]

    def por_wamid_presente(self, wamid):
        """A música cujo presente_surpresa tem este id de mensagem da Meta (os status de entrega chegam por ele)."""
        if not wamid:
            return None
        return _musica(db.execute_query("SELECT * FROM musicas WHERE presente_wa_msg_id = %s", (wamid,), fetch_one=True))

    def marcar_presente_wa(self, musica_id, status):
        """Entregue (só a partir de 'enviado') ou falhou (se ainda não chegou nem falhou). True se mudou agora —
        é o que garante um aviso só, mesmo com a Meta mandando 'entregue' e 'lido'."""
        if status == 'entregue':
            return db.execute_query("UPDATE musicas SET presente_wa_status = 'entregue', presente_wa_entregue_em = NOW() "
                                    "WHERE id = %s AND presente_wa_status = 'enviado'", (musica_id,), return_rowcount=True) == 1
        return db.execute_query("UPDATE musicas SET presente_wa_status = 'falhou' WHERE id = %s "
                                "AND (presente_wa_status IS NULL OR presente_wa_status = 'enviado' "
                                "OR presente_wa_status LIKE 'erro%%')",
                                (musica_id,), return_rowcount=True) == 1

    def presente_wa_sem_wamid(self, telefone):
        """Presente_surpresa saindo agora para este número (marcado há até 10 min, wamid ainda não gravado).
        Compara os 8 últimos dígitos: a Meta às vezes devolve o celular sem o 9."""
        if len(telefone or '') < 8:
            return False
        return bool(db.execute_query(
            """SELECT 1 FROM musicas WHERE presente_whatsapp IS NOT NULL AND presente_wa_msg_id IS NULL
               AND presente_enviado_em >= NOW() - INTERVAL 10 MINUTE AND RIGHT(presente_whatsapp, 8) = RIGHT(%s, 8)
               LIMIT 1""", (telefone,), fetch_one=True))

    def por_wamid_comprador(self, wamid):
        """A música cujo aviso de "música pronta" (o último enviado para quem comprou) tem este id de mensagem."""
        if not wamid:
            return None
        return _musica(db.execute_query("SELECT * FROM musicas WHERE comprador_wa_msg_id = %s", (wamid,), fetch_one=True))

    def marcar_comprador_wa(self, musica_id, wamid, status, erro=None):
        """Só avança (enviado → entregue → lido; falhou só de enviado/sem status) e só no wamid do último envio: o aviso
        atrasado de um envio trocado não mexe no novo. True se mudou agora."""
        antes = {'entregue': ('enviado',), 'lido': ('enviado', 'entregue'), 'falhou': ('enviado',)}[status]
        marcas = ', '.join(['%s'] * len(antes))
        return db.execute_query(
            f"""UPDATE musicas SET comprador_wa_status = %s,
                       comprador_wa_erro = COALESCE(%s, comprador_wa_erro)
                WHERE id = %s AND comprador_wa_msg_id = %s
                  AND (comprador_wa_status IN ({marcas}) OR comprador_wa_status IS NULL)""",
            (status, erro, musica_id, wamid, *antes), return_rowcount=True) == 1

    def comprador_wa_sem_wamid(self, telefone):
        """"Música pronta" saindo agora para este número (marcado há até 10 min, wamid ainda não gravado). Compara os 8
        últimos dígitos: a Meta às vezes devolve o celular sem o 9."""
        if len(telefone or '') < 8:
            return False
        return bool(db.execute_query(
            """SELECT 1 FROM musicas WHERE comprador_wa_msg_id IS NULL AND comprador_wa_modelo IS NOT NULL
               AND comprador_wa_em >= NOW() - INTERVAL 10 MINUTE AND RIGHT(whatsapp, 8) = RIGHT(%s, 8)
               LIMIT 1""", (telefone,), fetch_one=True))

    def reservar_aviso_comprador(self, musica_id, reserva_lida, modelo, troca):
        zerar = '' if troca else ', comprador_wa_status = NULL, comprador_wa_erro = NULL'
        return db.execute_query(
            f"""UPDATE musicas SET comprador_wa_reserva = comprador_wa_reserva + 1, comprador_wa_msg_id = NULL,
                       comprador_wa_em = NOW(), comprador_wa_modelo = %s{zerar}
                WHERE id = %s AND comprador_wa_reserva = %s""",
            (modelo, musica_id, reserva_lida), return_rowcount=True) == 1

    def preco_clipe_avulso(self, produto_id):
        """Preço cobrado do plano complemento ativo do produto (o do botão "Quero o clipe" da área da compra, como
        rotas._oferta_clipe); None = não vende o clipe agora ou falhou a leitura (aí o aviso sai sem a oferta)."""
        try:
            from database import get_plano_venda, listar_planos_produto, preco_cobrado_plano
            from musica.dominio.recursos import plano_vende_complemento
            for p in listar_planos_produto(produto_id):
                if not p['ativo']:
                    continue
                plano = get_plano_venda(produto_id, p['slug'])
                if plano_vende_complemento(plano):
                    return preco_cobrado_plano(produto_id, plano)
        except Exception:
            logger.exception(f'[MUSICA] Falha ao ler o preço do clipe avulso do produto {produto_id}')
        return None

    def numero_avisos(self, produto_id):
        """O api_phone_number_id do número só de avisos do produto (telefones_produto.responde_mensagens = 0)."""
        linha = db.execute_query("SELECT api_phone_number_id FROM telefones_produto WHERE produto_id = %s "
                                 "AND responde_mensagens = 0 AND api_phone_number_id IS NOT NULL ORDER BY id LIMIT 1",
                                 (produto_id,), fetch_one=True)
        return linha['api_phone_number_id'] if linha else None

    def presente_por_devolucao(self, thread_id, recusados):
        """A música cujo presente voltou: pelo thread do Gmail do envio ou, sem ele, pelo endereço exato de quem
        recebe entre os recusados (envios dos últimos 3 dias ainda não dados como perdidos)."""
        if thread_id:
            linha = db.execute_query("SELECT * FROM musicas WHERE presente_thread_id = %s AND presente_falhou_em IS NULL",
                                     (thread_id,), fetch_one=True)
            if linha:
                return _musica(linha)
        if not recusados:
            return None
        marcas = ', '.join(['%s'] * len(recusados))
        return _musica(db.execute_query(
            f"""SELECT * FROM musicas WHERE LOWER(presente_email) IN ({marcas}) AND presente_falhou_em IS NULL
               AND presente_enviado_em >= NOW() - INTERVAL 3 DAY ORDER BY presente_enviado_em DESC LIMIT 1""",
            tuple(recusados), fetch_one=True))

    def candidatas_lembrete(self):
        """Músicas que podem receber lembrete (a pessoa, a série e a hora saem de regras.escolher_lembretes /
        proximo_lembrete): não pagas, com e-mail, dos últimos 5 dias, paradas na letra ou na prévia (o checkout é a
        prévia que foi ao pagamento), de e-mails sem "não quero mais" nos últimos 90 dias e sem compra depois desta
        música, nas N horas antes dela (config.LEMBRETES_HORAS_DEPOIS_DA_COMPRA) nem nas últimas 24 h. "Mesmo
        e-mail" = o e-mail como gravado: criar_musica o grava já em regras.chave_email (sem espaços, minúsculas) — e
        assim usa o índice idx_musicas_email.
        `em_checkout`: o checkout DESTA música abriu ou há pedido dela esperando pagamento (1002);
        `pedido_aberto_id`/`_plano`: o pedido com o PIX ainda válido e o plano (fora o padrão), para o link reabri-lo.
        `whatsapp`: o celular do SMS que acompanha o lembrete (docs/SMS.md). `idioma`: o dos textos, da hora e dos
        links do lembrete (sem ele, a música do México receberia o lembrete do Brasil)."""
        linhas = db.execute_query(
            """SELECT m.id, m.token, m.produto_id, m.idioma, m.dominio, m.status, m.respostas, m.email, m.whatsapp,
                      m.criado_em, m.liberada_em, m.lembrete_etapa,
                      (m.checkout_aberto_em IS NOT NULL OR EXISTS (
                           SELECT 1 FROM musica_pedidos mp JOIN pedidos p ON p.id = mp.pedido_id
                           WHERE mp.musica_id = m.id AND p.estado_id = 1002)) AS em_checkout,
                      a.id AS pedido_aberto_id, IF(pp.padrao = 1, NULL, pp.slug) AS pedido_aberto_plano
               FROM musicas m
               LEFT JOIN musica_lembretes_saida saida
                      ON saida.email_chave = m.email AND saida.em >= NOW() - INTERVAL 90 DAY
               LEFT JOIN pedidos a ON a.id = (
                   SELECT MAX(p.id) FROM musica_pedidos mp JOIN pedidos p ON p.id = mp.pedido_id
                   WHERE mp.musica_id = m.id AND p.estado_id = 1002
                     AND (p.expiracao_solicitacao_bb IS NULL OR p.expiracao_solicitacao_bb > NOW()))
               LEFT JOIN produto_planos pp ON pp.id = a.plano_id
               WHERE m.liberada_em IS NULL AND m.email IS NOT NULL
                 AND m.criado_em >= NOW() - INTERVAL 5 DAY
                 AND m.status IN ('letra_pronta', 'previa_pronta') AND m.rascunho_de IS NULL
                 AND saida.email_chave IS NULL
                 -- OXXO/SPEI da Hotmart gerado e ainda não pago (1010): ela já está pagando, nada de "volte e compre"
                 AND NOT EXISTS (SELECT 1 FROM musica_pedidos mp JOIN pedidos p ON p.id = mp.pedido_id
                                 WHERE mp.musica_id = m.id AND p.estado_id = 1010)
                 AND NOT EXISTS (SELECT 1 FROM musicas outra WHERE outra.email = m.email
                                 AND outra.liberada_em >= LEAST(m.criado_em - INTERVAL %s HOUR,
                                                                NOW() - INTERVAL 1 DAY))
               ORDER BY m.id DESC
               LIMIT 5000""", (config.LEMBRETES_HORAS_DEPOIS_DA_COMPRA,), fetch_all=True) or []   # trava de segurança; o normal é bem menos (5 dias de músicas)
        return [_musica(l) for l in linhas]

    def series_lembrete(self):
        """As séries da janela que importa (5 dias de músicas + 3 de validade), com o status da música da vez."""
        linhas = db.execute_query(
            """SELECT l.email_chave, l.etapa, l.inicio, l.desde, l.enviados, l.ultimo_em, l.musica_id,
                      m.status AS musica_status
               FROM musica_lembretes l LEFT JOIN musicas m ON m.id = l.musica_id
               WHERE l.inicio >= NOW() - INTERVAL 8 DAY""", fetch_all=True) or []
        return {(l['email_chave'], l['etapa']): {'inicio': l['inicio'], 'desde': l['desde'], 'enviados': l['enviados'],
                                                 'ultimo_em': l['ultimo_em'], 'musica_id': l['musica_id'],
                                                 'musica_status': l['musica_status']}
                for l in linhas}

    def salvar_serie(self, chave_email, etapa, inicio, desde, enviados, ultimo_em, musica_id):
        db.execute_query(
            """INSERT INTO musica_lembretes (email_chave, etapa, inicio, desde, enviados, ultimo_em, musica_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               ON DUPLICATE KEY UPDATE inicio = VALUES(inicio), desde = VALUES(desde), enviados = VALUES(enviados),
                                       ultimo_em = VALUES(ultimo_em),
                                       sms_guardado = IF(musica_id <=> VALUES(musica_id), sms_guardado, NULL),
                                       musica_id = VALUES(musica_id)""",   # o SMS guardado é da música antiga
            (chave_email, etapa, inicio, desde, enviados, ultimo_em, musica_id))

    def guardar_sms(self, chave_email, etapa, numero):
        db.execute_query("UPDATE musica_lembretes SET sms_guardado = %s WHERE email_chave = %s AND etapa = %s",
                         (numero, chave_email, etapa))

    def tirar_sms_guardado(self, chave_email, etapa, numero):
        return db.execute_query(
            """UPDATE musica_lembretes SET sms_guardado = NULL
               WHERE email_chave = %s AND etapa = %s AND sms_guardado = %s""",
            (chave_email, etapa, numero), return_rowcount=True) == 1

    def sms_guardados(self):
        return db.execute_query(
            """SELECT email_chave, etapa, sms_guardado AS numero, musica_id, inicio
               FROM musica_lembretes WHERE sms_guardado IS NOT NULL""", fetch_all=True) or []

    # ---------------------------------------------------------- admin: músicas vendidas e rascunhos

    _SQL_VENDAS = """SELECT m.id, m.token, m.titulo, m.liberada_em, m.refeita_em, m.ajuste_cliente_em, m.video_status, m.dominio,
                             m.gerador,
                             p.id AS pedido_id, p.guid, p.contact_name, p.email AS email_compra, p.contact_phone,
                             p.valor_pago, p.data_pagamento, p.dns_origem, pp.nome AS plano
                      FROM musicas m JOIN pedidos p ON p.id = m.pedido_id
                      LEFT JOIN produto_planos pp ON pp.id = p.plano_id
                      WHERE m.liberada_em IS NOT NULL AND m.rascunho_de IS NULL"""

    def musicas_vendidas(self, busca='', limite=200):
        """As músicas pagas, mais recentes primeiro; `busca` = nº do pedido ou parte do e-mail/nome de quem comprou."""
        busca = (busca or '').strip()
        if busca.isdigit():
            return db.execute_query(self._SQL_VENDAS + " AND p.id = %s ORDER BY m.liberada_em DESC LIMIT %s",
                                    (int(busca), limite), fetch_all=True) or []
        if busca:
            parecido = f'%{busca}%'
            return db.execute_query(self._SQL_VENDAS + " AND (p.email LIKE %s OR p.contact_name LIKE %s) "
                                    "ORDER BY m.liberada_em DESC LIMIT %s", (parecido, parecido, limite),
                                    fetch_all=True) or []
        return db.execute_query(self._SQL_VENDAS + " ORDER BY m.liberada_em DESC LIMIT %s", (limite,),
                                fetch_all=True) or []

    def venda_da_musica(self, musica_id):
        return db.execute_query(self._SQL_VENDAS + " AND m.id = %s", (musica_id,), fetch_one=True)

    def rascunho_ativo(self, musica_id):
        """O rascunho do admin para refazer esta música, ainda não usado (no máximo um por vez: vale o mais antigo)."""
        return _musica(db.execute_query("SELECT * FROM musicas WHERE rascunho_de = %s AND rascunho_usado_em IS NULL "
                                        "ORDER BY id LIMIT 1", (musica_id,), fetch_one=True))

    def rascunhos_ativos(self, musica_id):
        linhas = db.execute_query("SELECT id FROM musicas WHERE rascunho_de = %s AND rascunho_usado_em IS NULL "
                                  "ORDER BY id", (musica_id,), fetch_all=True) or []
        return [l['id'] for l in linhas]

    def marcar_rascunho_usado(self, rascunho_id, usado=True):
        """Trava do "usar" (clique duplo / dois admins): só um consegue marcar. `usado=False` desfaz após falha."""
        if not usado:
            db.execute_query("UPDATE musicas SET rascunho_usado_em = NULL WHERE id = %s", (rascunho_id,))
            return True
        return db.execute_query("UPDATE musicas SET rascunho_usado_em = NOW() WHERE id = %s "
                                "AND rascunho_usado_em IS NULL", (rascunho_id,), return_rowcount=True) == 1

    def marcar_ajuste_cliente(self, musica_id):
        """A cliente usou o ajuste grátis (só a primeira vez grava a hora)."""
        db.execute_query("UPDATE musicas SET ajuste_cliente_em = NOW() WHERE id = %s AND ajuste_cliente_em IS NULL",
                         (musica_id,))

    def parar_lembretes_email(self, chave_email):
        db.execute_query("INSERT INTO musica_lembretes_saida (email_chave, em) VALUES (%s, NOW()) "
                         "ON DUPLICATE KEY UPDATE em = NOW()", (chave_email,))

    def paradas(self, status, minutos):
        """Músicas presas num status de espera há mais de `minutos` (worker reiniciado, tarefa perdida)."""
        coluna = 'gerando_desde' if status == 'gerando' else 'atualizado_em'
        linhas = db.execute_query(f"SELECT id FROM musicas WHERE status = %s AND {coluna} < NOW() - INTERVAL %s MINUTE "
                                  "AND (criado_em >= NOW() - INTERVAL 2 DAY OR rascunho_de IS NOT NULL) LIMIT 200", (status, minutos), fetch_all=True) or []
        return [l['id'] for l in linhas]

    def nao_pagas_antigas(self, dias):
        linhas = db.execute_query(
            """SELECT m.id, m.token FROM musicas m
               WHERE m.liberada_em IS NULL AND m.criado_em < NOW() - INTERVAL %s DAY
                 AND NOT EXISTS (SELECT 1 FROM musica_pedidos mp JOIN pedidos p ON p.id = mp.pedido_id
                                 WHERE mp.musica_id = m.id AND p.estado_id = %s)
               LIMIT 500""", (dias, _ESTADO_PAGO), fetch_all=True) or []
        return [dict(l) for l in linhas]

    def arquivos_para_apagar(self, dias, limite=500):
        """Não pagas cujos arquivos ainda estão no disco e cuja última geração (ou a criação) tem mais de `dias`: a
        prévia refeita pela recuperação ou gerada dias depois do quiz conta da geração. Fora: o que está em andamento
        (escrevendo/gerando/processando), pedido pago e pedido ligado à música
        nos últimos `dias` (PIX estático não expira, cartão reconcilia até 7 dias, OXXO da Hotmart fica pendente) e
        rascunho do admin ainda não aplicado (sai só com a linha, aos 90 dias)."""
        linhas = db.execute_query(
            """SELECT m.id, m.token FROM musicas m
               WHERE m.liberada_em IS NULL AND m.arquivos_apagados_em IS NULL
                 AND GREATEST(m.criado_em, COALESCE(m.gerando_desde, m.criado_em)) < NOW() - INTERVAL %s DAY
                 AND m.status NOT IN ('escrevendo', 'gerando', 'processando')
                 AND (m.rascunho_de IS NULL OR m.rascunho_usado_em IS NOT NULL)
                 AND NOT EXISTS (SELECT 1 FROM musica_pedidos mp JOIN pedidos p ON p.id = mp.pedido_id
                                 WHERE mp.musica_id = m.id
                                   AND (p.estado_id = %s OR mp.criado_em >= NOW() - INTERVAL %s DAY))
               ORDER BY m.id LIMIT %s""", (dias, _ESTADO_PAGO, dias, int(limite)), fetch_all=True) or []
        return [dict(l) for l in linhas]

    def marcar_arquivos_apagados(self, musica_id):
        db.execute_query("UPDATE musicas SET arquivos_apagados_em = NOW(), atualizado_em = atualizado_em "
                         "WHERE id = %s AND liberada_em IS NULL", (musica_id,))

    def apagar(self, musica_id):
        db.execute_query("DELETE FROM musicas WHERE id = %s AND liberada_em IS NULL", (musica_id,))

    def produto_musica(self, idioma=IDIOMA_PADRAO):
        """O produto que vende a Música no idioma: ativo, à venda no site, do idioma (produtos.idioma) e com plano
        padrão cujo principal é de música. Configuração no banco (CLAUDE.md: nada hardcoded por produto). Mais de
        um: o de menor id."""
        return db.execute_query(
            """SELECT p.* FROM produtos p
               WHERE p.ativo = 1 AND p.disponivel_web = 1 AND p.idioma = %s AND EXISTS (
                   SELECT 1 FROM produto_planos pp
                   JOIN plano_entregaveis pe ON pe.plano_id = pp.id AND pe.papel = 'principal'
                   JOIN entregaveis e ON e.id = pe.entregavel_id AND e.tipo = 'musica'
                   WHERE pp.produto_id = p.id AND pp.padrao = 1 AND pp.ativo = 1)
               ORDER BY p.id LIMIT 1""", (idioma,), fetch_one=True)

    def vendas_do_periodo(self, produto_id, inicio, fim):
        """Os pedidos pagos do produto no período (pela data de pagamento, como a "Receita por campanha" da Analytics
        Web), com o e-mail da pessoa (o da música; sem música, o do pedido)."""
        return db.execute_query(
            """SELECT p.id AS pedido_id, p.data_pagamento AS pago_em, p.valor_pago AS valor,
                      LOWER(TRIM(COALESCE(MAX(m.email), p.email))) AS email, MAX(m.origem) AS origem
               FROM pedidos p LEFT JOIN musicas m ON m.pedido_id = p.id AND m.rascunho_de IS NULL
               WHERE p.produto_id = %s AND p.estado_id = 1000 AND p.data_pagamento BETWEEN %s AND %s
               GROUP BY p.id""", (produto_id, inicio, fim), fetch_all=True) or []

    def primeira_compra_por_email(self, produto_id, emails):
        """{e-mail: quando pagou a 1ª música} destes e-mails, neste produto — "já tinha comprado" do quadro "De onde
        veio a compra" (docs/MUSICA.md "Recompra e indicação"). Usa idx_musicas_email."""
        emails = sorted({e for e in emails if e})
        if not emails:
            return {}
        marcas = ', '.join(['%s'] * len(emails))
        linhas = db.execute_query(
            f"""SELECT LOWER(TRIM(m.email)) AS email, MIN(p.data_pagamento) AS primeira
                FROM musicas m JOIN pedidos p ON p.id = m.pedido_id AND p.estado_id = 1000
                WHERE m.email IN ({marcas}) AND m.produto_id = %s AND m.rascunho_de IS NULL
                GROUP BY LOWER(TRIM(m.email))""", (*emails, produto_id), fetch_all=True) or []
        return {l['email']: l['primeira'] for l in linhas}

    def musicas_por_origem(self, produto_id, inicio, fim):
        """{origem: músicas criadas no período} das que vieram de um convite (musicas.origem)."""
        linhas = db.execute_query(
            """SELECT origem, COUNT(*) AS n FROM musicas
               WHERE produto_id = %s AND origem IS NOT NULL AND rascunho_de IS NULL AND criado_em BETWEEN %s AND %s
               GROUP BY origem""", (produto_id, inicio, fim), fetch_all=True) or []
        return {l['origem']: int(l['n']) for l in linhas}

    def links_de_recompra(self, produto_id, inicio, fim):
        """Os links curtos do P.S. "faça outra música" dos e-mails (marca recompra-<origem>) criados no período."""
        return db.execute_query(
            """SELECT l.id, l.ref_id, l.marca, l.criado_em, l.cliques_humanos, l.primeiro_clique_em,
                      l.ultimo_clique_em
               FROM links_curtos l JOIN musicas m ON m.id = l.ref_id AND m.produto_id = %s
               WHERE l.ref_tipo = 'musica' AND l.marca LIKE 'recompra-%%' AND l.criado_em BETWEEN %s AND %s""",
            (produto_id, inicio, fim), fetch_all=True) or []

    def links_de_lembrete(self, produto_id, inicio, fim):
        """Os links curtos marcados dos lembretes das músicas do produto criados entre `inicio` e `fim`. SMS que não
        saiu (falhou, dev, ou link sem registro em sms_envios) fica de fora."""
        return db.execute_query(
            """SELECT l.id, l.marca, l.criado_em, l.cliques_humanos, l.primeiro_clique_em, l.ultimo_clique_em,
                      LOWER(TRIM(m.email)) AS email, s.partes AS sms_partes
               FROM links_curtos l
               JOIN musicas m ON m.id = l.ref_id AND m.produto_id = %s
               LEFT JOIN sms_envios s ON s.link_id = l.id
               WHERE l.ref_tipo = 'musica' AND l.marca IS NOT NULL
                 AND l.criado_em BETWEEN %s AND %s
                 AND (s.id IS NOT NULL OR l.marca LIKE 'email-%%')
                 AND (s.id IS NULL OR s.status NOT IN ('falhou', 'ignorado_dev'))""",
            (produto_id, inicio, fim), fetch_all=True) or []

    def produto_vende_musica(self, produto_id):
        """O produto vende a Música (plano padrão com principal de música), em qualquer idioma ou canal — a mesma regra
        de produto_musica, sem filtrar idioma nem disponivel_web (o México vende pela Hotmart)."""
        return bool(produto_id) and db.execute_query(
            """SELECT 1 FROM produto_planos pp
               JOIN plano_entregaveis pe ON pe.plano_id = pp.id AND pe.papel = 'principal'
               JOIN entregaveis e ON e.id = pe.entregavel_id AND e.tipo = 'musica'
               WHERE pp.produto_id = %s AND pp.padrao = 1 LIMIT 1""", (produto_id,), fetch_one=True) is not None

    def previa_recente_do_email(self, email, dias):
        """A prévia pronta e não paga mais recente deste e-mail (o e-mail é gravado em regras.chave_email), dos
        últimos `dias` — para o atendimento por e-mail mandar o link certo a quem escreve sem ter comprado."""
        return _musica(db.execute_query(
            """SELECT * FROM musicas WHERE email = %s AND rascunho_de IS NULL AND liberada_em IS NULL
                 AND status = 'previa_pronta' AND criado_em >= NOW() - INTERVAL %s DAY
               ORDER BY id DESC LIMIT 1""", (email, dias), fetch_one=True))

    def musicas_pagas_do_email(self, email, limite):
        """Para a ficha do atendimento por e-mail: as músicas pagas desta pessoa (e-mail do quiz ou de quem pagou o
        pedido que liberou), mais recentes primeiro; `pedido_guid`/`pedido_dns` = o pedido da área da compra. O
        e-mail do quiz já é gravado em minúsculas; o do pedido compara pela collation (sem diferença de maiúsculas).
        UNION, e não OR: cada metade usa o seu índice (pedidos.email tem ~263 mil linhas)."""
        sql = """SELECT m.*, p.guid AS pedido_guid, p.dns_origem AS pedido_dns FROM musicas m
                 JOIN pedidos p ON p.id = m.pedido_id AND p.estado_id = %s
                 WHERE m.liberada_em IS NOT NULL AND m.rascunho_de IS NULL AND {}"""
        linhas = db.execute_query(
            f"({sql.format('m.email = %s')}) UNION ({sql.format('p.email = %s')}) ORDER BY liberada_em DESC LIMIT %s",
            (_ESTADO_PAGO, email, _ESTADO_PAGO, email, limite), fetch_all=True) or []
        return [_musica(l) for l in linhas]

    def pedidos_aguardando_pix_do_email(self, email, dias):
        """Para a ficha do atendimento: os pedidos da Música deste e-mail esperando o Pix (1002), dos últimos `dias`.
        O 1002 fica para sempre quando ela desiste do Pix e paga por outro checkout: só conta o de música ainda não
        liberada, ou mais novo que a liberação (o clipe comprado depois) enquanto o clipe não foi pago (clipe_pedido_id:
        um clipe por música)."""
        linhas = db.execute_query(
            """SELECT p.id, p.data_pedido, m.respostas, m.idioma FROM pedidos p
               JOIN musica_pedidos mp ON mp.pedido_id = p.id JOIN musicas m ON m.id = mp.musica_id
               WHERE p.estado_id = 1002 AND p.email = %s AND p.data_pedido >= NOW() - INTERVAL %s DAY
                 AND (m.liberada_em IS NULL OR (p.data_pedido > m.liberada_em AND m.clipe_pedido_id IS NULL))
               ORDER BY p.id DESC LIMIT 5""", (email, dias), fetch_all=True) or []
        for linha in linhas:
            if isinstance(linha.get('respostas'), (str, bytes)):
                linha['respostas'] = json.loads(linha['respostas'])
        return linhas

    def do_presente_thread(self, thread_id):
        """A música cujo e-mail de presente está nesta conversa do Gmail: quem escreve nela recebeu o presente."""
        return _musica(db.execute_query(
            "SELECT * FROM musicas WHERE presente_thread_id = %s AND rascunho_de IS NULL LIMIT 1",
            (thread_id,), fetch_one=True)) if thread_id else None

    def empresa_do_produto(self, produto):
        """A empresa que vende (termos e privacidade): a configuração fiscal ligada ao produto (nfe_config_id;
        a Música é da LBE). Ligar o produto à empresa não emite NF-e: ele está com nfe_automatica = 0."""
        from database import get_empresa_produto
        return get_empresa_produto(produto)

    def cobranca_liberada(self, produto_id):
        import bb_saude
        chave = db.execute_query("SELECT tenant_slug FROM chaves_pix_produto "
                                 "WHERE produto_id = %s AND ativo = 1 AND para_venda_web = 1 LIMIT 1",
                                 (produto_id,), fetch_one=True)
        return not chave or bb_saude.pode_avisar_cobranca(chave['tenant_slug'])

    def remetente_do_produto(self, produto_id):
        return db.execute_query("SELECT id, nome, idioma, email_remetente, email_nome_remetente, email_cor_primaria, "
                                "email_cor_secundaria FROM produtos WHERE id = %s",
                                (produto_id,), fetch_one=True) or {}
