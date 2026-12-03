-- A cliente ajusta a música já paga (02/12/2026, docs/MUSICA.md "A cliente ajusta a música"): pela página
-- /compra/<guid>/ajustar ela refaz a própria música uma vez grátis (antes, só o admin, em "Refazer"). Usa o mesmo
-- rascunho do admin (musicas.rascunho_de), com duas marcas:
-- - ajuste_cliente_em (na música dela): quando mandou criar a música nova = o ajuste grátis foi usado;
-- - rascunho_cliente (no rascunho): 1 = foi ela quem começou (o admin vê um selo; a página dela só mostra os dela);
-- - ajustes_comecados_cliente (na música dela): quantas vezes ela começou um ajuste (desistir antes de criar a música
--   não gasta o ajuste grátis, mas cada começo pode custar uma letra da OpenAI: o limite é RECOMECOS_AJUSTE_CLIENTE).
-- Idempotente.
SET NAMES utf8mb4;

SET @tem = (SELECT COUNT(*) FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND COLUMN_NAME = 'ajuste_cliente_em');
SET @sql = IF(@tem = 0, 'ALTER TABLE musicas
    ADD COLUMN ajuste_cliente_em DATETIME NULL COMMENT ''A cliente usou o ajuste grátis (mandou criar a música nova)'',
    ADD COLUMN rascunho_cliente TINYINT(1) NOT NULL DEFAULT 0 COMMENT ''Rascunho começado pela cliente (1) ou pelo admin (0)''',
    'SELECT 1');
PREPARE p FROM @sql; EXECUTE p; DEALLOCATE PREPARE p;

SET @tem = (SELECT COUNT(*) FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND COLUMN_NAME = 'ajustes_comecados_cliente');
SET @sql = IF(@tem = 0, 'ALTER TABLE musicas
    ADD COLUMN ajustes_comecados_cliente INT NOT NULL DEFAULT 0 COMMENT ''Quantas vezes a cliente começou um ajuste''',
    'SELECT 1');
PREPARE p FROM @sql; EXECUTE p; DEALLOCATE PREPARE p;

SHOW COLUMNS FROM musicas WHERE Field IN ('ajuste_cliente_em', 'rascunho_cliente', 'ajustes_comecados_cliente');
