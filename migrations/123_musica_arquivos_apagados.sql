-- Migration 123: arquivos das prévias não pagas apagados aos 7 dias (docs/MUSICA.md, "Limpeza").
--
-- 18 e 19/12/2026: o disco de 150 GB lotou duas vezes (Redis em MISCONF, site ~12 h fora). 72 GB eram de músicas
-- não pagas, guardadas por 90 dias. Agora a limpeza é em dois tempos: aos 7 dias saem só os ARQUIVOS (99,8% das
-- compras acontecem até o 7º dia) e esta coluna marca a música como expirada (a página da prévia avisa e o checkout
-- recusa); aos 90 dias sai a linha, como antes. A linha fica para o funil de prévias e a origem das vendas.
-- Rodar ANTES do código novo (o código lê a coluna). Idempotente.

SET NAMES utf8mb4;

DROP PROCEDURE IF EXISTS _musica_123_coluna;
DELIMITER //
CREATE PROCEDURE _musica_123_coluna()
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND COLUMN_NAME = 'arquivos_apagados_em') THEN
    ALTER TABLE musicas ADD COLUMN arquivos_apagados_em DATETIME NULL
      COMMENT 'Não paga: arquivos (storage/musica/<token>) apagados pela limpeza; a prévia expirou';
  END IF;
END //
DELIMITER ;

CALL _musica_123_coluna();
DROP PROCEDURE _musica_123_coluna;

SELECT COUNT(*) AS nao_pagas, SUM(arquivos_apagados_em IS NOT NULL) AS expiradas
FROM musicas WHERE liberada_em IS NULL;
