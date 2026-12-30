# Música: funil em vídeo (`/musica/v2`)

Versão 2 da página de vendas (30/12/2026), só no Brasil. **O site atual não muda**: `/musica/`, `/musica/criar` e
`/musica/p/<token>` continuam iguais; `/musica/v2` é um endereço novo, para teste A/B.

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

## Antes de publicar

- Conferir no nginx se `static/video/*.mp4` sai com cache longo e aceita `Range` (sem isso o iPhone não toca).
- Subir `static/vitrine/clipe-exemplo.mp4` e `.jpg`: em 30/12/2026 o endereço deles dava 404 em produção, então o cartão
  do clipe aparece sem o vídeo de exemplo, nos dois sites.
- Testar em iPhone de verdade (Safari e o navegador do Instagram/YouTube) e num Android simples.
- `X-Frame-Options: SAMEORIGIN` já permite o iframe (mesmo domínio). O checkout abre na página inteira.

## Ver no computador, sem banco

`.venv/bin/python scripts/prototipo_musica_video.py` → http://127.0.0.1:5077/musica/v2 (nada é enviado nem cobrado; a
música da prévia é um exemplo). `PROTOTIPO_CLIPE=<pasta>` mostra um exemplo do clipe no cartão.
