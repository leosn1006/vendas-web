-- Clipe animado 3D da Música (dez/2026, docs/MUSICA.md "Clipe animado"): a IA lê a letra, faz um retrato 3D das
-- pessoas pelas fotos e uma imagem por frase, sincronizada com a música. Substitui o vídeo de fotos na vitrine
-- (o vídeo de fotos continua para quem já comprou).
--
-- 1) musicas: o estado do clipe
--      clipe_status            NULL | fazendo | pronto | erro
--      clipe_erro              motivo da falha (para a equipe)
--      clipe_pedido_id         pedido que liberou o clipe (o da compra junto ou o do botão "transformar em clipe"):
--                              a regra "um clipe por música"
--      clipe_consentimento_em  quando ela marcou "autorizo usar estas fotos só para o meu clipe" (LGPD)
--      clipe_fotos_trocadas    1 = já usou a troca de fotos grátis (uma, até 7 dias depois de pronto)
--      clipe_pronto_em, clipe_avisado_em (e-mail "ficou pronto"), clipe_lembrete_em (e-mail "esperando as fotos")
--      clipe_gerador           o gerador de imagem das cenas (fal:muse-image-2 | fal:gpt-image-2 | simulado)
--      clipe_versao            a versão da música (1 ou 2) que o clipe usa
--      clipe_rodando_em        batimento da tarefa que faz o clipe (reivindicação: nunca duas ao mesmo tempo)
--      clipe_agendado_em       quando a tarefa foi para a fila (a que sumiu da fila é agendada de novo)
--      clipe_limpo_em          fotos e retrato apagados (limpeza diária, DIAS_TROCAR_FOTOS_CLIPE depois de pronto)
-- 2) musica_geracoes vira o custo de toda chamada paga da Música, não só do Apiframe:
--      etapa       musica (Apiframe, como antes) | retrato | roteiro | cena | whisper
--      quantidade  + unidade (credito | imagem | token_entrada | token_saida | minuto): o ROI multiplica pelo preço da
--                  configuração (custos_variaveis.py); nada gravado em reais. O fornecedor é o prefixo de `gerador`.
--      As linhas antigas: etapa musica, quantidade = creditos, unidade credito.
-- 3) Catálogo e planos (produto "Música de Presente", Brasil), todos INATIVOS. ⚠️ NÃO ATIVAR antes do código da área
--    da compra (fotos do clipe) e da compra depois (liberação do 'clipe-avulso') estar em produção: sem ele, quem
--    pagar recebe só a música. O Leo ativa no admin depois do teste real:
--      entregável recurso 'animacao'
--      plano 'clipe'        "Música + Clipe animado" R$ 29,90 (música + animação; os mesmos order bumps do plano
--                           'videoclipe'). Ao ativar, desativar o 'videoclipe' no admin (não apagar: pedidos antigos).
--      plano 'clipe-avulso' "Clipe animado", fora da vitrine (renovacao = 1): o botão "transformar em clipe" de quem
--                           comprou só a música. Preço provisório R$ 14,90 — conferir com o Leo antes de ativar.
-- Deploy: esta migration ANTES do código novo (colunas nulas; planos inativos). Idempotente.
SET NAMES utf8mb4;

