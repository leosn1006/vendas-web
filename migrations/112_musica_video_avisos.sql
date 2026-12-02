-- Videoclipe (02/12/2026, docs/MUSICA.md "Videoclipe"): ~1 em cada 10 compradores do vídeo escrevia "paguei e só veio o
-- áudio" — o vídeo é montado com as fotos DELA e nada avisava disso nem de quando ficava pronto. Duas marcas, para cada
-- aviso sair uma vez só: o e-mail "seu vídeo ficou pronto" e o lembrete "seu vídeo está esperando as suas fotos".
-- Idempotente.
SET NAMES utf8mb4;

SET @tem = (SELECT COUNT(*) FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND COLUMN_NAME = 'video_avisado_em');
SET @sql = IF(@tem = 0, 'ALTER TABLE musicas
    ADD COLUMN video_avisado_em DATETIME NULL COMMENT ''E-mail "seu videoclipe ficou pronto" enviado a quem comprou (uma vez)'',
    ADD COLUMN video_lembrete_em DATETIME NULL COMMENT ''Lembrete "seu vídeo está esperando as suas fotos" enviado (uma vez)''',
    'SELECT 1');
PREPARE p FROM @sql; EXECUTE p; DEALLOCATE PREPARE p;

SHOW COLUMNS FROM musicas LIKE 'video%';
