-- Migration 122: subtítulo da oferta da novela (docs/NOVELAS.md, "Caminho da cliente", passo 4).
--
-- A oferta no fim do último capítulo grátis dizia "Assista o final: mais N capítulos": a cliente fazia a conta de
-- R$ 1 por capítulo de 1 minuto. Agora ela vende o final ("Descubra como essa história termina"), e o texto fica
-- por novela. NULL = o texto padrão do player. O código funciona antes e depois desta migration.
-- Idempotente.

SET NAMES utf8mb4;

DROP PROCEDURE IF EXISTS _novelas_122_coluna;
DELIMITER //
CREATE PROCEDURE _novelas_122_coluna()
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novelas' AND COLUMN_NAME = 'oferta_subtitulo') THEN
    ALTER TABLE novelas ADD COLUMN oferta_subtitulo VARCHAR(120) NULL
      COMMENT 'Abaixo do oferta_titulo; NULL = "Descubra como essa história termina"' AFTER oferta_titulo;
  END IF;
END //
DELIMITER ;

CALL _novelas_122_coluna();
DROP PROCEDURE _novelas_122_coluna;

SELECT slug, oferta_titulo, oferta_subtitulo FROM novelas;
