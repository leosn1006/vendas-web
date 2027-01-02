# Música: funil em vídeo (`/musica/v2`)

Versão 2 da página de vendas (30/12/2026), só no Brasil. Endereço próprio, `/musica/v2`, e desde 31/12/2026 também
servida em `/musica/` para o grupo "Vídeo" do **teste A/B** (abaixo). `/musica/criar` e `/musica/p/<token>` não mudam.

Atenção ao nome: a URL `/musica/v2` é o **vídeo**, mas a página de analytics `musica-v2` é o **site de sempre** (o
vídeo grava em `musica-video`). No admin, os grupos se chamam "Atual" e "Vídeo".

## Como funciona para a pessoa

1. Capa com a apresentadora e o botão de play (não há página de vendas).
2. Vídeo 1 (abertura, 40 s) → no fim aparece "Quero ver como é fácil".
3. Antes de cada pergunta (ou grupo) ela fala; quando termina, a pergunta sobe por cima do vídeo e ela fica "ouvindo".

| Vídeo | Toca antes de |
|---|---|
| 2 | Pra quem é a música? |
| 3 | Nome (e, em seguida, a ocasião) |
| 4 | História (e, em seguida, a frase que não pode faltar) |
| 5 | Tom, estilo e voz |
| 6 | E-mail e WhatsApp |
| 7 | Letra pronta. Por cima do vídeo aparece **o título e o começo da letra de verdade** |
| 8 | Prévia pronta. Por cima do vídeo aparece **o nome de quem vai ganhar** |

O vídeo 7 (preço) traz o texto de 30/12/2026: por que o projeto existe, R$ 19,90 e "a prévia é de graça; se não mexer
com você, não leva". O clipe animado **não** é falado antes da compra: fica no cartão da prévia e no popup, como no site
atual (o teste A/B compara só o vídeo).

Cada vídeo toca uma vez por visita. Voltar uma pergunta não repete vídeo.

## Como foi feito

- `rotas.video` + `templates/musica/video.html`: a casca (capa, vídeo, folha). As telas são as páginas de sempre com
  `?video=1` dentro de um iframe do mesmo site; mexer no quiz ou na prévia muda os dois sites.
- `musica_base.html`: com `?video=1` esconde o topo, os links saem da folha (`<base target="_top">`) e `avisarFolha` /
  `etapaFunil` avisam a página de fora. `quiz.html` e `pedido.html` só chamam `avisarFolha`.
- É sempre o mesmo `<video>`: o iPhone só libera som depois de um toque, e trocar de página perderia a permissão.
- `?m=<token>` entra no endereço depois do quiz: se a página recarregar, volta para a letra ou a prévia.
- `?ocasiao=` funciona como no quiz. `?atalhos=1` mostra botões para pular entre os vídeos (só para demonstração).
- Vídeos em `static/video/` (`v1.mp4` a `v8.mp4`, `ouvindo.mp4`, `capa.jpg`). Trocou um vídeo: aumente o `?v=` na macro
  `arq` de `video.html`.

## Medição (Analytics Web, página `musica-video`)

0 abriu · 1 deu o play · 2 metade da abertura · 3 abertura inteira · 4 tocou no botão · 11–19 quiz (10 + a posição) ·
20 vídeo do preço · 21 viu a letra · 29 vídeo "ficou pronta" · 30 prévia · 40–44 compra (iguais às do site atual).

## Teste A/B (31/12/2026, migration 129)

**Onde:** na própria `/musica/` (o destino dos anúncios), sem redirecionar: `rotas.inicio` renderiza `video.html` no
lugar de `inicio.html` (o GCLID do rascunho e o cookie de origem continuam iguais). O México não entra.

