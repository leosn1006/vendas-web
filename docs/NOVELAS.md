# Novelas (Novela de Bolso)

Séries curtas originais em vídeo vertical (~1 min por capítulo). Os primeiros capítulos são grátis (também são o
anúncio); o resto libera depois da compra no checkout v2. Primeira: **A Marmiteira**, 15 capítulos, 5 grátis (6 até 16/12/2026),
R$ 10,90 (Pix ou cartão em até 2x), produto **Novela de Bolso** (LB, sem NF-e automática).

## Caminho da cliente

1. **Anúncio** (capítulos 1–2) → `/novela/assistir/<slug>` (ex.: `/novela/assistir/marmiteira?gclid=...`).
   - A página abre o player com a capa e o botão "Assistir".
   - **Abrir a página não cria nada.** Assim robô e pré-carregamento não viram pedido.
2. **Toque em Assistir**: o vídeo começa nesse mesmo toque (regra do som no celular), pelo endereço grátis.
   - Em paralelo, `POST /api/v1/novela/iniciar` cria o **pedido do clique** (estado **1012**) com a atribuição do
     anúncio, igual ao pedido 1008 da contribuição: gclid/wbraid/gbraid, campanha e o fbc da Meta.
   - O guid fica no cookie `novela_<slug>` e no localStorage. Ela volta ao mesmo pedido, e um clique de anúncio novo
     vale o último.
   - A URL vira `/novela/<guid>`.
   - Robô (`links_curtos.eh_robo`) e POST de outro site não criam pedido.
3. **Capítulos grátis**: no fim de cada um, o próximo começa sozinho em 3 s. A lista mostra ✓ nos assistidos e 🔒 nos
   pagos.
4. **Oferta**: no fim do último grátis (e ao tocar num 🔒), a cena escurece e sobe a oferta:
   - `oferta_titulo` ("E agora, Maria?") e `oferta_subtitulo` (NULL = "Descubra como essa história termina");
   - a capa, o preço, "A história completa, até o último capítulo" e as formas de pagamento;
   - a oferta vende **o final, não a quantidade**: até 18/12/2026 ela dizia "mais N capítulos", e a cliente fazia a
     conta de R$ 1 por capítulo de 1 minuto;
   - o botão "Quero ver o final".
   - Não é pop-up e não tem preço "de" inventado.
5. **Checkout** `/pay2/<produto>?ref=<guid>`: venda normal do site (1000, conversão com o valor real, e-mail de
   entrega). O rascunho é **vinculado** ao pedido do clique (`pedidos_vinculados`) e herda o clique do anúncio
   (`copiar_atribuicao_pedido`).
6. **Depois de pagar**, o checkout leva para `/novela/<guid do pedido pago>` com tudo liberado. O player começa no
   primeiro capítulo que ela não viu (progresso no aparelho). O e-mail de entrega aponta para o mesmo player, e a
   Estante 2 mostra o card "Minhas novelas".

**Na Estante 2** de quem comprou outro produto, a seção "Novelas para assistir no celular" mostra as novelas à venda que
ela não tem, com "Assista grátis" levando a `/novela/assistir/<slug>?de=estante` (não ao checkout).

**Começar em outro capítulo** (`?cap=N`, só capítulo grátis): para o criativo que já mostrou capítulos (ex.: anúncio
com o capítulo 2 → link com `?cap=3`), o player abre direto no seguinte; a lista continua com os anteriores.

O pedido 1012 **nunca é pago**, então nunca vai para o Google Ads nem para a Meta: não há conversão dupla. Ele também
fica fora do cross-sell, do follow-up e do WhatsApp (não tem `phone_number_id`).

## Quem vê o quê

`novelas/integracao.acesso(pedido)`:

| Pedido | Capítulos |
|---|---|
| sem pedido (`/novela/<slug>/gratis/<n>`) | só os grátis (`capitulos_gratis`) |
| 1012 (clique) | os grátis; todos, se um pedido **pago** vinculado a ele tiver a novela |
| 0/1000 com a novela nos itens | todos |
| qualquer outro | nada (404) |

## Vídeos: arquivo, nginx e X-Accel-Redirect

- Os capítulos ficam em `storage/novelas/<slug>/capNN.mp4` (+ `.vtt`).
  - É uma pasta privada, fora do git (`storage/.gitignore`): o repositório é público.
  - Nunca vão em `static/`, que é público.
- O banco guarda só a ficha (`novela_capitulos`).
- **O Flask só autoriza; quem manda o arquivo é o nginx.** A rota devolve `X-Accel-Redirect: /_novelas/<slug>/capNN.mp4`.
  - Essa location é `internal` (`infra/nginx/conf.d*/novelas.inc`, incluída em todo bloco de servidor antes de
    `location /static/`).
  - Lê de `./storage/novelas` montado no nginx (somente leitura).