-- ------------------------------------------------------------------ 1) musicas
SET @tem = (SELECT COUNT(*) FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND COLUMN_NAME = 'clipe_status');
SET @sql = IF(@tem = 0, 'ALTER TABLE musicas
    ADD COLUMN clipe_status VARCHAR(15) COLLATE utf8mb4_unicode_ci NULL COMMENT ''Clipe animado: fazendo | pronto | erro'',
    ADD COLUMN clipe_erro VARCHAR(500) COLLATE utf8mb4_unicode_ci NULL,
    ADD COLUMN clipe_pedido_id INT NULL COMMENT ''Pedido que liberou o clipe animado (um por música)'',
    ADD COLUMN clipe_consentimento_em DATETIME NULL COMMENT ''Autorizou o uso das fotos só para o clipe'',
    ADD COLUMN clipe_fotos_trocadas TINYINT(1) NOT NULL DEFAULT 0 COMMENT ''1 = já usou a troca de fotos grátis'',
    ADD COLUMN clipe_pronto_em DATETIME NULL,
    ADD COLUMN clipe_avisado_em DATETIME NULL COMMENT ''E-mail "seu clipe ficou pronto"'',
    ADD COLUMN clipe_lembrete_em DATETIME NULL COMMENT ''E-mail "seu clipe está esperando as fotos"'',
    ADD COLUMN clipe_gerador VARCHAR(30) COLLATE utf8mb4_unicode_ci NULL COMMENT ''Gerador das cenas do clipe'',
    ADD KEY idx_musicas_clipe_pedido (clipe_pedido_id)',
    'SELECT 1');
PREPARE p FROM @sql; EXECUTE p; DEALLOCATE PREPARE p;

-- Colunas que entraram depois do primeiro rascunho desta migration: cada uma com a sua checagem.
DROP PROCEDURE IF EXISTS _musica_125_colunas;
DELIMITER //
CREATE PROCEDURE _musica_125_colunas()
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND COLUMN_NAME = 'clipe_versao') THEN
    ALTER TABLE musicas ADD COLUMN clipe_versao TINYINT NULL COMMENT 'Versão da música (1 ou 2) usada no clipe';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND COLUMN_NAME = 'clipe_limpo_em') THEN
    ALTER TABLE musicas ADD COLUMN clipe_limpo_em DATETIME NULL
      COMMENT 'Fotos e retrato do clipe apagados (limpeza, LGPD)';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND COLUMN_NAME = 'clipe_rodando_em') THEN
    ALTER TABLE musicas ADD COLUMN clipe_rodando_em DATETIME NULL
      COMMENT 'Batimento da tarefa que está fazendo o clipe (uma por vez)';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musicas' AND COLUMN_NAME = 'clipe_agendado_em') THEN
    ALTER TABLE musicas ADD COLUMN clipe_agendado_em DATETIME NULL
      COMMENT 'Quando a tarefa do clipe foi para a fila (atualizado_em muda com qualquer escrita)';
  END IF;
END //
DELIMITER ;

CALL _musica_125_colunas();
DROP PROCEDURE _musica_125_colunas;

-- ------------------------------------------------------------------ 2) musica_geracoes
SET @tem = (SELECT COUNT(*) FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'musica_geracoes' AND COLUMN_NAME = 'etapa');
SET @sql = IF(@tem = 0, 'ALTER TABLE musica_geracoes
    ADD COLUMN etapa VARCHAR(10) COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT ''musica''
        COMMENT ''musica (Apiframe) | retrato | roteiro | cena | whisper'' AFTER motivo,
    ADD COLUMN quantidade DECIMAL(12,3) NULL COMMENT ''Quanto foi gasto, na unidade abaixo'' AFTER creditos,
    ADD COLUMN unidade VARCHAR(15) COLLATE utf8mb4_unicode_ci NULL
        COMMENT ''credito | imagem | token_entrada | token_saida | minuto'' AFTER quantidade',
    'SELECT 1');
PREPARE p FROM @sql; EXECUTE p; DEALLOCATE PREPARE p;

ALTER TABLE musica_geracoes MODIFY creditos SMALLINT NOT NULL DEFAULT 0
    COMMENT 'Créditos do Apiframe (0 nas outras etapas: o custo delas é quantidade × unidade)';

UPDATE musica_geracoes SET quantidade = creditos, unidade = 'credito'
WHERE unidade IS NULL AND etapa = 'musica';

-- ------------------------------------------------------------------ 3) catálogo e planos
SET @produto = (SELECT id FROM produtos WHERE nome = 'Música de Presente');

INSERT INTO entregaveis (tipo, recurso, nome_venda, descricao)
SELECT 'musica', 'animacao', 'Clipe animado em 3D', 'A sua música vira um clipe animado em 3D com vocês'
FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM entregaveis WHERE tipo = 'musica' AND recurso = 'animacao');

