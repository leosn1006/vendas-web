-- Cadastro do produto Novela de Bolso (novelinhas originais feitas com IA) — 1ª série: A Marmiteira.
-- Um produto só para todas as novelas no começo; cada novela é um plano. O plano padrão é A Marmiteira e entra a R$ 0,20
-- para o teste com pessoas convidadas; o Leo muda para R$ 10,90 (sem desconto) no admin antes do público geral. Idempotente: se o produto já existir (pelo nome), nada é inserido de novo.
--
-- Empresa: LB (antiga LSN, tenant lsn-livros), sem NF-e automática (igual à Música: não é livro).
--
-- O que NÃO vai aqui:
--   * O entregável da novela (capítulos em vídeo): precisa de um tipo novo em `entregaveis` e da tela de
--     capítulos na Estante — vem em migration própria, junto com o código. Enquanto o plano não tiver item
--     principal, o checkout responde 404 (regra do "plano à venda").
--   * E-mail remetente (precisa estar em "Enviar e-mail como" do Gmail do admin@).
--   * "Disponível para venda no site": entra DESLIGADO; ligar no admin quando tudo acima estiver pronto.
--   * Planilha do Google Ads: só quando for anunciar.

SET NAMES utf8mb4;

INSERT INTO produtos (nome, preco, ativo, disponivel_web, nfe_automatica, nfe_config_id, numero_convenio_bb, idioma,
                      email_nome_remetente, email_cor_primaria, email_cor_secundaria,
                      checkout_marca, checkout_cor_fundo, checkout_cor_destaque)
SELECT 'Novela de Bolso', 0.20, 1, 0, 0,
       (SELECT id FROM nfe_configuracao WHERE tenant_slug = 'lsn-livros'),
       (SELECT numero_convenio_bb FROM produtos WHERE id = 12),
       'pt-BR',
       'Novela de Bolso', '#B8892E', '#8A6420',
       'Novela de Bolso', '#0E1416', '#D4A857'
FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM produtos WHERE nome = 'Novela de Bolso');

SET @produto = (SELECT id FROM produtos WHERE nome = 'Novela de Bolso');

-- Plano padrão: A Marmiteira. Preço "de" = preço cobrado (sem desconto inventado), sem desconto de oferta.
-- Imagens em static/images: capa 3:4 (Estante) e banner horizontal (checkout).
INSERT INTO produto_planos (produto_id, slug, nome, descricao, imagem_grande, imagem_pequena,
                            preco_original, preco_promocional, desconto_oferta, padrao, vitrine, renovacao, ativo)
SELECT @produto, 'marmiteira', 'A Marmiteira — novela completa (15 capítulos)',
       'Eles a humilharam. Não sabiam quem ela era.',
       'novela-marmiteira-banner.webp', 'novela-marmiteira-capa.webp',
       0.20, 0.20, 0, 1, 1, 0, 1
FROM DUAL
WHERE @produto IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM produto_planos pp WHERE pp.produto_id = @produto AND pp.slug = 'marmiteira');

-- Chave PIX própria da venda web, na conta da LB (tenant lsn-livros).
INSERT INTO chaves_pix_produto (produto_id, chave_pix, tenant_slug, ativo, para_venda_web)
SELECT @produto, 'ee9486d9-4493-45ae-8741-9c5ceb46f926', 'lsn-livros', 1, 1
FROM DUAL
WHERE @produto IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM chaves_pix_produto WHERE chave_pix = 'ee9486d9-4493-45ae-8741-9c5ceb46f926');

-- Cartão (Cielo): até 2x sem juros quando estiver a R$ 10,90 (2 × R$ 5,45; mínimo de R$ 5 por parcela — a R$ 0,20 só à vista). Nome na fatura ≤ 13 letras.
INSERT INTO config_cartao_produto (produto_id, ativo, max_parcelas, parcelas_sem_juros, taxa_juros_mensal, soft_descriptor)
SELECT @produto, 1, 2, 2, 0.00, 'NovelaDeBolso'
FROM DUAL
WHERE @produto IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM config_cartao_produto WHERE produto_id = @produto);

-- Conferência (deve mostrar 1 produto, LB, sem NF-e automática, fora do site, e 1 plano padrão de R$ 0,20):
SELECT p.id AS produto_id, p.nome, p.disponivel_web, p.nfe_automatica,
       (SELECT tenant_slug FROM nfe_configuracao WHERE id = p.nfe_config_id) AS empresa, p.numero_convenio_bb,
       pp.slug, pp.nome AS plano, pp.preco_promocional, pp.padrao, pp.imagem_grande, pp.imagem_pequena
FROM produtos p LEFT JOIN produto_planos pp ON pp.produto_id = p.id
WHERE p.id = @produto;