**Quem entra:** só visita de anúncio, sem convite (`?origem=`): Google (`gclid`/`gbraid`/`wbraid`) e, desde 02/01/2027,
Meta (`utm_source=meta` com a campanha, a mesma regra de `meta_clique.clique_meta` que grava a campanha e o `fbc` no
rascunho; até então a Meta ficava fora por engano — a regra só conhecia o clique do Google). Orgânico e recompra veem a
de sempre, fora da conta. Robô (`links_curtos.eh_robo`, ex.: AdsBot, `facebookexternalhit`) **cai no sorteio como
gente**, mas não é gravado: mostrar ao revisor de anúncios sempre a página de sempre seria cloaking ("Circumventing
systems" no Google, risco de suspensão da conta).

**O grupo nunca troca** (`musica/teste_video.py`, ordem no docstring): a variante fica no rascunho da visita
(`pedidos.variante_landing`) e no cookie `musica_ab_<produto>` (30 dias). Volta por F5, lembrete, outro clique ou
rascunho novo depois de 24 h: mesmo grupo.

**Ligar/desligar:** Admin → Analytics Web do produto da Música → "Teste: página em vídeo × página de sempre" (botões
50/50 e Desligar; tabela `teste_landing.percentual_video`). Vale na hora. Desligado = todo mundo na de sempre, até quem
já foi sorteado (a variante gravada fica, para a análise).

**QA:** `/musica/?ab=video` ou `?ab=atual` (vale até com o teste desligado) e `/musica/v2` direto marcam o rascunho
`*-forcado`: aparecem em linhas separadas no admin, fora do resultado.

**A conta** (`database.busca_teste_landing`): por visita sorteada no período. A compra é a da VISITA: pedido pago
(Pix/cartão) de música criada no rascunho (`musicas.pedido_origem_id` → `musica_pedidos`/`musicas.pedido_id`), inclusive
o clipe avulso depois. Por isso quem volta por lembrete para a página de sempre (o `quiz_progresso` passa para
`musica-v2`, "a última página vence") continua contando para o Vídeo. **Não use** o quadro "Teste A/B das landings"
para este teste: a landing de sempre não grava a etapa 0 e o vídeo grava, as bases são diferentes.

**Por canal:** a tabela vem em blocos — todos, Google, Meta (e "sem canal", se houver). O canal sai do próprio
rascunho, não do cadastro da campanha: clique do Google (o rascunho grava `''`, não NULL) → Google; `fbc` ou campanha
cadastrada como `meta` → Meta. **Cada canal decide separado** (públicos diferentes: no Meta o clipe junto sai menos,
19% × 27% em dez/2026). **Ler a Meta a partir de 02/01/2027** (antes disso, quem estava no meio do funil e voltou pelo
anúncio pode ter caído no sorteio com o quiz andado).

**Métrica principal: margem por visita** = (receita − gerador da música − SMS) ÷ visitas. O anúncio custa igual para
os dois grupos do mesmo canal; o clipe animado fica de fora (~R$ 2 por clipe).

**Lucro por visita** (o dinheiro de verdade) = margem − anúncio − imposto (o `?imposto=` do ROI, 7,3% padrão). O
anúncio de cada visita = investimento do dia da campanha dela (`orcamento_campanha`) ÷ as visitas **sorteadas** da
campanha no dia (robô, pré-carregamento do app — `Sec-Purpose`/`Purpose`/`X-Purpose` prefetch —, QA e pedido do
checkout não contam; com o teste ligado, toda visita de anúncio humana em `/musica/` é sorteada). Campanha do último
clique, dia da criação do rascunho. Visita sem campanha (voltou pelo cookie) custa 0 ("N sem anúncio"). Campanha sem investimento gravado no
dia (ainda não sincronizou) não vira custo zero: a tela avisa "N sem custo". **Só dia inteiro de teste tem custo de
anúncio:** no dia em que o teste começou (`teste_video.TESTE_COMECOU_EM`, 31/12/2026 19h57, fixo: o
`teste_landing.inicio` é sobrescrito a cada religada), foi religado (`teste_landing.inicio`) ou o canal entrou
(`teste_video.CANAL_ENTROU_EM`: a Meta em 01/01/2027 23h41; o canal é o da campanha), parte das visitas da campanha não foi sorteada e o gasto do dia inteiro cairia sobre
poucas visitas (foi R$ 399 em 2 visitas da Meta) — essas visitas aparecem como "N em dia parcial", sem anúncio. Ainda
sai alto: o dia em que o teste foi desligado no meio (o fim não é guardado) e anúncio que leva direto ao quiz
(`/musica/criar`, sem sorteio).

**Regra de decisão** (combinada antes de ver os números):
- Corte no 1º dia (desligar e investigar): no Vídeo, deu o play abaixo de 60% das visitas, ou começou o quiz abaixo
  da metade da taxa do Atual, ou erro visível no iPhone/Android.
- Decisão: com 40 compras ou mais em cada grupo **do canal** (ou 7 dias, o que vier depois), olhando as visitas até 3
  dias antes da leitura (compras por lembrete chegam depois). Se o vídeo ganhar num canal e perder no outro, o passo
  seguinte é um percentual por canal (hoje é um só para o produto).

**Desempenho:** os vídeos (43 MB no caminho inteiro; 16 MB antes da 1ª pergunta) saem pelo **nginx**
(`infra/nginx/conf.d/musica-video.inc`, incluído do `novelas.inc`; volume `./app/musica/static/video` →
`/usr/share/nginx/musica-video`), com Range e cache de 30 dias `immutable` (a URL leva `?v=`). Pelo Flask, ocupariam
os 4 workers do Gunicorn. Os mp4 já têm o `moov` no começo (tocam antes de baixar tudo).

**Deploy:** migration 129 antes do código → `git pull` → rebuild do app → **recriar o nginx**
(`docker compose up -d nginx`: o volume é novo; só o reload não monta a pasta e os vídeos dão 404) →
`make reload-nginx`. Conferir: `curl -sI -H "Range: bytes=0-1" https://<domínio>/musica/static/video/v1.mp4?v=2` →
`206` e `Cache-Control: public, immutable`.

## Pendências

- Testar em iPhone de verdade (Safari e o navegador do Instagram/YouTube) e num Android simples, com `?ab=video`,
  antes de ligar.
- Origem do vídeo da reação no carro (v1) e o texto do v7 ("esse projeto existe… abençoa outra família"): o Leo vai
  confirmar com o Bruno; trocar se a reação não for nossa com autorização ou se o texto for questionado.
- Próxima fase: persona (mulher amável × cantora profissional), vídeos mais leves (~1 Mbps, 540×960), prefetch sem
  blob, botão de pular a abertura, e os mp4 fora do git (o repositório é público) em `storage/`.
- Subir `static/vitrine/clipe-exemplo.mp4` e `.jpg`: em 30/12/2026 o endereço deles dava 404 em produção, então o
  cartão do clipe aparece sem o vídeo de exemplo, nos dois sites.

## Ver no computador, sem banco

`.venv/bin/python scripts/prototipo_musica_video.py` → http://127.0.0.1:5077/musica/v2 (nada é enviado nem cobrado; a
música da prévia é um exemplo). `PROTOTIPO_CLIPE=<pasta>` mostra um exemplo do clipe no cartão.
