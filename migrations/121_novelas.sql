-- Novelas (Novela de Bolso, docs/NOVELAS.md): entregável do tipo 'novela', fichas dos capítulos e o funil do player.
-- Rodar DEPOIS da 120. Idempotente.
--   estado 1012 = novela: tocou em "Assistir", vendo os capítulos grátis (nunca é pago; a compra é o pedido do
--                 checkout ?ref=<guid>, vinculado a este — o player libera o resto pelo vínculo)
--   novelas          = uma por entregável: endereço (slug), pasta em storage/novelas, capítulos grátis, oferta
--   novela_capitulos = número, título, arquivo e duração de cada capítulo (gravados pelo novelas.publicar)
--   novela_eventos   = funil por pedido (cada evento/capítulo conta uma vez)
SET NAMES utf8mb4;

INSERT IGNORE INTO estado_pedidos (id, descricao) VALUES
    (1012, 'Novela: assistindo os capítulos grátis');

ALTER TABLE entregaveis
    MODIFY tipo ENUM('ebook','app','musica','novela') CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
        NOT NULL DEFAULT 'ebook';

CREATE TABLE IF NOT EXISTS novelas (
    id                INT AUTO_INCREMENT PRIMARY KEY,
    entregavel_id     INT NOT NULL,
    slug              VARCHAR(40) NOT NULL COMMENT 'Endereço: /novela/assistir/<slug>; pasta: storage/novelas/<slug>',
    titulo            VARCHAR(120) NOT NULL,
    sinopse           VARCHAR(300) NULL,
    capitulos_gratis  TINYINT UNSIGNED NOT NULL DEFAULT 6,
    oferta_titulo     VARCHAR(80) NULL COMMENT 'Fim do último capítulo grátis, ex.: "E agora, Maria?"',
    ativa             TINYINT(1) NOT NULL DEFAULT 1,
    criado_em         TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uk_novelas_slug (slug),
    UNIQUE KEY uk_novelas_entregavel (entregavel_id),
    CONSTRAINT fk_novelas_entregavel FOREIGN KEY (entregavel_id) REFERENCES entregaveis (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS novela_capitulos (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    novela_id   INT NOT NULL,
    numero      TINYINT UNSIGNED NOT NULL,
    titulo      VARCHAR(120) NULL,
    arquivo     VARCHAR(60) NOT NULL COMMENT 'Nome do mp4 dentro de storage/novelas/<slug>/ (legenda: mesmo nome .vtt)',
    legenda     TINYINT(1) NOT NULL DEFAULT 0 COMMENT '1 = existe o .vtt ao lado do mp4',
    duracao_s   SMALLINT UNSIGNED NULL,
    tamanho_mb  DECIMAL(6,2) NULL,
    UNIQUE KEY uk_novela_capitulo (novela_id, numero),
    CONSTRAINT fk_capitulo_novela FOREIGN KEY (novela_id) REFERENCES novelas (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS novela_eventos (
    pedido_id   INT NOT NULL COMMENT 'O pedido do player (1012 ou o pago)',
    novela_id   INT NOT NULL,
    evento      VARCHAR(20) NOT NULL COMMENT 'clicou | comecou | terminou | viu_oferta | quer_comprar | checkout',
    capitulo    TINYINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '0 = evento sem capítulo',
    criado_em   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (pedido_id, evento, capitulo),
    KEY idx_novela_eventos_novela (novela_id, criado_em)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- A Marmiteira: entregável (capa da Estante e banner do checkout iguais aos do plano), a novela e o item principal do
-- plano padrão do produto Novela de Bolso (120). Os capítulos entram pelo novelas.publicar.
SET @produto = (SELECT id FROM produtos WHERE nome = 'Novela de Bolso');
SET @plano = (SELECT id FROM produto_planos WHERE produto_id = @produto AND slug = 'marmiteira');

INSERT INTO entregaveis (tipo, nome_venda, descricao, imagem_grande, imagem_pequena)
SELECT 'novela', 'A Marmiteira (15 capítulos)', 'Novela completa para assistir no celular, com legenda',
       'novela-marmiteira-banner.webp', 'novela-marmiteira-capa.webp'
FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM novelas WHERE slug = 'marmiteira')
  AND NOT EXISTS (SELECT 1 FROM entregaveis WHERE tipo = 'novela' AND nome_venda = 'A Marmiteira (15 capítulos)');

SET @entregavel = (SELECT MIN(id) FROM entregaveis WHERE tipo = 'novela' AND nome_venda = 'A Marmiteira (15 capítulos)');

INSERT INTO novelas (entregavel_id, slug, titulo, sinopse, capitulos_gratis, oferta_titulo)
SELECT @entregavel, 'marmiteira', 'A Marmiteira', 'Eles a humilharam. Não sabiam quem ela era.', 5, 'E agora, Maria?'
FROM DUAL
WHERE @entregavel IS NOT NULL AND NOT EXISTS (SELECT 1 FROM novelas WHERE slug = 'marmiteira');

INSERT INTO plano_entregaveis (produto_id, plano_id, entregavel_id, papel, preco_original, preco_promocional, ordem)
SELECT @produto, @plano, @entregavel, 'principal', 0.00, 0.00, 1
FROM DUAL
WHERE @produto IS NOT NULL AND @plano IS NOT NULL AND @entregavel IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM plano_entregaveis WHERE plano_id = @plano AND entregavel_id = @entregavel);

-- Conferência: 1 novela com o entregável no plano padrão do produto.
SELECT n.id AS novela_id, n.slug, n.capitulos_gratis, e.id AS entregavel_id, e.tipo, pp.slug AS plano, pe.papel
FROM novelas n
JOIN entregaveis e ON e.id = n.entregavel_id
LEFT JOIN plano_entregaveis pe ON pe.entregavel_id = e.id
LEFT JOIN produto_planos pp ON pp.id = pe.plano_id
WHERE n.slug = 'marmiteira';
