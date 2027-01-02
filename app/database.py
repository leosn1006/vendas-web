"""
Módulo de conexão com o banco de dados MySQL.
"""
import os
import secrets
import time
import mysql.connector
from mysql.connector import Error, IntegrityError
from contextlib import contextmanager
import logging
from typing import TypedDict, Optional
from config import WHATSAPP_API_URL, WPP_WEB_API_URL

logger = logging.getLogger(__name__)


class Database:
    """
    Classe para gerenciar conexões com o banco de dados MySQL.
    """

    def __init__(self):
        """
        Inicializa as configurações de conexão com o banco de dados.
        """
        self.config = {
            'host': os.getenv('DB_HOST', 'localhost'),
            'port': int(os.getenv('DB_PORT', 3306)),
            'database': os.getenv('DB_NAME', 'vendasdb'),
            'user': os.getenv('DB_USER', 'appuser'),
            'password': os.getenv('DB_PASSWORD', ''),
            'charset': 'utf8mb4',
            'collation': 'utf8mb4_unicode_ci',
            'autocommit': False,
            'pool_name': 'vendas_pool',
            'pool_size': 5,
            'pool_reset_session': True,
            'connection_timeout': 10,
        }
        self._connection_pool = None

    def _create_pool(self):
        """
        Cria um pool de conexões com o banco de dados.
        """
        if self._connection_pool is None:
            try:
                self._connection_pool = mysql.connector.pooling.MySQLConnectionPool(**self.config)
                logger.info(f"Pool de conexões criado: {self.config['database']}@{self.config['host']}")
            except Error as e:
                logger.error(f"Erro ao criar pool de conexões: {e}")
                from whatsapp import notificar_admin_erro_sistema
                notificar_admin_erro_sistema(f"MYSQL | falha ao criar pool | {type(e).__name__}", log="log_app")
                raise

    def get_connection(self):
        if self._connection_pool is None:
            self._create_pool()

        for attempt in range(1, 4):
            try:
                return self._connection_pool.get_connection()
            except Error as e:
                if attempt < 3:
                    logger.warning(f"Erro ao obter conexão (tentativa {attempt}/3): {e}")
                    time.sleep(2 * attempt)
                    self._connection_pool = None
                    self._create_pool()
                else:
                    logger.error(f"Erro ao obter conexão: {e}")
                    raise

    @contextmanager
    def get_cursor(self, dictionary=True, buffered=True):
        """
        Context manager para obter um cursor do banco de dados.

        Args:
            dictionary: Se True, retorna resultados como dicionários
            buffered: Se True, faz buffer dos resultados

        Yields:
            mysql.connector.cursor.MySQLCursor: Cursor do banco de dados
        """
        connection = self.get_connection()
        cursor = None
        try:
            cursor = connection.cursor(dictionary=dictionary, buffered=buffered)
            yield cursor
            connection.commit()
        except Error as e:
            if connection:
                connection.rollback()
            logger.error(f"Erro na operação do banco de dados: {e}")
            raise
        finally:
            if cursor:
                cursor.close()
            if connection:
                connection.close()

    def execute_query(self, query, params=None, fetch_one=False, fetch_all=False, return_rowcount=False):
        """
        Executa uma query no banco de dados.

        Args:
            query: Query SQL a ser executada
            params: Parâmetros da query (opcional)
            fetch_one: Se True, retorna apenas um resultado
            fetch_all: Se True, retorna todos os resultados
            return_rowcount: Se True, retorna cursor.rowcount (útil para UPDATE/DELETE)

        Returns:
            Resultado da query ou None
        """
        with self.get_cursor() as cursor:
            cursor.execute(query, params or ())

            if fetch_one:
                return cursor.fetchone()
            elif fetch_all:
                return cursor.fetchall()
            elif return_rowcount:
                return cursor.rowcount

            return cursor.lastrowid

    def execute_many(self, query, params_list):
        """
        Executa múltiplas queries com diferentes parâmetros.

        Args:
            query: Query SQL a ser executada
            params_list: Lista de tuplas com os parâmetros

        Returns:
            Número de linhas afetadas
        """
        with self.get_cursor() as cursor:
            cursor.executemany(query, params_list)
            return cursor.rowcount

    def test_connection(self):
        """
        Testa a conexão com o banco de dados.

        Returns:
            bool: True se a conexão for bem-sucedida, False caso contrário
        """
        try:
            with self.get_cursor() as cursor:
                cursor.execute("SELECT 1")
                result = cursor.fetchone()
                logger.info("✅ Conexão com o banco de dados OK")
                return result is not None
        except Error as e:
            logger.error(f"❌ Erro ao testar conexão: {e}")
            return False


# Instância global do banco de dados
db = Database()


# Funções auxiliares para operações comuns

def get_produto_by_id(produto_id):
    """
    Busca um produto pelo ID.

    Args:
        produto_id: ID do produto

    Returns:
        dict: Dados do produto ou None
    """
    query = "SELECT * FROM produtos WHERE id = %s AND ativo = TRUE"
    return db.execute_query(query, (produto_id,), fetch_one=True)

class Pedido(TypedDict):
    id: Optional[int]
    produto_id: Optional[int]
    valor_pago: Optional[float]
    estado_id: int
    gclid: Optional[str]
    wbraid: Optional[str]
    gbraid: Optional[str]
    data_ultima_atualizacao: Optional[str]
    mensagem_sugerida: Optional[str]
    emoji_sugerida: Optional[str]
    data_contato_site: Optional[str]
    interesse_produto: Optional[bool]
    phone_number_id: Optional[str]
    contact_phone: Optional[str]
    contact_name: Optional[str]
    bsuid: Optional[str]
    contact_to: Optional[str]
    data_pedido: Optional[str]
    campaignid: Optional[str]
    adgroupid: Optional[str]
    creative: Optional[str]
    matchtype: Optional[str]
    device: Optional[str]
    placement: Optional[str]
    video_id: Optional[str]
    path_comprovante: Optional[str]
    data_followup: Optional[str]
    nome_banco: Optional[str]
    nome_pagador: Optional[str]
    data_pagamento: Optional[str]
    data_envio_pedido: Optional[str]
    data_envio_google_ads: Optional[str]
    data_agendamento_pagamento: Optional[str]
    dns_origem: Optional[str]

def criar_pedido(pedido: Pedido):
    """
    Cria um novo pedido.
    Args:
        Pedido: Dicionário com os dados do pedido, incluindo:
    Returns:
        int: ID do pedido criado
    """
    produto_id = pedido.get('produto_id') or 0
    valor_pago = pedido.get('valor_pago') or 0.0
    estado_id = 1  # Estado Iniciado
    gclid = pedido.get('gclid')
    wbraid = pedido.get('wbraid')
    gbraid = pedido.get('gbraid')
    mensagem_sugerida = (pedido.get('mensagem_sugerida') or '')[:255] or None
    emoji_sugerida = pedido.get('emoji_sugerida')
    phone_number_id = pedido.get('phone_number_id')
    contact_phone = pedido.get('contact_phone') or None
    contact_name = pedido.get('contact_name')
    bsuid = pedido.get('bsuid')
    contact_to = pedido.get('contact_to') or None
    data_pedido = pedido.get('data_pedido')
    interesse_produto = pedido.get('interesse_produto')  # None se não informado
    campaignid = pedido.get('campaignid')
    adgroupid = pedido.get('adgroupid')
    creative = pedido.get('creative')
    matchtype = pedido.get('matchtype')
    device = pedido.get('device')
    placement = pedido.get('placement')
    video_id = pedido.get('video_id')
    path_comprovante = pedido.get('path_comprovante') or ""
    data_followup = pedido.get('data_followup')
    nome_banco = pedido.get('nome_banco')
    nome_pagador = pedido.get('nome_pagador')
    data_pagamento = pedido.get('data_pagamento')
    data_envio_pedido = pedido.get('data_envio_pedido')
    data_envio_google_ads = pedido.get('data_envio_google_ads')
    data_agendamento_pagamento = pedido.get('data_agendamento_pagamento')
    dns_origem = pedido.get('dns_origem')


    guid = secrets.token_urlsafe(6)

    query = """
        INSERT INTO pedidos (
             produto_id
           , guid
           , valor_pago
           , estado_id
           , fluxo_inicial
           , gclid
           , wbraid
           , gbraid
           , data_ultima_atualizacao
           , mensagem_sugerida
           , emoji_sugerida
           , data_contato_site
           , phone_number_id
           , contact_phone
           , contact_name
           , bsuid
           , contact_to
           , data_pedido
           , interesse_produto
           , campaignid
           , adgroupid
           , creative
           , matchtype
           , device
           , placement
           , video_id
           , path_comprovante
           , data_followup
           , nome_banco
           , nome_pagador
           , data_pagamento
           , data_envio_pedido
           , data_envio_google_ads
           , data_agendamento_pagamento
           , dns_origem
            )
        VALUES (
             %s
           , %s
           , %s
           , %s
           , 'wpp'
           , %s
           , %s
           , %s
           , CURRENT_TIMESTAMP
           , %s
           , %s
           , CURRENT_TIMESTAMP
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           , %s
           )
    """
    pedido_id = db.execute_query(query, (
             produto_id
           , guid
           , valor_pago
           , estado_id
           , gclid
           , wbraid
           , gbraid
           , mensagem_sugerida
           , emoji_sugerida
           , phone_number_id
           , contact_phone
           , contact_name
           , bsuid
           , contact_to
           , data_pedido
           , interesse_produto
           , campaignid
           , adgroupid
           , creative
           , matchtype
           , device
           , placement
           , video_id
           , path_comprovante
           , data_followup
           , nome_banco
           , nome_pagador
           , data_pagamento
           , data_envio_pedido
           , data_envio_google_ads
           , data_agendamento_pagamento
           , dns_origem
        ))

    # Cria já na origem o registro de itens do pedido (principal + bônus do produto, sem
    # bump — bump é conceito só do checkout web), pra habilitar a tela /pedido/<guid> assim que
    # o produto for de fato entregue por mensagem (o principal só libera na tela depois disso,
    # e o bônus só quando o pedido for confirmado como pago — ver resolver_pedido_por_guid /
    # listar_itens_ebook_do_cliente em web/checkout.py). Envolto em try/except (igual às chamadas
    # equivalentes em web/checkout.py gerar_pix/gerar_cartao) porque isso é só um snapshot
    # informativo — uma falha aqui não pode derrubar a criação do lead, que é um caminho de
    # muito mais tráfego (todo clique de anúncio) e não deveria ficar acoplado a essa feature.
    try:
        plano = get_plano_venda(produto_id)  # WhatsApp: plano padrão
        if not plano:
            # Produto sem plano padrão à venda: o pedido nasce sem itens (Estante vazia). Avisa o admin — uma
            # vez por produto (o notificador não repete a mesma mensagem e tem limite por hora).
            logger.warning(f"[CRIAR-PEDIDO] Produto #{produto_id} sem plano padrão à venda — pedido #{pedido_id} sem itens")
            try:
                from notificacoes import notificador
                notificador.enviar_notificacao(
                    f"⚠️ *Produto sem plano*\n\nO produto {produto_id} não tem plano padrão à venda (ativo e com "
                    f"item principal): os pedidos do WhatsApp ficam sem itens e a Estante vazia. Ajuste em "
                    f"Planos e entregáveis no admin.")
            except Exception as erro_aviso:
                logger.error(f"[CRIAR-PEDIDO] Erro ao avisar o admin do produto #{produto_id}: {erro_aviso}")
        criar_itens_pedido_web(pedido_id, plano, valor_pago)
    except Exception as e:
        logger.error(f"[CRIAR-PEDIDO] Erro ao gravar itens do pedido #{pedido_id}: {e}")
        # Sem itens, a Estante desse pedido fica vazia: além do log, avisa o admin (com limite de envio).
        try:
            from notificacoes import notificador
            notificador.enviar_notificacao(
                f"⚠️ *Pedido sem itens*\n\nPedido #{pedido_id} (produto {produto_id}) ficou sem os itens do plano "
                f"({type(e).__name__}). A Estante dele fica vazia — verifique os planos do produto no admin.")
        except Exception as erro_aviso:
            logger.error(f"[CRIAR-PEDIDO] Erro ao avisar o admin do pedido #{pedido_id}: {erro_aviso}")

    return pedido_id


def atualizar_estado_pedido(pedido_id, novo_estado_id):
    """
    Atualiza o estado de um pedido.

    Args:
        pedido_id: ID do pedido
        novo_estado_id: ID do novo estado

    Returns:
        int: ID do pedido
    """

    query = "UPDATE pedidos SET estado_id = %s WHERE id = %s"
    db.execute_query(query, (novo_estado_id, pedido_id))
    return pedido_id


def atualizar_estado_pedido_se(pedido_id, estado_esperado, novo_estado_id) -> bool:
    """Muda o estado só se o pedido ainda estiver em estado_esperado (UPDATE atômico).
    Evita sobrescrever uma mudança feita por outro fluxo no meio do caminho (ex.: pagamento).
    Retorna True se mudou."""
    with db.get_cursor() as cursor:
        cursor.execute(
            "UPDATE pedidos SET estado_id = %s WHERE id = %s AND estado_id = %s",
            (novo_estado_id, pedido_id, estado_esperado),
        )
        return cursor.rowcount > 0


def tentar_travar_fluxo(pedido_id, estado_atual, estado_travado):
    """Atomicamente move pedido de estado_atual → estado_travado.
    Retorna True se adquiriu o lock, False se já estava travado (0 rows afetadas)."""
    with db.get_cursor() as cursor:
        cursor.execute(
            "UPDATE pedidos SET estado_id = %s WHERE id = %s AND estado_id = %s",
            (estado_travado, pedido_id, estado_atual),
        )
        return cursor.rowcount > 0


def salvar_mensagem_recebida_simples(pedido_id, mensagem_whatsapp):
    """Extrai message_id e texto da payload WhatsApp e salva como mensagem recebida."""
    dados_msg = mensagem_whatsapp['entry'][0]['changes'][0]['value']['messages'][0]
    message_id = dados_msg['id']
    mensagem_txt = dados_msg.get('text', {}).get('body', '') or ''
    salvar_mensagem_pedido(message_id, pedido_id, mensagem_txt, tipo_mensagem='recebida')


def buscar_ultima_mensagem_recebida_por_pedido(pedido_id: int, minutos: int = 10):
    """Retorna o texto da última mensagem recebida neste pedido nos últimos N minutos."""
    query = """
        SELECT mensagem_json
        FROM mensagens_pedidos
        WHERE pedido_id = %s
          AND tipo_mensagem = 'recebida'
          AND data_mensagem >= NOW() - INTERVAL %s MINUTE
        ORDER BY data_mensagem DESC
        LIMIT 1
    """
    row = db.execute_query(query, (pedido_id, minutos), fetch_one=True)
    return row['mensagem_json'] if row else None


def contar_comprovantes_recebidos_recentes(pedido_id: int, minutos: int = 5) -> int:
    """Conta comprovantes (imagens/docs) recebidos neste pedido nos últimos N minutos."""
    query = """
        SELECT COUNT(*) AS total
        FROM mensagens_pedidos
        WHERE pedido_id = %s
          AND tipo_mensagem = 'recebida'
          AND mensagem_json LIKE 'Comprovante recebido:%'
          AND data_mensagem >= NOW() - INTERVAL %s MINUTE
    """
    row = db.execute_query(query, (pedido_id, minutos), fetch_one=True)
    return row['total'] if row else 0


def pedido_dentro_da_janela_24h(pedido_id: int) -> bool:
    """True se há mensagem RECEBIDA do cliente nas últimas 24h (comparação em SQL,
    usando NOW() do próprio MySQL — evita mismatch de timezone app/banco).
    Pedido sem nenhuma mensagem recebida retorna False (não há janela aberta)."""
    query = """
        SELECT COUNT(*) AS total
        FROM mensagens_pedidos
        WHERE pedido_id = %s
          AND tipo_mensagem = 'recebida'
          AND data_mensagem >= NOW() - INTERVAL 24 HOUR
    """
    row = db.execute_query(query, (pedido_id,), fetch_one=True)
    return bool(row and row['total'] > 0)


def buscar_data_ultima_mensagem_recebida_pedido(pedido_id: int):
    """Datetime da última mensagem recebida do cliente neste pedido, ou None
    se ele nunca enviou nada. Usado só para exibição no banner."""
    query = """
        SELECT MAX(data_mensagem) AS ultima
        FROM mensagens_pedidos
        WHERE pedido_id = %s AND tipo_mensagem = 'recebida'
    """
    row = db.execute_query(query, (pedido_id,), fetch_one=True)
    return row['ultima'] if row else None


def contar_total_mensagens_pedido(pedido_id: int) -> int:
    """Retorna o sequencial máximo de mensagens do pedido (equivale ao total acumulado)."""
    query = "SELECT COALESCE(MAX(sequencial_mensagem), 0) AS total FROM mensagens_pedidos WHERE pedido_id = %s"
    row = db.execute_query(query, (pedido_id,), fetch_one=True)
    return row['total'] if row else 0


def salvar_mensagem_pedido(mensagem_id, pedido_id, mensagem_json, tipo_mensagem='recebida'):
    """
    Salva uma mensagem relacionada a um pedido.

    Args:
        mensagem_id: ID da mensagem do WhatsApp
        pedido_id: ID do pedido
        mensagem_json: JSON da mensagem
        tipo_mensagem: Tipo da mensagem (recebida ou enviada)

    Returns:
        str: ID da mensagem
    """
    query_seq = """
        SELECT COALESCE(MAX(sequencial_mensagem), 0) + 1 as proximo_sequencial
        FROM mensagens_pedidos
        WHERE pedido_id = %s
    """
    query_insert = """
        INSERT INTO mensagens_pedidos (message_id, pedido_id, sequencial_mensagem, mensagem_json, tipo_mensagem)
        VALUES (%s, %s, %s, %s, %s)
    """
    for tentativa in range(5):
        result = db.execute_query(query_seq, (pedido_id,), fetch_one=True)
        sequencial = result['proximo_sequencial'] if result else 1
        try:
            db.execute_query(query_insert, (mensagem_id, pedido_id, sequencial, mensagem_json, tipo_mensagem))
            return mensagem_id
        except IntegrityError as e:
            if e.errno == 1062 and 'uk_pedido_sequencial' in str(e) and tentativa < 4:
                logger.warning(f"Colisão de sequencial para pedido {pedido_id} (tentativa {tentativa + 1}), retentar...")
                continue
            raise

def get_pedido(id_pedido):
    """
    Busca um pedido pelo ID.

    Args:
        dict: Pedidos

    Returns:
        dict: Dados do pedido ou None
    """
    query = """
        SELECT *
        FROM pedidos p
        WHERE p.id = %s
    """
    return db.execute_query(query, (id_pedido,), fetch_one=True)

def atualizar_txid_pedido(pedido_id: int, txid: str) -> None:
    """Salva o txid do BB Pay no pedido."""
    db.execute_query(
        "UPDATE pedidos SET txid = %s WHERE id = %s",
        (txid, pedido_id)
    )


def get_pedido_by_txid(txid: str):
    """Busca um pedido pelo txid do BB Pay."""
    return db.execute_query(
        "SELECT * FROM pedidos WHERE txid = %s",
        (txid,), fetch_one=True
    )


def get_ultimo_pedido_by_phone(contact_phone, produto_id, phone_number_id=None):
    if phone_number_id is not None:
        query = """
            SELECT *
            FROM pedidos p
            WHERE p.contact_phone   = %s
            AND   p.produto_id      = %s
            AND   p.phone_number_id = %s
            ORDER BY p.data_pedido DESC
            LIMIT 1
        """
        return db.execute_query(query, (contact_phone, produto_id, phone_number_id), fetch_one=True)

    query = """
        SELECT *
        FROM pedidos p
        WHERE p.contact_phone = %s
        AND   p.produto_id    = %s
        ORDER BY p.data_pedido DESC
        LIMIT 1
    """
    return db.execute_query(query, (contact_phone, produto_id), fetch_one=True)

def get_ultimo_pedido_by_bsuid(bsuid, produto_id, phone_number_id=None):
    if not bsuid:
        return None
    if phone_number_id is not None:
        query = """
            SELECT *
            FROM pedidos p
            WHERE p.bsuid          = %s
            AND   p.produto_id     = %s
            AND   p.phone_number_id = %s
            ORDER BY p.data_pedido DESC
            LIMIT 1
        """
        return db.execute_query(query, (bsuid, produto_id, phone_number_id), fetch_one=True)
    query = """
        SELECT *
        FROM pedidos p
        WHERE p.bsuid      = %s
        AND   p.produto_id = %s
        ORDER BY p.data_pedido DESC
        LIMIT 1
    """
    return db.execute_query(query, (bsuid, produto_id), fetch_one=True)

def get_ultimo_pedido_por_mensagem_sugerida(mensagem_sugerida, produto_id, phone_number_id):
    """
    Busca o último pedido de um contato pelo telefone.
    -- filtra pedidos que estão nos estados Iniciado
    -- filtra pedidos com mensagem sugerida igual nas últimas 1 hora
    Args:
        mensagem_sugerida: Mensagem sugerida do pedido
        produto_id: ID do produto — evita vincular ao produto errado quando a mensagem é idêntica
        phone_number_id: ID do telefone que recebeu a mensagem — garante que o pedido foi direcionado para este telefone

    Returns:
        dict: Dados do pedido ou None
    """
    query = """
        SELECT *
        FROM pedidos p
        WHERE p.mensagem_sugerida = %s
          AND p.produto_id        = %s
          AND p.phone_number_id   = %s
          AND p.data_contato_site >= DATE_SUB(NOW(), INTERVAL 30 MINUTE)
          AND p.estado_id         =  1
        ORDER BY p.data_pedido DESC
        LIMIT 1
    """
    return db.execute_query(query, (mensagem_sugerida, produto_id, phone_number_id), fetch_one=True)

def vincula_pedido_com_contato(id_pedido, contact_phone, contact_name, phone_number_id,
                               bsuid=None, contact_to=None):
    """
    Vincula um pedido existente a um contato.
    Args:
        id_pedido: ID do pedido
        contact_phone: Telefone do contato (pode ser vazio se for usuário com username)
        contact_name: Nome do contato
        phone_number_id: ID do número de telefone
        bsuid: Business-Scoped User ID (quando telefone não está disponível)
        contact_to: Identificador para resposta — telefone ou BSUID
    Returns:
        Pedido atualizado ou None se não conseguiu vincular
    """
    query = """
        UPDATE pedidos
        SET contact_phone   = %s,
            contact_name    = %s,
            phone_number_id = %s,
            bsuid           = %s,
            contact_to      = %s,
            estado_id       = 1,
            data_pedido     = CURRENT_TIMESTAMP
        WHERE id = %s and estado_id = 1 -- só vincula se estiver no estado Iniciado
    """
    rows_affected = db.execute_query(query, (contact_phone or None, contact_name, phone_number_id,
                                              bsuid or None, contact_to or None, id_pedido),
                                     return_rowcount=True)
    if not rows_affected:
        return None
    return get_pedido(id_pedido)

#atualizar pedido com caminho do comprovante
def atualizar_pedido_com_comprovante(pedido_id, path_comprovante):
    """
    Atualiza um pedido com o caminho do comprovante.

    Args:
        pedido_id: ID do pedido
        path_comprovante: Caminho do comprovante

    Returns:
        int: ID do pedido
    """
    query = "UPDATE pedidos SET path_comprovante = %s WHERE id = %s"
    db.execute_query(query, (path_comprovante, pedido_id))
    return pedido_id

def _sincronizar_valor_principal_pedido_itens(pedido_id: int, valor_pago: float) -> None:
    """Atualiza pedido_itens.valor do item 'principal' pro valor efetivamente pago, quando um
    pedido do WhatsApp é confirmado como pago. Sem isso, o valor ficaria congelado no 0.00
    gravado em criar_pedido() (na criação do lead, antes de qualquer pagamento) pra sempre —
    subestimando qualquer relatório futuro que somar pedido_itens.valor. Não-op se o pedido não
    tiver item 'principal' (produto ainda não migrado pro catálogo de e-books). Só o primeiro
    principal leva o valor (ver criar_itens_pedido_web: num plano com vários, os outros ficam 0)."""
    db.execute_query(
        "UPDATE pedido_itens SET valor = %s WHERE pedido_id = %s AND tipo = 'principal' ORDER BY id LIMIT 1",
        (valor_pago, pedido_id)
    )


# atualizar pedido com o valor pago e estado de pago
def atualizar_pedido_com_pagamento(pedido_id, valor_pago, nome_banco, nome_pagador, data_pagamento):
    """
    Atualiza um pedido com o valor pago e estado de pago.

    Args:
        pedido_id: ID do pedido
        valor_pago: Valor pago
        nome_banco: Nome do banco pagador
        nome_pagador: Nome do pagador
        data_pagamento: Data do pagamento

    Returns:
        int: ID do pedido
    """
    query = "UPDATE pedidos SET valor_pago = %s, nome_banco = %s, nome_pagador = %s, data_pagamento = %s, estado_id = 0 WHERE id = %s"
    db.execute_query(query, (valor_pago, nome_banco, nome_pagador, data_pagamento, pedido_id))
    _sincronizar_valor_principal_pedido_itens(pedido_id, valor_pago)
    return pedido_id

def atualizar_pedido_com_interesse_produto(pedido_id, interesse_produto):
    """
    Atualiza um pedido com o interesse do produto.

    Args:
        pedido_id: ID do pedido
        interesse_produto: Interesse do produto (True/False)

    Returns:
        int: ID do pedido
    """
    query = "UPDATE pedidos SET interesse_produto = %s WHERE id = %s"
    db.execute_query(query, (interesse_produto, pedido_id))
    return pedido_id

def atualizar_identidade_pedido(pedido_id: int, contact_name: str, email: str,
                                contact_phone: str = '', phone_number_id: str = '') -> None:
    """Regrava nome, e-mail e WhatsApp de um pedido web que já passou de 1003/1004 (nova
    tentativa de cartão, 1006/1007), onde `finalizar_pedido_web` não atualiza nada. WhatsApp vazio
    na nova tentativa mantém o da tentativa anterior."""
    if contact_phone:
        db.execute_query(
            """UPDATE pedidos
               SET contact_name = %s, email = %s, contact_phone = %s, contact_to = %s, phone_number_id = %s
               WHERE id = %s""",
            (contact_name, email, contact_phone, contact_phone, phone_number_id or '', pedido_id),
        )
    else:
        db.execute_query(
            "UPDATE pedidos SET contact_name = %s, email = %s WHERE id = %s",
            (contact_name, email, pedido_id),
        )

def atualizar_pedido_com_data_followup(pedido_id):
    """
    Atualiza um pedido com a data do followup.

    Args:
        pedido_id: ID do pedido

    Returns:
        int: ID do pedido
    """
    query = "UPDATE pedidos SET data_followup = CURRENT_TIMESTAMP WHERE id = %s"
    db.execute_query(query, (pedido_id,))
    return pedido_id

def bloquear_followup_pedido(pedido_id: int) -> None:
    """Marca todas as datas de followup com o timestamp atual, impedindo que o beat scheduler
    envie qualquer followup para este pedido (o scheduler só processa pedidos com essas colunas NULL)."""
    db.execute_query(
        """UPDATE pedidos
           SET data_followup          = CURRENT_TIMESTAMP,
               data_followup_interesse_1 = CURRENT_TIMESTAMP,
               data_followup_interesse_2 = CURRENT_TIMESTAMP
           WHERE id = %s""",
        (pedido_id,),
    )


def atualizar_pedido_com_data_envio_pedido(pedido_id):
    """
    Atualiza um pedido com a data do envio do pedido.

    Args:
        pedido_id: ID do pedido

    Returns:
        int: ID do pedido
    """
    query = "UPDATE pedidos SET data_envio_pedido = CURRENT_TIMESTAMP WHERE id = %s"
    db.execute_query(query, (pedido_id,))
    return pedido_id

# O WhatsApp só permite mensagem livre até 24h depois da última mensagem do cliente (fora disso a Meta
# recusa e, no gateway, a mensagem sai e arrisca ban). Os followups usam uma data do lado do cliente
# como aproximação (nunca posterior à última mensagem dele) com folga de 2h. No fluxo normal eles saem
# bem antes disso; o limite só pega pedido que ficou parado, ex.: atrás de um chip fora do ar por dias.
JANELA_FOLLOWUP_HORAS = 22


def buscar_pedidos_followup( horas_sem_atualizacao: int) -> list:
    query = """
        SELECT *
        FROM pedidos
        WHERE estado_id = 3 -- estado 'produto enviado, aguardando pagamento'
        AND data_envio_pedido < NOW() - INTERVAL %s HOUR
        AND data_envio_pedido >= NOW() - INTERVAL %s HOUR -- enviado logo após o "sim" do cliente
        AND contact_to IS NOT NULL
        AND interesse_produto = 1
    """
    return db.execute_query(query, (horas_sem_atualizacao, JANELA_FOLLOWUP_HORAS), fetch_all=True)

def buscar_pedidos_followup_pagamento_web(minutos_sem_atualizacao: int = 60) -> list:
    """Pedidos web com PIX gerado e não pago, elegíveis ao e-mail de cobrança.

    A cliente que não consegue pagar tenta de novo, e cada tentativa no checkout vira um pedido
    novo. Sem as três travas abaixo, os pedidos abandonados de quem acabou pagando recebiam
    "ainda está te esperando", e quem tentou 5 vezes recebia 4 cobranças. A análise da caixa de
    e-mail (set/2026) mostrou 15 de 94 clientes cobrados depois de já terem pago. As travas
    comparam sempre o mesmo e-mail e o mesmo produto (collation unicode_ci: sem diferença de
    maiúsculas; usa idx_pedidos_email_estado)."""
    query = """
        SELECT p.*
        FROM pedidos p
        WHERE p.estado_id = 1002 -- estado 'Aguardando pagamento BB Pay'
        AND p.email IS NOT NULL AND p.email != ''
        AND p.data_followup_pagamento_web IS NULL
        AND p.data_ultima_atualizacao <= NOW() - INTERVAL %s MINUTE
        AND (p.expiracao_solicitacao_bb IS NULL OR p.expiracao_solicitacao_bb > NOW())
        -- Já pagou esse produto por outro pedido (site ou WhatsApp): não cobra
        AND NOT EXISTS (
            SELECT 1 FROM pedidos pg
            WHERE pg.email = p.email AND pg.produto_id = p.produto_id AND pg.estado_id IN (0, 1000))
        -- Pedido de música: quem lembra são os lembretes da própria Música (etapa checkout, musica.lembretes)
        AND NOT EXISTS (SELECT 1 FROM musica_pedidos mp WHERE mp.pedido_id = p.id)
        -- Uma cobrança por cliente e produto a cada 7 dias, mesmo com várias tentativas
        AND NOT EXISTS (
            SELECT 1 FROM pedidos pf
            WHERE pf.email = p.email AND pf.produto_id = p.produto_id AND pf.id <> p.id
              AND pf.data_followup_pagamento_web >= NOW() - INTERVAL 7 DAY)
        -- Entre as tentativas abertas, só a mais recente (é a que tem o QR válido por mais tempo)
        AND NOT EXISTS (
            SELECT 1 FROM pedidos pn
            WHERE pn.email = p.email AND pn.produto_id = p.produto_id
              AND pn.estado_id = 1002 AND pn.id > p.id)
        -- Checkout da contribuição (veio da Estante de uma entrega do braço estante, mesmo produto) cuja entrega TEM
        -- e-mail: quem cobra são os lembretes da própria contribuição (fluxo_contribuicao_email), senão ela recebe
        -- dois e-mails de cobrança. Entrega sem e-mail (o e-mail é opcional desde 14/11/2026) não tem lembrete:
        -- o Pix gerado e não pago é cobrado aqui, no e-mail digitado no checkout.
        -- Cross-sell de outro produto e lead do braço wpp continuam no follow-up normal.
        AND NOT EXISTS (
            SELECT 1 FROM pedidos_vinculados pv
            JOIN contribuicao_pedidos cp ON cp.pedido_id = pv.pedido_id_origem
            JOIN pedidos po ON po.id = pv.pedido_id_origem
            WHERE pv.pedido_id_adquirido = p.id AND cp.braco = 'estante' AND cp.produto_id = p.produto_id
              AND COALESCE(po.email, '') <> '')
    """
    return db.execute_query(query, (minutos_sem_atualizacao,), fetch_all=True)

