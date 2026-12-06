-- Lembretes da Música em novos tempos (06/12/2026, docs/MUSICA.md "Lembretes"): o e-mail sai a qualquer hora e o SMS
-- do 1º lembrete também; do 2º em diante, o SMS fora da janela (8h–22h no país dela) fica guardado nesta coluna e sai
-- na abertura da janela, se ela ainda não pagou nem mudou de etapa (casos_de_uso.enviar_sms_guardados). A música é a
-- musica_id da própria série. Idempotente.
SET NAMES utf8mb4;

SET @tem = (SELECT COUNT(*) FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musica_lembretes' AND COLUMN_NAME = 'sms_guardado');
SET @sql = IF(@tem = 0, 'ALTER TABLE musica_lembretes
    ADD COLUMN sms_guardado TINYINT NULL COMMENT ''Nº do lembrete cujo SMS espera a janela de horário (NULL = nenhum)'',
    ADD KEY idx_musica_lembretes_sms_guardado (sms_guardado)',
    'SELECT 1');
PREPARE p FROM @sql; EXECUTE p; DEALLOCATE PREPARE p;

SHOW COLUMNS FROM musica_lembretes WHERE Field = 'sms_guardado';
