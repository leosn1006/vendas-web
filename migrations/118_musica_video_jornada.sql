-- Videoclipe (11/12/2026, docs/MUSICA.md "Videoclipe"): metade de quem pagou o vídeo não fazia (35 de 69 em 08–11/12),
-- e 29 dessas 35 nem tentaram (nenhuma foto no servidor). Marcas para ver onde ela para e para a recuperação:
--   compra_aberta_em       1ª vez que ela abriu a área da compra no navegador (robô de link e equipe logada não contam)
--   video_escolheu_em      1ª vez que escolheu fotos para o vídeo
--   video_erro_navegador   último erro no celular dela (foto que não abriu, internet que caiu): o servidor não vê
--   video_recuperacao_em   e-mail único da recuperação de quem pagou e não fez (musica/ferramentas/recuperar_videos.py)
-- Deploy: esta migration ANTES do código novo (colunas novas, nulas: o código antigo não sente). Idempotente.
SET NAMES utf8mb4;

SET @tem = (SELECT COUNT(*) FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND COLUMN_NAME = 'compra_aberta_em');
SET @sql = IF(@tem = 0, 'ALTER TABLE musicas
    ADD COLUMN compra_aberta_em DATETIME NULL COMMENT ''1ª vez que quem comprou abriu a área da compra'',
    ADD COLUMN video_escolheu_em DATETIME NULL COMMENT ''1ª vez que escolheu fotos para o videoclipe'',
    ADD COLUMN video_erro_navegador VARCHAR(300) COLLATE utf8mb4_unicode_ci NULL
        COMMENT ''Último erro do vídeo no celular dela (foto que não abriu, internet que caiu)'',
    ADD COLUMN video_recuperacao_em DATETIME NULL COMMENT ''E-mail da recuperação do vídeo enviado (uma vez)''',
    'SELECT 1');
PREPARE p FROM @sql; EXECUTE p; DEALLOCATE PREPARE p;

SHOW COLUMNS FROM musicas WHERE Field IN ('compra_aberta_em', 'video_escolheu_em', 'video_erro_navegador',
                                          'video_recuperacao_em');