def marcar_followup_pagamento_web_enviado(pedido_id: int) -> None:
    db.execute_query(
        "UPDATE pedidos SET data_followup_pagamento_web = CURRENT_TIMESTAMP WHERE id = %s",
        (pedido_id,)
    )

def buscar_pedidos_followup_interesse_1() -> list:
    query = """
        SELECT *
        FROM pedidos
        WHERE estado_id = 2
          AND data_followup_interesse_1 IS NULL
          AND data_ultima_atualizacao <= NOW() - INTERVAL 15 MINUTE
          AND data_pedido >= NOW() - INTERVAL %s HOUR -- 1ª mensagem do cliente (ver JANELA_FOLLOWUP_HORAS)
          AND contact_to IS NOT NULL
    """
    return db.execute_query(query, (JANELA_FOLLOWUP_HORAS,), fetch_all=True)

def buscar_pedidos_followup_interesse_2() -> list:
    query = """
        SELECT *
        FROM pedidos
        WHERE estado_id = 2
          AND data_followup_interesse_1 IS NOT NULL
          AND data_followup_interesse_2 IS NULL
          AND data_followup_interesse_1 <= NOW() - INTERVAL 90 MINUTE
          AND data_pedido >= NOW() - INTERVAL %s HOUR -- 1ª mensagem do cliente (ver JANELA_FOLLOWUP_HORAS)
          AND contact_to IS NOT NULL
    """
    return db.execute_query(query, (JANELA_FOLLOWUP_HORAS,), fetch_all=True)

def marcar_followup_interesse_1(pedido_id):
    query = "UPDATE pedidos SET data_followup_interesse_1 = NOW() WHERE id = %s"
    db.execute_query(query, (pedido_id,))

def marcar_followup_interesse_2(pedido_id):
    query = "UPDATE pedidos SET data_followup_interesse_2 = NOW() WHERE id = %s"
    db.execute_query(query, (pedido_id,))

def buscar_pedidos_aguardando_bb_pay() -> list:
    """
    Retorna pedidos em estado 1002 (Aguardando BB Pay) com solicitação ainda não expirada.
    A expiração é definida como NOW() + 24h em gerar_pix(), portanto a varredura
    nunca acumula pedidos antigos não pagos.
    """
    query = """
        SELECT id, numero_solicitacao_bb
        FROM pedidos
        WHERE estado_id = 1002
          AND numero_solicitacao_bb IS NOT NULL
          AND expiracao_solicitacao_bb > NOW()
    """
    return db.execute_query(query, fetch_all=True)

def buscar_historico_conversa(pedido_id: int, limite: int = 10) -> list:
    """Busca as últimas mensagens do pedido formatadas para a OpenAI."""
    query = """
        SELECT tipo_mensagem, mensagem_json
        FROM mensagens_pedidos
        WHERE pedido_id = %s
        ORDER BY sequencial_mensagem DESC
        LIMIT %s
    """
    mensagens = db.execute_query(query, (pedido_id, limite), fetch_all=True)

    # Proteção defensiva
    if not mensagens:
        return []

    # Reverte para ordem cronológica
    mensagens = list(reversed(mensagens))

    return [
        {
            "role": "assistant" if msg['tipo_mensagem'] == 'enviada' else "user",
            "content": msg['mensagem_json']
        }
        for msg in mensagens
    ]

def busca_vendas_pendentes_google()-> list:
    """
    Busca vendas que converteram e possuem GCLID, mas ainda não foram enviadas para o Google Ads.
    Retorna também as configurações do Google Sheets do produto (para exportação offline).
    """
    query = """
        SELECT p.*,
               pr.id AS produto_id,
               pr.google_sheets_spreadsheet_id,
               pr.google_sheets_sheet_name,
               pr.google_ads_conversion_name
        FROM pedidos p
        JOIN produtos pr ON pr.id = p.produto_id
        WHERE p.gclid IS NOT NULL
          AND p.gclid != ''
          AND p.estado_id IN (0, 1000) -- Pago via WhatsApp (0) ou Pago via web (1000)
          AND p.data_envio_google_ads IS NULL
          AND pr.google_sheets_spreadsheet_id IS NOT NULL
        ORDER BY p.data_pagamento ASC
    """
    vendas = db.execute_query(query, fetch_all=True)
    #proteção defensiva caso o banco retorne None
    if vendas is None:
        return []

    return vendas

def marcar_venda_como_enviada_ao_google_ads(pedido_id):
    """
    Atualiza o pedido para marcar que a venda foi enviada ao Google Ads.
    """
    query = "UPDATE pedidos SET data_envio_google_ads = CURRENT_TIMESTAMP WHERE id = %s"
    db.execute_query(query, (pedido_id,))
    return pedido_id

def busca_vendas_pendentes_google_por_dns() -> list:
    """
    Busca vendas com GCLID pendentes de envio usando a tabela google_ads_planilha_dns
    (mapeamento produto × DNS de origem). Pedidos sem dns_origem ou sem mapeamento
    cadastrado na nova tabela são ignorados silenciosamente.
    """
    query = """
        SELECT p.*,
               g.produto_id,
               g.google_sheets_spreadsheet_id,
               g.google_sheets_sheet_name,
               g.google_ads_conversion_name,
               g.google_sa_env_var
        FROM pedidos p
        JOIN google_ads_planilha_dns g
          ON g.produto_id = p.produto_id
         AND g.dns        = p.dns_origem
         AND g.ativo      = TRUE
        WHERE (
                (p.gclid  IS NOT NULL AND p.gclid  != '')
             OR (p.wbraid IS NOT NULL AND p.wbraid != '')
             OR (p.gbraid IS NOT NULL AND p.gbraid != '')
              )
          AND p.estado_id IN (0, 1000)
          AND p.data_envio_google_ads IS NULL
        ORDER BY p.data_pagamento ASC
    """
    result = db.execute_query(query, fetch_all=True)
    return result if result else []


# ── google_ads_planilha_dns ───────────────────────────────────────────────────

def listar_planilhas_dns_produto(produto_id) -> list:
    result = db.execute_query(
        "SELECT * FROM google_ads_planilha_dns WHERE produto_id = %s ORDER BY dns",
        (produto_id,), fetch_all=True)
    return result or []

def adicionar_planilha_dns(produto_id, dns, spreadsheet_id, sheet_name, conversion_name, sa_env_var):
    db.execute_query(
        """INSERT INTO google_ads_planilha_dns
               (produto_id, dns, google_sheets_spreadsheet_id, google_sheets_sheet_name,
                google_ads_conversion_name, google_sa_env_var)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (produto_id, dns, spreadsheet_id, sheet_name, conversion_name, sa_env_var))

def atualizar_planilha_dns(planilha_id, dns, spreadsheet_id, sheet_name, conversion_name, sa_env_var, ativo):
    db.execute_query(
        """UPDATE google_ads_planilha_dns
           SET dns=%s, google_sheets_spreadsheet_id=%s, google_sheets_sheet_name=%s,
               google_ads_conversion_name=%s, google_sa_env_var=%s, ativo=%s
           WHERE id=%s""",
        (dns, spreadsheet_id, sheet_name, conversion_name, sa_env_var, ativo, planilha_id))

def remover_planilha_dns(planilha_id):
    db.execute_query(
        "DELETE FROM google_ads_planilha_dns WHERE id = %s", (planilha_id,))


# ── Conversões Meta ───────────────────────────────────────────────────────────

def busca_vendas_pendentes_meta() -> list:
    """Vendas de campanha da Meta ainda não aceitas, com o dataset e o token da campanha (vazios até a rotina de
    investimento descobri-los). A Meta rejeita a requisição inteira se houver evento com mais de 7 dias: daí o limite de 6."""
    query = """
        SELECT p.*, c.meta_dataset_id, c.meta_token_env_var
        FROM pedidos p
        JOIN campanhas c
          ON c.produto_id = p.produto_id
         AND c.campaignid = p.campaignid
         AND c.plataforma = 'meta'
        WHERE p.estado_id IN (0, 1000)
          AND COALESCE(p.gclid, '')  = ''
          AND COALESCE(p.wbraid, '') = ''
          AND COALESCE(p.gbraid, '') = ''
          AND p.data_envio_meta IS NULL
          AND p.data_pagamento >= NOW() - INTERVAL 6 DAY
        ORDER BY p.data_pagamento ASC
    """
    return db.execute_query(query, fetch_all=True) or []

def marcar_venda_como_enviada_a_meta(pedido_id):
    db.execute_query("UPDATE pedidos SET data_envio_meta = CURRENT_TIMESTAMP WHERE id = %s", (pedido_id,))

def criar_campanha_meta(produto_id, campaignid, venda_web):
    """Primeiro clique de anúncio: o ID fica no lugar do nome. Campanha que já existe não muda (o admin pode ter
    ajustado)."""
    db.execute_query(
        """INSERT IGNORE INTO campanhas (produto_id, campaignid, nome, venda_web, plataforma)
           VALUES (%s, %s, %s, %s, 'meta')""",
        (produto_id, campaignid, campaignid, venda_web))

def plataforma_campanha(produto_id, campaignid) -> str | None:
    row = db.execute_query(
        "SELECT plataforma FROM campanhas WHERE produto_id = %s AND campaignid = %s",
        (produto_id, campaignid), fetch_one=True)
    return row['plataforma'] if row else None

def atualizar_nome_automatico_campanha(produto_id, campaignid, nome):
    """Troca só o nome automático (igual ao ID). Nome dado no admin fica."""
    db.execute_query(
        "UPDATE campanhas SET nome = %s WHERE produto_id = %s AND campaignid = %s AND nome = campaignid",
        (nome[:255], produto_id, campaignid))

def gravar_clique_pedido(pedido_id, ip=None, navegador=None, fbc=None):
    """IP e navegador ao finalizar o pedido ou criar o lead; no lead, também o fbc. Pedido pago nunca muda."""
    db.execute_query(
        """UPDATE pedidos SET client_ip = %s, client_user_agent = %s, fbc = COALESCE(%s, fbc)
           WHERE id = %s AND estado_id NOT IN (0, 1000)""",
        ((ip or '')[:45] or None, (navegador or '')[:512] or None, fbc, pedido_id))

def atualizar_destino_campanha_meta(campaignid, conta_id, dataset_id, token_env_var):
    """A conta, o dataset e o token da campanha, descobertos pelo token. Campanha marcada como Google não muda."""
    db.execute_query(
        """UPDATE campanhas SET meta_conta_id = %s, meta_dataset_id = %s, meta_token_env_var = %s
           WHERE campaignid = %s AND plataforma = 'meta'""",
        (conta_id, dataset_id, token_env_var, campaignid))


# ── orcamento_campanha (sheets) ───────────────────────────────────────────────

def buscar_produto_id_por_campaignid(campaignid) -> int | None:
    row = db.execute_query(
        "SELECT produto_id FROM campanhas WHERE campaignid = %s LIMIT 1",
        (campaignid,), fetch_one=True)
    return row['produto_id'] if row else None

def upsert_orcamento_campanha(produto_id, campaignid, data, valor_investido, cliques, impressoes):
    db.execute_query(
        """INSERT INTO orcamento_campanha
               (produto_id, campaignid, data, valor_investido, cliques, impressoes)
           VALUES (%s, %s, %s, %s, %s, %s)
           ON DUPLICATE KEY UPDATE
               valor_investido = VALUES(valor_investido),
               cliques         = VALUES(cliques),
               impressoes      = VALUES(impressoes)""",
        (produto_id, campaignid, data, valor_investido, cliques, impressoes))


# ── telefones_produto ─────────────────────────────────────────────────────────

def get_produto_by_phone_number_id(phone_number_id):
    """
    Busca o produto associado a um phone_number_id do WhatsApp Business.
    Usado como fallback quando campaignid/gclid não chegam.

    Args:
        phone_number_id: Número WhatsApp do vendedor (phone_number_id da API)

    Returns:
        dict: Dados do produto ou None
    """
    query = """
        SELECT p.*
        FROM produtos p
        INNER JOIN telefones_produto tp ON tp.produto_id = p.id
        WHERE tp.api_phone_number_id = %s AND p.ativo = TRUE
        LIMIT 1
    """
    return db.execute_query(query, (phone_number_id,), fetch_one=True)


def listar_telefones_produto(produto_id):
    """
    Lista todos os telefones associados a um produto.

    Args:
        produto_id: ID do produto

    Returns:
        list: Lista de dicts com id, telefone, api_phone_number_id, token_env_key, created_at
    """
    query = """
        SELECT id, telefone, api_phone_number_id, token_env_key, provedor, created_at, contador_uso,
               quality_rating, status_api, name_status_api, qualidade_atualizada_em, qualidade_erro, responde_mensagens
        FROM telefones_produto
        WHERE produto_id = %s
        ORDER BY created_at ASC
    """
    return db.execute_query(query, (produto_id,), fetch_all=True) or []


def atualizar_telefone_produto(telefone_id, produto_id, telefone, api_phone_number_id, token_env_key, contador_uso=0,
                               provedor='meta', responde_mensagens=1):
    """responde_mensagens = 0: número só de avisos (ex.: Música) — fora do rodízio de venda e do webhook de venda."""
    query = """
        UPDATE telefones_produto
        SET telefone = %s, api_phone_number_id = %s, token_env_key = %s, contador_uso = %s, provedor = %s,
            responde_mensagens = %s
        WHERE id = %s AND produto_id = %s
    """
    db.execute_query(query, (telefone, api_phone_number_id or None, token_env_key or 'WHATSAPP_ACCESS_TOKEN', contador_uso,
                             _normalizar_provedor(provedor), 1 if responde_mensagens else 0, telefone_id, produto_id))
    _CACHE_SO_AVISOS['quando'] = 0.0   # neste processo; nos workers (webhook) a mudança vale em até 60 s
    _whatsapp_provedor_cache.clear()


def selecionar_telefone_produto(produto_id):
    """
    Seleciona o telefone do produto com menor contador_uso e o incrementa.
    Garante distribuição round-robin a partir do momento de implantação,
    ignorando o histórico de pedidos anteriores.

    Returns:
        dict com id, telefone, api_phone_number_id, token_env_key, provedor ou None se não houver telefones
    """
    with db.get_cursor() as cursor:
        cursor.execute("""
            SELECT id, telefone, api_phone_number_id, token_env_key, provedor
            FROM telefones_produto
            WHERE produto_id = %s
              -- chip do gateway sem pareamento (status_api NULL) ou caído não recebe lead novo: o cliente
              -- abriria o wa.me de um número que não responde. Números da Meta seguem como sempre.
              AND (provedor = 'meta' OR status_api = 'CONNECTED')
              AND responde_mensagens = 1   -- número só de avisos (ex.: Música) não recebe lead
            ORDER BY contador_uso ASC, created_at ASC
            LIMIT 1
        """, (produto_id,))
        telefone = cursor.fetchone()
        if telefone:
            cursor.execute("""
                UPDATE telefones_produto SET contador_uso = contador_uso + 1
                WHERE id = %s
            """, (telefone['id'],))
    return telefone


def adicionar_telefone_produto(telefone, produto_id, api_phone_number_id=None, token_env_key='WHATSAPP_ACCESS_TOKEN', provedor='meta'):
    """
    Adiciona um mapeamento telefone → produto.

    Args:
        telefone: display phone do WhatsApp (ex: 5561982155687), usado para lookup de produto
        produto_id: ID do produto
        api_phone_number_id: ID da API Meta (ex: 492584860944948), usado para enviar mensagens
        token_env_key: nome da variável de ambiente com o token desta conta (ex: 'WHATSAPP_ACCESS_TOKEN_2')
        provedor: 'meta' (Graph API oficial) ou 'wpp_web' (gateway WhatsApp Web)

    Returns:
        int: ID do registro criado
    """
    query = "INSERT INTO telefones_produto (telefone, produto_id, api_phone_number_id, token_env_key, provedor) VALUES (%s, %s, %s, %s, %s)"
    return db.execute_query(query, (telefone, produto_id, api_phone_number_id, token_env_key, _normalizar_provedor(provedor)))


def remover_telefone_produto(telefone_id, produto_id):
    query = "DELETE FROM telefones_produto WHERE id = %s AND produto_id = %s"
    db.execute_query(query, (telefone_id, produto_id))
    _whatsapp_provedor_cache.clear()


def listar_telefones_com_token(produto_id=None):
    """
    Números com api_phone_number_id preenchido, para a task de checagem de qualidade horária.

    Args:
        produto_id: se informado, restringe a um produto. Se None, lista de todos.

    Returns:
        list: dicts com id, produto_id, telefone, api_phone_number_id, token_env_key
    """
    query = """
        SELECT id, produto_id, telefone, api_phone_number_id, token_env_key, provedor,
               quality_rating, status_api, waba_id
        FROM telefones_produto
        WHERE api_phone_number_id IS NOT NULL AND api_phone_number_id != ''
    """
    params = ()
    if produto_id is not None:
        query += " AND produto_id = %s"
        params = (produto_id,)
    return db.execute_query(query, params, fetch_all=True) or []


_QUALITY_RATINGS_VALIDOS = {'GREEN', 'YELLOW', 'RED'}


def normalizar_quality_rating(quality_rating):
    """Mapeia qualquer valor fora de GREEN/YELLOW/RED (None, 'NA', valor futuro inesperado
    da API) para 'UNKNOWN'. A coluna é um ENUM restrito a essas 4 opções, mas a Graph API
    documenta outros valores possíveis (ex: 'NA' para número sem rating calculado ainda),
    que sem essa normalização fariam o UPDATE falhar e o número ficar preso mostrando erro
    de checagem."""
    return quality_rating if quality_rating in _QUALITY_RATINGS_VALIDOS else 'UNKNOWN'


def atualizar_qualidade_telefone(telefone_id, quality_rating, status_api=None, name_status_api=None, waba_id=None):
    """Grava o resultado bem-sucedido de uma checagem de qualidade. Limpa qualidade_erro.
    waba_id usa COALESCE pra não apagar um valor já conhecido caso a resposta não traga
    health_status por algum motivo pontual."""
    quality_rating = normalizar_quality_rating(quality_rating)
    db.execute_query(
        """UPDATE telefones_produto
           SET quality_rating = %s, status_api = %s, name_status_api = %s,
               waba_id = COALESCE(%s, waba_id),
               qualidade_atualizada_em = NOW(), qualidade_erro = NULL
           WHERE id = %s""",
        (quality_rating, status_api, name_status_api, waba_id, telefone_id)
    )


def upsert_custo_whatsapp_dia(data, telefone, pricing_category, produto_id, waba_id, moeda,
                              custo, msgs_cobradas, msgs_gratis, fonte):
    """Grava o custo do dia de um número/categoria (tabela whatsapp_custo_diario). Cada coleta traz o
    total acumulado do dia e substitui o anterior. produto_id NÃO entra no UPDATE: fica o dono do
    número na 1ª coleta do dia, para a troca de produto não contar o mesmo dia duas vezes."""
    db.execute_query(
        """INSERT INTO whatsapp_custo_diario
               (data, telefone, pricing_category, produto_id, waba_id, moeda,
                custo, msgs_cobradas, msgs_gratis, fonte)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON DUPLICATE KEY UPDATE
               waba_id       = VALUES(waba_id),
               moeda         = VALUES(moeda),
               custo         = VALUES(custo),
               msgs_cobradas = VALUES(msgs_cobradas),
               msgs_gratis   = VALUES(msgs_gratis),
               fonte         = VALUES(fonte)""",
        (data, telefone, pricing_category, produto_id, waba_id, moeda,
         custo, msgs_cobradas, msgs_gratis, fonte)
    )


def somar_custo_whatsapp_por_produto(data_ini, data_fim, produto_id=None):
    """Custo do WhatsApp (Meta) no período, separado por moeda, para as telas de ROI.

    Returns:
        {produto_id: {'usd': float, 'brl': float, 'msgs_cobradas': int}}
    """
    query = """
        SELECT produto_id,
               SUM(CASE WHEN moeda = 'USD' THEN custo ELSE 0 END) AS usd,
               SUM(CASE WHEN moeda = 'BRL' THEN custo ELSE 0 END) AS brl,
               SUM(msgs_cobradas) AS msgs_cobradas
        FROM whatsapp_custo_diario
        WHERE data BETWEEN %s AND %s
    """
    params = [data_ini, data_fim]
    if produto_id is not None:
        query += " AND produto_id = %s"
        params.append(produto_id)
    query += " GROUP BY produto_id"
    rows = db.execute_query(query, tuple(params), fetch_all=True) or []
    return {r['produto_id']: {'usd': float(r['usd'] or 0), 'brl': float(r['brl'] or 0),
                              'msgs_cobradas': int(r['msgs_cobradas'] or 0)} for r in rows}


_SQL_CUSTO_WPP_COLUNAS = """
    SUM(CASE WHEN c.moeda = 'USD' THEN c.custo ELSE 0 END) AS usd,
    SUM(CASE WHEN c.moeda = 'BRL' THEN c.custo ELSE 0 END) AS brl,
    SUM(c.msgs_cobradas) AS msgs_cobradas,
    SUM(c.msgs_gratis)   AS msgs_gratis
"""


def custo_whatsapp_por_dia(produto_id, data_ini, data_fim):
    """Custo do WhatsApp (Meta) do produto, um registro por dia. 'fechado' = todas as linhas do dia
    já passaram pela releitura do D-1 (fonte='fechamento'); senão o dia ainda é parcial."""
    return db.execute_query(
        f"""SELECT c.data, {_SQL_CUSTO_WPP_COLUNAS},
                   MIN(c.fonte = 'fechamento') AS fechado
            FROM whatsapp_custo_diario c
            WHERE c.produto_id = %s AND c.data BETWEEN %s AND %s
            GROUP BY c.data
            ORDER BY c.data DESC""",
        (produto_id, data_ini, data_fim), fetch_all=True
    ) or []


def custo_whatsapp_por_numero(produto_id, data_ini, data_fim):
    """Custo do WhatsApp (Meta) do produto por número e categoria no período, com o status atual do número."""
    return db.execute_query(
        f"""SELECT c.telefone, c.pricing_category, {_SQL_CUSTO_WPP_COLUNAS},
                   MAX(tp.status_api) AS status_api
            FROM whatsapp_custo_diario c
            LEFT JOIN telefones_produto tp ON tp.telefone = c.telefone
            WHERE c.produto_id = %s AND c.data BETWEEN %s AND %s
            GROUP BY c.telefone, c.pricing_category
            ORDER BY usd + brl DESC""",
        (produto_id, data_ini, data_fim), fetch_all=True
    ) or []


def atualizar_status_api_numero(api_phone_number_id, status_api):
    """Grava só o status_api do número (ex.: após parear o chip do gateway, ou quando o gateway confirma
    que o chip voltou), sem esperar a checagem horária — que é o único outro lugar que o atualiza."""
    db.execute_query(
        "UPDATE telefones_produto SET status_api = %s WHERE api_phone_number_id = %s",
        (status_api, api_phone_number_id)
    )


def registrar_erro_qualidade_telefone(telefone_id, erro_msg):
    """Grava falha da checagem (token inválido, número deletado, etc.) sem sobrescrever
    o último quality_rating conhecido — só marca que a checagem falhou."""
    db.execute_query(
        "UPDATE telefones_produto SET qualidade_erro = %s, qualidade_atualizada_em = NOW() WHERE id = %s",
        (erro_msg[:255], telefone_id)
    )


def contar_telefones_por_qualidade(produto_id):
    """Retorna dict {'RED': n, 'YELLOW': n, 'GREEN': n, 'UNKNOWN': n} para o produto — usado no badge do menu."""
    rows = db.execute_query(
        """SELECT quality_rating, COUNT(*) AS total
           FROM telefones_produto
           WHERE produto_id = %s AND api_phone_number_id IS NOT NULL AND api_phone_number_id != ''
           GROUP BY quality_rating""",
        (produto_id,), fetch_all=True
    ) or []
    contagem = {'RED': 0, 'YELLOW': 0, 'GREEN': 0, 'UNKNOWN': 0}
    for r in rows:
        contagem[r['quality_rating']] = r['total']
    return contagem


def get_telefone_produto_by_phone_number_id(api_phone_number_id):
    """Busca o registro de telefones_produto (id, produto_id, telefone) por api_phone_number_id.
    Usado para associar eventos de webhook de nível-número (qualidade, nome) ao telefone cadastrado."""
    return db.execute_query(
        "SELECT id, produto_id, telefone FROM telefones_produto WHERE api_phone_number_id = %s LIMIT 1",
        (api_phone_number_id,), fetch_one=True
    )


# ── notificacoes_telefone ─────────────────────────────────────────────────────

def criar_notificacao_telefone(telefone_id, produto_id, tipo_evento, mensagem, payload_raw=None):
    """Persiste um evento de webhook de nível-número (quality_update, name_update)."""
    import json as _json
    query = """
        INSERT INTO notificacoes_telefone (telefone_id, produto_id, tipo_evento, mensagem, payload_raw)
        VALUES (%s, %s, %s, %s, %s)
    """
    return db.execute_query(
        query,
        (telefone_id, produto_id, tipo_evento, mensagem,
         _json.dumps(payload_raw, ensure_ascii=False) if payload_raw is not None else None)
    )


def listar_notificacoes_telefone(telefone_id, limit=100):
    """Lista notificações de um número, mais recentes primeiro."""
    return db.execute_query(
        """SELECT id, telefone_id, tipo_evento, mensagem, created_at
           FROM notificacoes_telefone
           WHERE telefone_id = %s
           ORDER BY created_at DESC
           LIMIT %s""",
        (telefone_id, limit), fetch_all=True
    ) or []


def contar_notificacoes_telefone_recentes(produto_id, horas=24):
    """Retorna {telefone_id: total} de notificações nas últimas N horas, por telefone do produto.
    Usado para decidir o badge amarelo no botão 'Consultar histórico' de cada linha da listagem."""
    rows = db.execute_query(
        """SELECT telefone_id, COUNT(*) AS total
           FROM notificacoes_telefone
           WHERE produto_id = %s AND created_at >= NOW() - INTERVAL %s HOUR
           GROUP BY telefone_id""",
        (produto_id, horas), fetch_all=True
    ) or []
    return {r['telefone_id']: r['total'] for r in rows}


# ── notificacoes_conta_whatsapp (captura crua, sem UI nesta fase) ─────────────

def criar_notificacao_conta_whatsapp(tipo_evento, waba_id=None, business_id=None, payload_raw=None, mensagem=None):
    """Persiste evento de nível WABA/Business Manager (account_update, account_review_update,
    account_alerts, business_capability_update) — ex: aviso de spam/revisão de conta."""
    import json as _json
    return db.execute_query(
        """INSERT INTO notificacoes_conta_whatsapp (tipo_evento, waba_id, business_id, payload_raw, mensagem)
           VALUES (%s, %s, %s, %s, %s)""",
        (tipo_evento, waba_id, business_id, _json.dumps(payload_raw, ensure_ascii=False), mensagem)
    )


def listar_notificacoes_conta_whatsapp(waba_id=None, limit=200):
    """Lista eventos de nível WABA/Business Manager, mais recentes primeiro. Sem filtro
    por produto — usar listar_notificacoes_conta_whatsapp_produto pra isso."""
    query = "SELECT id, tipo_evento, mensagem, waba_id, business_id, payload_raw, created_at FROM notificacoes_conta_whatsapp"
    params = ()
    if waba_id is not None:
        query += " WHERE waba_id = %s"
        params = (waba_id,)
    query += " ORDER BY created_at DESC LIMIT %s"
    params = params + (limit,)
    return db.execute_query(query, params, fetch_all=True) or []


def listar_notificacoes_conta_whatsapp_produto(produto_id, limit=200):
    """Notificações de nível WABA/BM para as WABAs que sustentam os números deste produto
    (join indireto via waba_id, já que o evento não carrega produto_id/telefone_id)."""
    return db.execute_query(
        """SELECT id, tipo_evento, mensagem, waba_id, business_id, payload_raw, created_at
           FROM notificacoes_conta_whatsapp
           WHERE waba_id IN (
               SELECT DISTINCT waba_id FROM telefones_produto
               WHERE produto_id = %s AND waba_id IS NOT NULL
           )
           ORDER BY created_at DESC
           LIMIT %s""",
        (produto_id, limit), fetch_all=True
    ) or []


def contar_notificacoes_conta_recentes(produto_id, horas=24):
    """Total de notificações de conta/WABA nas últimas N horas pras WABAs deste produto —
    usado no badge do botão 'Notificações'."""
    row = db.execute_query(
        """SELECT COUNT(*) AS total FROM notificacoes_conta_whatsapp
           WHERE created_at >= NOW() - INTERVAL %s HOUR
           AND waba_id IN (
               SELECT DISTINCT waba_id FROM telefones_produto
               WHERE produto_id = %s AND waba_id IS NOT NULL
           )""",
        (horas, produto_id), fetch_one=True
    )
    return (row or {}).get('total', 0)


# ── mensagens_sugeridas_produto ───────────────────────────────────────────────

def listar_mensagens_sugeridas(produto_id):
    """
    Lista todas as mensagens sugeridas de um produto.

    Returns:
        list: Lista de dicts com id e mensagem
    """
    query = "SELECT id, mensagem FROM mensagens_sugeridas_produto WHERE produto_id = %s ORDER BY id ASC"
    return db.execute_query(query, (produto_id,), fetch_all=True) or []


def adicionar_mensagem_sugerida(produto_id, mensagem):
    """
    Adiciona uma mensagem sugerida para um produto.

    Returns:
        int: ID do registro criado
    """
    query = "INSERT INTO mensagens_sugeridas_produto (produto_id, mensagem) VALUES (%s, %s)"
    return db.execute_query(query, (produto_id, mensagem))


def remover_mensagem_sugerida(mensagem_id):
    """Remove uma mensagem sugerida pelo ID."""
    db.execute_query("DELETE FROM mensagens_sugeridas_produto WHERE id = %s", (mensagem_id,))


# ============================================================
# Ações de fluxo por produto  (tabela acoes_fluxo_produto)
# ============================================================

def listar_acoes_fluxo(produto_id, fluxo):
    """Retorna todas as ações de um fluxo para um produto, ordenadas por condicao, ordem e variante."""
    return db.execute_query(
        "SELECT * FROM acoes_fluxo_produto WHERE produto_id = %s AND fluxo = %s ORDER BY condicao, ordem, variante",
        (produto_id, fluxo), fetch_all=True
    ) or []


def get_acao_fluxo(acao_id):
    """Retorna uma ação pelo ID."""
    return db.execute_query(
        "SELECT * FROM acoes_fluxo_produto WHERE id = %s",
        (acao_id,), fetch_one=True
    )


def adicionar_acao_fluxo(produto_id, fluxo, ordem, condicao, acao,
                          url, mensagem, caption, nome_arquivo,
                          delay_inicial, delay_final,
                          param1=None, param2=None, variante=1):
    """Insere uma nova ação de fluxo. Retorna o ID criado."""
    return db.execute_query(
        """INSERT INTO acoes_fluxo_produto
               (produto_id, fluxo, ordem, condicao, acao,
                url, mensagem, caption, nome_arquivo, delay_inicial, delay_final,
                param1, param2, variante)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (produto_id, fluxo, ordem, condicao, acao,
         url or None, mensagem or None, caption or None, nome_arquivo or None,
         delay_inicial, delay_final,
         param1 or None, param2 or None, variante or 1)
    )


