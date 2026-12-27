-- Migration 126: o atendimento por e-mail da Música marca o pedido que não fazemos (docs/ATENDIMENTO_EMAIL.md
-- "Música", "Ficha da cliente").
--
-- Dez/2026: o "Dá sim" do ajuste saiu sozinho para quem pediu a própria voz na música. Agora a triagem diz quando a
-- pessoa pediu algo que não fazemos (voz própria, só o instrumental, idioma ou estilo que não temos...): a decisão
-- manda para uma pessoa, com um rascunho, e a tela mostra o aviso. As colunas servem ao aviso e à medição da
-- primeira semana (% dos e-mails marcados).
--   emails_atendimento.fora_do_que_fazemos  1 = a triagem viu um pedido que não fazemos (só a Música)
--   emails_atendimento.o_que_pediu          o que ela pediu, em poucas palavras (texto da IA, para quem atende)
-- Rodar ANTES do código novo (o código grava as colunas). Idempotente.

SET NAMES utf8mb4;

DROP PROCEDURE IF EXISTS _atendimento_126_colunas;
DELIMITER //
CREATE PROCEDURE _atendimento_126_colunas()
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'emails_atendimento'
                   AND COLUMN_NAME = 'fora_do_que_fazemos') THEN
    ALTER TABLE emails_atendimento ADD COLUMN fora_do_que_fazemos TINYINT(1) NOT NULL DEFAULT 0
      COMMENT 'Música: a triagem viu um pedido que não fazemos' AFTER motivo_triagem;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'emails_atendimento'
                   AND COLUMN_NAME = 'o_que_pediu') THEN
    ALTER TABLE emails_atendimento ADD COLUMN o_que_pediu VARCHAR(255) COLLATE utf8mb4_unicode_ci NULL
      COMMENT 'Música: o que ela pediu (quando fora_do_que_fazemos)' AFTER fora_do_que_fazemos;
  END IF;
END //
DELIMITER ;
CALL _atendimento_126_colunas();
DROP PROCEDURE IF EXISTS _atendimento_126_colunas;
