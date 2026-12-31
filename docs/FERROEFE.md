# Ferro e Fé (músicas cristãs para treinar)

100 músicas cristãs feitas por IA (trap, eletrônico, louvor animado, rock, épico de guerra), cada letra a partir de
um versículo, num app para a academia: treino de 30/45/60 min montado pela duração real (aquece → carga → cardio →
volta à calma), letra acompanhando a voz, busca, favoritas e "Palavra de hoje". Estudo e site do Bruno no repositório
privado `brunogpn/gloria-play` (nome de trabalho "Glória Play"). Decisões do Leo em 30/12/2026: nome **Ferro e Fé**,
**R$ 37 por 1 ano** (pagamento único; recorrência fica para depois), checkout da **LB** (Pix e cartão), **sem NF-e
automática** (a nota sai pelo contador), no máximo **2 aparelhos** conectados, qualquer domínio nosso (principal
lsnlivros.com.br).

## Caminho da cliente

1. **Landing** `/ferroefe` (`apps/ferroefe/venda.py`, template `ferroefe.html`): 3 músicas grátis tocam na própria
   página (Mil Cairão, Quem Contra Nós, Cadeia Quebrada: as dos anúncios; trocar só em `conteudo.AMOSTRAS` — a seção do versículo usa a primeira amostra com versículo no `palavras.json`, e amostra sem capa em `venda._CAPA_AMOSTRA` fica com a capa do estilo), o preço e o botão saem do plano à venda que tem o app como item. A
   visita entra no funil do site (rascunho 1004 + cookie `pedido_web_<produto>`), e o checkout leva o clique do anúncio.
   Sem plano cadastrado, a página abre sem preço nem botão.
2. **Checkout** `/pay/<produto>` (plano padrão) → pagou → `/pedido2/<guid>/abrir-app/ferroefe` → entra **já logada**
   (link de uso único) no app. O e-mail de entrega leva o mesmo botão.
3. **App** `/app/ferroefe/` (núcleo dos apps, `docs/APPS.md`): depois, ela entra com o e-mail e o código de 6 números.
   No fim do início: "Seu acesso vale até dd/mm/aaaa" e "Sair deste aparelho" (sem contador regressivo).
4. **Venceu**: tela "Seu acesso venceu" com "Renovar" (plano de renovação do produto de origem, se houver; senão o
   próprio plano, que soma mais 365 dias) e o áudio bloqueado. Os avisos do núcleo saem 7 dias e 1 dia antes.

## Limite de 2 aparelhos

`AppConfig.max_sessoes = 2`: cada entrada nova (código ou link) apaga as sessões da cliente além das 2 mais novas
(`auth.criar_sessao(..., manter=2)`; sessão vencida não ocupa vaga). Quem foi derrubada vê, ao entrar, "Sua conta foi
aberta em outro aparelho". Para voltar precisa do código, que vai para o e-mail de quem comprou: o acesso não circula
num grupo. A sessão é da cliente, não do app: o limite vem das licenças dela (`auth.limite_sessoes`), então entrar
pelo `/app/fatia/entrar` também conta, e quem tem Fatia + Ferro e Fé fica com 2 aparelhos nos dois.

Duas regras para o limite valer de verdade:
- **Entrada sem código só logo depois do pagamento.** O botão "Abrir meu app" da Estante e do e-mail de entrega cria
  um link de uso único sem código só nos primeiros 60 min depois de a licença ser liberada pelo pedido
  (`ENTRADA_SEM_CODIGO_MINUTOS`, `lic.pedido_liberou_ha_pouco`) — na prática, a volta do checkout. Depois, aparelho
  novo entra pelo código (no aparelho já logado o botão abre direto). Sem isso, quem recebesse o e-mail de entrega
  num grupo entraria de novo a cada vez que fosse derrubada. É janela, e não "uma vez só", para um antivírus de
  e-mail que abra o link antes dela não gastar a entrada.
- **Entrar de novo no mesmo aparelho não derruba o outro**: `auth.nova_sessao` encerra a sessão que o aparelho já
  tinha antes de criar a nova.

## Conteúdo (fora do git — o repositório é público)

`storage/ferroefe/` (ignorado em `storage/.gitignore`):

```
musicas.json    {"raw": [...], "sinc": {k: [[segundo, linha], ...]}}   (dados/musicas.json do Bruno)
palavras.json   [{"t", "r", "v"}]                                       (dados/palavras.json)
audio/<k>.mp3   112 kbps, ~217 MB as 100                                 (site/audio/)
```

`apps/ferroefe/conteudo.py` lê uma vez por processo e relê sozinho quando o arquivo muda (chave = data do arquivo).
"Épico viking" vira "Épico de guerra" na leitura (o som fica; o nome e as imagens não falam em viking).