def atualizar_acao_fluxo(acao_id, ordem, condicao, acao,
                          url, mensagem, caption, nome_arquivo,
                          delay_inicial, delay_final,
                          param1=None, param2=None, variante=1):
    """Atualiza uma ação existente pelo ID."""
    db.execute_query(
        """UPDATE acoes_fluxo_produto SET
               ordem=%s, condicao=%s, acao=%s,
               url=%s, mensagem=%s, caption=%s, nome_arquivo=%s,
               delay_inicial=%s, delay_final=%s,
               param1=%s, param2=%s, variante=%s
           WHERE id=%s""",
        (ordem, condicao, acao,
         url or None, mensagem or None, caption or None, nome_arquivo or None,
         delay_inicial, delay_final,
         param1 or None, param2 or None, variante or 1,
         acao_id)
    )


def remover_acao_fluxo(acao_id):
    """Remove uma ação de fluxo pelo ID."""
    db.execute_query("DELETE FROM acoes_fluxo_produto WHERE id = %s", (acao_id,))


def tipo_acao_variantes_existentes(produto_id, fluxo, condicao, ordem, excluir_acao_id=None):
    """
    Retorna o tipo de ação (coluna 'acao') já usado pelas variantes existentes
    deste passo (produto_id+fluxo+condicao+ordem), ou None se o passo ainda não
    tiver nenhuma linha. Usado para impedir que duas variantes do mesmo passo
    tenham tipos de conteúdo diferentes (ex: variante 1 = texto, variante 2 =
    imagem), o que faria o rodízio alternar o TIPO de mensagem enviada, não só o
    texto/mídia.
    """
    query = """SELECT acao FROM acoes_fluxo_produto
               WHERE produto_id=%s AND fluxo=%s AND condicao=%s AND ordem=%s"""
    params = [produto_id, fluxo, condicao, ordem]
    if excluir_acao_id:
        query += " AND id != %s"
        params.append(excluir_acao_id)
    query += " LIMIT 1"
    row = db.execute_query(query, tuple(params), fetch_one=True)
    return row['acao'] if row else None


# ============================================================
# Cursor de rodízio de variantes por número emissor (tabela variantes_fluxo_cursor)
# ============================================================

def selecionar_e_avancar_variante(phone_number_id, produto_id, fluxo, condicao, ordem, variantes_disponiveis):
    """
    Escolhe atomicamente a próxima variante em rodízio cíclico (a seguinte à
    última reservada) e já avança o cursor na MESMA transação, com lock de linha
    (SELECT ... FOR UPDATE) — evita que dois workers Celery concorrentes, processando
    pedidos diferentes para o mesmo phone_number_id+passo, leiam o mesmo estado e
    escolham a mesma variante (race condition).

    Deve ser chamada exatamente 1 vez por envio real (dentro de executar_acao(),
    no momento do envio) — nunca numa pré-varredura da lista de ações que pode
    rodar mais de uma vez por cliente (ex: fluxos com múltiplos retomadas via
    apply_async), senão o cursor avança múltiplas vezes por cliente e o rodízio
    pode "cancelar" (ex: 4 avanços com período 2 = nenhum avanço líquido).

    variantes_disponiveis: lista de linhas de acoes_fluxo_produto (dicts com pelo
    menos 'variante' e 'id') deste passo, em qualquer ordem.

    Retorna o número da variante escolhida.
    """
    numeros = sorted(v['variante'] for v in variantes_disponiveis)
    ids_por_variante = {v['variante']: v['id'] for v in variantes_disponiveis}

    with db.get_cursor() as cursor:
        # Garante que a linha do cursor exista antes de travar (idempotente).
        # ultima_variante=0 é um sentinel de "nunca enviado" — variantes reais
        # começam em 1, então nunca colide com um número de variante real.
        cursor.execute(
            """INSERT IGNORE INTO variantes_fluxo_cursor
                   (phone_number_id, produto_id, fluxo, condicao, ordem, ultima_variante)
               VALUES (%s, %s, %s, %s, %s, 0)""",
            (phone_number_id, produto_id, fluxo, condicao, ordem)
        )
        cursor.execute(
            """SELECT ultima_variante FROM variantes_fluxo_cursor
               WHERE phone_number_id=%s AND produto_id=%s AND fluxo=%s AND condicao=%s AND ordem=%s
               FOR UPDATE""",
            (phone_number_id, produto_id, fluxo, condicao, ordem)
        )
        ultima = cursor.fetchone()['ultima_variante']

        if ultima in numeros:
            proximo = numeros[(numeros.index(ultima) + 1) % len(numeros)]
        else:
            proximo = numeros[0]

        cursor.execute(
            """UPDATE variantes_fluxo_cursor SET ultima_variante=%s, acao_id=%s
               WHERE phone_number_id=%s AND produto_id=%s AND fluxo=%s AND condicao=%s AND ordem=%s""",
            (proximo, ids_por_variante[proximo], phone_number_id, produto_id, fluxo, condicao, ordem)
        )
    return proximo


# ============================================================
# Produto → planos → entregáveis (migration 085) — ver docs/PLANOS.md
#
# produto_planos: as ofertas do produto (Básico, Completo, Renovação...), cada uma com nome,
#   descrição, imagens, preço e desconto de oferta próprios. 1 plano padrão por produto: o do
#   WhatsApp e do link /pay/<produto> sem ?plano=.
# plano_entregaveis: o que cada plano entrega — entregável (e-book ou app) + papel
#   (principal/bonus/bump). Preço próprio só no bump; o preço da oferta é o do plano. `dias` só
#   vale para app. Os ids vieram de ebooks_produto: pedido_itens.ebook_produto_id aponta para cá.
# entregaveis: catálogo único (tipo 'ebook' com arquivo, ou 'app' com app_slug).
# ============================================================

_SELECT_PLANO_ENTREGAVEIS = """
    SELECT pe.id, pe.produto_id, pe.plano_id, pe.entregavel_id, pe.papel, pe.ordem, pe.dias,
           pe.preco_original, pe.preco_promocional,
           e.tipo, e.app_slug, e.recurso, e.nome_venda, e.descricao, e.path_arquivo, e.nome_arquivo,
           e.imagem_grande, e.imagem_pequena
    FROM plano_entregaveis pe JOIN entregaveis e ON e.id = pe.entregavel_id
"""


def get_plano(plano_id, produto_id=None):
    """Um plano pelo id (restrito ao produto, quando informado), ativo ou não."""
    sql = "SELECT * FROM produto_planos WHERE id = %s"
    params = [plano_id]
    if produto_id is not None:
        sql += " AND produto_id = %s"
        params.append(produto_id)
    return db.execute_query(sql, tuple(params), fetch_one=True)


def listar_planos_produto(produto_id):
    """Todos os planos do produto (admin), o padrão primeiro."""
    return db.execute_query(
        "SELECT * FROM produto_planos WHERE produto_id = %s ORDER BY padrao DESC, ordem, id",
        (produto_id,), fetch_all=True
    ) or []


def get_plano_venda(produto_id, slug=None):
    """O plano que o checkout vende: o de `slug` ou, sem slug, o padrão do produto — só se ativo e
    com ao menos um item principal (senão None = 'produto não configurado', o checkout recusa em vez
    de cobrar um preço arbitrário). Vem com `itens` (todos, numa consulta só — é a página de mais tráfego),
    `principais` (lista ordenada) e `app_slug` (o do primeiro principal que é app, ou None). Use
    itens_do_plano(plano, papel) para os bônus/bumps."""
    if slug:
        plano = db.execute_query(
            "SELECT * FROM produto_planos WHERE produto_id = %s AND slug = %s AND ativo = 1",
            (produto_id, slug), fetch_one=True)
    else:
        plano = db.execute_query(
            "SELECT * FROM produto_planos WHERE produto_id = %s AND padrao = 1 AND ativo = 1",
            (produto_id,), fetch_one=True)
    if not plano:
        return None
    plano['itens'] = listar_entregaveis_plano(plano['id'])
    principais = itens_do_plano(plano, 'principal')
    if not principais:
        return None
    plano['principais'] = principais
    plano['app_slug'] = next((p['app_slug'] for p in principais if p['tipo'] == 'app'), None)
    return plano


def itens_do_plano(plano, papel):
    """Os itens de um papel do plano devolvido por get_plano_venda (sem nova consulta)."""
    return [i for i in plano['itens'] if i['papel'] == papel]


def listar_entregaveis_plano(plano_id, papel=None):
    """Os itens do plano (com os dados do catálogo), por papel e ordem."""
    sql = _SELECT_PLANO_ENTREGAVEIS + " WHERE pe.plano_id = %s"
    params = [plano_id]
    if papel:
        sql += " AND pe.papel = %s"
        params.append(papel)
    return db.execute_query(
        sql + " ORDER BY FIELD(pe.papel, 'principal', 'bonus', 'bump'), pe.ordem, pe.id",
        tuple(params), fetch_all=True
    ) or []


def listar_bumps_validos(plano, bump_ids):
    """
    Os order bumps do plano (get_plano_venda, lido do banco nesta requisição) cujo `id` (do vínculo) está
    em `bump_ids` — nunca confie em preço/nome vindo do cliente: só os ids escolhidos valem, e o resto vem
    do banco. Bump de outro plano (ou de outro produto) é ignorado.
    """
    ids = {int(b) for b in (bump_ids or []) if str(b).isdigit()}
    return [i for i in itens_do_plano(plano, 'bump') if i['id'] in ids]


def resolver_plano_checkout(produto_id, slug=None):
    """(plano, valor a cobrar pelo plano) — (None, None) se o plano não está à venda (ver
    get_plano_venda). A checagem de existência SEMPRE roda antes do override de teste, para ele não
    mascarar um produto mal configurado."""
    plano = get_plano_venda(produto_id, slug)
    if not plano:
        return None, None
    return plano, preco_cobrado_plano(produto_id, plano)


def preco_cobrado_plano(produto_id, plano) -> float:
    """Preço que o checkout cobra pelo plano: o cadastrado ou o override de teste
    CHECKOUT_VALOR_TESTE_PRODUTO_<id>. Fonte única para o backend e para a tela (oferta)."""
    _teste = os.getenv(f'CHECKOUT_VALOR_TESTE_PRODUTO_{produto_id}')
    return float(_teste) if _teste else float(plano['preco_promocional'])


# ------------------------------------------------------------ catálogo de entregáveis (admin)

def listar_entregaveis(tipo=None):
    """O catálogo (e-books, apps e itens de música), por nome de venda."""
    if tipo:
        return db.execute_query("SELECT * FROM entregaveis WHERE tipo = %s ORDER BY nome_venda",
                                (tipo,), fetch_all=True) or []
    return db.execute_query("SELECT * FROM entregaveis ORDER BY tipo, nome_venda", fetch_all=True) or []


def get_entregavel(entregavel_id):
    return db.execute_query("SELECT * FROM entregaveis WHERE id = %s", (entregavel_id,), fetch_one=True)


def salvar_entregavel(entregavel_id, tipo, nome_venda, descricao, path_arquivo=None, nome_arquivo=None,
                      imagem_grande=None, imagem_pequena=None, app_slug=None, recurso=None):
    """Cria (entregavel_id None) ou atualiza um item do catálogo. E-book tem arquivo; app tem
    app_slug (pasta app/apps/<slug>); música tem recurso (musica.dominio.recursos). Retorna o id."""
    if tipo != 'ebook':
        path_arquivo = nome_arquivo = None
    if tipo != 'app':
        app_slug = None
    if tipo != 'musica':
        recurso = None
    valores = (tipo, app_slug, recurso, nome_venda, descricao or None, path_arquivo, nome_arquivo,
               imagem_grande or None, imagem_pequena or None)
    if entregavel_id:
        db.execute_query(
            """UPDATE entregaveis SET tipo=%s, app_slug=%s, recurso=%s, nome_venda=%s, descricao=%s, path_arquivo=%s,
                   nome_arquivo=%s, imagem_grande=%s, imagem_pequena=%s
               WHERE id=%s""", (*valores, entregavel_id))
        return entregavel_id
    return db.execute_query(
        """INSERT INTO entregaveis (tipo, app_slug, recurso, nome_venda, descricao, path_arquivo, nome_arquivo,
                                    imagem_grande, imagem_pequena)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""", valores)


def remover_entregavel(entregavel_id):
    """Remove um item do catálogo. True se removeu (False se o id já não existia — clique duplicado ou
    link obsoleto). Falha (FK) se ainda estiver em algum plano — o chamador orienta a tirar antes."""
    return db.execute_query("DELETE FROM entregaveis WHERE id = %s", (entregavel_id,), return_rowcount=True) > 0


# ------------------------------------------------------------ planos e seus itens (admin)

_CAMPOS_PLANO = ('slug', 'nome', 'descricao', 'imagem_grande', 'imagem_pequena', 'preco_original',
                 'preco_promocional', 'desconto_oferta', 'vitrine', 'renovacao', 'ordem', 'ativo',
                 'checkout_destaques', 'checkout_texto_botao')


def salvar_plano(produto_id, plano_id, dados: dict):
    """Cria (plano_id None) ou atualiza um plano do produto com os campos de _CAMPOS_PLANO. Slug
    repetido no produto vira ValueError com mensagem amigável. Retorna o id."""
    valores = [dados.get(c) for c in _CAMPOS_PLANO]
    try:
        if plano_id:
            db.execute_query(
                f"UPDATE produto_planos SET {', '.join(c + '=%s' for c in _CAMPOS_PLANO)} "
                "WHERE id = %s AND produto_id = %s", (*valores, plano_id, produto_id))
            return plano_id
        return db.execute_query(
            f"INSERT INTO produto_planos (produto_id, {', '.join(_CAMPOS_PLANO)}) "
            f"VALUES (%s, {', '.join(['%s'] * len(_CAMPOS_PLANO))})", (produto_id, *valores))
    except IntegrityError as e:
        if e.errno == 1062 and 'uk_produto_planos_slug' in str(e):
            raise ValueError(f"Já existe um plano com o identificador '{dados.get('slug')}' neste produto.")
        raise


def definir_plano_padrao(produto_id, plano_id):
    """Torna o plano o padrão do produto (o do WhatsApp e do link sem ?plano=). Numa transação: tira o
    padrão atual e marca o novo (a unique de padrao_produto não deixa dois)."""
    with db.get_cursor() as cursor:
        cursor.execute("SELECT id FROM produto_planos WHERE id = %s AND produto_id = %s", (plano_id, produto_id))
        if not cursor.fetchone():
            return False
        cursor.execute("UPDATE produto_planos SET padrao = 0 WHERE produto_id = %s AND padrao = 1", (produto_id,))
        cursor.execute("UPDATE produto_planos SET padrao = 1 WHERE id = %s", (plano_id,))
    return True


def remover_plano(produto_id, plano_id):
    """Remove um plano que nunca foi vendido, com seus itens. O padrão não sai (troque o padrão antes) e
    plano com pedido também não (os pedidos apontam para ele — desative em vez de remover). Retorna
    None se removeu, ou o motivo."""
    plano = get_plano(plano_id, produto_id)
    if not plano:
        return 'Plano não encontrado.'
    if plano['padrao']:
        return 'O plano padrão não pode ser removido — defina outro como padrão antes.'
    vendido = db.execute_query(
        """SELECT 1 FROM pedidos WHERE plano_id = %s
           UNION SELECT 1 FROM pedido_itens pi JOIN plano_entregaveis pe ON pe.id = pi.ebook_produto_id
                 WHERE pe.plano_id = %s LIMIT 1""", (plano_id, plano_id), fetch_one=True)
    if vendido:
        return 'Este plano já tem pedidos — desative-o em vez de remover.'
    with db.get_cursor() as cursor:
        cursor.execute("DELETE FROM plano_entregaveis WHERE plano_id = %s", (plano_id,))
        cursor.execute("DELETE FROM produto_planos WHERE id = %s AND produto_id = %s", (plano_id, produto_id))
    return None


def vincular_entregavel_plano(produto_id, plano_id, entregavel_id, papel, preco_original=0, preco_promocional=0,
                              ordem=1, dias=None):
    """Põe um entregável no plano com um papel. Preço só conta no bump; `dias` só no app (obrigatório
    quando o app é principal/bônus — é quanto tempo de acesso o plano dá). Levanta ValueError com
    mensagem amigável se o plano não é do produto, se o app vier sem dias ou se o item já está no plano."""
    if not get_plano(plano_id, produto_id):
        raise ValueError('Plano não encontrado neste produto.')
    entregavel = get_entregavel(entregavel_id)
    if not entregavel:
        raise ValueError('Item do catálogo não encontrado.')
    if entregavel['tipo'] == 'app':
        if not dias or int(dias) <= 0:
            raise ValueError('Informe os dias de acesso do app.')
    else:
        dias = None
    try:
        return db.execute_query(
            """INSERT INTO plano_entregaveis (produto_id, plano_id, entregavel_id, papel, preco_original,
                                              preco_promocional, ordem, dias)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (produto_id, plano_id, entregavel_id, papel, preco_original or 0, preco_promocional or 0, ordem, dias))
    except IntegrityError as e:  # uk_plano_entregaveis_item: o banco garante, mesmo com dois cliques juntos
        if e.errno == 1062 and 'uk_plano_entregaveis_item' in str(e):
            raise ValueError('Este item já está no plano.')
        raise


def get_vinculo_plano(vinculo_id, produto_id):
    """Um item de plano pelo id, restrito ao produto informado."""
    return db.execute_query(_SELECT_PLANO_ENTREGAVEIS + " WHERE pe.id = %s AND pe.produto_id = %s",
                            (vinculo_id, produto_id), fetch_one=True)


def atualizar_vinculo_plano(vinculo_id, produto_id, preco_original, preco_promocional, ordem=1, dias=None):
    """Atualiza preço/ordem/dias de um item do plano, restrito ao produto. Papel e entregável não
    mudam — para isso, remova e inclua de novo."""
    db.execute_query(
        """UPDATE plano_entregaveis SET preco_original=%s, preco_promocional=%s, ordem=%s, dias=%s
           WHERE id=%s AND produto_id=%s""",
        (preco_original, preco_promocional, ordem, dias, vinculo_id, produto_id))


def remover_vinculo_plano(vinculo_id, produto_id):
    """Tira um item do plano, restrito ao produto. True se removeu. Itens já vendidos continuam abrindo
    na Estante pela cópia gravada no próprio item do pedido (nome/arquivo)."""
    return db.execute_query("DELETE FROM plano_entregaveis WHERE id = %s AND produto_id = %s",
                            (vinculo_id, produto_id), return_rowcount=True) > 0


def copiar_itens_plano(produto_id, plano_origem_id, plano_destino_id):
    """Copia para o plano destino os itens do plano origem (do mesmo produto) que ele ainda não tem.
    Retorna quantos copiou."""
    if not (get_plano(plano_origem_id, produto_id) and get_plano(plano_destino_id, produto_id)):
        raise ValueError('Plano não encontrado neste produto.')
    return db.execute_query(
        """INSERT INTO plano_entregaveis (produto_id, plano_id, entregavel_id, papel, preco_original,
                                          preco_promocional, ordem, dias)
           SELECT produto_id, %s, entregavel_id, papel, preco_original, preco_promocional, ordem, dias
           FROM plano_entregaveis o
           WHERE o.plano_id = %s AND NOT EXISTS (
               SELECT 1 FROM plano_entregaveis d WHERE d.plano_id = %s AND d.entregavel_id = o.entregavel_id)""",
        (plano_destino_id, plano_origem_id, plano_destino_id), return_rowcount=True)


def copiar_planos_produto(produto_origem_id, produto_destino_id):
    """Clonagem de produto: copia os planos (com slug, preços, desconto, padrão...) e os itens de cada
    um para o produto novo. Retorna quantos planos copiou."""
    copiados = 0
    with db.get_cursor() as cursor:
        cursor.execute("SELECT * FROM produto_planos WHERE produto_id = %s ORDER BY id", (produto_origem_id,))
        for plano in cursor.fetchall():
            colunas = _CAMPOS_PLANO + ('padrao',)
            cursor.execute(
                f"INSERT INTO produto_planos (produto_id, {', '.join(colunas)}) "
                f"VALUES (%s, {', '.join(['%s'] * len(colunas))})",
                (produto_destino_id, *[plano[c] for c in colunas]))
            novo_plano_id = cursor.lastrowid
            cursor.execute(
                """INSERT INTO plano_entregaveis (produto_id, plano_id, entregavel_id, papel, preco_original,
                                                  preco_promocional, ordem, dias)
                   SELECT %s, %s, entregavel_id, papel, preco_original, preco_promocional, ordem, dias
                   FROM plano_entregaveis WHERE plano_id = %s""",
                (produto_destino_id, novo_plano_id, plano['id']))
            copiados += 1
    return copiados


def get_redirecionamento_produto(produto_id):
    """Produto que deixou de existir e virou plano de outro (produtos_redirecionados, migration 087): o
    destino {produto_destino_id, plano_slug, plano_padrao} para redirecionar links antigos, ou None."""
    try:
        return db.execute_query(
            """SELECT r.produto_destino_id, pp.slug AS plano_slug, pp.padrao AS plano_padrao
               FROM produtos_redirecionados r JOIN produto_planos pp ON pp.id = r.plano_id
               WHERE r.produto_id = %s AND pp.ativo = 1""", (produto_id,), fetch_one=True)
    except Error as e:
        if getattr(e, 'errno', None) == 1146:  # migration 087 ainda não aplicada
            return None
        raise


def listar_planos_com_app(app_slug=None, renovacao=None, so_venda_web=False, produto_id=None):
    """Planos ativos que têm um app como principal (com os dias do vínculo): vitrine de apps da
    Estante, landing, renovações do "Meu acesso" (só do produto de origem). Ordem: preço."""
    sql = """SELECT pp.*, pe.dias, e.app_slug, p.nome AS produto_nome, p.ativo AS produto_ativo,
                    p.disponivel_web
             FROM produto_planos pp
             JOIN plano_entregaveis pe ON pe.plano_id = pp.id AND pe.papel = 'principal'
             JOIN entregaveis e ON e.id = pe.entregavel_id AND e.tipo = 'app'
             JOIN produtos p ON p.id = pp.produto_id
             WHERE pp.ativo = 1"""
    params = []
    if app_slug is not None:
        sql += " AND e.app_slug = %s"
        params.append(app_slug)
    if renovacao is not None:
        sql += " AND pp.renovacao = %s"
        params.append(1 if renovacao else 0)
    if so_venda_web:
        sql += " AND p.ativo = TRUE AND p.disponivel_web = TRUE"
    if produto_id is not None:
        sql += " AND pp.produto_id = %s"
        params.append(produto_id)
    return db.execute_query(sql + " ORDER BY pp.preco_promocional, pp.produto_id, pp.ordem",
                            tuple(params), fetch_all=True) or []


def listar_itens_pedido(pedido_id):
    """Lista os itens gravados em `pedido_itens` para um pedido, em ordem de criação."""
    return db.execute_query(
        "SELECT * FROM pedido_itens WHERE pedido_id = %s ORDER BY id",
        (pedido_id,), fetch_all=True
    ) or []


def get_item_pedido(item_id, pedido_id):
    """Retorna um item de `pedido_itens` pelo ID, restrito ao pedido informado (evita baixar
    arquivo de outro pedido via manipulação de URL)."""
    return db.execute_query(
        "SELECT * FROM pedido_itens WHERE id = %s AND pedido_id = %s",
        (item_id, pedido_id), fetch_one=True
    )


def get_pedido_by_guid(guid: str):
    """Retorna o pedido pelo guid público (link /pedido/<guid>), ou None se não existir. Não
    filtra por estado_id aqui — quem chama decide o que mostrar (pago vs aguardando)."""
    return db.execute_query(
        "SELECT * FROM pedidos WHERE guid = %s", (guid,), fetch_one=True
    )


def garantir_guid_pedido(pedido_id: int) -> str:
    """Retorna o guid do pedido, gerando um na hora se ele ainda não tiver. Pedidos web criados
    antes da migration 062 (ou de qualquer futura lacuna) ficam com guid NULL pra sempre — o
    backfill em massa (o antigo scripts/backfill_pedido_guid_itens.py) só cobriu pedidos pagos via
    WhatsApp, não os web antigos parados em estados intermediários (1001-1006). Chamada nos
    pontos que respondem 'pago'/'aprovado' pro checkout, pra garantir que o cliente sempre
    receba um guid válido antes do redirect pra /pedido/<guid> — sem isso, um pedido web antigo
    confirmado agora mandaria o cliente pra "/pedido/null" logo depois de pagar."""
    pedido = get_pedido(pedido_id)
    if pedido.get('guid'):
        return pedido['guid']
    for _ in range(5):
        guid = secrets.token_urlsafe(6)
        try:
            db.execute_query("UPDATE pedidos SET guid = %s WHERE id = %s", (guid, pedido_id))
            return guid
        except IntegrityError as e:
            if 'uk_pedidos_guid' not in str(e):
                raise
    raise RuntimeError(f"Não foi possível gerar um guid único pro pedido {pedido_id}")


def listar_pedidos_pagos_relacionados(pedido_id: int, email: str, contact_phone: str):
    """Retorna outros pedidos pagos (id + guid — 'paga' aqui é a mesma definição de
    _pedido_pago em web/checkout.py: estado_id IN (0,1000), 0 = pago via WhatsApp, 1000 = pago
    via web) do mesmo cliente, achados por email OU contact_phone, excluindo o próprio
    pedido_id. Usa UNION de duas SELECTs independentes (uma por coluna) em vez de OR entre
    colunas — aproveita idx_pedidos_email_estado e idx_pedidos_phone separadamente, o que o
    MySQL não faz bem com OR entre índices de colunas diferentes.

    Traz o guid junto (não só o id) pra quem chamar poder pular garantir_guid_pedido nos
    pedidos que já têm um — a maioria, já que criar_pedido_web_unificado sempre gera um guid na
    criação; só pedidos antigos (pré-062) ficam sem.

    email/contact_phone vazios ('' ou None) viram None antes do parâmetro — `coluna = NULL`
    nunca bate em SQL, então isso já implementa 'só busca se tiver preenchido' sem precisar
    montar SQL condicional, e evita juntar dois clientes diferentes que só têm o campo vazio em
    comum."""
    email = email or None
    contact_phone = contact_phone or None
    return db.execute_query(
        """SELECT id, guid FROM pedidos WHERE estado_id IN (0, 1000) AND id != %s AND email = %s
           UNION
           SELECT id, guid FROM pedidos WHERE estado_id IN (0, 1000) AND id != %s AND contact_phone = %s""",
        (pedido_id, email, pedido_id, contact_phone), fetch_all=True
    ) or []


def listar_itens_pedido_ebook_multiplos(pedido_ids: list):
    """Como listar_itens_pedido_ebook, mas para vários pedidos de uma vez (usada pra juntar
    e-books de outros pedidos pagos do mesmo cliente). Traz também `guid_pedido` — o link de
    leitura de cada item aponta pro guid do pedido DONO daquele item (não pro guid da página
    atual), pra reaproveitar a regra de acesso de resolver_pedido_por_guid sem precisar mudá-la:
    cada pedido continua sendo o único 'dono' de autorização dos seus próprios itens.

    Reaproveita _SELECT_ITEM_PEDIDO_EBOOK como subquery (em vez de duplicar as colunas/JOINs à
    mão) — uma coluna nova ou correção de JOIN na constante compartilhada se propaga aqui sem
    precisar lembrar de replicar."""
    if not pedido_ids:
        return []
    placeholders = ','.join(['%s'] * len(pedido_ids))
    return db.execute_query(
        f"""SELECT sub.*, p.guid AS guid_pedido
            FROM ({_SELECT_ITEM_PEDIDO_EBOOK} WHERE pi.pedido_id IN ({placeholders})) AS sub
            JOIN pedidos p ON p.id = sub.pedido_id
            ORDER BY p.data_pagamento DESC, sub.id""",
        pedido_ids, fetch_all=True
    ) or []


# Nome/imagens/descrição/arquivo de cada item vêm do catálogo (entregaveis/plano_entregaveis), não
# do snapshot congelado em pedido_itens no momento da compra — assim a página /pedido/<guid>
# sempre mostra a versão atual cadastrada no catálogo (ex: se o admin corrigir um PDF ou
# renomear um e-book depois da venda).
#
# Itens antigos (anteriores à migration 061, com ebook_produto_id NULL) tentam resolver o
# mesmo jeito por um segundo caminho: e_legacy casa por path_arquivo direto contra o catálogo.
# Sem isso, (a) esses itens nunca teriam entregavel_id preenchido, então nunca bateriam a mesma
# chave de deduplicação de um item novo do mesmo e-book em _consolidar_itens_ebook
# (web/checkout.py) — mostrando o mesmo e-book duas vezes (uma bloqueada, uma liberada) na
# "Minha Estante" em vez de aplicar a regra 'liberado prevalece'; e (b) continuariam mostrando
# nome/imagem do snapshot congelado em vez da versão atual do catálogo, só por não terem um
# ebook_produto_id salvo. Só cai pro snapshot puro (pi.nome etc) quando nem o vínculo nem o
# path_arquivo batem com nada no catálogo (arquivo renomeado/removido do catálogo depois).
# `ebook_produto_id` é o id do vínculo em plano_entregaveis (nome mantido da migration 061).
_SELECT_ITEM_PEDIDO_EBOOK = """
    SELECT pi.id, pi.pedido_id, pi.tipo, pi.app_slug,
           COALESCE(pe.entregavel_id, e_legacy.id) AS entregavel_id,
           COALESCE(e.nome_venda, e_legacy.nome_venda, pi.nome) AS nome,
           COALESCE(e.path_arquivo, e_legacy.path_arquivo, pi.path_arquivo) AS path_arquivo,
           COALESCE(e.nome_arquivo, e_legacy.nome_arquivo, pi.nome_arquivo) AS nome_arquivo,
           COALESCE(e.descricao, e_legacy.descricao) AS descricao,
           COALESCE(e.imagem_grande, e_legacy.imagem_grande) AS imagem_grande,
           COALESCE(e.imagem_pequena, e_legacy.imagem_pequena) AS imagem_pequena
    FROM pedido_itens pi
    LEFT JOIN plano_entregaveis pe ON pe.id = pi.ebook_produto_id
    LEFT JOIN entregaveis e ON e.id = pe.entregavel_id
    LEFT JOIN entregaveis e_legacy ON e_legacy.path_arquivo = pi.path_arquivo AND pe.id IS NULL
"""


def listar_itens_pedido_ebook(pedido_id: int):
    """Lista os itens do pedido para a página /pedido/<guid>, com nome/imagens/descrição/
    arquivo vindos do catálogo de e-books (ver nota de _SELECT_ITEM_PEDIDO_EBOOK). Item
    'principal' vem primeiro."""
    return db.execute_query(
        _SELECT_ITEM_PEDIDO_EBOOK +
        " WHERE pi.pedido_id = %s ORDER BY FIELD(pi.tipo, 'principal', 'bonus', 'bump'), pi.id",
        (pedido_id,), fetch_all=True
    ) or []


def get_item_pedido_ebook(item_id: int, pedido_id: int):
    """Como get_item_pedido, mas com nome/imagens/descrição/arquivo vindos do catálogo de
    e-books (ver nota de _SELECT_ITEM_PEDIDO_EBOOK). Usada tanto para checar se o item
    pertence ao pedido quanto para servir o arquivo (o path_arquivo já vem resolvido do
    catálogo)."""
    return db.execute_query(
        _SELECT_ITEM_PEDIDO_EBOOK + " WHERE pi.id = %s AND pi.pedido_id = %s",
        (item_id, pedido_id), fetch_one=True
    )


def criar_itens_pedido_web(pedido_id, plano, valor_plano, bump_rows=None):
    """
    Grava em `pedido_itens` o snapshot do que o pedido inclui no momento da compra e marca
    `pedidos.plano_id`: uma linha por item principal do plano (o primeiro leva o valor do plano
    efetivamente cobrado; os demais 0.00 — ex.: Completo = e-book + app), uma linha 'bonus' por
    bônus do plano (0.00) e uma linha 'bump' por order bump aceito (já validado pelo chamador via
    listar_bumps_validos, com o preço do bump). Cada linha grava `ebook_produto_id` (o vínculo de
    origem em plano_entregaveis) e, quando o item é app, `app_slug` — é por ele que a licença é
    liberada (dias do vínculo); quando é de música, `recurso` — é por ele que a música, o videoclipe,
    o QR code e a entrega por e-mail são liberados (musica.casos_de_uso.liberar_do_pedido).

    Recebe `plano` (get_plano_venda) e `valor_plano` já resolvidos pelo chamador em vez de
    rebuscar — garante que o valor gravado bate com o que foi de fato cobrado (que pode divergir do
    preco_promocional por desconto de oferta ou pelo override CHECKOUT_VALOR_TESTE_PRODUTO_<id>).
    Plano vazio (None) não grava nada e só loga um aviso — o chamador (gerar_pix/gerar_cartao) já
    deve ter recusado o pedido antes, isso é só uma rede de segurança.

    Nota para quem for somar `pedido_itens.valor` em relatórios: esta função grava o item
    assim que o lead é criado (estado 1001), antes da confirmação de pagamento — pedidos
    nunca pagos também geram linhas aqui. Para receita real, sempre faça JOIN com
    `pedidos.estado_id` (só conta pago quando estado_id = 1000).
    """
    if not plano:
        logger.warning(f"[PEDIDO-ITENS] ⚠️ Pedido #{pedido_id} sem plano à venda — ficará sem pedido_itens.")
        return

    linhas = [('principal', item, valor_plano if i == 0 else 0.00) for i, item in enumerate(plano['principais'])]
    linhas += [('bonus', item, 0.00) for item in itens_do_plano(plano, 'bonus')]
    linhas += [('bump', item, item['preco_promocional']) for item in (bump_rows or [])]
    db.execute_many(
        """INSERT INTO pedido_itens
               (pedido_id, tipo, ebook_produto_id, app_slug, recurso, nome, path_arquivo, nome_arquivo, valor)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        [(pedido_id, tipo, item['id'], item['app_slug'] if item['tipo'] == 'app' else None,
          item.get('recurso') if item['tipo'] == 'musica' else None,
          item['nome_venda'], item['path_arquivo'], item['nome_arquivo'], valor)
         for tipo, item, valor in linhas]
    )
    db.execute_query("UPDATE pedidos SET plano_id = %s WHERE id = %s", (plano['id'], pedido_id))


