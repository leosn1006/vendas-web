-- Música: teste A/B da página em vídeo (31/12/2026, docs/MUSICA_VIDEO.md "Teste A/B"). Quem chega do anúncio em
-- /musica/ é sorteado entre a landing de sempre ('atual') e a página em vídeo da apresentadora ('video').
--   pedidos.variante_landing  a variante do RASCUNHO da visita (1004). Gravada uma vez e nunca trocada: quem volta por
--                             lembrete (e-mail/SMS) ou em outra página continua no grupo dela, e a compra chega pela
--                             música (musicas.pedido_origem_id = este rascunho). 'atual-forcado'/'video-forcado' =
--                             QA (?ab=) ou /musica/v2 direto: ficam fora do resultado. NULL = fora do teste.
--   teste_landing             o percentual por produto (0 = desligado: todo mundo na atual, inclusive quem tem cookie).
-- Deploy: esta migration ANTES do código novo (coluna nova, nula; tabela nova). Idempotente.
SET NAMES utf8mb4;

SET @tem = (SELECT COUNT(*) FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'pedidos' AND COLUMN_NAME = 'variante_landing');
SET @sql = IF(@tem = 0, 'ALTER TABLE pedidos
    ADD COLUMN variante_landing VARCHAR(20) COLLATE utf8mb4_unicode_ci NULL
        COMMENT ''Teste A/B da landing: atual | video | *-forcado (QA). NULL = fora do teste''',
    'SELECT 1');
PREPARE p FROM @sql; EXECUTE p; DEALLOCATE PREPARE p;

CREATE TABLE IF NOT EXISTS teste_landing (
    produto_id        INT NOT NULL PRIMARY KEY,
    percentual_video  TINYINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '0-100: parte das visitas do anúncio que vê o vídeo',
    inicio            DATETIME NULL COMMENT 'Última vez que o teste foi ligado (de 0 para mais de 0)',
    atualizado_em     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

SHOW COLUMNS FROM pedidos WHERE Field = 'variante_landing';
SELECT * FROM teste_landing;