**Publicar / trocar músicas** (no servidor, a partir de um clone do repo do Bruno):

```bash
rsync -av gloria-play/dados/musicas.json gloria-play/dados/palavras.json ~/vendas-web/storage/ferroefe/
rsync -av gloria-play/site/audio/ ~/vendas-web/storage/ferroefe/audio/
```

Não precisa reiniciar: os json são relidos quando mudam, e as datas dos mp3 no máximo a cada minuto. Música refeita =
mp3 novo com o mesmo nome: a URL leva `?v=<data do mp3>` (app e amostras), então o aparelho baixa a nova. Letra
corrigida no `musicas.json`: a URL da letra leva `?v=<resumo da letra>` (campo `vl`), e também chega a quem já ouviu.

**O JS do app** é o do site do Bruno, gerado por `scripts/ferroefe/gerar_app_js.py <site/index.html do Bruno>` (troca
os dados embutidos por `window.FF`, caminhos, nome do estilo; cada troca confere o trecho). Rodar de novo se o Bruno
mudar o site. O CSS (`static/apps/ferroefe/ff.css`) é o dele, como está. Fotos em WebP (`static/apps/ferroefe/img/`;
as grandes em 900 e 1800 px).

## Áudio e performance

- `/app/ferroefe/audio/<k>.mp3` e `/letra/<k>.json`: só com sessão e licença **ativa**; `/amostra/<k>.mp3`: só as 3
  grátis, sem login. O Flask só autoriza; o mp3 sai pelo nginx (`X-Accel-Redirect: /_ferroefe/audio/<k>.mp3`, location
  interna em `infra/nginx/conf.d/ferroefe.inc`, incluída de dentro do `novelas.inc` — vale em todo bloco 443), com
  Range (o iPhone exige). Volume `./storage/ferroefe:/usr/share/nginx/ferroefe:ro` no nginx.
- Cache de **30 dias só no aparelho** (`private`): música repetida não baixa de novo (e toca com sinal ruim).
  Consequência aceita: música já guardada toca mesmo depois de vencer.
- A autorização da mídia (`auth.status_midia`) fica **60 s em memória** por processo: o player pede vários pedaços do
  mesmo arquivo e o banco não é consultado a cada um. Só o "pode tocar" fica guardado: sessão derrubada ou licença
  vencida valem em até 60 s, e quem acabou de renovar ou entrar de novo toca na hora.
- A página do app manda a lista **sem as letras** (~24 KB); a letra vem quando a música toca. Faltando 20 s, o player
  **pré-carrega a próxima música** e a letra dela: troca de faixa sem pausa.
- Num erro de áudio, o player pergunta `/app/ferroefe/sessao`: 401 → tela de entrar; 403 → recarrega (tela de vencido).
- Compressão gzip ligada no nginx para todo o site (`infra/nginx/conf.d/00-compressao.conf`).

## Cadastro (admin) — produção

1. **Produto** novo da empresa **LB** (copiar da Novela de Bolso): `nfe_automatica = 0`, `disponivel_web = 1`, marca
   e cores do checkout (`#000000` / `#3d74ff`, "Ferro e Fé"), remetente já cadastrado em "Enviar e-mail como".
2. **Cartão** do produto (Admin → produto → Cartão): ativo, como a Novela.
3. **Chave Pix de venda web** e **planilha do Google Ads do domínio do anúncio** (sem ela a venda não vira conversão).
4. **Catálogo**: entregável `tipo = app`, `app_slug = ferroefe`, imagens `ferroefe-banner.webp` (grande, 1600×600) e
   `ferroefe-capa.webp` (pequena, 900×1200).
5. **Plano** padrão `anual`, R$ 37, as mesmas imagens, com o app como **principal** e `dias = 365`.
6. Copiar o conteúdo para `storage/ferroefe/` (acima) e recriar o nginx (volume novo) + `make reload-nginx`.

`publico=False` no `config.py` até o Leo e o Bruno homologarem: a landing fica fora dos buscadores e a Estante 2 não
oferece o app no cross-sell. A landing vende normalmente para quem tem o link.

## Pendências

- Teste num **iPhone e num Android de verdade**, no navegador e instalado, com a tela travada por 3 músicas (áudio em
  segundo plano e controles da tela bloqueada nunca foram testados em aparelho).
- Ícones 192/512 definitivos (os de hoje são provisórios, gerados do símbolo do site).
- Direito de uso comercial das músicas (KIE/Suno) e da tradução da Bíblia (ACF) — decisão do Leo e do Bruno.
- Order bump com a Música de Presente — ver proposta na conversa de 30/12/2026.