def buscar_todas_mensagens_pedido(pedido_id: int) -> list:
    """Retorna todas as mensagens de um pedido em ordem cronológica."""
    rows = db.execute_query(
        "SELECT tipo_mensagem, mensagem_json, sequencial_mensagem, data_mensagem "
        "FROM mensagens_pedidos WHERE pedido_id = %s ORDER BY sequencial_mensagem ASC",
        (pedido_id,), fetch_all=True
    )
    return rows if rows else []


def buscar_pedido_por_nome(contact_name: str, produto_id: int, canal_web: bool = None):
    """Busca o pedido mais recente de um cliente pelo nome (contact_name).
    canal_web=True restringe a pedidos web (estado_id>=1000), False a pedidos WhatsApp
    (estado_id<1000); None (padrão) não filtra por canal — usado em telas canal-agnósticas
    como Acertar Valor. Sem esse filtro na própria query, um cliente com pedido em ambos os
    canais podia ter o pedido do canal errado encontrado (o mais recente) e descartado por
    uma checagem posterior, mesmo havendo um pedido do canal certo mais antigo."""
    condicao_canal = ""
    if canal_web is True:
        condicao_canal = " AND estado_id >= 1000"
    elif canal_web is False:
        condicao_canal = " AND estado_id < 1000"
    return db.execute_query(
        f"SELECT * FROM pedidos WHERE contact_name LIKE %s AND produto_id = %s{condicao_canal} "
        "ORDER BY data_pedido DESC LIMIT 1",
        (f"%{contact_name}%", produto_id), fetch_one=True
    )


def acertar_valor_pedido(pedido_id: int, valor_pago: float):
    """Marca um pedido como pago com o valor informado e registra data_pagamento."""
    db.execute_query(
        "UPDATE pedidos SET valor_pago = %s, estado_id = 0, data_pagamento = NOW() WHERE id = %s",
        (valor_pago, pedido_id)
    )
    _sincronizar_valor_principal_pedido_itens(pedido_id, valor_pago)


# ============================================================
# Funções do fluxo Web Checkout Unificado (tabela pedidos)
# Usam estados 1001/1002/1003 para não conflitar com o fluxo WhatsApp (0-4).
# ============================================================

def get_produto_disponivel_web(produto_id: int):
    """Retorna produto de `produtos` habilitado para venda web ou None."""
    return db.execute_query(
        "SELECT * FROM produtos WHERE id = %s AND disponivel_web = TRUE AND ativo = TRUE",
        (produto_id,), fetch_one=True
    )


def get_empresa_produto(produto):
    """Quem vende o produto (rodapé do checkout, termos da Música): razão social, CNPJ e e-mail da configuração
    fiscal ligada a ele (nfe_config_id). Sem ela, a 'lsn-livros' — a mesma conta que recebe o PIX desses produtos
    (buscar_tenant_slug_produto), para o rodapé bater com o recebedor que o app do banco mostra."""
    if not produto:
        return {}
    if produto.get('nfe_config_id'):
        return db.execute_query("SELECT razao_social, cnpj, email FROM nfe_configuracao WHERE id = %s",
                                (produto['nfe_config_id'],), fetch_one=True) or {}
    return db.execute_query("SELECT razao_social, cnpj, email FROM nfe_configuracao WHERE tenant_slug = 'lsn-livros'",
                            fetch_one=True) or {}


def busca_produtos_disponiveis_web():
    """Retorna lista de produtos visíveis no portfólio (disponivel_web=TRUE e url_pagina_vendas preenchida)."""
    return db.execute_query(
        """SELECT id, nome, preco, descricao, url_pagina_vendas, url_imagem_complementar
           FROM produtos
           WHERE disponivel_web = TRUE AND ativo = TRUE AND url_pagina_vendas IS NOT NULL AND preco IS NOT NULL
           ORDER BY id""",
        fetch_one=False
    ) or []


def listar_produtos_cross_sell_cliente(entregaveis_possuidos):
    """Planos de e-book para a seção de cross-sell da Estante 2 (/pedido2/<guid>): o plano padrão
    (ativo, de vitrine) de cada produto com venda web cujo e-book principal a cliente ainda não tem.
    `entregaveis_possuidos` = ids dos entregáveis que ela já tem (o chamador tira de
    listar_itens_ebook_do_cliente). Planos com app ficam com a vitrine de apps (apps/_nucleo/estante.py);
    os da Música ficam fora (a compra começa no quiz de /musica, não no checkout), e os das novelas também (a venda
    começa nos capítulos grátis do player, docs/NOVELAS.md).

    Só planos padrão: e-books que só existem como bônus/bump de outros produtos ficam de fora de
    propósito (não têm preço nem configuração fiscal independentes)."""
    rows = db.execute_query(
        """SELECT pp.produto_id, pp.id AS plano_id, pp.slug AS plano_slug, pp.padrao AS plano_padrao,
                  pp.preco_promocional, pp.desconto_oferta, pp.nome AS nome_venda,
                  pp.imagem_pequena, pp.imagem_grande,
                  GROUP_CONCAT(pe.entregavel_id) AS principais, MAX(e.tipo = 'app') AS tem_app,
                  MAX(e.tipo = 'musica') AS tem_musica, MAX(e.tipo = 'novela') AS tem_novela
           FROM produto_planos pp
           JOIN produtos p ON p.id = pp.produto_id
           JOIN plano_entregaveis pe ON pe.plano_id = pp.id AND pe.papel = 'principal'
           JOIN entregaveis e ON e.id = pe.entregavel_id
           WHERE pp.padrao = 1 AND pp.ativo = 1 AND pp.vitrine = 1
             AND p.disponivel_web = TRUE AND p.ativo = TRUE
           GROUP BY pp.id
           ORDER BY p.id""",
        fetch_all=True
    ) or []
    return [r for r in rows
            if not r['tem_app'] and not r['tem_musica'] and not r['tem_novela']
            and not {int(i) for i in r['principais'].split(',')} & set(entregaveis_possuidos)]


def registrar_visualizacao_estante(pedido_id: int, variante: str) -> None:
    """Loga uma abertura de /pedido/<guid> (v1) ou /pedido2/<guid> (v2) — só pra ter o
    denominador da taxa de clique (visualizou → comprou) na comparação v1/v2 do admin. Envolto
    em try/except pelo chamador não é necessário aqui porque uma falha de INSERT não deve
    derrubar a página da estante — mas como db.execute_query já propaga exceção, deixamos o
    chamador decidir (ver rota /pedido2/<guid>)."""
    db.execute_query(
        "INSERT INTO estante_visualizacoes (pedido_id, variante) VALUES (%s, %s)",
        (pedido_id, variante)
    )


def registrar_progresso_quiz(pedido_id: int, pagina: str, etapa: int, etapa_nome: str) -> None:
    """Guarda a etapa mais avançada que a visita alcançou no quiz (tabela quiz_progresso, uma linha por
    pedido). Na mesma página nunca regride: voltar uma pergunta (botão Voltar) ou um beacon atrasado não
    apaga o avanço. Se a visita abriu OUTRA página do mesmo produto (ex.: teste A/B /fatia-e x /fatia1-e,
    mesmo cookie e mesmo pedido), vale a última página: a linha passa para ela e as etapas recomeçam —
    como o gclid do último clique (rastrear_visita_funil), a venda conta para a página de onde ela comprou.
    O MySQL avalia as atribuições da esquerda pra direita: etapa_nome e etapa comparam com a pagina
    antiga, que só é trocada por último."""
    db.execute_query(
        """INSERT INTO quiz_progresso (pedido_id, pagina, etapa, etapa_nome)
           VALUES (%s, %s, %s, %s)
           ON DUPLICATE KEY UPDATE
             etapa_nome = IF(pagina <> VALUES(pagina) OR VALUES(etapa) >= etapa, VALUES(etapa_nome), etapa_nome),
             etapa      = IF(pagina <> VALUES(pagina), VALUES(etapa), GREATEST(etapa, VALUES(etapa))),
             pagina     = VALUES(pagina)""",
        (pedido_id, pagina, etapa, etapa_nome)
    )


def marcar_variante_pedido(pedido_id: int, variante: str) -> None:
    """Marca em qual variante do checkout (v1/v2) um pedido nasceu — só a v2 (/pay2/<produto_id>)
    chama isso hoje; pedidos do fluxo v1 mantêm o default 'v1' da coluna sem precisar de UPDATE."""
    db.execute_query(
        "UPDATE pedidos SET variante_checkout = %s WHERE id = %s",
        (variante, pedido_id)
    )


def gravar_vinculo_pedido(pedido_id_origem: int, pedido_id_adquirido: int) -> None:
    """Vincula explicitamente dois pedidos do mesmo cliente — gravado no momento em que o
    vínculo é conhecido de verdade (clique em 'Comprar' a partir de uma estante específica,
    /pay2/<produto_id>?ref=<guid>), sem depender do que o cliente digitar depois no formulário
    de identificação (que é editável de propósito). Complementa (não substitui) a busca por
    e-mail/telefone em listar_pedidos_pagos_relacionados — ver plano peaceful-seeking-pizza.md.

    INSERT IGNORE porque o mesmo vínculo pode ser gravado de novo em F5 (UNIQUE KEY
    uk_pedidos_vinculados faz o no-op) e porque é um extra que enriquece a busca futura, não
    algo que pode quebrar a compra em si."""
    db.execute_query(
        "INSERT IGNORE INTO pedidos_vinculados (pedido_id_origem, pedido_id_adquirido) VALUES (%s, %s)",
        (pedido_id_origem, pedido_id_adquirido)
    )


def listar_pedidos_vinculados_pagos(pedido_id: int) -> list:
    """Travessia em cadeia sobre pedidos_vinculados a partir de pedido_id — acha vínculos
    diretos, acrescenta ao conjunto, repete até não achar nada novo. Cobre cross-sell em
    múltiplos saltos (A→B→C): um vínculo direto só acharia B a partir de A, não C (que só está
    ligado a B) — por isso o laço, em vez de uma única query.

    Retorna só pedidos pagos (estado_id IN (0,1000)) — o vínculo nasce ANTES do pagamento (no
    GET do /pay2), então a tabela pode ter linhas de pedidos nunca pagos/abandonados; isso é
    seguro pra travessia em si (um pedido não pago nunca vira ponte pra mais nada, porque virar
    ref de um novo cross-sell exige passar pelo mesmo gate de resolver_pedido_por_guid, que já
    exige pagamento/entrega), só precisa filtrar no fim, antes de considerar os itens desses
    pedidos como 'já possuídos'.

    Mesmo formato de listar_pedidos_pagos_relacionados (list de dicts id+guid), pra poder ser
    somado (união por id) ao resultado dela sem mudar o resto de listar_itens_ebook_do_cliente."""
    ids_conhecidos = {pedido_id}
    fronteira = ids_conhecidos
    for _ in range(10):  # teto defensivo — nunca deveria chegar perto disso numa cadeia real
        placeholders = ','.join(['%s'] * len(fronteira))
        linhas = db.execute_query(
            f"""SELECT pedido_id_origem, pedido_id_adquirido FROM pedidos_vinculados
                WHERE pedido_id_origem IN ({placeholders}) OR pedido_id_adquirido IN ({placeholders})""",
            tuple(fronteira) * 2, fetch_all=True
        ) or []
        encontrados = {row['pedido_id_origem'] for row in linhas} | {row['pedido_id_adquirido'] for row in linhas}
        fronteira = encontrados - ids_conhecidos
        if not fronteira:
            break
        ids_conhecidos |= fronteira

    ids_conhecidos.discard(pedido_id)
    if not ids_conhecidos:
        return []
    placeholders = ','.join(['%s'] * len(ids_conhecidos))
    return db.execute_query(
        f"SELECT id, guid, produto_id FROM pedidos WHERE id IN ({placeholders}) AND estado_id IN (0, 1000)",
        tuple(ids_conhecidos), fetch_all=True
    ) or []


# ============================================================================================
# Contribuição web: "entrega antes, contribuição depois" no site (migration 100, docs/CONTRIBUICAO_WEB.md).
# O pedido da entrega fica em 1008 (clicou) → 1009 (livro entregue, aguardando contribuição); a contribuição
# é um pedido web normal do checkout v2 (/pay2?ref=<guid>), ligado em pedidos_vinculados.
# ============================================================================================

ESTADO_CONTRIBUICAO_CLICOU = 1008
ESTADO_CONTRIBUICAO_ENTREGUE = 1009

# Marcos do funil que a página pode gravar (POST /api/v1/contribuicao/evento). Os demais (nome_em, email_em,
# checkout_em, lembretes) são gravados pelo servidor. Nome de coluna vem SÓ desta lista, nunca do cliente.
MARCOS_CONTRIBUICAO_PAGINA = ('audio1_play_em', 'audio1_fim_em', 'audio2_play_em')
_MARCOS_CONTRIBUICAO = MARCOS_CONTRIBUICAO_PAGINA + ('nome_em', 'email_em', 'estante_em', 'checkout_em')


def get_contribuicao_config(produto_id: int):
    """Configuração do teste do produto (ou None se o produto não tem a modalidade)."""
    return db.execute_query("SELECT * FROM contribuicao_config WHERE produto_id = %s", (produto_id,), fetch_one=True)


def criar_pedido_contribuicao(produto_id: int, nome: str, atrib: dict, plano: dict) -> dict:
    """Pedido da entrega no site (estado 1008, fluxo 'web'), com a atribuição do clique (lead_incluir.
    atribuicao_do_clique) e os itens do plano padrão — principal liberado e bônus com cadeado quando ele
    chegar a 1009. Sem phone_number_id: o orquestrador do WhatsApp nunca acha esse pedido. Retorna {id, guid}."""
    guid = secrets.token_urlsafe(6)
    clique = atrib.get('clique') or {}
    valor_principal = float(plano['preco_promocional'])
    pedido_id = db.execute_query(
        """INSERT INTO pedidos
             (produto_id, guid, valor_pago, estado_id, fluxo_inicial, contact_name, gclid, wbraid, gbraid, fbc,
              data_ultima_atualizacao, data_contato_site, dns_origem,
              campaignid, adgroupid, creative, matchtype, device, placement, video_id)
           VALUES (%s, %s, 0.0, %s, 'web', %s, %s, %s, %s, %s,
                   CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, %s,
                   %s, %s, %s, %s, %s, %s, %s)""",
        (produto_id, guid, ESTADO_CONTRIBUICAO_CLICOU, (nome or '')[:100], atrib.get('gclid') or '',
         atrib.get('wbraid') or '', atrib.get('gbraid') or '', clique.get('fbc'), atrib.get('dns_origem') or '',
         atrib.get('campaignid') or '', atrib.get('adgroupid') or '', atrib.get('creative') or '',
         atrib.get('matchtype') or '', atrib.get('device') or '', atrib.get('placement') or '',
         atrib.get('video_id') or ''))
    criar_itens_pedido_web(pedido_id, plano, valor_principal)
    return {'id': pedido_id, 'guid': guid}


def atualizar_clique_contribuicao(pedido_id: int, atrib: dict) -> None:
    """Clicou de novo num anúncio (gclid/wbraid/gbraid/fbc novos) e caiu na mesma entrega (guid do aparelho): vale o
    último clique, como no lead novo do WhatsApp, para a venda voltar à campanha certa. Só em entrega não paga."""
    clique = atrib.get('clique') or {}
    db.execute_query(
        """UPDATE pedidos SET gclid = %s, wbraid = %s, gbraid = %s, fbc = %s, campaignid = %s, adgroupid = %s,
                  creative = %s, matchtype = %s, device = %s, placement = %s, video_id = %s
           WHERE id = %s AND estado_id IN (%s, %s)""",
        (atrib.get('gclid') or '', atrib.get('wbraid') or '', atrib.get('gbraid') or '', clique.get('fbc'),
         atrib.get('campaignid') or '', atrib.get('adgroupid') or '', atrib.get('creative') or '',
         atrib.get('matchtype') or '', atrib.get('device') or '', atrib.get('placement') or '',
         atrib.get('video_id') or '', pedido_id, ESTADO_CONTRIBUICAO_CLICOU, ESTADO_CONTRIBUICAO_ENTREGUE))


def definir_nome_contribuicao(pedido_id: int, nome: str) -> None:
    """Só antes da entrega (1008): depois, o nome do pedido não muda por esta rota."""
    if db.execute_query("UPDATE pedidos SET contact_name = %s WHERE id = %s AND estado_id = %s",
                        (nome[:100], pedido_id, ESTADO_CONTRIBUICAO_CLICOU), return_rowcount=True):
        marcar_marco_contribuicao(pedido_id, 'nome_em')


def registrar_contribuicao_pedido(pedido_id: int, produto_id: int, braco: str, teste: bool, com_nome: bool = False):
    """Linha do clique no A/B (os dois braços). INSERT IGNORE: o mesmo pedido nunca troca de braço."""
    db.execute_query(
        f"""INSERT IGNORE INTO contribuicao_pedidos (pedido_id, produto_id, braco, teste, nome_em)
            VALUES (%s, %s, %s, %s, {'NOW()' if com_nome else 'NULL'})""",
        (pedido_id, produto_id, braco, 1 if teste else 0))


def marcar_marco_contribuicao(pedido_id: int, marco: str) -> None:
    """Grava o primeiro momento de um marco do funil (nunca sobrescreve)."""
    if marco not in _MARCOS_CONTRIBUICAO:
        raise ValueError(f'Marco de contribuição inválido: {marco!r}')
    db.execute_query(
        f"UPDATE contribuicao_pedidos SET {marco} = NOW() WHERE pedido_id = %s AND {marco} IS NULL", (pedido_id,))


def contar_clique_contribuicao(pedido_id: int) -> None:
    """Clicou de novo em "Quero receber" (mesmo aparelho, mesmo pedido): mais um clique na conta do A/B — no braço
    wpp cada clique vira um lead (uma linha), então os dois braços contam cliques do mesmo jeito."""
    db.execute_query("UPDATE contribuicao_pedidos SET cliques = cliques + 1 WHERE pedido_id = %s", (pedido_id,))


def juntar_clique_na_entrega_anterior(novo_id: int, anterior_id: int) -> None:
    """Era a mesma pessoa voltando (mesmo navegador, mesmo nome da entrega anterior): o clique novo vira mais um
    clique da entrega anterior e sai da conta do A/B (senão o funil contaria duas vezes a mesma pessoa). O pedido
    novo fica em 1008, como qualquer clique que não chegou à entrega."""
    contar_clique_contribuicao(anterior_id)
    db.execute_query("DELETE FROM contribuicao_pedidos WHERE pedido_id = %s AND braco = 'estante'", (novo_id,))


def get_contribuicao_pedido(pedido_id: int):
    return db.execute_query("SELECT * FROM contribuicao_pedidos WHERE pedido_id = %s", (pedido_id,), fetch_one=True)


def entregar_pedido_contribuicao(pedido_id: int, nome: str) -> bool:
    """Tocou em "Abrir meu livro": o livro é entregue (1008 → 1009), sem e-mail — desde 14/11/2026 o e-mail é
    opcional e informado na Estante (definir_email_entrega_contribuicao). O marco "recebeu o livro" do funil é a
    abertura da Estante (estante_em). Retorna True só para quem fez a transição (dois toques: só um entrega)."""
    alterados = db.execute_query(
        """UPDATE pedidos SET contact_name = COALESCE(NULLIF(%s, ''), contact_name),
                  estado_id = %s, data_ultima_atualizacao = CURRENT_TIMESTAMP,
                  data_pedido = COALESCE(data_pedido, CURRENT_TIMESTAMP)
           WHERE id = %s AND estado_id = %s""",
        ((nome or '')[:100], ESTADO_CONTRIBUICAO_ENTREGUE, pedido_id, ESTADO_CONTRIBUICAO_CLICOU),
        return_rowcount=True)
    return bool(alterados)


def definir_email_entrega_contribuicao(pedido_id: int, email: str) -> bool:
    """E-mail opcional informado na Estante da entrega (1009): grava UMA vez — o e-mail não é verificado, e trocá-lo
    faria do guid um jeito de mandar o "seu livro chegou" e o "Reenviar o e-mail" para qualquer endereço. Marca
    email_em, que é o ponto de partida dos lembretes. True só para quem gravou."""
    alterados = db.execute_query(
        """UPDATE pedidos SET email = %s, data_ultima_atualizacao = CURRENT_TIMESTAMP
           WHERE id = %s AND estado_id = %s AND COALESCE(email, '') = ''""",
        (email, pedido_id, ESTADO_CONTRIBUICAO_ENTREGUE), return_rowcount=True)
    if not alterados:
        return False
    marcar_marco_contribuicao(pedido_id, 'email_em')
    return True


def contribuicao_paga(pedido: dict, por_email: bool = True) -> bool:
    """A cliente desta entrega já contribuiu? Pedido pago (0/1000) do mesmo produto vinculado a este (o checkout
    v2 com ?ref=) ou, com por_email, com o mesmo e-mail — quem paga por outro caminho (outra aba, /tempero-e).

    por_email=False em tudo que MOSTRA algo: o e-mail da entrega não é verificado (qualquer um digita o de outra
    pessoa), então ele só serve para NÃO mandar lembrete a quem já comprou."""
    if any(v['produto_id'] == pedido['produto_id'] for v in listar_pedidos_vinculados_pagos(pedido['id'])):
        return True
    email = (pedido.get('email') or '').strip()
    if not por_email or not email:
        return False
    row = db.execute_query(
        "SELECT 1 FROM pedidos WHERE email = %s AND produto_id = %s AND estado_id IN (0, 1000) AND id <> %s LIMIT 1",
        (email, pedido['produto_id'], pedido['id']), fetch_one=True)
    return bool(row)


def copiar_atribuicao_pedido(origem_id: int, destino_id: int) -> None:
    """O pedido da contribuição (checkout) herda o clique do anúncio da entrega — só nos campos vazios, para a
    venda voltar à campanha certa. A entrega nunca é paga (não vira conversão): não há conversão dupla.

    Um canal só e um clique só: os três do Google (gclid/wbraid/gbraid) vêm JUNTOS e só se o destino não tem clique
    nenhum — o destino com um wbraid novo da URL (iPhone) não pode ganhar o gclid antigo da origem, que valeria mais
    na planilha (identificador_do_clique). O fbc só vem se nenhum dos dois tem sinal do Google. O que o destino já
    tem é lido ANTES (no UPDATE com JOIN o MySQL não garante a ordem do SET: uma condição que olhasse um campo
    do Google já trocado daria resultado diferente conforme a ordem). Pedido já pago não muda."""
    destino = db.execute_query("SELECT gclid, wbraid, gbraid, fbc FROM pedidos WHERE id = %s", (destino_id,),
                               fetch_one=True) or {}
    sem_google = not any((destino.get(c) or '') for c in ('gclid', 'wbraid', 'gbraid'))
    sem_clique = sem_google and not (destino.get('fbc') or '')
    db.execute_query(
        """UPDATE pedidos d JOIN pedidos o ON o.id = %s
           SET d.gclid      = IF(%s, o.gclid, d.gclid),
               d.wbraid     = IF(%s, o.wbraid, d.wbraid),
               d.gbraid     = IF(%s, o.gbraid, d.gbraid),
               d.fbc        = IF(COALESCE(d.fbc, '') = '' AND %s
                                 AND CONCAT(COALESCE(o.gclid, ''), COALESCE(o.wbraid, ''), COALESCE(o.gbraid, '')) = '',
                                 o.fbc, d.fbc),
               d.campaignid = IF(COALESCE(d.campaignid, '') = '', o.campaignid, d.campaignid),
               d.adgroupid  = IF(COALESCE(d.adgroupid, '') = '', o.adgroupid, d.adgroupid),
               d.creative   = IF(COALESCE(d.creative, '') = '', o.creative, d.creative),
               d.matchtype  = IF(COALESCE(d.matchtype, '') = '', o.matchtype, d.matchtype),
               d.device     = IF(COALESCE(d.device, '') = '', o.device, d.device),
               d.placement  = IF(COALESCE(d.placement, '') = '', o.placement, d.placement),
               d.video_id   = IF(COALESCE(d.video_id, '') = '', o.video_id, d.video_id)
           WHERE d.id = %s AND d.estado_id NOT IN (0, 1000)""",
        (origem_id, sem_clique, sem_clique, sem_clique, sem_google, destino_id))


def buscar_contribuicoes_para_lembrete() -> list:
    """Entregas (1009) com e-mail que chegaram na hora de um lembrete. `lembrete` = 1 ou 2. As travas de "já
    pagou" ficam em contribuicao_paga (chamada por pedido no fluxo), igual à lição do follow-up web."""
    return db.execute_query(
        """SELECT p.*, cp.lembrete1_em, cp.lembrete2_em, cp.email_em,
                  CASE WHEN cp.lembrete1_em IS NULL THEN 1 ELSE 2 END AS lembrete
           FROM contribuicao_pedidos cp
           JOIN pedidos p ON p.id = cp.pedido_id
           JOIN contribuicao_config cc ON cc.produto_id = cp.produto_id AND cc.ativo = 1
           WHERE cp.braco = 'estante' AND p.estado_id = 1009 AND p.email IS NOT NULL AND p.email <> ''
             AND cp.email_em >= NOW() - INTERVAL 3 DAY
             -- Duas entregas com o mesmo e-mail (celular e computador): só a mais recente recebe lembretes
             AND NOT EXISTS (SELECT 1 FROM contribuicao_pedidos cp2 JOIN pedidos p2 ON p2.id = cp2.pedido_id
                             WHERE cp2.produto_id = cp.produto_id AND cp2.braco = 'estante' AND p2.estado_id = 1009
                               AND p2.email = p.email AND cp2.email_em > cp.email_em)
             -- E-mail informado na Estante DEPOIS de o follow-up do checkout (Pix não pago) já ter cobrado o checkout
             -- desta entrega: ela já recebeu a cobrança; os lembretes seriam a segunda.
             AND NOT EXISTS (SELECT 1 FROM pedidos_vinculados pv JOIN pedidos pc ON pc.id = pv.pedido_id_adquirido
                             WHERE pv.pedido_id_origem = p.id AND pc.data_followup_pagamento_web IS NOT NULL)
             AND ((cp.lembrete1_em IS NULL AND cp.email_em <= NOW() - INTERVAL cc.lembrete1_minutos MINUTE)
               OR (cp.lembrete1_em IS NOT NULL AND cp.lembrete2_em IS NULL
                   AND cp.email_em <= NOW() - INTERVAL cc.lembrete2_minutos MINUTE
                   -- o 1º pode ter atrasado (fora do horário): o 2º nunca sai colado nele
                   AND cp.lembrete1_em <= NOW() - INTERVAL LEAST(480, cc.lembrete2_minutos - cc.lembrete1_minutos) MINUTE))
           ORDER BY cp.email_em""",
        fetch_all=True) or []


def marcar_lembrete_contribuicao(pedido_id: int, lembrete: int) -> bool:
    """Reserva o lembrete ANTES de enviar (como a Música): duas varreduras simultâneas não mandam o mesmo e-mail.
    Retorna False se outra varredura já reservou."""
    coluna = {1: 'lembrete1_em', 2: 'lembrete2_em'}[lembrete]
    return bool(db.execute_query(
        f"UPDATE contribuicao_pedidos SET {coluna} = NOW() WHERE pedido_id = %s AND {coluna} IS NULL",
        (pedido_id,), return_rowcount=True))


