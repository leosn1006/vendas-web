-- 127: WhatsApp de quem comprou a Música com o vídeo tutorial (docs/MUSICA.md, seção WhatsApp).
-- O aviso de "música pronta" passa a ter 3 templates (musica_pronta, musica_pronta_oferta_v2, musica_pronta_clipe_v2):
-- grava qual saiu e o que a Meta avisou (o com vídeo que falha dá lugar ao musica_pronta). E o clipe_liberado, para
-- quem compra o clipe depois. Idempotente (pode rodar de novo).

SET @tem = (SELECT COUNT(*) FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND COLUMN_NAME = 'comprador_wa_modelo');
SET @sql = IF(@tem = 0, 'ALTER TABLE musicas
    ADD COLUMN comprador_wa_modelo VARCHAR(64) NULL COMMENT ''Template do último aviso de quem comprou (NULL antigo = musica_pronta)'' AFTER comprador_wa_em,
    ADD COLUMN comprador_wa_status VARCHAR(20) NULL COMMENT ''enviado | entregue | lido | falhou (avisos da Meta)'' AFTER comprador_wa_modelo,
    ADD COLUMN comprador_wa_erro VARCHAR(255) NULL COMMENT ''Erro da Meta (código e título); fica depois da troca pelo musica_pronta'' AFTER comprador_wa_status,
    ADD COLUMN comprador_wa_reserva INT NOT NULL DEFAULT 0 COMMENT ''Sobe a cada envio: só a tarefa que leu o valor atual envia (reservar_aviso_comprador)'' AFTER comprador_wa_erro,
    ADD COLUMN clipe_wa_msg_id VARCHAR(128) NULL COMMENT ''wamid do clipe_liberado (clipe comprado depois)'' AFTER comprador_wa_reserva,
    ADD COLUMN clipe_wa_em DATETIME NULL AFTER clipe_wa_msg_id,
    ADD KEY idx_musicas_clipe_wa (clipe_wa_msg_id)', 'SELECT 1');
PREPARE p FROM @sql; EXECUTE p; DEALLOCATE PREPARE p;

