-- Custo do gerador da Música no ROI (06/12/2026, docs/MUSICA.md "Custos"): uma linha por pedido de geração ao
-- ApiFrame (cada uma gasta créditos). O ROI soma os créditos do período × US$ por crédito × PTAX (custos_variaveis.py).
-- SEM chave estrangeira para musicas: as músicas não pagas são apagadas depois de 90 dias (política de privacidade) e
-- o custo delas tem de continuar no ROI. Também sem e-mail/telefone (a cliente, quando preciso, vem de musica_id).
-- Passado: desde 20/11 (início do ciclo do financeiro), estimado a partir de musicas.geracoes (estimado = 1).
-- Deploy: código novo primeiro, esta migration logo depois (ver abaixo). Idempotente.
SET NAMES utf8mb4;

CREATE TABLE IF NOT EXISTS musica_geracoes (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    musica_id   INT NULL COMMENT 'musicas.id (sem FK: a música pode ser apagada, o custo fica)',
    produto_id  INT NOT NULL,
    job_id      VARCHAR(64) COLLATE utf8mb4_unicode_ci NULL COMMENT 'Job do gerador (conferência com o painel)',
    motivo      VARCHAR(20) COLLATE utf8mb4_unicode_ci NOT NULL
        COMMENT 'primeira | nova_tentativa | outra_versao | ajuste | estimado',
    creditos    SMALLINT NOT NULL COMMENT 'Créditos gastos (11 no ApiFrame em dez/2026)',
    estimado    TINYINT(1) NOT NULL DEFAULT 0 COMMENT '1 = preenchido pela migration 117 a partir de musicas.geracoes',
    criado_em   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_musica_geracoes_produto (produto_id, criado_em),
    KEY idx_musica_geracoes_musica (musica_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Passado: as gerações de cada música que o código ainda não gravou (musicas.geracoes − linhas já gravadas), assim a
-- ordem do deploy é: código novo primeiro, esta migration logo depois — o que o código gravou não se repete e o que
-- escapou (insert antes desta tabela existir) entra aqui. Sem linha gravada, a última vai na data de gerando_desde e
-- as demais na criação da música. 11 créditos = o valor do ApiFrame no período. Rodar de novo não faz nada (a música
-- que já tem linha estimada é pulada).
INSERT INTO musica_geracoes (musica_id, produto_id, job_id, motivo, creditos, estimado, criado_em)
SELECT m.id, m.produto_id, NULL, 'estimado', 11, 1,
       IF(n.n = 1 AND m.gravadas = 0, GREATEST(COALESCE(m.gerando_desde, m.criado_em), m.criado_em), m.criado_em)
FROM (SELECT mu.id, mu.produto_id, mu.geracoes, mu.gerando_desde, mu.criado_em,
             (SELECT COUNT(*) FROM musica_geracoes g WHERE g.musica_id = mu.id) AS gravadas
      FROM musicas mu
      WHERE mu.criado_em >= '2026-11-20' AND mu.geracoes > 0
        AND NOT EXISTS (SELECT 1 FROM musica_geracoes e WHERE e.musica_id = mu.id AND e.estimado = 1)) m
JOIN (SELECT a.d + 10 * b.d + 1 AS n
      FROM (SELECT 0 d UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
            UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8 UNION ALL SELECT 9) a
      CROSS JOIN (SELECT 0 d UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4) b) n
  ON n.n <= m.geracoes - m.gravadas;

-- Conferência: as linhas das músicas desde 20/11 devem bater com a soma de musicas.geracoes (até 50 por música).
SELECT (SELECT COUNT(*) FROM musica_geracoes g JOIN musicas m ON m.id = g.musica_id
        WHERE m.criado_em >= '2026-11-20') AS linhas,
       (SELECT SUM(LEAST(geracoes, 50)) FROM musicas WHERE criado_em >= '2026-11-20' AND geracoes > 0) AS soma_geracoes;