# E-mails que a própria cliente provoca no site (migration 101). Por tipo: intervalo mínimo e máximo em 24h por pedido,
# máximo por IP em 1h (alto o bastante para IP de operadora compartilhado, o CGNAT do 4G) e o teto global por hora,
# que vem de fora (variável de ambiente) e protege a cota do Gmail do admin@.
LIMITES_ENVIO_EMAIL = {
    'reenvio_estante':      {'intervalo_min': 5, 'por_dia': 3, 'ip_hora': 20},
    'entrega_contribuicao': {'intervalo_min': None, 'por_dia': 1, 'ip_hora': 20},
    'lembrete_contribuicao': {'intervalo_min': None, 'por_dia': 2, 'ip_hora': None},  # beat, sem IP
}


def reservar_envio_email(tipo: str, pedido_id: int, ip: str, limite_global_hora: int) -> str:
    """Reserva um envio (tabela envios_email_site) se nenhum limite do tipo estourou. Retorna 'ok' ou o limite que
    barrou: 'recente' (intervalo), 'dia' (24h do pedido), 'ip' (1h do IP) ou 'global' (teto por hora do tipo).
    Checagem e gravação num só INSERT ... SELECT, sem trava: dois pedidos no mesmo instante podem passar os dois
    (aceito — o estouro é de uma unidade; a entrega já é única pela transição 1008 → 1009)."""
    lim = LIMITES_ENVIO_EMAIL[tipo]
    ip = (ip or '')[:45] or None
    checagens = [  # (motivo, condição que BARRA, parâmetros) — na ordem em que o motivo é informado
        ('recente', "SUM(pedido_id = %s AND criado_em > NOW() - INTERVAL %s MINUTE) > 0",
         (pedido_id, lim['intervalo_min'])) if lim['intervalo_min'] else None,
        ('dia', "SUM(pedido_id = %s AND criado_em > NOW() - INTERVAL 1 DAY) >= %s",
         (pedido_id, lim['por_dia'])) if lim['por_dia'] else None,
        ('ip', "SUM(ip <=> %s AND criado_em > NOW() - INTERVAL 1 HOUR) >= %s",
         (ip, lim['ip_hora'])) if lim['ip_hora'] else None,
        ('global', "SUM(criado_em > NOW() - INTERVAL 1 HOUR) >= %s", (limite_global_hora,)),
    ]
    checagens = [c for c in checagens if c]
    barra = ' OR '.join(f'({cond})' for _, cond, _ in checagens)
    params = tuple(p for _, _, ps in checagens for p in ps)
    gravou = db.execute_query(
        f"""INSERT INTO envios_email_site (tipo, pedido_id, ip)
            SELECT %s, %s, %s FROM DUAL
            WHERE NOT COALESCE((SELECT {barra} FROM envios_email_site
                                WHERE tipo = %s AND criado_em > NOW() - INTERVAL 1 DAY), FALSE)""",
        (tipo, pedido_id, ip) + params + (tipo,), return_rowcount=True)
    if gravou:
        return 'ok'
    for motivo, cond, ps in checagens:
        r = db.execute_query(
            f"""SELECT COALESCE(({cond}), FALSE) AS barra FROM envios_email_site
                WHERE tipo = %s AND criado_em > NOW() - INTERVAL 1 DAY""", ps + (tipo,), fetch_one=True)
        if r and r['barra']:
            return motivo
    return 'global'


def desfazer_envio_email(tipo: str, pedido_id: int) -> None:
    """A reserva foi feita mas o envio nem foi para a fila (Redis fora): devolve a vaga, senão ela fica barrada sem
    ter recebido nada."""
    db.execute_query("DELETE FROM envios_email_site WHERE tipo = %s AND pedido_id = %s ORDER BY id DESC LIMIT 1",
                     (tipo, pedido_id))


def busca_teste_contribuicao(produto_id: int, data_ini, data_fim) -> list:
    """Resultado do A/B da contribuição (admin, Analytics Web do produto): uma linha por braço com o funil e a receita dos
    cliques do período (contribuicao_pedidos.criado_em). Os cliques de QA/piloto (?contrib=, teste=1) vêm em linhas
    separadas (`teste` = True), depois das do A/B: acompanham o piloto sem entrar no resultado.

    Pago: braço estante = pedido 0/1000 do produto vinculado à entrega (checkout ?ref=) ou com o mesmo e-mail depois
    do clique; braço wpp = o próprio lead em estado 0 (comprovante aceito pela IA, não dinheiro recebido).
    Cada pagamento conta UMA vez por braço: a mesma cliente com duas entregas (celular e computador) e um pagamento
    só não vira duas vendas. Por isso a soma é feita aqui, não no SQL.

    Desempenho: o pagamento do braço estante sai de UMA consulta à parte, com duas buscas em UNION (pelo vínculo e
    pelo e-mail), cada uma no seu índice. Com as duas num OR dentro de uma subconsulta por clique, o MySQL varria os
    pedidos pagos do produto para cada clique (293 cliques × 9.341 pagos numa semana do Tempero → até 40 s, acima
    do timeout de 30 s do gunicorn)."""
    linhas = db.execute_query(
        """SELECT cp.pedido_id, cp.braco, cp.teste, cp.cliques, cp.nome_em, cp.audio1_play_em, cp.audio1_fim_em,
                  cp.email_em, cp.estante_em, cp.audio2_play_em, cp.checkout_em,
                  IF(cp.braco = 'wpp', p.data_pedido, NULL)       AS data_pedido,
                  IF(cp.braco = 'wpp', p.data_envio_pedido, NULL) AS data_envio_pedido,
                  IF(cp.braco = 'wpp' AND p.estado_id = 0, p.id, NULL) AS pago_id
           FROM contribuicao_pedidos cp
           JOIN pedidos p ON p.id = cp.pedido_id
           WHERE cp.produto_id = %s AND cp.criado_em BETWEEN %s AND %s""",
        (produto_id, data_ini, data_fim), fetch_all=True) or []
    # Braço estante: o 1º pedido pago (menor id) entre os vinculados à entrega e os do mesmo e-mail pagos depois do
    # clique — a mesma regra de antes, agora com cada busca no seu índice (pedidos_vinculados pela origem;
    # idx_pedidos_email_estado pelo e-mail).
    pagos_estante = {}
    if any(l['braco'] == 'estante' for l in linhas):
        for r in db.execute_query(
                """SELECT origem, MIN(pago_id) AS pago_id FROM (
                   SELECT cp.pedido_id AS origem, pg.id AS pago_id
                   FROM contribuicao_pedidos cp
                   JOIN pedidos_vinculados pv ON pv.pedido_id_origem = cp.pedido_id
                   JOIN pedidos pg ON pg.id = pv.pedido_id_adquirido
                   WHERE cp.produto_id = %s AND cp.criado_em BETWEEN %s AND %s AND cp.braco = 'estante'
                     AND pg.produto_id = cp.produto_id AND pg.estado_id IN (0, 1000) AND pg.id <> cp.pedido_id
                   UNION ALL
                   SELECT cp.pedido_id, pg.id
                   FROM contribuicao_pedidos cp
                   JOIN pedidos p ON p.id = cp.pedido_id
                   JOIN pedidos pg ON pg.email = p.email AND pg.estado_id IN (0, 1000)
                   WHERE cp.produto_id = %s AND cp.criado_em BETWEEN %s AND %s AND cp.braco = 'estante'
                     AND COALESCE(p.email, '') <> '' AND pg.produto_id = cp.produto_id AND pg.id <> p.id
                     AND pg.data_pagamento >= cp.criado_em
                   ) x GROUP BY origem""",
                (produto_id, data_ini, data_fim, produto_id, data_ini, data_fim), fetch_all=True) or []:
            pagos_estante[r['origem']] = r['pago_id']
        for l in linhas:
            if l['braco'] == 'estante':
                l['pago_id'] = pagos_estante.get(l['pedido_id'])
    marcos = {'nome': 'nome_em', 'audio1': 'audio1_play_em', 'audio1_fim': 'audio1_fim_em', 'email': 'email_em',
              'estante': 'estante_em', 'audio2': 'audio2_play_em', 'checkout': 'checkout_em',
              'conversas': 'data_pedido', 'receberam_link': 'data_envio_pedido'}
    por_braco, pagos = {}, {}
    for l in linhas:
        chave = (l['braco'], bool(l['teste']))
        t = por_braco.setdefault(chave, {'braco': l['braco'], 'teste': chave[1], 'cliques': 0, **{k: 0 for k in marcos}})
        t['cliques'] += int(l['cliques'] or 0)
        for k, coluna in marcos.items():
            t[k] += 1 if l[coluna] else 0
        if l['pago_id']:
            pagos.setdefault(chave, set()).add(l['pago_id'])
    valores = {}
    todos = sorted({i for ids in pagos.values() for i in ids})
    if todos:
        marcadores = ', '.join(['%s'] * len(todos))
        valores = {r['id']: float(r['valor_pago'] or 0) for r in db.execute_query(
            f"SELECT id, valor_pago FROM pedidos WHERE id IN ({marcadores})", tuple(todos), fetch_all=True) or []}
    for chave, t in por_braco.items():
        ids = pagos.get(chave, set())
        t['pagos'] = len(ids)
        t['receita'] = sum(valores.get(i, 0.0) for i in ids)
    ordem = [(b, teste) for teste in (False, True) for b in ('wpp', 'estante')]
    return [por_braco[k] for k in ordem if k in por_braco]


# --- Teste A/B da página em vídeo da Música (docs/MUSICA_VIDEO.md "Teste A/B", migration 129) ---------------------

def get_teste_landing(produto_id: int):
    """{'percentual_video', 'inicio', ...} do produto, ou None (teste nunca configurado = desligado)."""
    return db.execute_query("SELECT * FROM teste_landing WHERE produto_id = %s", (produto_id,), fetch_one=True)


def salvar_teste_landing(produto_id: int, percentual_video: int) -> None:
    """Grava o percentual (0-100). `inicio` marca a última vez que o teste saiu do 0 (o admin compara dali)."""
    percentual_video = max(0, min(100, int(percentual_video)))
    db.execute_query(
        """INSERT INTO teste_landing (produto_id, percentual_video, inicio)
           VALUES (%s, %s, IF(%s > 0, NOW(), NULL))
           ON DUPLICATE KEY UPDATE
             inicio = IF(VALUES(percentual_video) > 0 AND percentual_video = 0, NOW(), inicio),
             percentual_video = VALUES(percentual_video)""",
        (produto_id, percentual_video, percentual_video))


def get_variante_landing(pedido_id: int):
    linha = db.execute_query("SELECT variante_landing FROM pedidos WHERE id = %s", (pedido_id,), fetch_one=True)
    return linha['variante_landing'] if linha else None


def gravar_variante_landing(pedido_id: int, variante: str) -> None:
    """Grava a variante no rascunho só se ele ainda não tem (a do sorteio nunca troca); a de QA ('-forcado') sempre
    grava, para tirar o pedido do resultado. Só em rascunho (1003/1004): um pedido pago não muda de grupo."""
    db.execute_query(
        """UPDATE pedidos SET variante_landing = %s
           WHERE id = %s AND estado_id IN (1003, 1004)
             AND (variante_landing IS NULL OR %s LIKE '%%-forcado')""",
        (variante, pedido_id, variante))


def _nivel_quiz_teste(pagina, etapa) -> dict:
    """Até onde a visita foi, igual para as duas páginas. No vídeo (musica-video) 0–4 são da abertura e o quiz é
    10 + a posição; na de sempre (musica-v2) o quiz é 1–9. Letra (20/21), prévia (29/30) e compra (40+) iguais.
    Quem voltou por lembrete para a página de sempre (a linha passou para musica-v2) já tinha feito o quiz."""
    etapa = int(etapa) if etapa is not None else -1
    if pagina == 'musica-video':
        return {'play': etapa >= 1, 'abertura': etapa >= 3, 'quero_ver': etapa >= 4, 'quiz': etapa >= 11}
    passou = etapa >= 1   # na página de sempre não há abertura: chegar ao quiz já é ter passado por ela
    return {'play': passou, 'abertura': passou, 'quero_ver': passou, 'quiz': passou}


CANAIS_TESTE_LANDING = ('google', 'meta')   # a ordem das linhas na tela; 'todos' vem antes, 'outro' depois


def _canal_da_visita(v: dict) -> str:
    """De onde veio a visita sorteada, pelo próprio rascunho (não pelo cadastro da campanha): clique do Google
    (gclid/wbraid/gbraid) ou da Meta (fbc, ou campanha cadastrada como meta). O rascunho grava '' e não NULL."""
    if any((v.get(c) or '').strip() for c in ('gclid', 'wbraid', 'gbraid')):
        return 'google'
    if v.get('fbc') or v.get('plataforma') == 'meta':
        return 'meta'
    return 'outro'


def _dia_inteiro_de_teste(canal: str, dia, inicio_teste) -> bool:
    """O teste rodou o dia inteiro para este canal? Só então o custo do anúncio do dia se divide pelas visitas
    sorteadas: no dia em que o teste (ou o canal) entrou, parte das visitas da campanha não foi sorteada e o gasto do
    dia inteiro cairia sobre poucas visitas (a Meta entrou às 23h41 de 01/01: R$ 399 em 2 visitas)."""
    import datetime as _dt
    from musica.teste_video import CANAL_ENTROU_EM, TESTE_COMECOU_EM
    def data(valor):
        if isinstance(valor, _dt.datetime):
            return valor.date()
        if isinstance(valor, _dt.date):
            return valor
        return _dt.date.fromisoformat(str(valor)[:10])
    if dia is None:
        return True
    dia = data(dia)
    canal_entrou = CANAL_ENTROU_EM.get(canal) or TESTE_COMECOU_EM
    if dia <= data(canal_entrou):
        return False
    # o dia em que o teste foi (re)ligado; os dias antes dele com visitas sorteadas são de um período ligado anterior
    return not (inicio_teste and dia == data(inicio_teste))


def busca_teste_landing(produto_id: int, data_ini, data_fim, taxa_imposto: float = 7.3, inicio_teste=None) -> list:
    """Resultado do A/B da página em vídeo (admin, Analytics Web): uma linha por variante com o funil, as compras, os
    custos e o lucro das visitas do período (rascunhos com variante_landing, por data_contato_site). As linhas vêm
    por canal (`canal`: 'todos', 'google', 'meta', 'outro') — desde 01/2027 a Meta também é sorteada, e os públicos
    reagem diferente. As de QA ('-forcado') vêm no fim, só em 'todos' (`teste` = True).

    A compra é da VISITA, não da última página: música criada no rascunho (musicas.pedido_origem_id) e pedidos pagos
    dela (musica_pedidos + musicas.pedido_id) — quem voltou por lembrete conta para a variante em que foi sorteada.
    Custos: gerador da música (musica_geracoes, sem as devolvidas) e SMS (ref_tipo 'musica') das músicas da visita,
    convertidos na hora como no ROI (custos_variaveis). O clipe animado fica de fora (~R$ 2 por clipe).

    Anúncio (para o lucro): cada visita carrega o custo por visita da campanha dela NAQUELE dia = investimento do dia
    (orcamento_campanha) ÷ as visitas sorteadas da campanha no dia (com o teste ligado, toda visita de anúncio humana
    em /musica/ é sorteada; robô, pré-carregamento, QA e pedido do checkout ficam fora). Campanha e dia são os do
    rascunho: vale a campanha do último clique, mas o dia é o da criação do rascunho (o reaproveitado em 24 h por outro
    anúncio no dia seguinte fica no dia de antes — raro, aceito). Visita sem campanha (voltou pelo cookie) custa 0 e
    conta em `visitas_sem_campanha`. Visita de campanha sem investimento gravado no dia entra em `visitas_sem_custo` (a
    tela avisa) em vez de custo zero. Dia em que o teste (`inicio_teste`, o teste_landing.inicio) ou o canal
    (teste_video.CANAL_ENTROU_EM) entrou: sem custo de anúncio, em `visitas_dia_parcial` (o gasto do dia inteiro
    cairia sobre poucas visitas). Ainda saem altos: o dia em que o teste foi desligado no meio (não guardamos o fim)
    e anúncio que leva direto ao quiz (/musica/criar, sem sorteio).
    Lucro = receita − custos − anúncio − imposto (`taxa_imposto`% da receita, como no ROI)."""
    from custos_variaveis import (CREDITOS_KIE_SQL, GERACAO_DEVOLVIDA, cotacao_apiframe, usd_dos_creditos)
    from sms import config as config_sms
    filtro = ("FROM pedidos o WHERE o.produto_id = %s AND o.data_contato_site BETWEEN %s AND %s "
              "AND o.variante_landing IS NOT NULL")
    params = (produto_id, data_ini, data_fim)
    visitas = db.execute_query(
        f"""SELECT o.id, o.variante_landing AS variante, q.pagina, q.etapa, o.gclid, o.wbraid, o.gbraid, o.fbc,
                   o.campaignid, DATE(o.data_contato_site) AS dia, c.plataforma
            FROM pedidos o LEFT JOIN quiz_progresso q ON q.pedido_id = o.id
            LEFT JOIN campanhas c ON c.produto_id = o.produto_id AND c.campaignid = o.campaignid
            WHERE o.produto_id = %s AND o.data_contato_site BETWEEN %s AND %s AND o.variante_landing IS NOT NULL""",
        params, fetch_all=True) or []
    musicas = db.execute_query(
        f"""SELECT m.id, m.pedido_origem_id AS origem, m.status, m.liberada_em
            FROM musicas m WHERE m.pedido_origem_id IN (SELECT o.id {filtro})""",
        params, fetch_all=True) or []
    pagos = db.execute_query(
        f"""SELECT DISTINCT x.origem, pg.id, pg.valor_pago, pp.slug
            FROM (SELECT m.pedido_origem_id AS origem, mp.pedido_id
                  FROM musicas m JOIN musica_pedidos mp ON mp.musica_id = m.id
                  WHERE m.pedido_origem_id IN (SELECT o.id {filtro})
                  UNION
                  SELECT m.pedido_origem_id, m.pedido_id FROM musicas m
                  WHERE m.pedido_id IS NOT NULL AND m.pedido_origem_id IN (SELECT o.id {filtro})) x
            JOIN pedidos pg ON pg.id = x.pedido_id AND pg.estado_id = 1000
            LEFT JOIN produto_planos pp ON pp.id = pg.plano_id""",
        params + params, fetch_all=True) or []
    geracoes = db.execute_query(
        # Subconsulta: GERACAO_DEVOLVIDA e CREDITOS_KIE_SQL usam gerador/resultado sem tabela, e musicas também tem
        # uma coluna gerador (ambígua no JOIN direto).
        f"""SELECT origem, COUNT(*) AS geracoes,
                   SUM(IF({GERACAO_DEVOLVIDA}, 0, creditos)) AS creditos, {CREDITOS_KIE_SQL} AS creditos_kie
            FROM (SELECT g.gerador, g.resultado, g.creditos, m.pedido_origem_id AS origem
                  FROM musica_geracoes g JOIN musicas m ON m.id = g.musica_id
                  WHERE g.etapa = 'musica' AND m.pedido_origem_id IN (SELECT o.id {filtro})) x
            GROUP BY origem""",
        params, fetch_all=True) or []
    sms = db.execute_query(
        f"""SELECT m.pedido_origem_id AS origem, SUM(s.partes) AS partes
            FROM sms_envios s JOIN musicas m ON m.id = s.ref_id
            WHERE s.ref_tipo = 'musica' AND s.enviado_em IS NOT NULL
              AND m.pedido_origem_id IN (SELECT o.id {filtro})
            GROUP BY m.pedido_origem_id""",
        params, fetch_all=True) or []
    # anúncio: visitas sorteadas de cada campanha por dia (as dos dois grupos; sem QA) e o investimento do dia. Só as
    # sorteadas: robô (o pré-visualizador da Meta sem cookie abre um rascunho a cada acesso) e pedido aberto no
    # checkout também têm a campanha e baixariam o custo por visita.
    visitas_campanha = db.execute_query(
        """SELECT o.campaignid, DATE(o.data_contato_site) AS dia, COUNT(*) AS n
           FROM pedidos o WHERE o.produto_id = %s AND o.data_contato_site BETWEEN %s AND %s
             AND o.campaignid IS NOT NULL AND o.campaignid <> ''
             AND o.variante_landing IS NOT NULL AND o.variante_landing NOT LIKE '%%-forcado'
           GROUP BY o.campaignid, DATE(o.data_contato_site)""",
        params, fetch_all=True) or []
    investimentos = db.execute_query(
        """SELECT campaignid, data, valor_investido FROM orcamento_campanha
           WHERE produto_id = %s AND data BETWEEN DATE(%s) AND DATE(%s)""",
        params, fetch_all=True) or []
    total_visitas_dia = {(l['campaignid'], str(l['dia'])): int(l['n'] or 0) for l in visitas_campanha}
    investido_dia = {(l['campaignid'], str(l['data'])): float(l['valor_investido'] or 0) for l in investimentos}

    # o canal de cada campanha, pelas visitas dela que têm o sinal (uma visita da Meta sem fbc e sem o cadastro fica
    # 'outro', mas o gasto e o divisor são da campanha: o dia parcial também tem que ser)
    canal_da_campanha = {}
    for v in visitas:
        canal_v = _canal_da_visita(v)
        if canal_v != 'outro' and (v.get('campaignid') or '').strip():
            canal_da_campanha.setdefault(v['campaignid'].strip(), canal_v)

    def custo_da_visita(v, canal):
        """Custo do anúncio desta visita: 0.0 sem campanha (voltou pelo cookie do sorteio, sem clique — não há anúncio a
        cobrar); 'parcial' no dia em que o teste ou o canal entrou; None se tem campanha e ela ainda não tem
        investimento gravado no dia (a tela avisa)."""
        chave = ((v.get('campaignid') or '').strip(), str(v.get('dia')))
        if not chave[0]:
            return 0.0
        if not _dia_inteiro_de_teste(canal_da_campanha.get(chave[0], canal), v.get('dia'), inicio_teste):
            return 'parcial'
        if chave not in investido_dia or not total_visitas_dia.get(chave):
            return None
        return investido_dia[chave] / total_visitas_dia[chave]

    grupos_de = {}   # rascunho → chaves (variante, teste, canal) em que a visita conta
    grupos = {}
    for v in visitas:
        variante = v['variante'] or ''
        teste = variante.endswith('-forcado')
        base = variante.replace('-forcado', '')
        canal = _canal_da_visita(v)
        chaves = [(base, teste, 'todos')] + ([] if teste else [(base, teste, canal)])
        grupos_de[v['id']] = chaves
        nivel = _nivel_quiz_teste(v['pagina'], v['etapa'])
        anuncio = None if teste else custo_da_visita(v, canal)
        for chave in chaves:
            t = grupos.setdefault(chave, {
                'variante': chave[0], 'teste': teste, 'canal': chave[2], 'visitas': 0, 'play': 0, 'abertura': 0,
                'quero_ver': 0, 'quiz': 0, 'terminou_quiz': 0, 'previa': 0, 'checkout': 0, 'compraram': 0,
                'pedidos_pagos': 0, 'clipe': 0, 'receita': 0.0, 'geracoes': 0, 'custo_gerador': 0.0,
                'custo_sms': 0.0, 'custo_anuncio': 0.0, 'visitas_sem_custo': 0, 'visitas_sem_campanha': 0,
                'visitas_dia_parcial': 0})
            t['visitas'] += 1
            for k in ('play', 'abertura', 'quero_ver', 'quiz'):
                t[k] += 1 if nivel[k] else 0
            t['checkout'] += 1 if v['etapa'] is not None and int(v['etapa']) >= 40 and int(v['etapa']) != 41 else 0
            if not teste:
                if anuncio is None:
                    t['visitas_sem_custo'] += 1
                elif anuncio == 'parcial':
                    t['visitas_dia_parcial'] += 1
                else:
                    t['custo_anuncio'] += anuncio
                if not (v.get('campaignid') or '').strip():
                    t['visitas_sem_campanha'] += 1

    def por_visita(linhas):
        vistos = {}
        for l in linhas:
            if l['origem'] in grupos_de:
                vistos.setdefault(l['origem'], []).append(l)
        return vistos

    def grupos_da(origem):
        return [grupos[c] for c in grupos_de[origem]]

    for origem, ms in por_visita(musicas).items():
        for t in grupos_da(origem):
            t['terminou_quiz'] += 1
            t['previa'] += 1 if any(m['status'] == 'previa_pronta' or m['liberada_em'] for m in ms) else 0
    for origem, ps in por_visita(pagos).items():
        for t in grupos_da(origem):
            t['compraram'] += 1
            t['pedidos_pagos'] += len(ps)
            # planos com vídeo: clipe animado (junto ou avulso depois) ou o videoclipe de fotos
            t['clipe'] += 1 if any((p['slug'] or '').startswith('clipe') or p['slug'] == 'videoclipe' for p in ps) else 0
            t['receita'] += sum(float(p['valor_pago'] or 0) for p in ps)
    fator = cotacao_apiframe()['fator'] if geracoes else 0.0
    for origem, gs in por_visita(geracoes).items():
        for t in grupos_da(origem):
            for g in gs:
                t['geracoes'] += int(g['geracoes'] or 0)
                t['custo_gerador'] += usd_dos_creditos(int(g['creditos'] or 0), int(g['creditos_kie'] or 0)) * fator
    for origem, ss in por_visita(sms).items():
        for t in grupos_da(origem):
            t['custo_sms'] += sum(int(s['partes'] or 0) for s in ss) * config_sms.CUSTO_UNITARIO

    for t in grupos.values():
        t['custo'] = t['custo_gerador'] + t['custo_sms']
        t['margem'] = t['receita'] - t['custo']
        t['imposto'] = t['receita'] * float(taxa_imposto or 0) / 100
        t['lucro'] = t['margem'] - t['custo_anuncio'] - t['imposto']
        n = t['visitas']
        t['receita_visita'] = t['receita'] / n if n else 0.0
        t['margem_visita'] = t['margem'] / n if n else 0.0
        t['lucro_visita'] = t['lucro'] / n if n else 0.0
        t['ticket'] = t['receita'] / t['compraram'] if t['compraram'] else 0.0
    canais = ('todos',) + CANAIS_TESTE_LANDING + ('outro',)
    ordem = [(v, False, c) for c in canais for v in ('atual', 'video')] + \
            [(v, True, 'todos') for v in ('atual', 'video')]
    return [grupos[k] for k in ordem if k in grupos]


def busca_comparativo_variante_checkout(data_ini, data_fim) -> dict:
    """Compara v1 x v2 no período, pro piloto de cross-sell na estante (ver plano
    peaceful-seeking-pizza.md). A v1 é o controle do A/B — não tem seção de cross-sell — por
    isso só faz sentido medir visualização dela, não conversão; conversão de cross-sell só
    existe na v2 (todo pedido variante_checkout='v2' nasce do botão 'Comprar' do cross-sell,
    já que /pay2/<produto_id> só é alcançável a partir de lá).

    'pedidos_criados_v2' filtra por data_pedido, que só é gravada quando o cliente preenche
    nome/e-mail (finalizar_pedido_web/criar_pedido_web_unificado) — não na criação do rascunho
    em /pay2. Ou seja, mede quem preencheu os dados, não quem só visitou o checkout e abandonou
    antes disso (não há hoje um log de visualização de página de checkout, só da estante)."""
    visualizacoes = db.execute_query(
        """SELECT variante, COUNT(*) AS total
           FROM estante_visualizacoes
           WHERE criado_em BETWEEN %s AND %s
           GROUP BY variante""",
        (data_ini, data_fim), fetch_all=True
    ) or []
    views_por_variante = {row['variante']: row['total'] for row in visualizacoes}

    cross_sell = db.execute_query(
        """SELECT COUNT(*) AS pedidos_criados,
                  SUM(estado_id = 1000) AS pedidos_pagos,
                  SUM(CASE WHEN estado_id = 1000 THEN valor_pago ELSE 0 END) AS valor_total
           FROM pedidos
           WHERE variante_checkout = 'v2' AND data_pedido BETWEEN %s AND %s""",
        (data_ini, data_fim), fetch_one=True
    ) or {}

    views_v1 = views_por_variante.get('v1', 0)
    views_v2 = views_por_variante.get('v2', 0)
    pedidos_pagos = int(cross_sell.get('pedidos_pagos') or 0)
    valor_total = float(cross_sell.get('valor_total') or 0)

    return {
        'views_v1': views_v1,
        'views_v2': views_v2,
        'pedidos_criados_v2': int(cross_sell.get('pedidos_criados') or 0),
        'pedidos_pagos_v2': pedidos_pagos,
        'valor_total_v2': valor_total,
        'ticket_medio_v2': round(valor_total / pedidos_pagos, 2) if pedidos_pagos else 0.0,
        'taxa_conversao_v2': round(100 * pedidos_pagos / views_v2, 2) if views_v2 else 0.0,
    }


_PROVEDORES_VALIDOS = ('meta', 'wpp_web')
_PROVEDOR_CACHE_TTL_S = 60
_whatsapp_provedor_cache: dict = {}  # api_phone_number_id -> (provedor, expira_em_monotonic)


def _normalizar_provedor(provedor) -> str:
    return provedor if provedor in _PROVEDORES_VALIDOS else 'meta'


def get_provedor_numero(api_phone_number_id: str) -> str:
    """'meta' ou 'wpp_web' do número cadastrado em telefones_produto.
    Número vazio ou não cadastrado cai em 'meta' (comportamento anterior à coluna).
    Falha de banco NÃO vira 'meta': adivinhar mandaria o token do gateway para a Graph API (ou o inverso).
    Com valor vencido em cache, ele é reaproveitado (stale-if-error); sem cache, a exceção propaga.
    Cache curto (TTL) em vez de permanente: editar o provedor no admin vale em até um minuto em todos
    os processos (gunicorn e workers Celery), sem reiniciar nada."""
    if not api_phone_number_id:
        return 'meta'
    agora = time.monotonic()
    em_cache = _whatsapp_provedor_cache.get(api_phone_number_id)
    if em_cache and em_cache[1] > agora:
        return em_cache[0]
    try:
        row = db.execute_query(
            "SELECT provedor FROM telefones_produto WHERE api_phone_number_id = %s LIMIT 1",
            (api_phone_number_id,), fetch_one=True
        )
    except Exception as e:
        if em_cache:
            logging.getLogger(__name__).warning(
                f"[WHATSAPP-PROVEDOR] ⚠️ Banco indisponível; usando provedor em cache de {api_phone_number_id}: {e}")
            return em_cache[0]
        raise
    provedor = _normalizar_provedor(row.get('provedor') if row else None)
    _whatsapp_provedor_cache[api_phone_number_id] = (provedor, agora + _PROVEDOR_CACHE_TTL_S)
    return provedor


def get_whatsapp_api_url(api_phone_number_id: str) -> str:
    """URL base (com barra final) para falar com o número: gateway WhatsApp Web para provedor
    'wpp_web', Graph API da Meta para o resto. Lança ValueError se o número é wpp_web mas
    WPP_WEB_API_URL não está configurada."""
    if get_provedor_numero(api_phone_number_id) != 'wpp_web':
        return WHATSAPP_API_URL
    if not WPP_WEB_API_URL:
        raise ValueError(
            f"[WHATSAPP-URL] ❌ Número {api_phone_number_id} é provedor 'wpp_web' mas WPP_WEB_API_URL não está "
            f"definida no .env (ex.: http://api-wpp-web:3100/v24.0/)."
        )
    return WPP_WEB_API_URL if WPP_WEB_API_URL.endswith('/') else WPP_WEB_API_URL + '/'


_whatsapp_token_cache: dict = {}  # api_phone_number_id -> token string resolvido


