-- De onde veio a compra da Música (06/12/2026, docs/MUSICA.md "De onde veio a compra"): cada lembrete, por e-mail ou
-- SMS, sai com um link curto marcado (canal-etapa-n, ex.: email-previa-1, sms-checkout-2). O link é o registro do
-- envio; o clique de pessoa soma cliques_humanos e grava ultimo_clique_em. Idempotente.
SET NAMES utf8mb4;

SET @tem = (SELECT COUNT(*) FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'links_curtos' AND COLUMN_NAME = 'marca');
SET @sql = IF(@tem = 0, 'ALTER TABLE links_curtos
    ADD COLUMN marca VARCHAR(40) COLLATE utf8mb4_unicode_ci NULL COMMENT ''canal-etapa-n do lembrete, ex.: email-previa-1'',
    ADD COLUMN ultimo_clique_em DATETIME NULL COMMENT ''Último clique de pessoa (o primeiro fica em primeiro_clique_em)'',
    ADD KEY idx_links_curtos_marca (marca)',
    'SELECT 1');
PREPARE p FROM @sql; EXECUTE p; DEALLOCATE PREPARE p;

-- O quadro liga o link ao envio do SMS (sms_envios.link_id).
SET @tem = (SELECT COUNT(*) FROM information_schema.STATISTICS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'sms_envios' AND INDEX_NAME = 'idx_sms_envios_link');
SET @sql = IF(@tem = 0, 'ALTER TABLE sms_envios ADD KEY idx_sms_envios_link (link_id)', 'SELECT 1');
PREPARE p FROM @sql; EXECUTE p; DEALLOCATE PREPARE p;

-- Antes: quantos links de lembrete por SMS existem e quantos já têm marca.
SELECT 'antes' AS momento, COUNT(*) AS links_sms_lembrete, SUM(l.marca IS NOT NULL) AS com_marca,
       SUM(l.ultimo_clique_em IS NOT NULL) AS com_ultimo_clique
FROM links_curtos l JOIN sms_envios s ON s.link_id = l.id
WHERE l.origem = 'musica_lembrete' AND s.origem = 'musica_lembrete';

-- SMS antigos: a marca vem da etapa do envio ('previa 1' -> 'sms-previa-1'). Só links de lembrete da Música, só os
-- ainda sem marca, só etapa no formato "<etapa> <n>".
UPDATE links_curtos l JOIN sms_envios s ON s.link_id = l.id
SET l.marca = CONCAT('sms-', REPLACE(s.etapa, ' ', '-'))
WHERE l.origem = 'musica_lembrete' AND s.origem = 'musica_lembrete' AND l.marca IS NULL
  AND s.etapa REGEXP '^(letra|previa|checkout) [0-9]+$';

-- Último clique de pessoa, dos acessos guardados (90 dias); antes disso, o primeiro clique.
UPDATE links_curtos l
JOIN (SELECT link_id, MAX(criado_em) AS ultimo FROM links_curtos_acessos
      WHERE robo = 0 AND link_id IS NOT NULL GROUP BY link_id) a ON a.link_id = l.id
SET l.ultimo_clique_em = a.ultimo
WHERE l.ultimo_clique_em IS NULL AND l.cliques_humanos > 0;
UPDATE links_curtos SET ultimo_clique_em = primeiro_clique_em
WHERE ultimo_clique_em IS NULL AND primeiro_clique_em IS NOT NULL;

-- Depois: com_marca deve ser igual a links_sms_lembrete.
SELECT 'depois' AS momento, COUNT(*) AS links_sms_lembrete, SUM(l.marca IS NOT NULL) AS com_marca,
       SUM(l.ultimo_clique_em IS NOT NULL) AS com_ultimo_clique
FROM links_curtos l JOIN sms_envios s ON s.link_id = l.id
WHERE l.origem = 'musica_lembrete' AND s.origem = 'musica_lembrete';
SELECT marca, COUNT(*) AS links FROM links_curtos WHERE marca IS NOT NULL GROUP BY marca ORDER BY marca;