- Motivo: o app roda com 4 workers síncronos. Mandar vídeo pelo Gunicorn, como a Música faz com `send_file`, travaria
  o site com 4 pessoas assistindo.
- O nginx também faz o Range (206), que o iPhone exige.
- **Domínio novo** (ex.: noveladebolso.com.br): o bloco 443 dele precisa do `include /etc/nginx/conf.d/novelas.inc;`.
  Sem ele, o vídeo dá 404.
- Legenda:
  - o `.srt` da produção vira WebVTT no publicar;
  - o player desenha a legenda em letra grande (a do navegador é pequena e varia);
  - o vídeo não tem legenda gravada.
- Download:
  - sem botão de baixar (`controlslist="nodownload"`);
  - o endereço do capítulo pago só abre com o pedido certo;
  - gravar a tela não dá para impedir.

## Publicar uma novela

1. **Migration da novela**, no padrão da `121_novelas.sql`:
   - entregável `tipo='novela'` com as capas;
   - linha em `novelas`: slug, título, sinopse, `capitulos_gratis`, `oferta_titulo` e, se quiser, `oferta_subtitulo`
     (migration 122);
   - item **principal** no plano que a vende (hoje, um plano por novela no produto Novela de Bolso).
   - O admin não cria novela: o catálogo recusa e só edita nome e imagens.
2. **Copiar os mp4 finais + .srt** para `storage/novelas/_entrada/<slug>/` (no servidor, via scp).
3. **Publicar dentro do container** (tem ffmpeg e o banco):
   ```
   docker compose exec app python -m novelas.publicar --slug marmiteira --entrada /app/storage/novelas/_entrada/marmiteira
   ```
   - Compacta: 720p, H.264/AAC, faststart, ~1,3 Mbps. A Marmiteira foi de ~21 MB para ~5,8 MB por capítulo.
   - Converte a legenda e grava `novela_capitulos`.
   - `--so 3,7` republica só esses capítulos. A troca do arquivo é atômica.
4. Quantos capítulos são grátis: `UPDATE novelas SET capitulos_gratis = N` (vale na hora).

**E-mail de entrega**: numa compra de novela, o botão e o texto apontam para o player. Se um dia um plano de novela
tiver e-book de bônus ou order bump, o e-mail precisa de um segundo botão para a Estante, como o dos apps. Hoje
nenhum tem.

## Funil (Analytics Web do produto)

- `novela_eventos` (pedido, evento, capítulo; cada um conta uma vez).
- O servidor grava `clicou`, `checkout` e `estante` (o clique chegou pela vitrine da Estante 2, `?de=estante` na URL
  que o player manda ao `/iniciar`; só no pedido que nasce por ela: o pedido que o aparelho já tinha fica com a
  origem do primeiro clique). O navegador não consegue mandar esses três. O comentário da coluna `evento` (migration
  121) não lista `estante`.
- O player grava, por sendBeacon: `comecou`/`terminou` por capítulo, `viu_oferta` e `quer_comprar`.
- Depois de pagar ela assiste pelo pedido pago, mas o evento conta no pedido do clique de onde ele veio.
- O card "🎬 Novela: do clique à compra" mostra:
  - cliques, oferta, checkout e pagos (pelo vínculo);
  - **receita por clique**;
  - **de onde veio** (`regras.origem_do_clique`): Google (gclid, wbraid/gbraid do iPhone ou campanha), Meta (fbc ou
    `campanhas.plataforma = 'meta'`), Estante ou sem marca (link direto, testadoras). Mesma regra da conversão: vale
    o anúncio que o pedido tem agora (o último); a Estante só quando não há anúncio. Cada origem tem o mesmo funil e a
    receita por clique;
  - a **retenção por capítulo** (onde a barra cai é onde a história perde gente).

## Tráfego

~32 MB por visitante que vê os 5 grátis inteiros, ou seja ~32 GB por dia a cada 1.000 cliques. Antes de escalar a
campanha, conferir o limite de tráfego da VPS. Se apertar, CDN na frente de `/_novelas/`.

## Código

`app/novelas/`:
- `dados.py`, `regras.py`, `integracao.py`;
- `rotas.py`;
- `publicar.py`;
- `templates/novelas/player.html`.

Ganchos no resto do sistema:
- `web/__init__.py` (`checkout_v2`: origem do player; Estante 2: "Minhas novelas");
- `checkout*.html` (`PLANO_NOVELA`);
- `fluxos/entrega_pedido_email.py`;
- `database.listar_produtos_cross_sell_cliente` (novela fora do cross-sell de e-books);
- admin (tipo novela no catálogo; card da Analytics Web).

Testes: `tests/novelas/`.

## Próximos passos (fase 2)

- "Guarde sua novela" (link no próprio WhatsApp/e-mail) para quem ainda não comprou.
- CDN, se o tráfego pedir.