def get_token_env_key(api_phone_number_id: str) -> str:
    """Retorna o nome da variável de ambiente (token_env_key) cadastrada em
    telefones_produto para o phone_number_id dado, sem resolver o valor do token.
    Lança ValueError se o número não estiver cadastrado.
    """
    if not api_phone_number_id:
        return 'WHATSAPP_ACCESS_TOKEN'

    row = db.execute_query(
        "SELECT token_env_key FROM telefones_produto WHERE api_phone_number_id = %s LIMIT 1",
        (api_phone_number_id,), fetch_one=True
    )
    if not row:
        raise ValueError(
            f"[WHATSAPP-TOKEN] ❌ phone_number_id '{api_phone_number_id}' não encontrado em telefones_produto. "
            f"Cadastre o número no admin (produto → Números WhatsApp) e preencha o campo API phone_number_id."
        )
    return row.get('token_env_key') or 'WHATSAPP_ACCESS_TOKEN'


def get_whatsapp_token(api_phone_number_id: str) -> str:
    """Retorna o token WhatsApp correto para o phone_number_id dado, com cache em memória.
    Lança ValueError com mensagem clara se o número não estiver cadastrado ou o token não estiver no .env.
    """
    if not api_phone_number_id:
        token = os.getenv('WHATSAPP_ACCESS_TOKEN', '')
        if not token:
            raise ValueError("[WHATSAPP-TOKEN] ❌ WHATSAPP_ACCESS_TOKEN não está configurado no .env")
        return token

    if api_phone_number_id not in _whatsapp_token_cache:
        key = get_token_env_key(api_phone_number_id)
        token = os.getenv(key)
        if not token:
            raise ValueError(
                f"[WHATSAPP-TOKEN] ❌ Variável de ambiente '{key}' não está definida no .env. "
                f"Configure o token da conta WhatsApp associada ao número {api_phone_number_id}."
            )
        _whatsapp_token_cache[api_phone_number_id] = token

    return _whatsapp_token_cache[api_phone_number_id]


def phone_number_id_cadastrado(api_phone_number_id: str) -> bool:
    """Verifica se o phone_number_id está registrado em telefones_produto, sem resolver o token.
    Em caso de falha no banco, loga o erro e retorna False (fail-safe: bloqueia a mensagem).
    """
    if not api_phone_number_id:
        return False
    try:
        row = db.execute_query(
            "SELECT 1 FROM telefones_produto WHERE api_phone_number_id = %s LIMIT 1",
            (api_phone_number_id,), fetch_one=True
        )
        return row is not None
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(
            f"[WHATSAPP-TOKEN] ❌ Falha ao verificar phone_number_id '{api_phone_number_id}' no banco: {e}"
        )
        return False


_CACHE_SO_AVISOS = {'quando': 0.0, 'ids': frozenset()}


def numero_so_avisos(api_phone_number_id: str) -> bool:
    """O número só envia avisos (responde_mensagens = 0)? O webhook entrega o que chega dele para o produto dono
    (ex.: Música), sem lead nem IA. Cache de 60 s: roda a cada mensagem recebida. Falha no banco = False (segue o
    caminho de sempre só se nunca leu; com leitura anterior, segue com ela — um erro passageiro não pode mandar o
    número da Música para o fluxo de venda)."""
    import time
    if not api_phone_number_id:
        return False
    if time.time() - _CACHE_SO_AVISOS['quando'] > 60:
        try:
            linhas = db.execute_query("SELECT api_phone_number_id FROM telefones_produto WHERE responde_mensagens = 0 "
                                      "AND api_phone_number_id IS NOT NULL", fetch_all=True) or []
            _CACHE_SO_AVISOS['ids'] = frozenset(str(l['api_phone_number_id']) for l in linhas)
            _CACHE_SO_AVISOS['quando'] = time.time()
        except Exception as e:
            import logging
            logging.getLogger(__name__).error(f"[WHATSAPP] Falha ao ler os números só de avisos: {e}")
    return str(api_phone_number_id) in _CACHE_SO_AVISOS['ids']


def buscar_status_numero_empresa(api_phone_number_id: str):
    """Telefone e status_api do chip cadastrado em telefones_produto pelo api_phone_number_id.
    None se api_phone_number_id vazio ou não cadastrado (excluído da base)."""
    if not api_phone_number_id:
        return None
    query = """
        SELECT telefone, status_api
        FROM telefones_produto
        WHERE api_phone_number_id = %s
        LIMIT 1
    """
    return db.execute_query(query, (api_phone_number_id,), fetch_one=True)


def numero_empresa_operacional(api_phone_number_id: str) -> bool:
    """True se o chip ainda está cadastrado em telefones_produto e sem status de problema
    (mesmo critério do badge em numeros_whatsapp.html: status_api preenchido e != 'CONNECTED'
    bloqueia; status_api NULL — nunca checado — não bloqueia)."""
    info = buscar_status_numero_empresa(api_phone_number_id)
    if info is None:
        return False
    status = info.get('status_api')
    return not status or status == 'CONNECTED'


def get_phone_number_id_produto(produto_id: int):
    """Retorna o api_phone_number_id (ID da API Meta) associado ao produto ou None. Número só de avisos
    (responde_mensagens = 0, ex.: Música) não conta: texto livre dos fluxos não pode sair por ele."""
    row = db.execute_query(
        "SELECT api_phone_number_id FROM telefones_produto WHERE produto_id = %s AND api_phone_number_id IS NOT NULL "
        "AND responde_mensagens = 1 LIMIT 1",
        (produto_id,), fetch_one=True
    )
    return row['api_phone_number_id'] if row else None


def da_url(valor) -> str:
    """Valor de campanha que veio da URL ou do corpo (o cliente escolhe o texto): no máximo os 255 das colunas
    VARCHAR(255) de pedidos — maior que isso o INSERT falharia (MySQL em modo estrito) e a landing daria 500. Os de
    verdade têm bem menos (gclid/wbraid ~100 caracteres)."""
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        valor = str(valor)   # número no corpo JSON (ex.: campaignid) vale como texto, como antes
    return valor[:255] if isinstance(valor, str) else ''



def criar_pedido_web_inicial(produto_id: int, estado_id: int, dns_origem: str = '',
                             gclid: str = '', campaignid: str = '', adgroupid: str = '',
                             creative: str = '', matchtype: str = '',
                             device: str = '', placement: str = '',
                             video_id: str = '', fbc: str = None,
                             wbraid: str = '', gbraid: str = '') -> int:
    """
    Cria um pedido em `pedidos` numa etapa anterior à identificação do cliente
    (estado_id 1004 = chegou na página de vendas, ou 1003 = chegou no checkout) — sem
    contact_phone/contact_name/email, só dados de campanha. Mesma ideia de `criar_pedido`
    (fluxo WhatsApp, que cria o pedido no clique do botão, antes de qualquer conversa).
    Retorna o id.
    """
    guid = secrets.token_urlsafe(6)
    return db.execute_query(
        """INSERT INTO pedidos
             (produto_id, guid, valor_pago, estado_id, fluxo_inicial, gclid, wbraid, gbraid, fbc,
              data_ultima_atualizacao, data_contato_site,
              dns_origem, campaignid, adgroupid, creative, matchtype, device, placement, video_id)
           VALUES (%s, %s, 0.0, %s, 'web', %s, %s, %s, %s,
                   CURRENT_TIMESTAMP, CURRENT_TIMESTAMP,
                   %s, %s, %s, %s, %s, %s, %s, %s)""",
        (produto_id, guid, estado_id, da_url(gclid), da_url(wbraid), da_url(gbraid), fbc,
         dns_origem or '', da_url(campaignid), da_url(adgroupid), da_url(creative),
         da_url(matchtype), da_url(device), da_url(placement), da_url(video_id))
    )


def atualizar_campanha_rascunho(pedido_id: int, gclid: str = '', campaignid: str = '', adgroupid: str = '',
                                creative: str = '', matchtype: str = '', device: str = '', placement: str = '',
                                video_id: str = '', fbc: str = None, wbraid: str = '', gbraid: str = '') -> None:
    """Visita nova de anúncio num pedido rascunho já existente (1004/1003, mesmo cookie): passa a valer a
    campanha do último clique — é o gclid/wbraid/gbraid (Google) ou o fbc (Meta) que volta para o canal na venda
    (padrão do Ads; sem isso, quem volta por outro anúncio teria a venda creditada ao primeiro). Os quatro são
    regravados juntos: o clique novo apaga o do outro canal (a venda vai para um só)."""
    db.execute_query(
        """UPDATE pedidos SET gclid = %s, wbraid = %s, gbraid = %s, fbc = %s, campaignid = %s, adgroupid = %s,
                  creative = %s, matchtype = %s, device = %s, placement = %s, video_id = %s
           WHERE id = %s AND estado_id IN (1004, 1003)""",
        (da_url(gclid), da_url(wbraid), da_url(gbraid), fbc, da_url(campaignid), da_url(adgroupid),
         da_url(creative), da_url(matchtype), da_url(device),
         da_url(placement), da_url(video_id), pedido_id))


def get_pedido_nao_finalizado(pedido_id: int, produto_id: int):
    """Retorna o pedido se ele ainda estiver numa etapa pré-identificação (1004 ou 1003),
    restrito ao produto informado — evita reaproveitar/atualizar pedido de outro produto ou
    um pedido que já foi finalizado (protege a troca de order bump após já ter finalizado:
    ver `finalizar_pedido_web`)."""
    return db.execute_query(
        "SELECT * FROM pedidos WHERE id = %s AND produto_id = %s AND estado_id IN (1004, 1003)",
        (pedido_id, produto_id), fetch_one=True
    )


def get_pedido_cartao_para_retry(pedido_id: int, produto_id: int):
    """Igual a get_pedido_nao_finalizado, mas também aceita 1006 (cartão negado numa tentativa
    anterior) — permite ao cliente tentar outro cartão reaproveitando o mesmo pedido, em vez de
    criar um pedido novo a cada tentativa negada (o que deixaria 'lixo' de pedidos 1005/1006
    órfãos). Usado só pelo fluxo de cartão; get_pedido_nao_finalizado continua igual pro Pix."""
    return db.execute_query(
        "SELECT * FROM pedidos WHERE id = %s AND produto_id = %s AND estado_id IN (1004, 1003, 1006, 1007)",
        (pedido_id, produto_id), fetch_one=True
    )


def avancar_pedido_web(pedido_id: int, estado_id: int) -> None:
    """Avança um pedido ainda não finalizado (1004→1003) sem recriar a linha."""
    db.execute_query(
        """UPDATE pedidos SET estado_id = %s, data_ultima_atualizacao = CURRENT_TIMESTAMP
           WHERE id = %s AND estado_id IN (1004, 1003)""",
        (estado_id, pedido_id)
    )


def finalizar_pedido_web(pedido_id: int, phone_number_id: str, contact_phone: str,
                         contact_name: str, email: str) -> bool:
    """
    Preenche a identidade do cliente num pedido já existente (1004/1003) e avança pra 1001
    (Pedido web criado) — usado quando o cliente chegou na landing/checkout antes de finalizar.
    Só atualiza se o pedido ainda estiver em 1004/1003 (WHERE protege contra reaproveitar um
    pedido que já foi adiante, ex: cliente quer trocar de order bump depois de já ter gerado um
    PIX — nesse caso o caminho correto é criar um pedido novo via `criar_pedido_web_unificado`).
    Retorna True se atualizou alguma linha, False caso o pedido não estivesse mais em 1004/1003.
    """
    _contact_phone = contact_phone or ''
    linhas = db.execute_query(
        """UPDATE pedidos
           SET phone_number_id = %s, contact_phone = %s, contact_name = %s, contact_to = %s,
               email = %s, estado_id = 1001, data_pedido = CURRENT_TIMESTAMP,
               data_ultima_atualizacao = CURRENT_TIMESTAMP
           WHERE id = %s AND estado_id IN (1004, 1003)""",
        (phone_number_id or '', _contact_phone, contact_name or '', _contact_phone or None,
         email or '', pedido_id),
        return_rowcount=True
    )
    return bool(linhas)


def criar_pedido_web_unificado(produto_id: int, phone_number_id: str,
                               contact_phone: str, contact_name: str,
                               dns_origem: str = '',
                               email: str = '', gclid: str = '',
                               campaignid: str = '', adgroupid: str = '',
                               creative: str = '', matchtype: str = '',
                               device: str = '', placement: str = '',
                               video_id: str = '', fbc: str = None,
                               wbraid: str = '', gbraid: str = '') -> int:
    """Cria pedido em `pedidos` com estado 1001 (Pedido web criado). Retorna o id."""
    _contact_phone = contact_phone or ''
    guid = secrets.token_urlsafe(6)
    return db.execute_query(
        """INSERT INTO pedidos
             (produto_id, guid, valor_pago, estado_id, fluxo_inicial, gclid, wbraid, gbraid, fbc,
              data_ultima_atualizacao, data_contato_site, data_pedido,
              phone_number_id, contact_phone, contact_name, contact_to, email,
                dns_origem,
              campaignid, adgroupid, creative, matchtype, device, placement, video_id)
           VALUES (%s, %s, 0.0, 1001, 'web', %s, %s, %s, %s,
                   CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP,
                   %s, %s, %s, %s, %s,
                    %s,
                   %s, %s, %s, %s, %s, %s, %s)""",
        (produto_id, guid, da_url(gclid), da_url(wbraid), da_url(gbraid), fbc,
         phone_number_id or '', _contact_phone, contact_name or '', _contact_phone or None, email or '',
            dns_origem or '',
         da_url(campaignid), da_url(adgroupid), da_url(creative),
         da_url(matchtype), da_url(device), da_url(placement), da_url(video_id))
    )


def atualizar_pedido_solicitacao_bb(pedido_id: int, numero_solicitacao_bb: str,
                                    url_bbpay: str = '', qr_code_pix: str = '',
                                    expiracao: str = '') -> None:
    """Salva dados da solicitação BB Pay e avança estado para 1002 (Aguardando pagamento)."""
    db.execute_query(
        """UPDATE pedidos
           SET estado_id = 1002,
               numero_solicitacao_bb = %s,
               url_bbpay = %s,
               qr_code_pix = %s,
               expiracao_solicitacao_bb = %s,
               data_ultima_atualizacao = CURRENT_TIMESTAMP
           WHERE id = %s""",
        (numero_solicitacao_bb, url_bbpay or '', qr_code_pix or '',
         expiracao or None, pedido_id)
    )


def get_pedido_by_solicitacao_bb(numero_solicitacao_bb: str):
    """Retorna pedido pelo txid BB Pay ou None."""
    return db.execute_query(
        "SELECT * FROM pedidos WHERE numero_solicitacao_bb = %s",
        (numero_solicitacao_bb,), fetch_one=True
    )


def confirmar_pagamento_web(pedido_id: int, valor: float, nome_pagador: str = '',
                            cpf_cnpj_pagador: str = '', valor_liquido: float = None,
                            data_repasse: str = None, e2e_id: str = '',
                            metodo_pagamento: str = None) -> bool:
    """
    Confirma pagamento web: avança para estado 1000 e registra dados do pagador.
    `metodo_pagamento` só é gravado quando informado (ex.: 'hotmart'); PIX e cartão não passam e nada muda.

    O `WHERE ... AND estado_id != 1000` torna a operação atômica (compare-and-swap): se duas
    chamadas concorrentes (ex: polling do cliente e o sweep de resiliência) tentarem confirmar
    o mesmo pedido ao mesmo tempo, só uma delas efetivamente atualiza a linha. Retorna True só
    para quem "ganhou" — quem chama deve usar isso pra decidir se dispara a entrega (evita
    e-mail duplicado).
    """
    linhas = db.execute_query(
        """UPDATE pedidos
           SET estado_id = 1000,
               valor_pago = %s,
               nome_pagador = %s,
               cpf_cnpj_pagador = %s,
               valor_liquido_pagamento = %s,
               data_repasse = %s,
               e2e_id = %s,
               metodo_pagamento = COALESCE(%s, metodo_pagamento),
               data_pagamento = CURRENT_TIMESTAMP,
               data_ultima_atualizacao = CURRENT_TIMESTAMP
           WHERE id = %s AND estado_id != 1000""",
        (valor, nome_pagador or '', cpf_cnpj_pagador or '',
         valor_liquido, data_repasse, e2e_id or '', metodo_pagamento, pedido_id),
        return_rowcount=True
    )
    return bool(linhas)


def marcar_ebook_enviado(pedido_id: int) -> None:
    """Registra o momento em que o ebook foi enviado via WhatsApp."""
    db.execute_query(
        """UPDATE pedidos
           SET data_envio_ebook = CURRENT_TIMESTAMP,
               data_ultima_atualizacao = CURRENT_TIMESTAMP
           WHERE id = %s""",
        (pedido_id,)
    )


# ── pagamento com cartão de crédito (Cielo) ────────────────────────────────────

def get_config_cartao_produto(produto_id: int):
    """Config de cartão do produto (max_parcelas, parcelas_sem_juros, taxa_juros_mensal,
    soft_descriptor), só se ativa. None se o produto não aceita cartão."""
    return db.execute_query(
        "SELECT * FROM config_cartao_produto WHERE produto_id = %s AND ativo = 1",
        (produto_id,), fetch_one=True
    )


def get_config_cartao_produto_admin(produto_id: int):
    """Igual a get_config_cartao_produto, mas sem filtrar por `ativo` — usado na tela de
    admin pra mostrar/editar a config mesmo quando desativada."""
    return db.execute_query(
        "SELECT * FROM config_cartao_produto WHERE produto_id = %s",
        (produto_id,), fetch_one=True
    )


def salvar_config_cartao_produto(produto_id: int, ativo: bool, max_parcelas: int,
                                 parcelas_sem_juros: int, taxa_juros_mensal: float,
                                 soft_descriptor: str) -> None:
    """Cria ou atualiza a config de cartão do produto (1 linha por produto)."""
    db.execute_query(
        """INSERT INTO config_cartao_produto
               (produto_id, ativo, max_parcelas, parcelas_sem_juros, taxa_juros_mensal, soft_descriptor)
           VALUES (%s, %s, %s, %s, %s, %s)
           ON DUPLICATE KEY UPDATE
               ativo = VALUES(ativo), max_parcelas = VALUES(max_parcelas),
               parcelas_sem_juros = VALUES(parcelas_sem_juros),
               taxa_juros_mensal = VALUES(taxa_juros_mensal),
               soft_descriptor = VALUES(soft_descriptor)""",
        (produto_id, int(ativo), max_parcelas, parcelas_sem_juros, taxa_juros_mensal, soft_descriptor)
    )


def avancar_pedido_cartao_aguardando(pedido_id: int) -> None:
    """Marca o pedido como 'prestes a chamar a Cielo' (estado 1005) e método='cartao'.
    Chamado ANTES da chamada HTTP — é o estado intermediário que permite ao sweep de
    reconciliação achar pedidos presos mesmo se a chamada travar antes de qualquer resposta."""
    db.execute_query(
        """UPDATE pedidos
           SET estado_id = 1005, metodo_pagamento = 'cartao',
               data_ultima_atualizacao = CURRENT_TIMESTAMP
           WHERE id = %s""",
        (pedido_id,)
    )


def marcar_pedido_cartao_negado(pedido_id: int) -> bool:
    """CAS: só avança 1005→1006 (evita sobrescrever um pedido que outra chamada concorrente
    já confirmou como pago). Retorna True se atualizou."""
    linhas = db.execute_query(
        """UPDATE pedidos SET estado_id = 1006, data_ultima_atualizacao = CURRENT_TIMESTAMP
           WHERE id = %s AND estado_id = 1005""",
        (pedido_id,), return_rowcount=True
    )
    return bool(linhas)


def criar_tentativa_pagamento_cartao(pedido_id: int, merchant_order_id: str,
                                     valor_original: float, valor: float, parcelas: int,
                                     bandeira: str, cartao_mascarado: str, nome_titular: str,
                                     request_json: dict, origem: str = 'sop') -> int:
    """Grava a tentativa ANTES de chamar a Cielo (payment_id ainda NULL) — garante rastro de
    auditoria mesmo se a chamada HTTP nunca responder. `request_json` já deve vir SEM
    CardNumber/SecurityCode/PaymentToken. `origem` = tipo da credencial (migration 105).
    Retorna o id da linha."""
    import json as _json
    return db.execute_query(
        """INSERT INTO pagamento_cartao
               (pedido_id, merchant_order_id, valor_original, valor, parcelas, origem,
                bandeira, cartao_mascarado, nome_titular, request_json)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (pedido_id, merchant_order_id, valor_original, valor, parcelas, origem,
         bandeira, cartao_mascarado, nome_titular,
         _json.dumps(request_json, ensure_ascii=False))
    )


def atualizar_tentativa_pagamento_cartao(tentativa_id: int, payment_id: str = None,
                                         tid: str = None, authorization_code: str = None,
                                         status_cielo: int = None, return_code: str = None,
                                         return_message: str = None, categoria_erro: str = None,
                                         response_json: dict = None, bandeira: str = None,
                                         cartao_mascarado: str = None) -> None:
    """Completa a linha de auditoria com o resultado da chamada à Cielo (aprovado ou negado).
    `return_code`/`return_message` são o dado técnico — nunca exibidos ao cliente, só usados
    aqui e no log. `bandeira` é opcional (Payment.CreditCard.Brand da própria resposta da
    Cielo, já em lowercase) — sobrescreve o palpite pré-envio com a fonte definitiva;
    `COALESCE` mantém o valor já gravado quando não vier nada aqui (nunca reseta pra NULL).
    `cartao_mascarado` idem: com o SOP o número só existe na Cielo, que o devolve mascarado."""
    import json as _json
    db.execute_query(
        """UPDATE pagamento_cartao
           SET payment_id = %s, tid = %s, authorization_code = %s, status_cielo = %s,
               return_code = %s, return_message = %s, categoria_erro = %s, response_json = %s,
               bandeira = COALESCE(%s, bandeira),
               cartao_mascarado = COALESCE(%s, cartao_mascarado)
           WHERE id = %s""",
        (payment_id, tid, authorization_code, status_cielo, return_code, return_message,
         categoria_erro,
         _json.dumps(response_json, ensure_ascii=False) if response_json is not None else None,
         bandeira, cartao_mascarado,
         tentativa_id)
    )


def get_ultima_tentativa_pagamento_cartao(pedido_id: int):
    """Tentativa de pagamento com cartão mais recente do pedido (para reconciliação)."""
    return db.execute_query(
        "SELECT * FROM pagamento_cartao WHERE pedido_id = %s ORDER BY id DESC LIMIT 1",
        (pedido_id,), fetch_one=True
    )


def get_bandeira_bin_cache(bin_numero: str):
    """Linha de cache pra esse BIN, ou None se ainda não foi consultado (cache miss —
    diferente de bandeira=NULL, que é um cache hit onde a bandeira não tem ícone)."""
    return db.execute_query(
        "SELECT bandeira FROM bandeira_bin WHERE bin = %s",
        (bin_numero,), fetch_one=True
    )


def salvar_bandeira_bin_cache(bin_numero: str, bandeira: str = None, card_type: str = None,
                              issuer: str = None, foreign_card: bool = None,
                              corporate_card: bool = None, prepaid: bool = None) -> None:
    """Grava o resultado da Consulta BIN da Cielo (mesmo quando bandeira é NULL — é um
    resultado de cache válido). INSERT IGNORE: BIN é chave primária, não sobrescreve se já
    existir (evita corrida entre chamadas concorrentes pro mesmo BIN)."""
    db.execute_query(
        """INSERT IGNORE INTO bandeira_bin
               (bin, bandeira, card_type, issuer, foreign_card, corporate_card, prepaid)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (bin_numero, bandeira, card_type, issuer, foreign_card, corporate_card, prepaid)
    )


def buscar_pedidos_aguardando_cartao_cielo() -> list:
    """Pedidos em 1005 (aguardando autorização Cielo) há mais de 5 minutos — candidatos ao
    sweep de reconciliação do Celery Beat. Limite de 30 dias: pedidos mais antigos já
    serão marcados como 1007 pelo reconciliar_cartao()."""
    return db.execute_query(
        """SELECT id FROM pedidos
           WHERE estado_id = 1005
             AND data_ultima_atualizacao < NOW() - INTERVAL 5 MINUTE
             AND data_ultima_atualizacao > NOW() - INTERVAL 30 DAY""",
        fetch_all=True
    ) or []


def marcar_pedido_nao_processado(pedido_id: int) -> bool:
    """CAS: 1005 → 1007. Retorna True se ganhou a corrida."""
    linhas = db.execute_query(
        """UPDATE pedidos SET estado_id = 1007, data_ultima_atualizacao = CURRENT_TIMESTAMP
           WHERE id = %s AND estado_id = 1005""",
        (pedido_id,), return_rowcount=True
    )
    return bool(linhas)


def buscar_idade_pedido(pedido_id: int):
    """Retorna timedelta desde data_ultima_atualizacao do pedido, ou None se não encontrado."""
    from datetime import timedelta
    row = db.execute_query(
        "SELECT TIMESTAMPDIFF(SECOND, data_ultima_atualizacao, NOW()) AS segundos FROM pedidos WHERE id = %s",
        (pedido_id,), fetch_one=True
    )
    return timedelta(seconds=row['segundos']) if row else None


# ── pagamento_pix ─────────────────────────────────────────────────────────────

def listar_chaves_pix_produto(produto_id) -> list:
    """Lista todas as chaves PIX de um produto (ativas e inativas)."""
    return db.execute_query(
        "SELECT id, chave_pix, ativo, para_venda_web, tenant_slug, criado_em FROM chaves_pix_produto WHERE produto_id = %s ORDER BY criado_em DESC",
        (produto_id,),
        fetch_all=True,
    ) or []


class ChavePixEmOutroProduto(Exception):
    """A chave já está ativa em outro produto — o PIX recebido seria atribuído ao produto errado."""


def adicionar_chave_pix_produto(produto_id, chave_pix: str, tenant_slug: str = 'lsn-livros') -> str:
    """
    Cadastra uma chave PIX no produto e diz o que aconteceu:
      'adicionada' — chave nova no produto;
      'reativada'  — já existia desativada (UNIQUE produto+chave): volta ativa, com a conta BB
                     escolhida e sem a marca de QR web (quem decide isso é o botão "Usar no QR web");
      'ja_ativa'   — já estava ativa: nada muda (nem a conta BB, que confirma os pedidos web).
    Levanta ChavePixEmOutroProduto se a chave está ativa em outro produto: o PIX recebido é ligado
    ao produto pela chave (busca_chaves_pix_produtos), e duas ativas deixam a atribuição ao acaso.
    Antes era INSERT IGNORE: a chave desativada era ignorada em silêncio e o admin dizia "sucesso".
    """
    chave_pix = chave_pix.strip()
    atual = db.execute_query(
        "SELECT id, ativo FROM chaves_pix_produto WHERE produto_id = %s AND chave_pix = %s",
        (produto_id, chave_pix), fetch_one=True,
    )
    if atual and atual['ativo']:
        return 'ja_ativa'
    outro = db.execute_query(
        "SELECT produto_id FROM chaves_pix_produto WHERE chave_pix = %s AND ativo = 1 AND produto_id <> %s LIMIT 1",
        (chave_pix, produto_id), fetch_one=True,
    )
    if outro:
        raise ChavePixEmOutroProduto(
            f'a chave já está ativa no produto #{outro["produto_id"]} — desative-a lá antes')
    if atual:
        db.execute_query(
            "UPDATE chaves_pix_produto SET ativo = 1, tenant_slug = %s, para_venda_web = 0 WHERE id = %s",
            (tenant_slug, atual['id']),
        )
        return 'reativada'
    db.execute_query(
        "INSERT INTO chaves_pix_produto (produto_id, chave_pix, tenant_slug) VALUES (%s, %s, %s)",
        (produto_id, chave_pix, tenant_slug),
    )
    return 'adicionada'


def desativar_chave_pix_produto(chave_id: int):
    """Soft-delete: marca a chave como inativa (mantém histórico)."""
    db.execute_query(
        "UPDATE chaves_pix_produto SET ativo = 0 WHERE id = %s",
        (chave_id,),
    )


def busca_financeiro_produto(produto_id, data_ini, data_fim, fluxo_inicial: str = 'todos', forma: str = 'todos',
                             plano: str = 'todos') -> dict:
    """
    Retorna resumo e lista de transações do produto no período.

    Fonte de verdade: tabelas de pagamento (pagamento_pix / pagamento_cartao / devolucoes_pix),
    não pedidos. fluxo_inicial ('web', 'wpp') vem do campo homônimo em pedidos para PIX
    vinculado e cartão; PIX sem pedido é sempre 'wpp'.

    Leg 1: PIX sem pedido (WhatsApp/orgânico) — pedido_id IS NULL
    Leg 2: PIX com pedido — fluxo_inicial do pedido (suporta web e wpp com QR estático)
    Leg 3: Cartão aprovado (status_cielo=2) — sempre web
    Leg 4: Devoluções PIX — valor negativo, filtradas por horario_liquidacao

    `plano_id` de cada linha: o plano do pedido; sem pedido (PIX do WhatsApp) ou pedido de antes da
    migration 085, o plano padrão do produto; devolução, o do PIX devolvido. `plano` ('todos' ou um id)
    filtra o resumo e a lista, como a origem.
    """
    padrao = db.execute_query("SELECT id FROM produto_planos WHERE produto_id = %s AND padrao = 1",
                              (produto_id,), fetch_one=True)
    padrao_id = padrao['id'] if padrao else None
    transacoes = db.execute_query(
        """SELECT pp.horario, pp.valor, pp.chave_pix, pp.cpf_cnpj, pp.nome_pagador,
                  pp.txid, pp.e2e_id,
                  pp.nfe_emitida_id,
                  ne.c_stat       AS nfe_c_stat,
                  ne.chave_acesso AS nfe_chave_acesso,
                  'wpp'           AS fluxo_inicial,
                  'pix'           AS forma,
                  %s AS plano_id
           FROM pagamento_pix pp
           LEFT JOIN nfe_emitidas ne ON ne.id = pp.nfe_emitida_id
           WHERE pp.produto_id = %s AND pp.horario BETWEEN %s AND %s
             AND pp.pedido_id IS NULL

           UNION ALL

           SELECT pp.horario, pp.valor, pp.chave_pix, pp.cpf_cnpj, pp.nome_pagador,
                  pp.txid, pp.e2e_id,
                  pp.nfe_emitida_id,
                  ne.c_stat       AS nfe_c_stat,
                  ne.chave_acesso AS nfe_chave_acesso,
                  ped.fluxo_inicial,
                  'pix'           AS forma,
                  COALESCE(ped.plano_id, %s) AS plano_id
           FROM pagamento_pix pp
           JOIN pedidos ped ON ped.id = pp.pedido_id
           LEFT JOIN nfe_emitidas ne ON ne.id = pp.nfe_emitida_id
           WHERE ped.produto_id = %s AND pp.horario BETWEEN %s AND %s
             AND pp.pedido_id IS NOT NULL

           UNION ALL

           SELECT ped.data_pagamento AS horario,
                  pc.valor,
                  NULL AS chave_pix,
                  REPLACE(REPLACE(REPLACE(ped.cpf_cnpj_pagador, '.', ''), '-', ''), '/', '') AS cpf_cnpj,
                  ped.nome_pagador,
                  NULL AS txid, NULL AS e2e_id,
                  NULL AS nfe_emitida_id,
                  NULL AS nfe_c_stat,
                  NULL AS nfe_chave_acesso,
                  ped.fluxo_inicial,
                  'cartao' AS forma,
                  COALESCE(ped.plano_id, %s) AS plano_id
           FROM pagamento_cartao pc
           JOIN pedidos ped ON ped.id = pc.pedido_id AND ped.estado_id = 1000
           WHERE ped.produto_id = %s
             AND pc.status_cielo = 2
             AND ped.data_pagamento BETWEEN %s AND %s

           UNION ALL

           SELECT dp.horario_liquidacao AS horario, -dp.valor AS valor,
                  dp.chave_pix, pp.cpf_cnpj, pp.nome_pagador,
                  NULL AS txid, dp.e2e_id,
                  NULL AS nfe_emitida_id,
                  NULL AS nfe_c_stat,
                  NULL AS nfe_chave_acesso,
                  'devolucao' AS fluxo_inicial,
                  'devolucao' AS forma,
                  COALESCE(pdev.plano_id, %s) AS plano_id
           FROM devolucoes_pix dp
           LEFT JOIN pagamento_pix pp ON pp.id = dp.pagamento_pix_id
           LEFT JOIN pedidos pdev ON pdev.id = pp.pedido_id
           WHERE dp.produto_id = %s
             AND dp.horario_liquidacao BETWEEN %s AND %s

           ORDER BY horario DESC""",
        (
            padrao_id, produto_id, data_ini, data_fim,
            padrao_id, produto_id, data_ini, data_fim,
            padrao_id, produto_id, data_ini, data_fim,
            padrao_id, produto_id, data_ini, data_fim,
        ),
        fetch_all=True,
    ) or []

    # Resumo respeita apenas o filtro de origem (fluxo_inicial), não o de forma —
    # senão filtrar por forma='pix' zeraria as linhas de Cartão/Devolução do
    # próprio card que existe pra mostrar a quebra por forma.
    # Contadores dos botões de origem/forma: só o plano escolhido (os do plano usam a lista inteira).
    transacoes_plano = [t for t in transacoes if plano == 'todos' or str(t['plano_id']) == str(plano)]
    transacoes_origem = [
        t for t in transacoes
        if (fluxo_inicial == 'todos' or t['fluxo_inicial'] == fluxo_inicial)
        and (plano == 'todos' or str(t['plano_id']) == str(plano))
    ]
    total_pix        = float(sum(t['valor'] for t in transacoes_origem if t['forma'] == 'pix'))
    total_cartao     = float(sum(t['valor'] for t in transacoes_origem if t['forma'] == 'cartao'))
    qtd_pix          = sum(1 for t in transacoes_origem if t['forma'] == 'pix')
    total_devolucoes = float(-sum(t['valor'] for t in transacoes_origem if t['forma'] == 'devolucao'))

    transacoes_filtradas = [
        t for t in transacoes_origem
        if forma == 'todos' or t['forma'] == forma
    ]

    return {
        'resumo': {
            'total_valor':      total_pix,
            'qtd_transacoes':   qtd_pix,
            'ticket_medio':     round(total_pix / qtd_pix, 2) if qtd_pix > 0 else 0.0,
            'total_cartao':     total_cartao,
            'total_devolucoes': total_devolucoes,
        },
        'transacoes':           transacoes,
        'transacoes_plano':     transacoes_plano,
        'transacoes_filtradas': transacoes_filtradas,
    }


