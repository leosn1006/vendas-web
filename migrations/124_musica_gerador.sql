-- Migration 124: qual gerador fez cada música e o resultado de cada geração (docs/MUSICA.md "Troca automática de
-- gerador").
--
-- Dez/2026: o gerador caiu três vezes (Mureka 19/11, Suno 08/12, Mureka 22/12) e a troca era à mão. Agora os geradores
-- ficam em ordem (MUSICA_GERADORES: Mureka principal, Suno reserva) e a nova tentativa vai para o outro. Para ver o
-- custo certo, as vendas e as falhas de cada um:
--   musicas.gerador            o gerador da prévia que ela ouve: 'apiframe:mureka' | 'apiframe:suno' | ... (gravado
--                              quando a prévia fica pronta)
--   musicas.provedor           passa a guardar o gerador do job em andamento ('apiframe:mureka'; antes só 'apiframe'):
--                              é quem consulta o job. Alargada para 30.
--   musica_geracoes.gerador    o gerador que aceitou aquela geração (os créditos já são os dele)
--   musica_geracoes.resultado  pronta | falhou | travou (NULL = ainda gerando, ou de antes desta migration)
--
-- Passado: pelos créditos gravados (Mureka 6, Suno 11). O Mureka só existe no código desde 09/12/2026 00h57 (commit
-- af6bc2a); as linhas estimadas pela 117 são todas de antes de 06/12, com 11 = Suno, correto. Nas músicas, pela última
-- geração delas (a "outra versão" que falhou pode marcar a errada: raro); as de antes da 117 (sem linha), Suno.
-- Rodar ANTES do código novo (o código grava as colunas). Idempotente.

SET NAMES utf8mb4;

DROP PROCEDURE IF EXISTS _musica_124_colunas;
DELIMITER //
CREATE PROCEDURE _musica_124_colunas()
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND COLUMN_NAME = 'gerador') THEN
    ALTER TABLE musicas ADD COLUMN gerador VARCHAR(30) COLLATE utf8mb4_unicode_ci NULL
      COMMENT 'Gerador da última geração: apiframe:mureka | apiframe:suno | simulado' AFTER provedor;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musica_geracoes' AND COLUMN_NAME = 'gerador') THEN
    ALTER TABLE musica_geracoes ADD COLUMN gerador VARCHAR(30) COLLATE utf8mb4_unicode_ci NULL
      COMMENT 'Gerador que aceitou: apiframe:mureka | apiframe:suno | simulado' AFTER motivo;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musica_geracoes' AND COLUMN_NAME = 'resultado') THEN
    ALTER TABLE musica_geracoes ADD COLUMN resultado VARCHAR(10) COLLATE utf8mb4_unicode_ci NULL
      COMMENT 'pronta | falhou | travou (NULL = gerando ou anterior à migration 124)' AFTER creditos;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM information_schema.STATISTICS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musica_geracoes'
                   AND INDEX_NAME = 'idx_musica_geracoes_job') THEN
    ALTER TABLE musica_geracoes ADD KEY idx_musica_geracoes_job (job_id);
  END IF;
END //
DELIMITER ;

CALL _musica_124_colunas();
DROP PROCEDURE _musica_124_colunas;

ALTER TABLE musicas MODIFY provedor VARCHAR(30) COLLATE utf8mb4_unicode_ci NULL
    COMMENT 'Gerador do job em andamento (quem consulta): apiframe:mureka | apiframe:suno | simulado; antigo: apiframe';

-- Passado das gerações: pelos créditos (só o Apiframe gravou créditos > 0).
UPDATE musica_geracoes SET gerador = 'apiframe:mureka' WHERE gerador IS NULL AND creditos = 6;
UPDATE musica_geracoes SET gerador = 'apiframe:suno' WHERE gerador IS NULL AND creditos = 11;

-- Passado das músicas: o gerador da última geração delas; sem linha (antes de 20/11), Suno.
UPDATE musicas m
JOIN (SELECT musica_id, MAX(id) AS id FROM musica_geracoes WHERE gerador IS NOT NULL AND musica_id IS NOT NULL
      GROUP BY musica_id) u ON u.musica_id = m.id
JOIN musica_geracoes g ON g.id = u.id
SET m.gerador = g.gerador
WHERE m.gerador IS NULL AND m.provedor = 'apiframe';
UPDATE musicas SET gerador = 'apiframe:suno'
WHERE gerador IS NULL AND provedor = 'apiframe' AND COALESCE(gerando_desde, criado_em) < '2026-12-08 21:00';

SELECT gerador, COUNT(*) AS musicas, SUM(liberada_em IS NOT NULL) AS pagas FROM musicas
WHERE provedor IS NOT NULL GROUP BY gerador;