SET @e_musica = (SELECT MIN(id) FROM entregaveis WHERE tipo = 'musica' AND recurso = 'musica');
SET @e_clipe = (SELECT MIN(id) FROM entregaveis WHERE tipo = 'musica' AND recurso = 'animacao');
SET @plano_video = (SELECT id FROM produto_planos WHERE produto_id = @produto AND slug = 'videoclipe');

INSERT INTO produto_planos (produto_id, slug, nome, descricao, imagem_grande, preco_original, preco_promocional,
                            desconto_oferta, padrao, vitrine, renovacao, ordem, ativo)
SELECT @produto, p.slug, p.nome, p.descricao, p.imagem, p.preco, p.preco, 0, 0, p.vitrine, p.renovacao, p.ordem, 0
FROM (SELECT 'clipe' AS slug, 'Música + Clipe animado' AS nome,
             'A sua música e um clipe animado em 3D com vocês, feito a partir das suas fotos' AS descricao,
             'musica-plano-videoclipe.webp' AS imagem, 29.90 AS preco, 1 AS vitrine, 0 AS renovacao, 3 AS ordem
      UNION ALL SELECT 'clipe-avulso', 'Clipe animado',
             'A sua música vira um clipe animado em 3D com vocês', 'musica-plano-videoclipe.webp', 14.90, 0, 1, 4) p
WHERE @produto IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM produto_planos pp WHERE pp.produto_id = @produto AND pp.slug = p.slug);

SET @plano_clipe = (SELECT id FROM produto_planos WHERE produto_id = @produto AND slug = 'clipe');
SET @plano_avulso = (SELECT id FROM produto_planos WHERE produto_id = @produto AND slug = 'clipe-avulso');

-- Principais: música + animação no 'clipe'; só a animação no 'clipe-avulso'.
INSERT INTO plano_entregaveis (produto_id, plano_id, entregavel_id, papel, preco_original, preco_promocional, ordem)
SELECT @produto, i.plano_id, i.entregavel_id, 'principal', 0.00, 0.00, i.ordem
FROM (SELECT @plano_clipe AS plano_id, @e_musica AS entregavel_id, 1 AS ordem
      UNION ALL SELECT @plano_clipe, @e_clipe, 2
      UNION ALL SELECT @plano_avulso, @e_clipe, 1) i
WHERE i.plano_id IS NOT NULL AND i.entregavel_id IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM plano_entregaveis pe WHERE pe.plano_id = i.plano_id AND pe.entregavel_id = i.entregavel_id);

-- Order bumps do 'clipe' = os do 'videoclipe' de hoje (preço e ordem como estão no admin).
INSERT INTO plano_entregaveis (produto_id, plano_id, entregavel_id, papel, preco_original, preco_promocional, ordem)
SELECT @produto, @plano_clipe, pe.entregavel_id, pe.papel, pe.preco_original, pe.preco_promocional, pe.ordem
FROM plano_entregaveis pe
WHERE @plano_clipe IS NOT NULL AND pe.plano_id = @plano_video AND pe.papel = 'bump'
  AND NOT EXISTS (SELECT 1 FROM plano_entregaveis x WHERE x.plano_id = @plano_clipe AND x.entregavel_id = pe.entregavel_id);

-- Conferência: os planos da Música com os itens.
SELECT pp.id, pp.slug, pp.nome, pp.preco_promocional, pp.vitrine, pp.renovacao, pp.ativo,
       GROUP_CONCAT(CONCAT(e.recurso, ':', pe.papel) ORDER BY pe.papel, pe.ordem) AS itens
FROM produto_planos pp
LEFT JOIN plano_entregaveis pe ON pe.plano_id = pp.id
LEFT JOIN entregaveis e ON e.id = pe.entregavel_id
WHERE pp.produto_id = @produto
GROUP BY pp.id ORDER BY pp.ordem, pp.id;