# Alias para compatibilidade com imports existentes
busca_financeiro_pix = busca_financeiro_produto


def busca_chaves_pix_produtos() -> dict:
    """
    Retorna dict {chave_pix: produto_id} com todas as chaves PIX ativas.
    Um produto pode ter múltiplas chaves (tabela chaves_pix_produto).
    """
    rows = db.execute_query(
        "SELECT chave_pix, produto_id FROM chaves_pix_produto WHERE ativo = 1",
        fetch_all=True,
    )
    return {row['chave_pix']: row['produto_id'] for row in (rows or [])}


def salvar_pagamento_pix(pix: dict, produto_id, tenant_slug: str = 'lsn-livros') -> int | None:
    """
    Persiste uma transação PIX recebida, marcando de qual conta BB (tenant) veio.
    Usa INSERT IGNORE para evitar duplicatas (unicidade garantida por e2e_id).
    Após inserir, faz back-fill de devoluções órfãs com o mesmo e2e_id.

    Retorna o id do registro inserido, ou None se já existia.
    """
    from datetime import datetime

    # Horário vem como ISO 8601 com offset, ex: "2026-03-31T06:59:38.00-03:00"
    horario_str = pix.get('horario', '')
    try:
        horario = datetime.fromisoformat(horario_str).replace(tzinfo=None)
    except (ValueError, TypeError):
        horario = None

    pagador  = pix.get('pagador') or {}
    cpf_cnpj = pagador.get('cpf') or pagador.get('cnpj') or None
    txid     = pix.get('txid') or None

    with db.get_cursor() as cursor:
        cursor.execute(
            """INSERT IGNORE INTO pagamento_pix
               (e2e_id, produto_id, chave_pix, tenant_slug, valor, horario, cpf_cnpj, nome_pagador, txid)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                pix.get('endToEndId'),
                produto_id,
                pix.get('chave', ''),
                tenant_slug,
                float(pix.get('valor', 0)),
                horario,
                cpf_cnpj,
                pagador.get('nome'),
                txid,
            ),
        )
        pix_id = cursor.lastrowid if cursor.rowcount > 0 else None

    # Back-fill: vincular devoluções órfãs que chegaram antes deste PIX ser ingerido
    e2e_id = pix.get('endToEndId')
    if e2e_id:
        db.execute_query(
            """UPDATE devolucoes_pix dp
               JOIN pagamento_pix pp ON pp.e2e_id = dp.e2e_id
               SET dp.pagamento_pix_id = pp.id,
                   dp.produto_id       = COALESCE(dp.produto_id, pp.produto_id),
                   dp.atualizado_em    = NOW()
               WHERE dp.e2e_id = %s AND dp.pagamento_pix_id IS NULL""",
            (e2e_id,),
        )

    return pix_id


def salvar_devolucao_pix(devolucao: dict, tenant_slug: str = 'lsn-livros', chaves: dict = None) -> int:
    """
    Persiste uma devolução de PIX. Idempotente por rtr_id (upsert): se a mesma
    devolução for vista de novo (mesmo dia ou depois), atualiza status/horário
    em vez de duplicar — devoluções podem mudar de estado entre uma consulta e outra.

    produto_id é resolvido com fallback: primeiro tenta pelo pagamento_pix já
    persistido (e2e_id); se não achar (ou o pagamento_pix achado ainda não tiver
    produto_id), cai pra chaves_pix_produto usando a própria chave que vem no
    payload da devolução (mesma lógica de fluxo_pix_bb.py pro PIX normal). Sem
    isso, uma devolução cujo PIX original não foi persistido ainda ficava
    invisível pra sempre em qualquer tela por produto.

    Args:
        chaves: dict {chave_pix: produto_id} pré-carregado (opcional) — evita
            uma query em chaves_pix_produto por devolução quando o caller já
            tem o dict em mãos (ver fluxos.fluxo_pix_bb.buscar_devolucoes).

    Retorna cursor.rowcount (semântica do ON DUPLICATE KEY UPDATE do MySQL):
    1 = inserida nova, 2 = já existia e algo mudou, 0 = já existia e nada mudou.
    """
    from datetime import datetime

    parent = db.execute_query(
        "SELECT id, produto_id FROM pagamento_pix WHERE e2e_id = %s",
        (devolucao.get('endToEndId'),),
        fetch_one=True,
    )
    pagamento_pix_id = parent['id'] if parent else None
    produto_id = parent['produto_id'] if parent else None
    if produto_id is None:
        if chaves is None:
            chaves = busca_chaves_pix_produtos()
        produto_id = chaves.get(devolucao.get('chave', ''))
    if not parent:
        logger.error(
            f"[PIX-DEVOL][{tenant_slug}] e2e_id {devolucao.get('endToEndId')} sem "
            f"pagamento_pix correspondente — gravando com pagamento_pix_id=NULL "
            f"(produto_id resolvido via chave: {produto_id})"
        )

    def _parse(dt_str):
        try:
            return datetime.fromisoformat(dt_str).replace(tzinfo=None)
        except (ValueError, TypeError):
            return None

    with db.get_cursor() as cursor:
        cursor.execute(
            """INSERT INTO devolucoes_pix
               (pagamento_pix_id, produto_id, e2e_id, chave_pix, rtr_id, valor,
                natureza, descricao, motivo, status, horario_solicitacao,
                horario_liquidacao, tenant_slug)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON DUPLICATE KEY UPDATE
                   pagamento_pix_id   = VALUES(pagamento_pix_id),
                   produto_id         = VALUES(produto_id),
                   chave_pix          = VALUES(chave_pix),
                   status             = VALUES(status),
                   horario_liquidacao = VALUES(horario_liquidacao),
                   atualizado_em      = IF(
                       pagamento_pix_id   <=> VALUES(pagamento_pix_id) AND
                       produto_id         <=> VALUES(produto_id) AND
                       status             <=> VALUES(status) AND
                       horario_liquidacao <=> VALUES(horario_liquidacao),
                       atualizado_em, NOW()
                   )""",
            (
                pagamento_pix_id,
                produto_id,
                devolucao.get('endToEndId'),
                devolucao.get('chave'),
                devolucao.get('rtrId'),
                float(devolucao.get('valor', 0)),
                devolucao.get('natureza'),
                devolucao.get('descricao'),
                devolucao.get('motivo'),
                devolucao.get('status'),
                _parse(devolucao.get('horario_solicitacao')),
                _parse(devolucao.get('horario_liquidacao')),
                tenant_slug,
            ),
        )
        return cursor.rowcount


# ============================================================
# Notificações de pedido (substitui WhatsApp ao admin)
# ============================================================

def criar_notificacao_pedido(pedido_id: int, produto_id: int, motivo: str, mensagem: str = '',
                             mesmo_em_analise: bool = False) -> bool:
    """Cria notificação se não houver uma em_analise para o pedido. Retorna True se inseriu.
    Ignora notificações com motivo='sugestao_resposta_email' na checagem de duplicidade — um
    rascunho de e-mail aguardando aprovação não é um alerta que deva bloquear uma escalação
    (WhatsApp ou e-mail) nova para o mesmo pedido.
    `mesmo_em_analise=True` insere sem essa checagem (risco à vida não pode sumir atrás de outra notificação)."""
    if mesmo_em_analise:
        with db.get_cursor() as cursor:
            cursor.execute(
                "INSERT INTO notificacoes_pedido (pedido_id, produto_id, motivo, mensagem) VALUES (%s, %s, %s, %s)",
                (pedido_id, produto_id, motivo, mensagem),
            )
            return cursor.rowcount > 0
    with db.get_cursor() as cursor:
        cursor.execute(
            """INSERT INTO notificacoes_pedido (pedido_id, produto_id, motivo, mensagem)
               SELECT %s, %s, %s, %s
               WHERE NOT EXISTS (
                   SELECT 1 FROM notificacoes_pedido
                   WHERE pedido_id = %s AND estado = 'em_analise' AND motivo != 'sugestao_resposta_email'
               )""",
            (pedido_id, produto_id, motivo, mensagem, pedido_id),
        )
        return cursor.rowcount > 0


def tem_notificacao_em_analise_por_motivo(pedido_id: int, motivo: str) -> bool:
    """True se há notificação em_analise com este motivo no pedido (ex.: não repetir o alerta de risco à vida)."""
    row = db.execute_query(
        "SELECT 1 FROM notificacoes_pedido WHERE pedido_id = %s AND estado = 'em_analise' AND motivo = %s LIMIT 1",
        (pedido_id, motivo),
        fetch_one=True,
    )
    return row is not None


def tem_notificacao_em_analise(pedido_id: int) -> bool:
    """Retorna True se houver notificação em_analise (que exige atenção humana) para o pedido.
    Exclui sugestao_resposta_email — um rascunho de e-mail aguardando aprovação não deve
    silenciar o agente (WhatsApp ou escalonamento de e-mail) para esse pedido."""
    row = db.execute_query(
        "SELECT 1 FROM notificacoes_pedido WHERE pedido_id = %s AND estado = 'em_analise' "
        "AND motivo != 'sugestao_resposta_email' LIMIT 1",
        (pedido_id,),
        fetch_one=True,
    )
    return row is not None


def contar_notificacoes_em_analise(produto_id: int, motivo: str = None) -> int:
    """Retorna quantidade de notificações em_analise para o produto (usado no badge).
    Por padrão exclui sugestões de resposta de e-mail — badge próprio, ver
    contar_notificacoes_em_analise(produto_id, motivo='sugestao_resposta_email')."""
    if motivo:
        condicao_motivo, params = "AND motivo = %s", (produto_id, motivo)
    else:
        condicao_motivo, params = "AND motivo != 'sugestao_resposta_email'", (produto_id,)
    row = db.execute_query(
        f"SELECT COUNT(*) AS total FROM notificacoes_pedido WHERE produto_id = %s AND estado = 'em_analise' {condicao_motivo}",
        params,
        fetch_one=True,
    )
    return int(row['total']) if row else 0


def listar_notificacoes_em_analise(produto_id: int, motivo: str = None) -> list:
    """Lista notificações em_analise do produto, mais antigas primeiro, com dados do pedido.
    Por padrão exclui sugestões de resposta de e-mail (têm tela própria — ver
    notificacoes_web_produto); passe motivo='sugestao_resposta_email' para listar só essas."""
    if motivo:
        condicao_motivo, params = "AND n.motivo = %s", (produto_id, motivo)
    else:
        condicao_motivo, params = "AND n.motivo != 'sugestao_resposta_email'", (produto_id,)
    return db.execute_query(
        f"""SELECT n.id, n.pedido_id, n.motivo, n.mensagem, n.created_at,
                  p.contact_name, p.contact_phone, p.email
           FROM notificacoes_pedido n
           JOIN pedidos p ON p.id = n.pedido_id
           WHERE n.produto_id = %s AND n.estado = 'em_analise' {condicao_motivo}
           ORDER BY n.created_at ASC""",
        params,
        fetch_all=True,
    ) or []


def marcar_notificacao_respondida(notificacao_id: int, produto_id: int) -> None:
    """Marca a notificação como respondida, garantindo que pertence ao produto."""
    db.execute_query(
        "UPDATE notificacoes_pedido SET estado = 'respondido' WHERE id = %s AND produto_id = %s",
        (notificacao_id, produto_id),
    )


def buscar_notificacao_por_id(notificacao_id: int, produto_id: int):
    """Pedido_id e motivo da notificação — usado pra decidir de volta pra onde redirecionar
    depois de marcar como respondida (tela de notificações do WhatsApp vs conversa de e-mail)."""
    return db.execute_query(
        "SELECT id, pedido_id, motivo FROM notificacoes_pedido WHERE id = %s AND produto_id = %s",
        (notificacao_id, produto_id), fetch_one=True,
    )


def buscar_notificacao_em_analise_pedido(pedido_id: int):
    """Retorna a notificação em_analise ativa do pedido (exclui sugestao_resposta_email — tem
    banner/tela própria, ver buscar_notificacao_email_pedido), ou None."""
    return db.execute_query(
        "SELECT id FROM notificacoes_pedido WHERE pedido_id = %s AND estado = 'em_analise' "
        "AND motivo != 'sugestao_resposta_email' LIMIT 1",
        (pedido_id,), fetch_one=True
    )


def bloquear_pedido(pedido_id: int) -> None:
    """Marca pedido como bloqueado (WhatsApp) e resolve notificações em_analise do WhatsApp
    (atômico) — não mexe numa sugestão de e-mail pendente, que é de outro canal e o admin ainda
    não viu."""
    with db.get_cursor() as cursor:
        cursor.execute("UPDATE pedidos SET bloqueado = 1 WHERE id = %s", (pedido_id,))
        cursor.execute(
            "UPDATE notificacoes_pedido SET estado = 'respondido' "
            "WHERE pedido_id = %s AND estado = 'em_analise' AND motivo != 'sugestao_resposta_email'",
            (pedido_id,),
        )


def criar_sugestao_resposta_email(pedido_id: int, produto_id: int, mensagem: str) -> bool:
    """Cria notificação de sugestão de resposta de e-mail. Dedupe restrito ao próprio motivo
    (diferente de criar_notificacao_pedido, que dedupe por QUALQUER notificação em_analise do
    pedido) — um pedido web pode ter uma notificação do WhatsApp aberta e ainda assim precisa
    da sugestão de e-mail visível, senão o rascunho da IA seria descartado silenciosamente."""
    with db.get_cursor() as cursor:
        cursor.execute(
            """INSERT INTO notificacoes_pedido (pedido_id, produto_id, motivo, mensagem)
               SELECT %s, %s, 'sugestao_resposta_email', %s
               WHERE NOT EXISTS (
                   SELECT 1 FROM notificacoes_pedido
                   WHERE pedido_id = %s AND estado = 'em_analise' AND motivo = 'sugestao_resposta_email'
               )""",
            (pedido_id, produto_id, mensagem, pedido_id),
        )
        return cursor.rowcount > 0


def buscar_notificacao_email_pedido(pedido_id: int):
    """Retorna a notificação de sugestão de resposta de e-mail em_analise do pedido, ou None."""
    return db.execute_query(
        "SELECT id, mensagem FROM notificacoes_pedido "
        "WHERE pedido_id = %s AND estado = 'em_analise' AND motivo = 'sugestao_resposta_email' LIMIT 1",
        (pedido_id,), fetch_one=True,
    )


def bloquear_pedido_email(pedido_id: int) -> None:
    """Marca pedido como email_bloqueado e resolve notificações de sugestão de e-mail em_analise
    (atômico). Independente de pedidos.bloqueado — não mexe nas notificações do WhatsApp."""
    with db.get_cursor() as cursor:
        cursor.execute("UPDATE pedidos SET email_bloqueado = 1 WHERE id = %s", (pedido_id,))
        cursor.execute(
            "UPDATE notificacoes_pedido SET estado = 'respondido' "
            "WHERE pedido_id = %s AND estado = 'em_analise' AND motivo = 'sugestao_resposta_email'",
            (pedido_id,),
        )


# ============================================================
# Conversas por e-mail (pedidos web 1000-1004)
# ============================================================

def definir_gmail_thread_pedido(pedido_id: int, thread_id: str) -> None:
    """Ancora o pedido à thread do Gmail — usado tanto no envio da entrega quanto no fallback
    por assunto durante o polling, para as próximas mensagens da mesma thread baterem direto."""
    db.execute_query(
        "UPDATE pedidos SET gmail_thread_id = %s WHERE id = %s",
        (thread_id, pedido_id),
    )


def resolver_pedido_por_thread_gmail(thread_id: str):
    """Busca o pedido dono de uma thread do Gmail (match direto, caminho preferencial do polling)."""
    return db.execute_query(
        "SELECT * FROM pedidos WHERE gmail_thread_id = %s LIMIT 1",
        (thread_id,), fetch_one=True,
    )


def salvar_mensagem_email_pedido(pedido_id: int, direcao: str, gmail_message_id: str,
                                  gmail_thread_id: str, assunto: str, remetente: str,
                                  destinatario: str, corpo_texto: str, corpo_html: str,
                                  data_mensagem, rfc_message_id: str = None) -> int | None:
    """Persiste uma mensagem de e-mail do pedido. Retorna o id inserido, ou None se
    gmail_message_id já existir — dedupe/idempotência do polling (roda a cada 10min e pode
    revisitar a mesma mensagem). rfc_message_id (header Message-ID) é o que ancora o threading
    da próxima resposta — ver buscar_ultima_mensagem_email_pedido."""
    try:
        return db.execute_query(
            """INSERT INTO mensagens_email_pedido
               (pedido_id, direcao, gmail_message_id, gmail_thread_id, rfc_message_id, assunto,
                remetente, destinatario, corpo_texto, corpo_html, data_mensagem)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (pedido_id, direcao, gmail_message_id, gmail_thread_id, rfc_message_id, assunto,
             remetente, destinatario, corpo_texto, corpo_html, data_mensagem),
        )
    except IntegrityError as e:
        if e.errno == 1062:
            logger.info(f"[EMAIL] Mensagem {gmail_message_id} já persistida — ignorando duplicata")
            return None
        raise


def buscar_mensagens_email_pedido(pedido_id: int) -> list:
    """Timeline de mensagens de e-mail do pedido, mais antiga primeiro."""
    return db.execute_query(
        "SELECT * FROM mensagens_email_pedido WHERE pedido_id = %s ORDER BY data_mensagem ASC",
        (pedido_id,), fetch_all=True,
    ) or []


def buscar_ultima_mensagem_email_pedido(pedido_id: int):
    """Última mensagem de e-mail (qualquer direção) do pedido — usada pra threading da próxima
    resposta: rfc_message_id vira In-Reply-To/References, assunto vira base do 'Re: ...'."""
    return db.execute_query(
        "SELECT assunto, rfc_message_id FROM mensagens_email_pedido "
        "WHERE pedido_id = %s ORDER BY data_mensagem DESC LIMIT 1",
        (pedido_id,), fetch_one=True,
    )


def buscar_historico_email_conversa(pedido_id: int, limite: int = 10) -> list:
    """Últimas mensagens de e-mail do pedido formatadas para a OpenAI (mesmo formato de
    buscar_historico_conversa, usado no WhatsApp). Respostas do admin (direcao='enviada') só têm
    corpo_html — nesse caso extrai o texto das tags pra não perder o histórico do que já foi
    dito ao cliente."""
    import re as _re
    query = """
        SELECT direcao, corpo_texto, corpo_html
        FROM mensagens_email_pedido
        WHERE pedido_id = %s
        ORDER BY data_mensagem DESC
        LIMIT %s
    """
    mensagens = db.execute_query(query, (pedido_id, limite), fetch_all=True)
    if not mensagens:
        return []
    mensagens = list(reversed(mensagens))
    resultado = []
    for msg in mensagens:
        conteudo = msg['corpo_texto']
        if not conteudo and msg.get('corpo_html'):
            conteudo = _re.sub('<[^>]+>', ' ', msg['corpo_html'])
        resultado.append({
            "role": "assistant" if msg['direcao'] == 'enviada' else "user",
            "content": (conteudo or '').strip(),
        })
    return resultado


def salvar_anexo_email_mensagem(mensagem_id: int, nome_arquivo: str, caminho_arquivo: str,
                                 mime_type: str, tamanho_bytes: int) -> int:
    return db.execute_query(
        """INSERT INTO mensagens_email_pedido_anexos
           (mensagem_id, nome_arquivo, caminho_arquivo, mime_type, tamanho_bytes)
           VALUES (%s, %s, %s, %s, %s)""",
        (mensagem_id, nome_arquivo, caminho_arquivo, mime_type, tamanho_bytes),
    )


def buscar_anexos_email_pedido(pedido_id: int) -> list:
    """Todos os anexos de todas as mensagens de e-mail do pedido (agrupar por mensagem_id no
    template/view)."""
    return db.execute_query(
        """SELECT a.* FROM mensagens_email_pedido_anexos a
           JOIN mensagens_email_pedido m ON m.id = a.mensagem_id
           WHERE m.pedido_id = %s""",
        (pedido_id,), fetch_all=True,
    ) or []


def buscar_anexo_email_por_id(anexo_id: int):
    """Anexo de e-mail + pedido_id da mensagem dona (para checagem de acesso na view)."""
    return db.execute_query(
        """SELECT a.*, m.pedido_id FROM mensagens_email_pedido_anexos a
           JOIN mensagens_email_pedido m ON m.id = a.mensagem_id
           WHERE a.id = %s""",
        (anexo_id,), fetch_one=True,
    )


def buscar_pedido_web_por_email(termo: str, produto_id: int):
    """Pedido web (estado_id 1000-1006) mais recente cujo e-mail bate com o termo — equivalente
    web de get_ultimo_pedido_by_phone (WhatsApp), usado na busca da tela "Conversas Web"."""
    if not termo:
        return None
    return db.execute_query(
        """SELECT * FROM pedidos
           WHERE produto_id = %s AND estado_id IN (1000, 1001, 1002, 1003, 1004, 1005, 1006, 1008, 1009)
             AND email LIKE %s
           -- Pago primeiro: a entrega da contribuição (1008/1009) tem e-mail digitado sem verificação
           ORDER BY estado_id = 1000 DESC, data_pedido DESC LIMIT 1""",
        (produto_id, f'%{termo}%'), fetch_one=True,
    )


# ============================================================
# Atendimento por e-mail (fila global — ver fluxos/fluxo_email_conversas.py)
# ============================================================

# Pedidos dos últimos 12 meses: janela da busca de vínculo (e-mail/telefone/CPF/nome). Os campos
# são os que a cascata (fluxos/email_vinculo.py) e as respostas (fluxos/email_respostas.py) usam.
_SELECT_PEDIDO_VINCULO = """
    SELECT p.id, p.guid, p.estado_id, p.produto_id, p.email, p.contact_phone, p.contact_name,
           p.nome_pagador, p.data_pedido, p.dns_origem, p.data_envio_pedido, p.interesse_produto
    FROM pedidos p
"""
_JANELA_VINCULO = "p.data_pedido >= NOW() - INTERVAL 12 MONTH"


def buscar_chave_pix_do_email(enderecos: list) -> dict | None:
    """A chave PIX em formato de e-mail (pudim@, tempero@…) para onde a cliente escreveu, se houver:
    {'produto_id', 'aponta_produto'}. Cliente do WhatsApp vê a chave, acha que é e-mail e escreve
    pra ela — o alias é a melhor pista de produto que esses e-mails têm.

    aponta_produto=False quando o produto dono da chave está inativo: é o caso do pascoa@ (Páscoa,
    aposentado), que até set/2026 foi a chave do QR de TODOS os produtos do site (Temperos, Fatia,
    Pudim…) — quem escreve para ela pode ser cliente de qualquer produto. Só chaves_pix_produto
    (produtos.chave_pix está desatualizado).

    vende_musica=True: a chave é de um produto da Música (musica@, a chave antiga). Ninguém vê esse endereço como
    chave (o QR do site usa a chave aleatória desde 29/10/2026): quem escreve para ele está respondendo aos nossos
    e-mails da Música, e o atendimento trata como "e-mail da Música", não como "confundiu a chave PIX"."""
    enderecos = [e.lower() for e in enderecos if e and '@' in e]
    if not enderecos:
        return None
    marcadores = ','.join(['%s'] * len(enderecos))
    linha = db.execute_query(
        f"""SELECT c.produto_id, pr.ativo, EXISTS (
                SELECT 1 FROM produto_planos pp
                JOIN plano_entregaveis pe ON pe.plano_id = pp.id AND pe.papel = 'principal'
                JOIN entregaveis e ON e.id = pe.entregavel_id AND e.tipo = 'musica'
                WHERE pp.produto_id = c.produto_id AND pp.padrao = 1) AS vende_musica
            FROM chaves_pix_produto c
            JOIN produtos pr ON pr.id = c.produto_id
            WHERE c.ativo = 1 AND c.chave_pix IN ({marcadores})
            ORDER BY pr.ativo DESC LIMIT 1""",
        tuple(enderecos), fetch_one=True,
    )
    return {'produto_id': linha['produto_id'], 'aponta_produto': bool(linha['ativo']),
            'vende_musica': bool(linha['vende_musica'])} if linha else None


def buscar_produto_por_chave_pix(enderecos: list) -> int | None:
    """Produto dono da chave PIX para onde a cliente escreveu — None se não é chave ou se a chave
    não aponta um produto (ver buscar_chave_pix_do_email)."""
    chave = buscar_chave_pix_do_email(enderecos)
    return chave['produto_id'] if chave and chave['aponta_produto'] else None


def buscar_pedidos_vinculo_por_email(emails: list) -> list:
    emails = [e for e in {(e or '').strip().lower() for e in emails} if e]
    if not emails:
        return []
    marcadores = ','.join(['%s'] * len(emails))
    return db.execute_query(
        f"{_SELECT_PEDIDO_VINCULO} WHERE p.email IN ({marcadores}) AND {_JANELA_VINCULO}"
        " ORDER BY p.data_pedido DESC LIMIT 50",
        tuple(emails), fetch_all=True,
    ) or []


def _variantes_telefone(telefone: str) -> set:
    """contact_phone é gravado só com dígitos e com DDI, mas há pedidos com o 9 do celular
    (5561999998888, 13 dígitos) e sem ele (556199998888, 12). A cliente escreve de qualquer jeito
    — com ou sem DDI, com ou sem o 9 —, então gera as duas formas com DDI."""
    digitos = ''.join(c for c in (telefone or '') if c.isdigit())
    if len(digitos) in (10, 11):
        digitos = '55' + digitos
    if len(digitos) == 13 and digitos[4] == '9':
        return {digitos, digitos[:4] + digitos[5:]}
    if len(digitos) == 12:
        return {digitos, digitos[:4] + '9' + digitos[4:]}
    return {digitos} if len(digitos) == 13 else set()


def buscar_pedidos_vinculo_por_telefone(telefones: list) -> list:
    variantes = set()
    for t in telefones:
        variantes |= _variantes_telefone(t)
    if not variantes:
        return []
    marcadores = ','.join(['%s'] * len(variantes))
    return db.execute_query(
        f"{_SELECT_PEDIDO_VINCULO} WHERE p.contact_phone IN ({marcadores}) AND {_JANELA_VINCULO}"
        " ORDER BY p.data_pedido DESC LIMIT 50",
        tuple(sorted(variantes)), fetch_all=True,
    ) or []


def buscar_pedidos_vinculo_por_cpf(cpf_digitos: str) -> list:
    """CPF/CNPJ de quem pagou: pedidos.cpf_cnpj_pagador (gravado formatado pelo checkout) e
    pagamento_pix.cpf_cnpj (só dígitos, vindo do BB) ligado ao pedido."""
    if not cpf_digitos:
        return []
    return db.execute_query(
        f"""{_SELECT_PEDIDO_VINCULO}
            WHERE {_JANELA_VINCULO} AND (
                REPLACE(REPLACE(REPLACE(p.cpf_cnpj_pagador, '.', ''), '-', ''), '/', '') = %s
                OR p.id IN (SELECT pp.pedido_id FROM pagamento_pix pp
                            WHERE pp.cpf_cnpj = %s AND pp.pedido_id IS NOT NULL))
            ORDER BY p.data_pedido DESC LIMIT 50""",
        (cpf_digitos, cpf_digitos), fetch_all=True,
    ) or []


def buscar_pedidos_vinculo_por_nome(nome_completo: str, primeiro: str = '', ultimo: str = '') -> dict:
    """Nome do remetente (ou do pagador lido no comprovante) contra contact_name e nome_pagador —
    a busca que um humano fazia com LIKE. Collation unicode_ci: sem diferença de acento/caixa.
    Validada na medição de 27/09/2026: quando aponta 1 pessoa só, acertou 10/10 contra o gabarito
    das respostas humanas; nomes comuns trazem dezenas de pessoas (quem decide é o chamador, pela
    contagem de pessoas distintas). Retorna as duas estratégias separadas:
    {'completo': [...], 'primeiro_ultimo': [...]} — o chamador tenta a primeira antes."""
    resultado = {'completo': [], 'primeiro_ultimo': []}
    if nome_completo:
        resultado['completo'] = db.execute_query(
            f"""{_SELECT_PEDIDO_VINCULO}
                WHERE (p.contact_name LIKE %s OR p.nome_pagador LIKE %s) AND {_JANELA_VINCULO}
                ORDER BY p.data_pedido DESC LIMIT 200""",
            (f'%{nome_completo}%',) * 2, fetch_all=True,
        ) or []
    if primeiro and ultimo and primeiro != ultimo:
        resultado['primeiro_ultimo'] = db.execute_query(
            f"""{_SELECT_PEDIDO_VINCULO}
                WHERE ((p.contact_name LIKE %s AND p.contact_name LIKE %s)
                       OR (p.nome_pagador LIKE %s AND p.nome_pagador LIKE %s)) AND {_JANELA_VINCULO}
                ORDER BY p.data_pedido DESC LIMIT 200""",
            (f'%{primeiro}%', f'%{ultimo}%') * 2, fetch_all=True,
        ) or []
    return resultado


