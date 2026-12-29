-- Clipe animado (28/12/2026, docs/MUSICA.md "Vídeo explicativo do clipe"): ~1/3 de quem compra o clipe nunca manda as
-- fotos e o erro do envio só aparecia na tela dela. Marcas pelo navegador dela (como as do videoclipe, migration 118;
-- compra_aberta_em passa a valer para qualquer compra):
--   clipe_como_em            1ª vez que tocou no vídeo de como fazer o clipe (área da compra)
--   clipe_escolheu_em        1ª vez que escolheu uma foto para o clipe
--   clipe_erro_navegador     último erro do clipe no celular dela (foto que não abre, envio, internet, autorização)
--   oferta_video_em          1ª vez que tocou no vídeo da oferta do clipe (comprou só a música)
--   clipe_troca_avisada_em   e-mail "o clipe novo ficou pronto" da troca de fotos (uma vez)
-- As trocas já prontas antes desta migration contam como avisadas (senão a música ajustada, que refaz o clipe,
-- mandaria o aviso da troca dias depois); a que estiver sendo feita no deploy recebe o aviso (manutenção).
-- Deploy: esta migration ANTES do código novo (colunas novas, nulas: o código antigo não sente). Idempotente.
SET NAMES utf8mb4;

SET @tem = (SELECT COUNT(*) FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND COLUMN_NAME = 'clipe_como_em');
SET @sql = IF(@tem = 0, 'ALTER TABLE musicas
    ADD COLUMN clipe_como_em DATETIME NULL COMMENT ''1ª vez que tocou no vídeo de como fazer o clipe'',
    ADD COLUMN clipe_escolheu_em DATETIME NULL COMMENT ''1ª vez que escolheu uma foto para o clipe'',
    ADD COLUMN clipe_erro_navegador VARCHAR(300) COLLATE utf8mb4_unicode_ci NULL
        COMMENT ''Último erro do clipe no celular dela (foto, envio, internet, autorização)'',
    ADD COLUMN oferta_video_em DATETIME NULL COMMENT ''1ª vez que tocou no vídeo da oferta do clipe'',
    ADD COLUMN clipe_troca_avisada_em DATETIME NULL COMMENT ''E-mail do clipe novo da troca de fotos enviado''',
    'SELECT 1');
PREPARE p FROM @sql; EXECUTE p; DEALLOCATE PREPARE p;

UPDATE musicas SET clipe_troca_avisada_em = COALESCE(clipe_avisado_em, NOW()), atualizado_em = atualizado_em
 WHERE clipe_fotos_trocadas = 1 AND clipe_troca_avisada_em IS NULL AND clipe_status = 'pronto';

SHOW COLUMNS FROM musicas WHERE Field IN ('clipe_como_em', 'clipe_escolheu_em', 'clipe_erro_navegador',
                                          'oferta_video_em', 'clipe_troca_avisada_em');
