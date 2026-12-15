-- Recompra e indicação (15/12/2026, docs/MUSICA.md "Recompra e indicação"): de onde veio a música nova quando ela
-- nasce de um convite nosso (área da compra, página do presente ou P.S. de um e-mail que já sai), para o quadro
-- "De onde veio a compra" da Analytics Web. Valores em musica/dominio/regras.py ORIGENS_RECOMPRA; NULL = fluxo normal.
-- Deploy: esta migration ANTES do código novo (coluna nova, nula: o código antigo não sente). Idempotente.
SET NAMES utf8mb4;

SET @tem = (SELECT COUNT(*) FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND COLUMN_NAME = 'origem');
SET @sql = IF(@tem = 0, 'ALTER TABLE musicas
    ADD COLUMN origem VARCHAR(40) COLLATE utf8mb4_unicode_ci NULL
        COMMENT ''Convite que trouxe a música (recompra/indicação); NULL = fluxo normal''',
    'SELECT 1');
PREPARE p FROM @sql; EXECUTE p; DEALLOCATE PREPARE p;

SET @tem = (SELECT COUNT(*) FROM information_schema.STATISTICS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND INDEX_NAME = 'idx_musicas_convite');
SET @sql = IF(@tem = 0, 'ALTER TABLE musicas ADD KEY idx_musicas_convite (produto_id, origem, criado_em)', 'SELECT 1');
PREPARE p FROM @sql; EXECUTE p; DEALLOCATE PREPARE p;

SHOW COLUMNS FROM musicas WHERE Field = 'origem';