def buscar_pedidos_vinculo_por_produto_e_nome(produto_id: int, inicio, fim, palavras: list) -> list:
    """Busca focada para quem escreveu para o alias de um produto (quase sempre a chave PIX, logo
    depois de recebê-la no WhatsApp): só pedidos desse produto criados entre `inicio` e `fim` (o
    horário do e-mail — nunca depois dele), pagos ou não, com QUALQUER palavra do nome no contato
    ou no pagador. O chamador pontua quantas palavras batem. Datas no horário de São Paulo, sem
    fuso, como data_pedido. Usa idx_pedidos_data_estado (janela curta)."""
    palavras = [p for p in palavras if p]
    if not produto_id or not palavras:
        return []
    por_palavra = ['(p.contact_name LIKE %s OR p.nome_pagador LIKE %s)'] * len(palavras)
    params = [x for p in palavras for x in (f'%{p}%', f'%{p}%')]
    # Ordena por quantas palavras batem antes do LIMIT: numa semana movimentada, uma palavra comum
    # ('maria') enche as 100 linhas — quem bate mais palavras (a cliente) não pode ficar de fora.
    return db.execute_query(
        f"""{_SELECT_PEDIDO_VINCULO}
            WHERE p.data_pedido BETWEEN %s AND %s AND p.produto_id = %s AND ({' OR '.join(por_palavra)})
            ORDER BY ({' + '.join(por_palavra)}) DESC, p.data_pedido DESC LIMIT 100""",
        (inicio, fim, produto_id, *params, *params), fetch_all=True,
    ) or []


def inserir_email_atendimento(dados: dict) -> int | None:
    """Registra um e-mail recebido na fila. None se gmail_message_id já existe (o leitor pode
    revisitar a mesma mensagem — idempotência pelo UNIQUE)."""
    import json as _json
    campos = ['gmail_message_id', 'gmail_thread_id', 'rfc_message_id', 'remetente_email', 'remetente_nome',
              'destinatario', 'assunto', 'recebido_em', 'tipo', 'categoria', 'motivo_triagem', 'pedido_id',
              'produto_id', 'metodo_vinculo', 'candidatos', 'estado', 'resposta_tipo', 'resposta_html',
              'fora_do_que_fazemos', 'o_que_pediu']
    valores = [dados.get(c) for c in campos]
    valores[campos.index('fora_do_que_fazemos')] = 1 if dados.get('fora_do_que_fazemos') else 0
    i_candidatos = campos.index('candidatos')
    if valores[i_candidatos] is not None:
        valores[i_candidatos] = _json.dumps(valores[i_candidatos], ensure_ascii=False, default=str)
    try:
        return db.execute_query(
            f"INSERT INTO emails_atendimento ({', '.join(campos)}) VALUES ({', '.join(['%s'] * len(campos))})",
            tuple(valores),
        )
    except IntegrityError as e:
        if e.errno == 1062:
            return None
        raise


_CAMPOS_EDITAVEIS_ATENDIMENTO = {
    'tipo', 'categoria', 'pedido_id', 'produto_id', 'metodo_vinculo', 'candidatos', 'estado',
    'resposta_tipo', 'resposta_html', 'resposta_automatica', 'respondido_em', 'respondido_por',
}


def get_email_atendimento_por_mensagem(gmail_message_id: str):
    linha = db.execute_query("SELECT id FROM emails_atendimento WHERE gmail_message_id = %s",
                             (gmail_message_id,), fetch_one=True)
    return get_email_atendimento(linha['id']) if linha else None


def atualizar_email_atendimento(atendimento_id: int, **campos) -> None:
    import json as _json
    invalidos = set(campos) - _CAMPOS_EDITAVEIS_ATENDIMENTO
    if invalidos:
        raise ValueError(f'Campos não editáveis em emails_atendimento: {invalidos}')
    if not campos:
        return
    if campos.get('candidatos') is not None:
        campos['candidatos'] = _json.dumps(campos['candidatos'], ensure_ascii=False, default=str)
    atribuicoes = ', '.join(f'{c} = %s' for c in campos)
    db.execute_query(f"UPDATE emails_atendimento SET {atribuicoes} WHERE id = %s",
                     (*campos.values(), atendimento_id))


def get_email_atendimento(atendimento_id: int):
    import json as _json
    linha = db.execute_query(
        """SELECT a.*, pr.nome AS produto_nome, pe.guid AS pedido_guid, pe.estado_id AS pedido_estado_id
           FROM emails_atendimento a
           LEFT JOIN produtos pr ON pr.id = a.produto_id
           LEFT JOIN pedidos  pe ON pe.id = a.pedido_id
           WHERE a.id = %s""",
        (atendimento_id,), fetch_one=True,
    )
    if linha and isinstance(linha.get('candidatos'), (str, bytes)):
        linha['candidatos'] = _json.loads(linha['candidatos'])
    return linha


def listar_emails_atendimento(estado: str = None, tipo: str = None, categoria: str = None,
                              produto: str = None, limite: int = 300) -> list:
    """Fila global do admin. produto: None = todos, 'sem' = sem produto, '<id>' = um produto.
    Pendentes: mais antigos primeiro (fila); histórico (respondidos, ruído…): mais recentes primeiro."""
    condicoes, params = ['1=1'], []
    pendentes = not estado and tipo != 'ruido'  # ruído nunca fica pendente: filtro 'Ruído' mostra tudo
    if estado:
        condicoes.append('a.estado = %s'); params.append(estado)
    elif pendentes:
        condicoes.append("a.estado IN ('a_responder', 'aguardando_aprovacao')")
    if tipo:
        condicoes.append('a.tipo = %s'); params.append(tipo)
    else:
        condicoes.append("a.tipo <> 'ruido'")
    if categoria:
        condicoes.append('a.categoria = %s'); params.append(categoria)
    if produto == 'sem':
        condicoes.append('a.produto_id IS NULL')
    elif produto and str(produto).isdigit():
        condicoes.append('a.produto_id = %s'); params.append(int(produto))
    return db.execute_query(
        f"""SELECT a.id, a.remetente_email, a.remetente_nome, a.assunto, a.recebido_em, a.tipo,
                   a.categoria, a.estado, a.pedido_id, a.metodo_vinculo, a.resposta_tipo, a.fora_do_que_fazemos,
                   a.produto_id, pr.nome AS produto_nome
            FROM emails_atendimento a
            LEFT JOIN produtos pr ON pr.id = a.produto_id
            WHERE {' AND '.join(condicoes)}
            ORDER BY a.recebido_em {'ASC' if pendentes else 'DESC'} LIMIT %s""",
        (*params, limite), fetch_all=True,
    ) or []


def reservar_envio_atendimento(atendimento_id: int, por: str) -> bool:
    """Reserva o envio (UPDATE condicional = atômico): só um clique/processo ganha. Duplo clique
    ou reenvio do formulário perdem aqui, antes de mandar o e-mail de novo."""
    return db.execute_query(
        """UPDATE emails_atendimento SET respondido_por = %s, respondido_em = NOW()
           WHERE id = %s AND estado IN ('a_responder', 'aguardando_aprovacao') AND respondido_em IS NULL""",
        (por, atendimento_id), return_rowcount=True,
    ) == 1


def liberar_envio_atendimento(atendimento_id: int) -> None:
    """Desfaz a reserva quando o envio falhou (o atendimento volta a poder ser enviado)."""
    db.execute_query(
        """UPDATE emails_atendimento SET respondido_por = NULL, respondido_em = NULL
           WHERE id = %s AND estado IN ('a_responder', 'aguardando_aprovacao')""",
        (atendimento_id,),
    )


def contar_emails_atendimento_pendentes() -> int:
    linha = db.execute_query(
        "SELECT COUNT(*) AS n FROM emails_atendimento WHERE estado IN ('a_responder', 'aguardando_aprovacao')",
        fetch_one=True,
    )
    return linha['n'] if linha else 0


def listar_emails_atendimento_pendentes_por_thread() -> list:
    """Pendentes de humano — o leitor confere no Gmail se alguém já respondeu direto por lá."""
    return db.execute_query(
        """SELECT id, gmail_thread_id, recebido_em FROM emails_atendimento
           WHERE estado IN ('a_responder', 'aguardando_aprovacao')""",
        fetch_all=True,
    ) or []


def fechar_atendimentos_anteriores_do_thread(thread_id: str, exceto_id: int) -> list:
    """Nova mensagem num thread que já tinha pendência: a antiga sai da fila (o humano vê o thread
    inteiro na mais nova). Retorna os ids fechados, pra atualizar os marcadores."""
    ids = [l['id'] for l in (db.execute_query(
        """SELECT id FROM emails_atendimento
           WHERE gmail_thread_id = %s AND id <> %s AND estado IN ('a_responder', 'aguardando_aprovacao')""",
        (thread_id, exceto_id), fetch_all=True) or [])]
    if ids:
        marcadores = ','.join(['%s'] * len(ids))
        db.execute_query(
            f"""UPDATE emails_atendimento SET estado = 'sem_acao', respondido_por = 'substituido',
                       respondido_em = NOW() WHERE id IN ({marcadores})""",
            tuple(ids),
        )
    return ids


def thread_email_ja_respondido(thread_id: str) -> bool:
    """Já respondemos algo neste thread (anti-loop: a resposta seguinte nunca é automática)."""
    return db.execute_query(
        """SELECT 1 FROM emails_atendimento
           WHERE gmail_thread_id = %s AND estado IN ('respondido', 'aguardando_cliente')
             AND resposta_html IS NOT NULL LIMIT 1""",
        (thread_id,), fetch_one=True,
    ) is not None


def contar_respostas_automaticas_recentes(remetente_email: str, horas: int = 24) -> int:
    linha = db.execute_query(
        """SELECT COUNT(*) AS n FROM emails_atendimento
           WHERE remetente_email = %s AND resposta_automatica = 1
             AND respondido_em >= NOW() - INTERVAL %s HOUR""",
        (remetente_email, horas), fetch_one=True,
    )
    return linha['n'] if linha else 0


# ─── NF-e ────────────────────────────────────────────────────────────────────

def buscar_nfe_configuracao_ativa() -> dict | None:
    """Retorna a configuração NF-e ativa (primeiro registro ativo)."""
    return db.execute_query(
        "SELECT * FROM nfe_configuracao WHERE ativo = 1 LIMIT 1",
        fetch_one=True,
    )


def buscar_nfe_configuracao_por_slug(slug: str) -> dict | None:
    """Retorna a configuração NF-e de um tenant específico pelo slug."""
    return db.execute_query(
        "SELECT * FROM nfe_configuracao WHERE tenant_slug = %s AND ativo = 1",
        (slug,),
        fetch_one=True,
    )


def buscar_tenant_slug_produto(produto_id: int) -> str:
    """
    Retorna o tenant_slug (conta BB Pix) associado ao produto, via
    produtos.nfe_config_id -> nfe_configuracao.tenant_slug.
    Produtos sem nfe_config_id (NULL) usam a conta default 'lsn-livros'.
    """
    row = db.execute_query(
        """SELECT nc.tenant_slug
           FROM produtos p
           LEFT JOIN nfe_configuracao nc ON nc.id = p.nfe_config_id
           WHERE p.id = %s""",
        (produto_id,), fetch_one=True,
    )
    return (row or {}).get('tenant_slug') or 'lsn-livros'


def buscar_pagamento_pix_por_id(pagamento_pix_id: int) -> dict | None:
    return db.execute_query(
        """SELECT pp.*, p.nome AS x_prod, p.isbn, p.nome_nfe
           FROM pagamento_pix pp
           LEFT JOIN produtos p ON p.id = pp.produto_id
           WHERE pp.id = %s""",
        (pagamento_pix_id,), fetch_one=True,
    )


def buscar_pagamento_pix_por_txid(txid: str) -> dict | None:
    """Retorna o pagamento_pix mais recente cujo txid bate com o pedido_id passado como string."""
    return db.execute_query(
        "SELECT * FROM pagamento_pix WHERE txid = %s ORDER BY horario DESC LIMIT 1",
        (txid,), fetch_one=True,
    )


def buscar_chave_pix_venda_web(produto_id: int) -> str | None:
    """Retorna a chave PIX marcada para uso no QR estático do checkout web."""
    row = db.execute_query(
        "SELECT chave_pix FROM chaves_pix_produto WHERE produto_id = %s AND ativo = 1 AND para_venda_web = 1 LIMIT 1",
        (produto_id,), fetch_one=True,
    )
    return row['chave_pix'] if row else None


def buscar_chave_pix_tenant_web(produto_id: int) -> dict | None:
    """Retorna chave_pix e tenant_slug da chave web do produto — usado no per-txid da API BB."""
    return db.execute_query(
        "SELECT chave_pix, tenant_slug FROM chaves_pix_produto "
        "WHERE produto_id = %s AND ativo = 1 AND para_venda_web = 1 LIMIT 1",
        (produto_id,), fetch_one=True,
    )


def buscar_pedidos_pendentes_pix_estatico(minutos: int = None) -> list:
    """
    Retorna pedidos em estado 1002 com QR estático (numero_solicitacao_bb IS NULL),
    sem expiração ou ainda dentro da janela, atualizados nas últimas 24 h — ou só nos últimos
    `minutos` (a reserva rápida, a cada 2 min).
    Inclui tenant_slug e data_ultima_atualizacao para consulta per-txid na API BB.
    """
    janela = f'{int(minutos)} MINUTE' if minutos else '24 HOUR'
    return db.execute_query(
        """SELECT p.id, p.produto_id, p.valor_pago, p.nome_pagador,
                  p.cpf_cnpj_pagador, p.e2e_id, p.email, p.contact_name,
                  p.fluxo_inicial, p.data_ultima_atualizacao,
                  cpp.tenant_slug
           FROM pedidos p
           JOIN chaves_pix_produto cpp
             ON cpp.produto_id = p.produto_id AND cpp.para_venda_web = 1
           WHERE p.estado_id = 1002
             AND p.numero_solicitacao_bb IS NULL
             AND (p.expiracao_solicitacao_bb IS NULL OR p.expiracao_solicitacao_bb > NOW())
             AND p.data_ultima_atualizacao > NOW() - INTERVAL """ + janela + """
           ORDER BY p.data_ultima_atualizacao""",
        fetch_all=True,
    ) or []


def buscar_tenants_pendentes_pix_estatico() -> list[str]:
    """
    Retorna os tenant_slugs únicos das contas BB que precisam ser consultadas
    para confirmar pedidos web pendentes (estado_id=1002, QR estático).
    Usa chaves_pix_produto.tenant_slug como fonte de verdade do tenant por chave.
    """
    rows = db.execute_query(
        """SELECT DISTINCT cpp.tenant_slug
           FROM pedidos p
           JOIN chaves_pix_produto cpp
             ON cpp.produto_id = p.produto_id
            AND cpp.para_venda_web = 1
          WHERE p.estado_id = 1002
            AND p.numero_solicitacao_bb IS NULL
            AND (p.expiracao_solicitacao_bb IS NULL OR p.expiracao_solicitacao_bb > NOW())
            AND p.data_ultima_atualizacao > NOW() - INTERVAL 24 HOUR""",
        fetch_all=True,
    ) or []
    return [r['tenant_slug'] for r in rows]


def vincular_pedido_ao_pagamento_pix(pix_id: int, pedido_id: int) -> None:
    """Grava pedido_id no pagamento_pix. Idempotente — não sobrescreve vínculo existente."""
    db.execute_query(
        "UPDATE pagamento_pix SET pedido_id = %s WHERE id = %s AND pedido_id IS NULL",
        (pedido_id, pix_id),
    )


def incrementar_numero_nfe(config_id: int) -> int:
    """Incrementa e retorna o próximo número de NF-e com lock de linha."""
    with db.get_cursor() as cursor:
        cursor.execute(
            "SELECT ultimo_numero_nfe FROM nfe_configuracao WHERE id = %s FOR UPDATE",
            (config_id,),
        )
        row = cursor.fetchone()
        novo = row['ultimo_numero_nfe'] + 1
        cursor.execute(
            "UPDATE nfe_configuracao SET ultimo_numero_nfe = %s WHERE id = %s",
            (novo, config_id),
        )
    return novo


def criar_nfe_pendente(
    tenant_id: int,
    pagamento_pix_id: int,
    chave_acesso: str,
    numero: str,
    serie: str,
    ambiente: int,
    xml_assinado: str,
) -> int:
    """INSERT em nfe_emitidas com status=enviando. Retorna o id gerado."""
    return db.execute_query(
        """INSERT INTO nfe_emitidas
           (tenant_id, pagamento_pix_id, chave_acesso, numero, serie, ambiente,
            xml_assinado, status_emissao, tentativas)
           VALUES (%s, %s, %s, %s, %s, %s, %s, 'enviando', 1)""",
        (tenant_id, pagamento_pix_id, chave_acesso, numero, serie, ambiente, xml_assinado),
    )


def inserir_nfe_emitida_cartao(
    tenant_id: int,
    pagamento_cartao_id: int,
    chave_acesso: str,
    numero: int,
    serie: str,
    ambiente: int,
    xml_assinado: str,
) -> int:
    """INSERT em nfe_emitidas para pagamento por cartão. Retorna o id gerado."""
    return db.execute_query(
        """INSERT INTO nfe_emitidas
           (tenant_id, pagamento_cartao_id, chave_acesso, numero, serie, ambiente,
            xml_assinado, status_emissao, tentativas)
           VALUES (%s, %s, %s, %s, %s, %s, %s, 'enviando', 1)""",
        (tenant_id, pagamento_cartao_id, chave_acesso, numero, serie, ambiente, xml_assinado),
    )


def vincular_nfe_ao_pagamento_pix(pagamento_pix_id: int, nfe_id: int) -> None:
    db.execute_query(
        "UPDATE pagamento_pix SET nfe_emitida_id = %s WHERE id = %s",
        (nfe_id, pagamento_pix_id),
    )


def vincular_nfe_ao_pagamento_cartao(pagamento_cartao_id: int, nfe_id: int) -> None:
    # Mantido por compatibilidade — o vínculo real é nfe_emitidas.pagamento_cartao_id
    # já inserido por inserir_nfe_emitida_cartao (UNIQUE INDEX garante unicidade).
    pass


def atualizar_nfe_autorizada(
    nfe_id: int,
    c_stat: str,
    x_motivo: str,
    n_prot: str,
    dh_recbto: str,
    xml_nfe_proc: str,
) -> None:
    db.execute_query(
        """UPDATE nfe_emitidas
           SET c_stat=%s, x_motivo=%s, n_prot=%s, dh_recbto=%s,
               xml_nfe_proc=%s, status_emissao='autorizada', ultimo_erro=NULL
           WHERE id=%s""",
        (c_stat, x_motivo, n_prot, dh_recbto, xml_nfe_proc, nfe_id),
    )


def atualizar_nfe_rejeitada(nfe_id: int, c_stat: str, x_motivo: str) -> None:
    db.execute_query(
        """UPDATE nfe_emitidas
           SET c_stat=%s, x_motivo=%s, status_emissao='rejeitada'
           WHERE id=%s""",
        (c_stat, x_motivo, nfe_id),
    )


def atualizar_nfe_aguardando_retorno(nfe_id: int, n_rec: str) -> None:
    """Salva nRec para consulta assíncrona posterior."""
    db.execute_query(
        "UPDATE nfe_emitidas SET n_rec=%s, status_emissao='aguardando_retorno' WHERE id=%s",
        (n_rec, nfe_id),
    )


def atualizar_nfe_erro(nfe_id: int, erro_msg: str) -> None:
    db.execute_query(
        """UPDATE nfe_emitidas
           SET status_emissao='erro', ultimo_erro=%s, tentativas=tentativas+1
           WHERE id=%s""",
        (erro_msg[:2000], nfe_id),
    )


def gravar_log_soap(
    nfe_id: int,
    operacao: str,
    url: str,
    soap_request: str,
    soap_response: str,
    status_http: int,
    duracao_ms: float,
) -> None:
    db.execute_query(
        """INSERT INTO nfe_log_comunicacao
           (nfe_id, operacao, url, soap_request, soap_response, status_http, duracao_ms)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (nfe_id, operacao, url, soap_request, soap_response, status_http, int(duracao_ms)),
    )


def buscar_pagamentos_pix_sem_nfe(
    tenant_slug: str,
    dias_minimos: int = 7,
    valor_minimo: float = 2.0,
    limite: int = 500,
) -> list[dict]:
    """
    Pagamentos PIX do tenant elegíveis para emissão de NF-e.

    Regras:
    - Recebidos há pelo menos dias_minimos (janela de devolução/garantia).
    - Valor original >= valor_minimo (descarta testes).
    - Sem NF-e autorizada ainda (ne.id IS NULL ou status='erro' = retry).
    - Exclui rejeitadas (precisam de intervenção humana) e enviando (em progresso).
    - PIX com devolução total (valor_liquido <= 0) são excluídos via HAVING.
    - PIX com devolução parcial retornam valor_liquido = valor - devoluções liquidadas.
    - Pagador com CNPJ (14 dígitos) é excluído: decisão do contador (14/09/2026) —
      SEFAZ rejeita (cStat=232, IE do destinatário não informada) sem a IE real da
      empresa, que não coletamos no checkout. Fica de fora, sem tentar.
    - Música não é livro: fica fora o pagamento cujo pedido tem item de música (pedido_itens.recurso) —
      pelo vínculo do PIX ao pedido ou, sem ele, pelo txid (no PIX estático do site, txid = id do pedido).
      Também fica fora produto com nfe_automatica = 0 (produto do pedido; sem pedido, o da chave).

    Retorna lista de {id, valor_liquido}.
    """
    rows = db.execute_query(
        """SELECT pp.id,
                  pp.valor - COALESCE(SUM(dp.valor), 0) AS valor_liquido
           FROM pagamento_pix pp
           LEFT JOIN nfe_emitidas ne ON ne.pagamento_pix_id = pp.id
           LEFT JOIN devolucoes_pix dp ON dp.pagamento_pix_id = pp.id
               AND dp.horario_liquidacao IS NOT NULL
           LEFT JOIN pedidos ped ON ped.id = pp.pedido_id
           LEFT JOIN produtos pr ON pr.id = COALESCE(ped.produto_id, pp.produto_id)
           WHERE pp.tenant_slug = %s
             AND (pr.id IS NULL OR pr.nfe_automatica = 1)
             AND NOT EXISTS (SELECT 1 FROM pedido_itens pi
                             WHERE pi.recurso IS NOT NULL
                               AND pi.pedido_id = COALESCE(pp.pedido_id,
                                     CASE WHEN pp.txid REGEXP '^[0-9]+$' THEN CAST(pp.txid AS UNSIGNED) END))
             AND pp.horario <= NOW() - INTERVAL %s DAY
             AND pp.valor >= %s
             AND pp.nfe_emitida_id IS NULL
             AND (ne.id IS NULL OR ne.status_emissao = 'erro')
             AND (ne.status_emissao IS NULL OR ne.status_emissao NOT IN ('rejeitada', 'enviando'))
             AND (pp.cpf_cnpj IS NULL
                  OR LENGTH(REPLACE(REPLACE(REPLACE(pp.cpf_cnpj,'.',''),'-',''),'/','')) != 14)
           GROUP BY pp.id
           HAVING valor_liquido > 0
           ORDER BY pp.id ASC
           LIMIT %s""",
        (tenant_slug, dias_minimos, valor_minimo, limite),
        fetch_all=True,
    )
    return [{'id': r['id'], 'valor_liquido': float(r['valor_liquido'])} for r in rows] if rows else []


def buscar_pagamentos_cartao_sem_nfe(
    config_id: int,
    dias_minimos: int = 7,
    valor_minimo: float = 2.0,
    limite: int = 500,
) -> list[dict]:
    """
    Pagamentos por cartão aprovados elegíveis para NF-e.
    config_id filtra pelo tenant via produtos.nfe_config_id. Pedido com item de música fica fora (não é livro).

    Pagador com CNPJ (14 dígitos) é excluído: decisão do contador (14/09/2026) —
    SEFAZ rejeita (cStat=232, IE do destinatário não informada) sem a IE real da
    empresa, que não coletamos no checkout. Fica de fora, sem tentar.
    """
    rows = db.execute_query(
        """SELECT pc.id, pc.valor, ped.nome_pagador,
                  REPLACE(REPLACE(REPLACE(ped.cpf_cnpj_pagador,'.',''),'-',''),'/','') AS cpf_cnpj,
                  ped.produto_id
           FROM pagamento_cartao pc
           JOIN pedidos ped ON ped.id = pc.pedido_id AND ped.estado_id = 1000
           JOIN produtos p ON p.id = ped.produto_id AND p.nfe_config_id = %s AND p.nfe_automatica = 1
           LEFT JOIN nfe_emitidas ne ON ne.pagamento_cartao_id = pc.id
           WHERE pc.status_cielo = 2
             AND NOT EXISTS (SELECT 1 FROM pedido_itens pi WHERE pi.pedido_id = ped.id AND pi.recurso IS NOT NULL)
             AND pc.valor >= %s
             AND ped.data_pagamento <= NOW() - INTERVAL %s DAY
             AND (ne.id IS NULL OR ne.status_emissao = 'erro')
             AND (ne.status_emissao IS NULL OR ne.status_emissao NOT IN ('rejeitada', 'enviando'))
             AND (ped.cpf_cnpj_pagador IS NULL
                  OR LENGTH(REPLACE(REPLACE(REPLACE(ped.cpf_cnpj_pagador,'.',''),'-',''),'/','')) != 14)
           ORDER BY pc.id ASC
           LIMIT %s""",
        (config_id, valor_minimo, dias_minimos, limite),
        fetch_all=True,
    )
    return list(rows) if rows else []


def buscar_pagamento_cartao_por_id(cartao_id: int) -> dict | None:
    return db.execute_query(
        """SELECT pc.id, pc.valor, pc.bandeira, pc.cartao_mascarado,
                  ped.nome_pagador, ped.produto_id, ped.data_pagamento,
                  REPLACE(REPLACE(REPLACE(ped.cpf_cnpj_pagador,'.',''),'-',''),'/','') AS cpf_cnpj,
                  p.nome AS x_prod, p.isbn, p.nome_nfe
           FROM pagamento_cartao pc
           JOIN pedidos ped ON ped.id = pc.pedido_id
           LEFT JOIN produtos p ON p.id = ped.produto_id
           WHERE pc.id = %s""",
        (cartao_id,),
        fetch_one=True,
    )


def criar_execucao_nfe(
    tenant_id: int,
    pix_elegiveis: int,
    pix_limite_atingido: bool,
    cartao_elegiveis: int,
    cartao_limite_atingido: bool,
) -> int:
    """Registra o início de uma rodada da rotina diária de NF-e. Retorna o id gerado."""
    return db.execute_query(
        """INSERT INTO nfe_execucoes
               (tenant_id, iniciado_em, pix_elegiveis, pix_disparados, pix_limite_atingido,
                cartao_elegiveis, cartao_disparados, cartao_limite_atingido, status)
           VALUES (%s, NOW(), %s, %s, %s, %s, %s, %s, 'em_andamento')""",
        (
            tenant_id, pix_elegiveis, pix_elegiveis, int(pix_limite_atingido),
            cartao_elegiveis, cartao_elegiveis, int(cartao_limite_atingido),
        ),
    )


def finalizar_execucao_nfe(
    execucao_id: int,
    resultados: list[dict],
) -> None:
    """
    Fecha uma execução da rotina diária: agrega os resultados de cada
    emitir_nfe/emitir_nfe_cartao (status, c_stat), soma o valor autorizado via
    join com pagamento_pix/pagamento_cartao, e grava tudo em nfe_execucoes.
    """
    import json
    from collections import Counter

    contagem = Counter(r.get('status', 'desconhecido') for r in resultados)
    qtd_autorizada_100 = sum(1 for r in resultados if r.get('status') == 'autorizada' and r.get('c_stat') == '100')
    qtd_autorizada_150 = sum(1 for r in resultados if r.get('status') == 'autorizada' and r.get('c_stat') == '150')
    nfe_ids = [r['nfe_id'] for r in resultados if r.get('nfe_id')]

    valor_total = 0.0
    if nfe_ids:
        placeholders = ','.join(['%s'] * len(nfe_ids))
        row = db.execute_query(
            f"""SELECT SUM(COALESCE(pp.valor, pc.valor)) AS total
               FROM nfe_emitidas ne
               LEFT JOIN pagamento_pix pp ON pp.id = ne.pagamento_pix_id
               LEFT JOIN pagamento_cartao pc ON pc.id = ne.pagamento_cartao_id
               WHERE ne.id IN ({placeholders}) AND ne.status_emissao = 'autorizada'""",
            tuple(nfe_ids),
            fetch_one=True,
        )
        valor_total = float(row['total']) if row and row['total'] is not None else 0.0

    detalhe = [
        {
            'pagamento_pix_id': r.get('pagamento_pix_id'),
            'pagamento_cartao_id': r.get('pagamento_cartao_id'),
            'nfe_id': r.get('nfe_id'),
            'status': r.get('status'),
            'c_stat': r.get('c_stat'),
            'x_motivo': r.get('x_motivo'),
        }
        for r in resultados
        if r.get('status') in ('rejeitada', 'erro_permanente', 'erro_transiente_esgotado')
    ]

    ultimo_numero = db.execute_query(
        """SELECT ne.ultimo_numero_nfe AS n FROM nfe_execucoes ex
           JOIN nfe_configuracao ne ON ne.id = ex.tenant_id
           WHERE ex.id = %s""",
        (execucao_id,),
        fetch_one=True,
    )

    db.execute_query(
        """UPDATE nfe_execucoes
           SET finalizado_em = NOW(), status = 'concluido',
               qtd_autorizada_100 = %s, qtd_autorizada_150 = %s, qtd_rejeitada = %s,
               qtd_erro = %s, qtd_ja_emitida = %s, valor_total_autorizado = %s,
               ultimo_numero_nfe_final = %s, detalhe_rejeicoes_json = %s
           WHERE id = %s""",
        (
            qtd_autorizada_100,
            qtd_autorizada_150,
            contagem.get('rejeitada', 0),
            contagem.get('erro_permanente', 0) + contagem.get('erro_transiente_esgotado', 0),
            contagem.get('ja_emitida', 0),
            valor_total,
            ultimo_numero['n'] if ultimo_numero else None,
            json.dumps(detalhe, ensure_ascii=False, default=str) if detalhe else None,
            execucao_id,
        ),
    )


def listar_execucoes_nfe(tenant_id: int, limite: int = 30) -> list[dict]:
    return db.execute_query(
        """SELECT * FROM nfe_execucoes WHERE tenant_id = %s
           ORDER BY iniciado_em DESC LIMIT %s""",
        (tenant_id, limite),
        fetch_all=True,
    ) or []
