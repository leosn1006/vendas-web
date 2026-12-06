-- O Google (app Mensagens do Android) abre todo link de SMS com um Chrome de servidor Linux ("X11; Linux x86_64") das
-- redes dele, de segundos a horas depois da entrega, e isso contava como clique (dez/2026: 3401 de 5870 SMS
-- "clicados", 279 por gente). Também "antispam/1.0.0". O filtro (links_curtos.eh_robo) passa a reconhecê-los; aqui o
-- histórico guardado é reclassificado e os cliques dos links afetados são recontados. Idempotente. docs/SMS.md.
-- Só o UA não basta (tablet Android manda o mesmo): é UA E rede do Google (as mesmas de links_curtos.REDES_GOOGLE).
-- As tabelas m116_* são auxiliares desta migration e são apagadas no fim.
SET NAMES utf8mb4;

DROP TABLE IF EXISTS m116_redes_google;
CREATE TABLE m116_redes_google (ini INT UNSIGNED NOT NULL, fim INT UNSIGNED NOT NULL);
INSERT INTO m116_redes_google VALUES
    (INET_ATON('66.249.64.0'), INET_ATON('66.249.95.255')),     -- 66.249.64.0/19
    (INET_ATON('66.102.0.0'), INET_ATON('66.102.15.255')),      -- 66.102.0.0/20
    (INET_ATON('64.233.160.0'), INET_ATON('64.233.191.255')),   -- 64.233.160.0/19
    (INET_ATON('74.125.0.0'), INET_ATON('74.125.255.255')),     -- 74.125.0.0/16
    (INET_ATON('192.178.0.0'), INET_ATON('192.179.255.255')),   -- 192.178.0.0/15
    (INET_ATON('209.85.128.0'), INET_ATON('209.85.255.255')),   -- 209.85.128.0/17
    (INET_ATON('72.14.192.0'), INET_ATON('72.14.255.255')),     -- 72.14.192.0/18
    (INET_ATON('216.239.32.0'), INET_ATON('216.239.63.255'));   -- 216.239.32.0/19

-- Recontar só links com todos os acessos ainda guardados: a limpeza diária (sms.limpeza) apaga os de mais de 90 dias,
-- então um link criado há menos de 89 dias tem todos. (Os links curtos nasceram em 14/11/2026: hoje, todos.) Os
-- acessos de links mais velhos também ficam como estão, para acessos e contadores não se desencontrarem.
SET @desde = NOW() - INTERVAL 89 DAY;

-- Os acessos que viram robô: UA de servidor Linux de uma rede do Google, ou "antispam". IP só IPv4 (ou IPv4 mapeado
-- em IPv6, "::ffff:"), como links_curtos._rede_google; o nginx só escuta IPv4.
DROP TABLE IF EXISTS m116_acessos_robo;
CREATE TABLE m116_acessos_robo (id BIGINT PRIMARY KEY, link_id INT NULL, KEY (link_id))
SELECT a.id, a.link_id FROM links_curtos_acessos a   -- código inexistente também (o admin conta os chutes)
LEFT JOIN links_curtos l ON l.id = a.link_id
WHERE (a.link_id IS NULL OR l.criado_em >= @desde)
  AND (a.user_agent LIKE '%antispam%'
       OR (a.user_agent LIKE '%X11; Linux x86_64%'
           AND REPLACE(a.ip, '::ffff:', '') REGEXP '^[0-9]{1,3}([.][0-9]{1,3}){3}$'
           AND EXISTS (SELECT 1 FROM m116_redes_google g
                       WHERE INET_ATON(REPLACE(a.ip, '::ffff:', '')) BETWEEN g.ini AND g.fim)));

-- Antes. "mesmo_ua_fora_do_google" = o mesmo UA vindo de outra rede (tablet, computador): continua contando como gente.
SELECT 'antes' AS momento, @desde AS recontar_desde,
       (SELECT COUNT(*) FROM links_curtos_acessos a JOIN m116_acessos_robo r ON r.id = a.id
         WHERE a.robo = 0) AS acessos_a_reclassificar,
       (SELECT COUNT(*) FROM links_curtos_acessos a WHERE a.robo = 0 AND a.user_agent LIKE '%X11; Linux x86_64%'
         AND a.id NOT IN (SELECT id FROM m116_acessos_robo)) AS mesmo_ua_fora_do_google,
       (SELECT COUNT(*) FROM links_curtos WHERE marca LIKE 'sms-%') AS links_sms,
       (SELECT SUM(cliques_humanos > 0) FROM links_curtos WHERE marca LIKE 'sms-%') AS sms_clicados,
       (SELECT SUM(cliques_humanos > 0) FROM links_curtos WHERE marca LIKE 'email-%') AS email_clicados;

-- 1) Os acessos desses robôs passam a ser robô.
UPDATE links_curtos_acessos a JOIN m116_acessos_robo r ON r.id = a.id SET a.robo = 1 WHERE a.robo = 0;

-- 2) Recontagem dos links que tiveram acesso desses robôs (os outros não mudam): cliques, primeiro e último clique
-- só com os acessos de pessoa.
UPDATE links_curtos l
JOIN (SELECT DISTINCT link_id FROM m116_acessos_robo WHERE link_id IS NOT NULL) r ON r.link_id = l.id
LEFT JOIN (SELECT link_id, COUNT(*) AS cliques, MIN(criado_em) AS primeiro, MAX(criado_em) AS ultimo
           FROM links_curtos_acessos WHERE robo = 0 AND link_id IS NOT NULL GROUP BY link_id) h
  ON h.link_id = l.id
SET l.cliques_humanos = COALESCE(h.cliques, 0), l.primeiro_clique_em = h.primeiro, l.ultimo_clique_em = h.ultimo
WHERE l.criado_em >= @desde;

-- Depois: acessos_a_reclassificar = 0; sms_clicados perto de 279 (SMS desde 20/11) + os mais novos.
SELECT 'depois' AS momento, @desde AS recontar_desde,
       (SELECT COUNT(*) FROM links_curtos_acessos a JOIN m116_acessos_robo r ON r.id = a.id
         WHERE a.robo = 0) AS acessos_a_reclassificar,
       (SELECT COUNT(*) FROM links_curtos_acessos a WHERE a.robo = 0 AND a.user_agent LIKE '%X11; Linux x86_64%'
         AND a.id NOT IN (SELECT id FROM m116_acessos_robo)) AS mesmo_ua_fora_do_google,
       (SELECT COUNT(*) FROM links_curtos WHERE marca LIKE 'sms-%') AS links_sms,
       (SELECT SUM(cliques_humanos > 0) FROM links_curtos WHERE marca LIKE 'sms-%') AS sms_clicados,
       (SELECT SUM(cliques_humanos > 0) FROM links_curtos WHERE marca LIKE 'email-%') AS email_clicados;
SELECT marca, COUNT(*) AS links, SUM(cliques_humanos > 0) AS clicados FROM links_curtos
WHERE marca IS NOT NULL GROUP BY marca ORDER BY marca;

DROP TABLE IF EXISTS m116_acessos_robo;
DROP TABLE IF EXISTS m116_redes_google;
