# Produto Música (Música de Presente)

A cliente responde um quiz sobre quem vai ganhar a música, uma IA escreve a letra, o gerador compõe 2 versões
e ela **ouve 40 s grátis de cada uma** antes de pagar. Pagou, recebe a música completa (ouvir, baixar) e os
itens que comprou. Veio do projeto do Bruno (`brunogpn/musica-presente`); a lógica de quiz, letra, geração,
prévia e videoclipe é dele, o encaixe (planos, checkout, pagamento, e-mail, Celery, Ads) é o do sistema.

## O que se vende (produto → planos → entregáveis, ver PLANOS.md)

Entregável `tipo = 'musica'` com um **recurso** (`entregaveis.recurso`, gravado também em `pedido_itens.recurso`),
como o `app_slug` dos apps. Lista em `app/musica/dominio/recursos.py`:

| Recurso | Papel no plano | O que libera |
|---|---|---|
| `musica` | principal | as 2 versões completas (ouvir, baixar, letra) |
| `videoclipe` | principal | fotos da cliente + música em vídeo vertical (o antigo; continua para quem comprou) |
| `animacao` | principal | clipe animado em 3D feito por IA a partir de até 3 fotos (ver "Clipe animado 3D") |
| `qrcode` | order bump | cartão para imprimir com o QR da página do presente |
| `entrega_email` | order bump | e-mail e/ou WhatsApp para quem recebe (agora ou na hora marcada), com aviso para quem comprou; **só o link** |
| `entrega_whatsapp` | — | recurso antigo, **não vendido**: o WhatsApp entrou no bump `entrega_email` (migration 091) |

Planos: **Música** (padrão), **Música + Clipe animado** (`clipe`, R$ 29,90, no lugar do **Música + Videoclipe**, que
fica inativo) e **Clipe animado** (`clipe-avulso`, R$ 14,90, `renovacao=1`, fora da vitrine: o botão da área da compra).
Os preços são do plano e dos bumps (admin), nunca do código.
O admin recusa recurso no papel errado e item de música no plano padrão de produto com WhatsApp.

## O caminho da cliente

```
/musica/?ocasiao=mae  (landing; cria o rascunho 1004 com o GCLID)
  → /musica/criar     (quiz; e-mail obrigatório; WhatsApp opcional, que já abre preenchido no checkout)
  → /musica/p/<token> (letra → ajustes → "criar a música" → espera → prévia → escolha do plano)
  → /pay/<produto>?plano=...&musica=<token>   (checkout de sempre, com os order bumps)
  → /musica/compra/<guid>   (quem comprou: ouvir/baixar, QR, presente por e-mail, fotos do videoclipe)
  → /musica/m/<token>       (o presente: só a música e o vídeo; é para onde o QR e o e-mail apontam)
```

- **Checkout:** plano de música só abre com `?musica=` de uma música com a prévia pronta, do mesmo produto e
  ainda não comprada; sem isso volta para a prévia. `gerar_pix`/`gerar_cartao` conferem de novo
  (`musica_invalida`) e gravam o vínculo em **`musica_pedidos`** (um pedido → uma música; a mesma música pode ter
  mais de um PIX, o primeiro pago libera, e pagamento em dobro avisa a equipe).
- **Liberação:** `tasks.enviar_email_entrega` chama `musica.liberar_do_pedido` (ponto único, como os apps). Redes de
  segurança: a página da compra e `musica.manutencao` (beat, 5 min). Liberada = `musicas.liberada_em` + `pedido_id`.
- **E-mail de entrega:** o mesmo do sistema, com o botão "🎵 Ouvir minha música" para a área da compra.
- **Pagamento esperando o banco (desde dez/2026, `docs/PIX_CONFIRMACAO.md`):** o `guid` do pedido vai na resposta do
  Pix (só planos de música). Sem confirmação em 8 min, a tela do Pix leva para `/musica/compra/<guid>?de=pix`. Com o
  pedido em 1002, `uc.compra` levanta `Aguardando` e a página mostra só a espera (`aguardando.html`: nada da música, o
  e-mail mascarado, o aviso de banco lento). Ela confere sozinha em `/compra/<guid>/status` e recarrega quando pagar.
  O botão reabre o **mesmo** pedido no checkout: "Voltar para o QR Code" para quem veio da tela (`?de=pix`), "Abrir o
  pagamento" para quem chegou de outro jeito. Outros estados não pagos continuam "não encontrada".
- **Presente por e-mail (e/ou WhatsApp, ver a seção WhatsApp):** o e-mail sempre com cópia (cc) para quem comprou. Se não chegar (erro no envio, ou devolução do
  servidor de quem recebe — quase sempre caixa lotada — que a leitura da caixa do `admin@` reconhece pelo thread do
  envio), tenta de novo: até **4 envios no mesmo dia**, esperando 1 h, 2 h e 4 h. Depois, quem comprou recebe o link
  para mandar por conta própria e a equipe é avisada. Devolução da cópia de quem comprou não gera reenvio.
- **Estante 2:** card "Minha música". A Música fica fora do cross-sell de e-books (a compra começa no quiz).
- **Google Ads:** o GCLID fica no rascunho da landing (`musicas.pedido_origem_id`); se a compra criar pedido novo
  (ex.: voltou pelo lembrete), ele herda a campanha. Conversão pelo fluxo de sempre (planilha), valor real pago.
- **Analytics Web:** página `musica-v2` (o quiz antigo, de 12 telas, ficou como `musica`) — quiz 1–9 (a etapa leva o nome da tela), letra 20, prévia 30, clique em comprar 40.
- **NF-e:** produto com `nfe_automatica = 0` (admin → dados básicos, só admin) fica fora da emissão diária, por PIX
  e cartão. **A Música precisa ficar assim** até a decisão fiscal (música não é livro).

## Lembretes por e-mail e SMS (`musica.lembretes`, desde 27/10/2026)

Quem parou numa etapa recebe **2 lembretes**, nos tempos da etapa (`config.LEMBRETES_MINUTOS`, desde 06/12/2026):
**letra e prévia, 15 min e 3 h; checkout, 30 min e 3 h** depois de entrar nela, por até 3 dias. Antes eram 15 min,
3 h e 24 h para todas, das 8h às 22h. Mudou porque, em 16 dias, 92% compraram em até 30 min e só 2% depois de 24 h.
Além disso, o checkout aos 15 min pegava quem ainda estava pagando, e a janela empurrava a noite toda para um pico
às 8h, que esgotava o teto de e-mail até o meio-dia.
- O **e-mail sai a qualquer hora** (a Música vende 24 h). Se venceram dois juntos (rodada atrasada, troca de música),
  sai só o mais recente.
- O **SMS** que acompanha o lembrete (`config.LEMBRETES_SMS`: o 1º da prévia e o 1º e o 2º do checkout; o 2º da
  prévia ficou só por e-mail em 08/12/2026, porque não vendia, `docs/SMS.md`) do **1º lembrete sai a qualquer hora**, porque
  ela acabou de sair do site. **Do 2º em diante, só das 8h às 22h** (`LEMBRETES_JANELA`, no horário do país dela).
  Fora disso, fica guardado (`musica_lembretes.sms_guardado`, migration 114) e sai quando a janela abre
  (`casos_de_uso.enviar_sms_guardados`, no máximo `MUSICA_LEMBRETES_POR_RODADA` por rodada, espalhados pela manhã),
  desde que ela ainda não tenha pagado nem pedido para parar e continue na mesma etapa, com a mesma música. Se não, é
  descartado.
- **Reserva do teto para o 1º:** do 2º lembrete em diante, o e-mail só usa até 80% do teto do dia
  (`LEMBRETES_RESERVA_DO_1O`). Depois disso, esses saem só por SMS, e o resto do teto fica para o 1º, que vende mais.
  Quem não tem SMS no lembrete (letra, 2º da prévia, sem celular) usa o teto inteiro.

Regras em `regras.escolher_lembretes` / `proximo_lembrete` / `sms_agora`; textos em `mensagens._LEMBRETES` (o 3º texto
de cada etapa ficou sem uso; volta se `LEMBRETES_MINUTOS` voltar a ter 3 tempos).

**Venda primeiro (desde 02/12/2026, `app/cota_email.py`).** Todos os e-mails do sistema saem pelo Gmail do `admin@`
(os endereços dos produtos, como `musica@`, são apelidos da mesma caixa, com a mesma cota). Em 01/12 os lembretes eram
~89% dos ~560 e-mails por dia, esgotavam a cota e o Gmail passava a recusar **tudo**: 19 compras pagas ficaram sem
o e-mail de entrega. Agora:
- recusa por limite (HTTP 429) liga o sinal por 1 h: com ele, os lembretes da Contribuição e o e-mail de PIX não pago
  esperam, e os **lembretes da Música saem só por SMS** (Comtele, fora da cota do Gmail);
- teto de lembretes da Música **por e-mail** por dia (`MUSICA_LEMBRETES_EMAIL_POR_DIA`, padrão 300; passou dele, só
  SMS; **0 = só SMS**) e por rodada de 5 min (`MUSICA_LEMBRETES_POR_RODADA`, padrão 20: o resto, e-mail e SMS, fica
  para a rodada seguinte);
- a **entrega de quem pagou** insiste de 30 em 30 min por até 24 h quando a recusa é de cota, e a varredura
  `tasks.reenviar_entregas_pendentes` (a cada 30 min) reenvia toda compra paga do site (`fluxo_inicial = 'web'`) dos
  últimos 3 dias sem o e-mail de entrega, pelo mesmo caminho da tarefa (`tasks._entregar_pedido`: libera apps e
  música, trava curta por pedido contra envio duplo); pedido que falhou 6 vezes por outro motivo é pulado.
A solução de fundo (pendente) é tirar os lembretes do Gmail (Amazon SES ou outra conta).

| Etapa | Quando | Link do botão |
|---|---|---|
| `letra` | viu a letra e não criou a música | página da música (`/musica/p/<token>`) |
| `previa` | ouviu a prévia e não foi ao checkout | página da música |
| `checkout` | o checkout desta música abriu (`musicas.checkout_aberto_em`) ou ela tem pedido esperando pagamento (1002) | checkout reabrindo o pedido com o PIX ainda válido |

- **A série é da pessoa (o e-mail), não da música** — tabela `musica_lembretes` (e-mail + etapa: quando começou,
  quantos saíram, o último, a música; migration 096). Faça quantas músicas fizer, mude de etapa, peça "outra versão":
  no máximo os lembretes da etapa (hoje 2), em cada visita. Os e-mails falam da música que chegou mais longe no funil (checkout > prévia > letra) e,
  empatando, da mais recente. A **contagem** é da pessoa e o **relógio** é da música: se ela faz outra música, a série
  continua no próximo lembrete, contado de quando a nova assumiu ("outra versão" da música da vez não mexe no
  relógio: aquela etapa espera a versão ficar pronta e as outras seguem; música da vez parada em erro, paga ou em
  outra etapa não trava ninguém) — nunca dispara de uma vez o que venceu para
  a anterior), e sem esticar a validade (3 dias do início da série). Uma música que já recebeu lembrete numa etapa
  seguinte não volta a receber da anterior (`musicas.lembrete_etapa`, marca da própria música). Uma série que acabou
  só recomeça para uma música criada depois de a janela dela fechar (voltou dias depois: nova visita, nova série).
  No mínimo 2 h entre dois lembretes para a mesma pessoa.
- **Para** quando ela compra (depois da música, nas últimas 24 h, ou a música foi criada até N horas depois de uma
  compra — `MUSICA_LEMBRETES_HORAS_DEPOIS_DA_COMPRA`, padrão 12: é ela refazendo, não outra venda) ou toca em "Não
  quer mais estes lembretes?" no rodapé (`/musica/p/<token>/sem-lembretes`: o link só pergunta, o botão confirma — leitores de e-mail abrem links
  sozinhos). O pedido de saída vale para a pessoa por 90 dias (`musica_lembretes_saida`).
- Pedido de música **não** recebe o e-mail genérico de PIX não pago (`fluxo_followup_web`): a etapa `checkout` cuida.
- **BB com problema segura o checkout (desde dez/2026):** a etapa `checkout` (e-mail e SMS, inclusive o SMS
  guardado) só sai se `repositorio.cobranca_liberada(produto)`, ou seja, se `bb_saude.pode_avisar_cobranca` da conta
  da chave Pix do produto (`docs/PIX_CONFIRMACAO.md`). Durante a pane, e até uma reserva completa rodar depois dela,
  ninguém recebe "falta pagar". Letra e prévia seguem normais. Os 2 textos do checkout dizem "Já fez o Pix? … Não
  precisa pagar de novo" (`mensagens.JA_PAGOU`), e o 2º passou a dizer "se você ainda não finalizou". Na pane de 20/12
  o lembrete foi para quem já tinha pago, e três contestaram. O checkout existe só no Brasil (México = Hotmart), mas os
  textos estão nos dois idiomas.
- **SMS junto (desde 14/11/2026, `docs/SMS.md`):** cada e-mail das etapas `previa` e `checkout` também sai por SMS
  para o celular do quiz/checkout. Texto sem acento em 1 parte, com link curto `/m/<codigo>` para o mesmo destino
  do e-mail. A etapa `letra` não recebe. Resultado em Admin → SMS enviados.
- WhatsApp não (falta um template aprovado, e follow-up pelo WhatsApp arrisca a BM). De `musicas` (095) continua valendo só
  `lembrete_etapa` (a marca acima); `lembrete_desde`, `lembretes_enviados`, `lembrete_ultimo_em` e `sem_lembretes`
  ficaram sem uso.

### De onde veio a compra (desde dez/2026; Analytics Web do produto)

**Como funciona:**
- **Cada lembrete sai com um link curto marcado**, por e-mail e por SMS (`links_curtos.marca` = `canal-etapa-n`, ex.:
  `email-previa-1`, `sms-checkout-2`; migration 115). O link criado é o registro do envio, e a hora de criação é o
  horário.
- **Cliques:** o clique de pessoa soma `cliques_humanos` e grava `ultimo_clique_em`. O "não quero mais lembretes"
  continua link direto.
- **Falhas:**
  - se o e-mail não saiu (o Gmail recusou, ou a falha foi antes do envio), o link é apagado e não conta como envio; tempo
    esgotado, conexão caída ou erro 5xx do Gmail podem ter entregado, então o link fica;
  - se o link curto falhar, o e-mail sai com o link direto;
  - quem recebe "só por SMS" (teto ou cota do e-mail) não ganha link de e-mail.
- **Histórico:** os SMS antigos (desde 14/11) ganharam a marca na migration. O e-mail só é medido a partir dela.

**Atribuição** (`regras.origem_da_venda`, quadro montado por `casos_de_uso.origem_das_vendas`): cada compra paga no
período (pela data de pagamento, como a Receita da tela) cai em um grupo só, nesta ordem:
- **recompra / indicação (convite):** a música paga nasceu de um convite nosso (`musicas.origem`, ver "Recompra e
  indicação" abaixo) — vence o lembrete, porque é como a música nasceu;
- **lembrete:** o último lembrete que ela clicou antes de pagar, sem janela de tempo, é o dono da compra;
- **já tinha comprado (sem convite):** o mesmo e-mail já tinha pago outra música e voltou sem o link do convite (a
  linha de base da recompra);
- **recebeu lembrete e pagou sem clicar:** recebeu lembrete antes de pagar e não clicou;
- **site (fluxo normal):** pagou antes de qualquer lembrete sair.

**Regras da atribuição:**
- **Pela pessoa (o e-mail), não pela música:** o lembrete pode ser da música A e a compra, da B.
- **Um lembrete só traz a compra seguinte a ele.** Na 2ª compra da mesma pessoa, valem os lembretes enviados depois
  da 1ª. Lembretes e compras de até 30 dias antes do período (`ORIGEM_DIAS_ANTES`) entram só para atribuir.
- **Venda sem e-mail** não herda lembrete de ninguém.
- **Clique nos primeiros 10 s depois do envio não conta** (`CLIQUE_MINIMO_SEGUNDOS`): é verificador de e-mail ou
  antivírus. O próprio link curto já registra esse acesso como robô.
- **Último clique:** do link guardamos o primeiro e o último clique. Se o último foi depois de pagar, vale o primeiro.

**O que o quadro mostra, por lembrete:** enviados, quantos clicaram, cliques, compras, R$, custo do SMS
(`SMS_CUSTO_UNITARIO`) e R$ de venda por R$ 1 de SMS. Também mostra a faixa de horário do envio (madrugada, manhã,
tarde, noite) e a média de cliques de quem comprou por lembrete.

**Por que pela música e não pela visita:** a compra é ligada pela música paga, não pelo pedido da visita (o quiz da tela
conta por visita). 5,5% das vendas (16 dias até 06/12) foram pagas em outro pedido: ela voltou em outro aparelho ou
depois de 24 h, que é exatamente quem os lembretes trazem.

### Recompra e indicação (desde 15/12/2026)

Quem comprou (e quem recebeu o presente) chega por anúncio e não conhece o nosso endereço. O convite para fazer outra
música entra **no fim do que já sai depois da compra** — nenhuma mensagem nova, nenhum SMS, sem preço nem desconto:
- **área da compra** (`compra.html`): cartão no fim, depois do que ela veio fazer (ouvir, baixar, enviar, QR, ajuste);
- **página do presente** (`musica.html`): cartão discreto depois da letra, nunca acima do play;
- **P.S. de uma frase** (link de texto, não botão — `mensagens.outra_musica`) nos e-mails: entrega (Brasil e México,
  pelo `integracao.bloco_outra_musica_da_entrega`: o do Brasil em `fluxos/entrega_pedido_email.py`, o do México em
  `integracao.email_de_entrega`), vídeo pronto, "o presente chegou" e o e-mail do presente (quem recebeu, com cópia
  para quem comprou — a compra que vier desse link conta como `email-presente` mesmo se foi a própria compradora:
  medida mista, aceita).
- **Ficam sem convite:** e-mails de problema ou que cobram uma tarefa (presente não entregue, lembrete das fotos,
  recuperação do vídeo, música atualizada) e o WhatsApp (modelos aprovados pela Meta).

**Medição:**
- **Origem** = lista fechada `regras.ORIGENS_RECOMPRA` (`compra-fim`, `presente-fim`, `email-entrega`, `email-video`,
  `email-presente-chegou`, `email-presente`); valor de fora é ignorado. O link leva à landing do idioma com
  `?origem=` (`links.outra_musica`), **sem parâmetro de anúncio**: o GCLID da compra antiga nunca viaja.
- `/musica` e `/criar` com `?origem=` gravam o cookie `musica_origem_<produto>` (1 dia, a janela do rascunho do funil);
  chegada com clique de anúncio (`gclid`, `gbraid`, `wbraid`, `gad_campaignid`, `fbclid`) apaga. `api_criar` grava em
  `musicas.origem` (migration 119).
- **Rascunho do funil novo, sem campanha:** quem chega pelo convite não reaproveita o rascunho **com campanha** do
  cookie `pedido_web_<produto>` (24 h), senão o GCLID dele iria para a compra nova (pelo vínculo da música e pelo
  checkout, que reaproveita o rascunho do cookie). O rascunho sem campanha é reaproveitado (o F5 não cria outro).
- **E-mails:** o link é um link curto marcado `recompra-<origem>` (`notificador.link_recompra`): conta envios e cliques
  de pessoa — um envio por música e convite (o reenvio da entrega e as novas tentativas do presente não somam); e-mail
  que não saiu apaga o link. Sem domínio (o link não abriria), o e-mail sai sem o P.S. Fica fora dos lembretes (`links_de_lembrete` só lê `email-%` e SMS). Se o link curto falhar, sai o link
  direto. **Páginas:** link direto, sem contagem de clique (vale a música criada).
- **Quadro:** grupos "Recompra / indicação" e "Já tinha comprado" no resumo e a tabela por origem (e-mails, clicaram,
  músicas criadas, compras, R$). Na "Receita por campanha" e no ROI, estas vendas aparecem como "Campanha não
  informada" (canal próprio no ROI fica para depois, se o volume pedir).

**Fase 2 (não feita):** desconto na segunda música — o link já nasce com o plano de desconto (plano fora da vitrine,
como a Renovação), sem campo de cupom para digitar; o quiz sem a etapa de contato para quem já comprou.

## Custos no ROI: gerador da música (Apiframe e kie) e SMS (desde dez/2026)

O ROI de Produtos tem a coluna **"Custos variáveis"** (ApiFrame + SMS), descontada do ROI e do Lucro Líquido; no ROI do
produto ela entra nos cards Web e Total (nunca no PIX, para não descontar 2x) e o quadro **"Custo da prévia"** mostra
gerações, custo por geração, SMS, custo variável por venda e o funil por cliente (1, 2, 3, 4+ prévias × % de compra;
prévias = as que ela viu, 1 por música + outras versões; as novas tentativas automáticas só entram no custo).
Cálculo em `app/custos_variaveis.py`; nada é gravado em reais.

- **ApiFrame:** cada pedido de geração aceito pelo gerador vira uma linha em `musica_geracoes` (migration 117), gravada
  em `casos_de_uso._mandar_gerar` logo depois do aceite, com o motivo (`primeira`, `nova_tentativa`, `outra_versao`, `ajuste`,
  `recuperacao`), o gerador e os créditos dele; quando o job termina, o `resultado` (pronta / falhou / travou / sem_audio).
  **A falha da Apiframe não conta custo:** ela devolve os créditos da geração que falhou (conferido no painel dela em
  23/12/2026; num teste, o saldo nem chegou a baixar). A regra fica num lugar só, `custos_variaveis.GERACAO_DEVOLVIDA`
  (`resultado = 'falhou'` e gerador `apiframe:*`), usada no ROI, no funil por cliente e no painel "Gerador da música":
  as gerações contam todas (o volume), os créditos e o **custo por geração** só as cobradas. Contam custo: "travou" (o
  job pode terminar e ser cobrado), "sem_audio" (a Apiframe concluiu o job, cobrou, mas não mandou áudio; para a música
  e o disjuntor é falha), a que ainda está gerando, a falha de outro provedor (a regra dele será outra) e as de antes de
  22/12/2026 17h35, que não têm resultado gravado (o ROI das quedas de 08/12 e da manhã de 22/12 fica um pouco acima do
  real). FAILED, ERROR, CANCELED e TIMEOUT da Apiframe viram 'falhou'; só o FAILED foi visto devolvido — se a fatura
  não bater na conferência mensal, olhar esses.
  Recusa do gerador não grava (não gasta crédito); erro ao gravar só vai para o log (nunca trava a música).
  Custo = créditos × o US$ do crédito **do provedor** × PTAX × (1 + `APIFRAME_IOF`/100): `APIFRAME_USD_POR_CREDITO`
  para os `apiframe:*`, `KIE_USD_POR_CREDITO` para os `kie:*` (o crédito da kie vale ~metade: 12 créditos ≈ US$ 0,06 no
  Suno). Créditos de provedores diferentes nunca se somam no mesmo preço (`custos_variaveis.CREDITOS_KIE_SQL` separa os
  da kie nas três telas). **A falha da kie conta custo** até alguém conferir no painel dela que o crédito volta (ela
  diz que sim); se voltar, incluir `kie:` em `GERACAO_DEVOLVIDA`. As chaves `apiframe_usd`/`apiframe_reais` do código
  são o gerador inteiro (Apiframe + kie); na tela, "Gerador".
- **SMS:** `sms_envios` que saíram (`enviado_em` preenchido, a mesma regra de Admin → SMS enviados, inclusive o que a
  operadora recusou depois) × `SMS_CUSTO_UNITARIO` (resposta recebida custa R$ 0,12 na Comtele e fica de fora: é pouco).
- **Sem FK para `musicas`:** as linhas das não pagas são apagadas depois de 90 dias (`limpar_antigas`) e o custo delas tem
  de ficar. O funil por cliente, que lê `musicas`, só cobre esses 90 dias. A tabela não guarda e-mail nem telefone.
- **Passado:** a migration 117 estimou as gerações desde 20/11/2026 (início do ciclo do financeiro) a partir de
  `musicas.geracoes` menos as linhas que o código já gravou (`estimado = 1`, motivo `estimado`). Fica um pouco abaixo
  do real: o contador zera no ajuste. **Deploy: código novo primeiro, a migration logo depois** (o que escapar entre
  os dois entra na estimativa; rodar de novo não duplica).

| Variável | Padrão | O que é |
|---|---|---|
| `MUSICA_APIFRAME_CREDITOS_MUREKA` / `_SUNO` | 6 / 11 | créditos por geração (o par de músicas) de cada modelo, gravados em cada linha com o gerador que aceitou (o antigo `MUSICA_APIFRAME_CREDITOS_GERACAO`, valor único, não vale mais) |
| `APIFRAME_USD_POR_CREDITO` | 0.0099 | plano Pro US$ 99/10.000 e recarga US$ 100 ≈ 10.000 (dez/2026) |
| `MUSICA_KIE_CREDITOS_SUNO` | 12 | créditos da kie por geração do Suno V5_5 (o par); a kie informa o real em `creditsConsumed` |
| `KIE_USD_POR_CREDITO` | 0.005 | crédito da kie.ai (dez/2026: 12 créditos ≈ US$ 0,06) |
| `APIFRAME_IOF` | 0 | IOF (%) do cartão que paga o ApiFrame (o do Leo não cobra); separado do IOF da Meta |
| `SMS_CUSTO_UNITARIO` | 0.09 | tarifa da Comtele desde nov/2026 |

**Conferência mensal** (sem alarme): créditos do ciclo (`SUM(creditos)`, já por modelo) × US$ 0,0099 contra as faturas do ApiFrame (Billing →
Invoices), e SMS do ciclo × R$ 0,09 contra o extrato da Comtele (Financeiro → Extrato de Saldo). Em dez/2026 bateu:
3.589 gerações ≈ US$ 391 × US$ 399 pagos (23/11 a 06/12). Fora da conta: as ferramentas `gerar_amostras`/`gerar_exemplos`.

```sql
-- devolvida = (resultado <=> 'falhou' AND LEFT(gerador, 9) <=> 'apiframe:'), como custos_variaveis.GERACAO_DEVOLVIDA
SELECT produto_id, COUNT(*) geracoes,
       SUM(IF(resultado <=> 'falhou' AND LEFT(gerador, 9) <=> 'apiframe:', 0, creditos)) creditos,
       ROUND(SUM(IF(resultado <=> 'falhou' AND LEFT(gerador, 9) <=> 'apiframe:', 0, creditos)) * 0.0099, 2) usd
FROM musica_geracoes WHERE criado_em >= '2026-11-20' AND criado_em < '2026-12-20' GROUP BY produto_id;
SELECT produto_id, SUM(partes) sms, ROUND(SUM(partes) * 0.09, 2) reais FROM sms_envios
WHERE enviado_em IS NOT NULL AND criado_em >= '2026-11-20' AND criado_em < '2026-12-20' GROUP BY produto_id;
```

## Clipe animado 3D (dez/2026)

A IA lê a letra, faz um **retrato 3D** das pessoas a partir das fotos da cliente e **uma imagem por frase**, no tempo
da música. Substitui o vídeo de fotos na vitrine (o código do `videoclipe` continua para quem já comprou). Nos textos,
sempre "animação 3D" — **nunca citar estúdio** (Disney, Pixar...).

**Como se compra**
- **Junto:** plano `clipe` (música + `animacao`). A liberação grava `musicas.clipe_pedido_id`.
- **Depois:** quem comprou só a música vê na área da compra "Transforme sua música em um clipe animado 3D" (só música
  do Brasil, sem clipe nenhum — nem o de fotos — e com o plano complemento **ativo**). O link é
  `/pay/<produto>?plano=clipe-avulso&musica=<token>`. Plano complemento = principal só `animacao`
  (`recursos.plano_vende_complemento`): o checkout confere a música **já comprada**, deste produto e sem clipe
  (`casos_de_uso.musica_para_complemento`) em vez da prévia, e liga o pedido à música por `musica_pedidos`.
  O pagamento passa por `_liberar_clipe_avulso`: marca `clipe_pedido_id` uma vez e **nunca** chama `marcar_liberada`
  (sem o falso "paga de novo"); um 2º Pix do clipe avisa a equipe para devolver. **Um clipe por música.**
- **Checkout preenchido (desde 23/12/2026):** o botão leva também `&compra=<assinatura>` (`casos_de_uso.codigo_compra`,
  HMAC da `SECRET_KEY`, vale 3 dias, gerada a cada visita à área). Com ela, o checkout abre com nome, e-mail e WhatsApp
  de **quem comprou** (o pedido que pagou a música; nunca os `presente_*`), sem "Confirme seu e-mail". O token sozinho
  não preenche nada: ele também está com quem ganhou (página do presente, QR). Até 23/12 o token trazia o e-mail e o
  WhatsApp do quiz. O guid da área não vai no link (ele abre a área inteira). Sem `SECRET_KEY`, não preenche.
- A área da compra e a página do presente leem os itens de **todos os pedidos pagos** da música
  (`recursos_da_musica`): os links do pedido da música e do pedido do clipe abrem a mesma área. O e-mail de entrega do
  pedido do clipe diz "falta escolher as fotos".
- México: fora por enquanto (o checkout complemento recusa outro idioma; o plano não tem oferta na Hotmart).

**Fotos e autorização** (área da compra, `#clipe`): até 3 — quem recebe (obrigatória), "sua foto ou de vocês dois" e
"mais alguém" (filhos, netos, cachorro; opcionais). "Para mim" mostra só a primeira. Uma foto por requisição
(`POST /api/compra/<guid>/clipe/foto`, reduzida no navegador), guardada em `storage/musica/<token>/clipe/fotos/`. A
caixa "Autorizo usar estas fotos só para fazer o meu clipe" é obrigatória e grava `clipe_consentimento_em` (LGPD).
**Troca de fotos grátis: uma**, até `MUSICA_DIAS_TROCAR_FOTOS_CLIPE` (7) dias depois de pronto. Ela ganha um e-mail
quando fica pronto, um lembrete se não mandou as fotos e, depois da troca, "seu clipe novo ficou pronto" (uma vez,
`clipe_troca_avisada_em`, desde 29/12/2026 — antes a troca não avisava, e a tela diz "pode fechar: avisamos por
e-mail"). `clipe_pronto_em` continua sendo o do 1º clipe (o prazo da troca conta dele). O clipe refeito pela música
ajustada não avisa: o e-mail da música atualizada já disse que ele estava sendo refeito.

**A tarefa** `musica.fazer_clipe` (fila **baixa**, `casos_de_uso.fazer_clipe`), ~4–5 min:
1. retrato (fal, as fotos como referência);
2. Whisper com a letra no prompt + `legenda.encaixar` (encaixe global); se menos da metade das linhas ganhar tempo, as
   cenas são distribuídas por igual e a equipe é avisada;
3. `clipe.planejar_cenas`: junta frases a menos de 2 s, no máximo 6 s por imagem, teto de 50 imagens;
4. roteiro (OpenAI `MUSICA_MODELO_ROTEIRO`, JSON; 2 tentativas, senão o clipe falha);
5. cenas em paralelo (`MUSICA_CLIPE_PARALELO` = 25), 2 tentativas por gerador e depois a reserva:
   **Muse** (`meta/muse-image-2/edit`) principal, **GPT Image 2** reserva (`MUSICA_CLIPE_GERADORES`);
6. montagem no ffmpeg (1080×1920, fusão de 0,3 s, título "Para <nome>").

Estados (`clipe_status`): NULL (esperando as fotos) → `fazendo` → `pronto` | `erro`. A tarefa reivindica o clipe
(`clipe_rodando_em`, batimento a cada etapa e cena): duas tarefas do mesmo clipe nunca rodam juntas. A `manutencao`
retoma uma vez o clipe cuja tarefa começou e está sem batimento há 30 min e, se parar de novo, marca erro. O que nunca
começou (fila cheia ou tarefa perdida num deploy) volta para a fila a cada 45 min (`clipe_agendado_em`), sem virar erro:
se a tarefa de antes ainda estava lá, a segunda que rodar sai sem gastar. Retomar **não paga de novo**: o retrato, o roteiro e as
cenas ficam no disco até o fim. Falha numa troca de fotos: o clipe de antes continua (volta a `pronto`).

**Música refeita ou ajustada** (`usar_rascunho`): o clipe é refeito sozinho, sem cobrar, com o retrato guardado; passados
os 7 dias, a área volta a pedir as fotos (sem gastar a troca) e o clipe antigo fica até o novo.

**Disco e LGPD:** ao ficar pronto, as fotos e as cenas são apagadas; ficam o mp4 (~25 MB), a capa, o retrato e o
roteiro. Aos 7 dias, a limpeza diária (`limpar_clipes`) apaga o retrato e o roteiro (`clipe_limpo_em`).

**Custo** (~R$ 2,35 num clipe de 2min30 com o Muse): cada chamada paga vira uma linha em `musica_geracoes` com `etapa`
(`retrato` | `roteiro` | `cena` | `whisper`), `gerador`, `quantidade` e `unidade` (`imagem` | `token_entrada` |
`token_saida` | `minuto`); as da música têm `etapa = 'musica'`. O preço vem de `custos_variaveis.PRECOS_IA_USD`
(trocável por `CUSTOS_IA_USD`, JSON `{"gerador|unidade": usd}`) × PTAX, e entra nos "Custos variáveis" do ROI
("· Clipe"). **O preço do gpt-5.4-mini (0,75/4,50 por milhão de tokens) é provisório:** conferir na fatura da OpenAI.

**Vitrine na prévia:** o cartão do plano com clipe mostra o exemplo em vídeo (sem som, em loop, só baixa quando aparece
na tela), de `app/musica/static/vitrine/clipe-exemplo.mp4` + `.jpg` (o clipe do Eduardo e da Daniela, autorizado; só o
trecho curto entra no repositório, nunca as fotos). Sem os arquivos, o cartão fica sem vídeo;
`MUSICA_VITRINE_CLIPE=0` tira sem deploy. O popup "última chance" oferece o clipe se o plano dele tiver desconto de oferta.

| Variável | Padrão | O que é |
|---|---|---|
| `FAL_API_KEY` | — | chave do fal (só produção) |
| `MUSICA_CLIPE_GERADORES` | `fal:muse-image-2,fal:gpt-image-2` | ordem dos geradores de imagem. **Fora da produção é sempre `simulado`** (`AMBIENTE`), salvo `MUSICA_CLIPE_PERMITIR_REAL=1` |
| `MUSICA_MODELO_ROTEIRO` | `gpt-5.4-mini` | modelo do roteiro |
| `MUSICA_CLIPE_PARALELO` | 25 | cenas pedidas ao mesmo tempo |
| `MUSICA_DIAS_TROCAR_FOTOS_CLIPE` | 7 | prazo da troca grátis e do retrato guardado |
| `MUSICA_VITRINE_CLIPE` | 1 | exemplo em vídeo na prévia |

**Consultas prontas** (sem alarme):

```sql
-- clipes em erro ou parados
SELECT id, clipe_status, clipe_erro, clipe_rodando_em, atualizado_em FROM musicas
WHERE clipe_status = 'erro' OR (clipe_status = 'fazendo' AND COALESCE(clipe_rodando_em, atualizado_em) < NOW() - INTERVAL 30 MINUTE);
-- custo do clipe por etapa no mês
SELECT etapa, gerador, unidade, SUM(quantidade) FROM musica_geracoes
WHERE etapa <> 'musica' AND criado_em >= '2026-12-01' GROUP BY etapa, gerador, unidade;
```

**Ligar** (nesta ordem): migration **125** (entra com os planos `clipe` e `clipe-avulso` **inativos**) → deploy →
`FAL_API_KEY` no `.env` → teste real no servidor numa música paga de teste (sincronia, repetição, tempo, custo no ROI
contra o painel do fal, `du` da pasta) → arquivo da vitrine → no admin, ativar `clipe` e `clipe-avulso` e desativar
`videoclipe`. Na 1ª semana: conversão da prévia antes e depois, vendas por plano, custo real por clipe, clipes em erro.

## Qualidade da letra (dez/2026)

Amostra de 20 letras de 20–23/12 (10 pagas, 10 não): nenhuma inventou fato, mas a **frase obrigatória** saía colada
crua e com erro de digitação (10/20), o **refrão** era genérico, "Fulana, meu amor, meu bem" (~10/20), havia linhas
forçadas pela rima ("manteiga derretida" lida como manteiga) e clichês repetidos entre músicas. Base de 7 dias: **15,4%
das pagas e 6,2% das não pagas pediram para reescrever a letra**.

Em vez de uma segunda chamada de IA (mais espera na tela e risco de estragar a métrica), as instruções ganharam regras
(frase obrigatória corrigida e cantada no refrão/ponte, refrão com gancho, sentido antes da rima, expressões figuradas,
clichês proibidos, só a ocasião escolhida, pedido de casamento, "ex" sem frieza e um exemplo de refrão bom × fraco).

**Resultado (24/12/2026): virou a versão 3 oficial**, nos dois idiomas. Comparação às cegas com 56 histórias (as 20 da
amostra + 2 por ocasião): na minha leitura, proposta 43 × hoje 0 (13 empates); numa segunda leitura independente,
45 × 6 (5 empates). Todas as 5 piores letras e as 19 com a frase colada crua no `[Outro]` eram da versão de hoje. As
6 em que a de hoje ganhou viraram três regras antes da troca: a lembrança mais específica (data, lugar, cena única)
nunca fica de fora; letra pronta nas lembranças = manter os versos dela; "aceita…" para marido/esposa = renovar os
votos, nunca um primeiro pedido. Tempo médio: 37 s × 34 s por letra. O espanhol recebeu as mesmas regras sem rodada
própria (o México vende pouco).

Para testar uma próxima mudança, o mesmo caminho: criar `conteudo/<idioma>/instrucoes_letra_proposta.md` (cópia da
oficial + mudanças; sem ele a ferramenta não roda) e:
1. no servidor: `docker compose exec app python -m musica.ferramentas.comparar_letras --ids <ids> --por-ocasiao 2`
   (duas letras da OpenAI por música, escritas na hora com o mesmo modelo: uma com as instruções de hoje e outra com
   as propostas; não grava nada no banco). Sai em `storage/musica/comparacao_letras/` o arquivo às cegas (A/B
   sorteados) e a chave;
2. ler às cegas: refrão com gancho e nome, linha sem sentido, lembrança esquecida, fato inventado, frase obrigatória
   cantada e corrigida, clichê;
3. se melhorar: a proposta vira o `instrucoes_letra.md` (nos dois idiomas) e o arquivo da proposta sai. Medir 7 dias
   depois contra a base:

```sql
SELECT liberada_em IS NOT NULL AS paga, COUNT(*) AS musicas, SUM(ajustes_letra > 0) AS pediram_ajuste,
       ROUND(100 * SUM(ajustes_letra > 0) / COUNT(*), 1) AS pct
FROM musicas WHERE produto_id = 17 AND rascunho_de IS NULL AND letra_exibicao IS NOT NULL
  AND criado_em >= NOW() - INTERVAL 7 DAY GROUP BY paga;
```

Para exportar letras com acento: `mysql --default-character-set=utf8mb4`. As amostras têm histórias das clientes:
apagar depois de ler.

## Refazer a música de uma compra (admin, desde 29/10/2026)

Quando a cliente pede mudança depois de pagar (letra, nome, pronúncia, voz…): **Admin → 🎵 Músicas vendidas**
(`/admin/musicas`, só administradores; busca por nº do pedido, e-mail ou nome) → abrir a música → **Refazer a música**.

- Cria um **rascunho** (`musicas.rascunho_de` = id da original; migration 098), sem e-mail nem pedido — fora dos
  lembretes e dos limites. A música dela **não muda** até o admin clicar em "Usar esta na compra".
- O rascunho começa com o título e a letra dela (ou letra nova, se marcar). Dá para: **pedir ajuste à IA** (sem o
  limite de 2 da cliente), **editar à mão** o título e as duas letras (a que ela lê e a cantada, com `[Verse]`/`[Chorus]`
  e o nome escrito como se fala) e **mudar as escolhas** da música (relação, nome/apelido/pronúncia, ocasião,
  lembranças, frase, tom, estilo, voz, "de"). O servidor confere só o grupo que mudou (relação/ocasião/tom ou
  estilo/voz) com as regras do quiz — músicas do quiz antigo, sem ocasião, não travam.
- **Travado** (`casos_de_uso.CAMPOS_EDITAVEIS` é a lista do que pode): e-mail/WhatsApp de quem comprou, pedido, plano,
  itens, valor, presente agendado e as fotos do vídeo.
- **Criar a música** gera as 2 versões (~R$ 0,60 por vez, sem limite) para ouvir no admin.
- **Usar esta na compra** copia os áudios para a pasta da original (temporário + `os.replace`, sem janela quebrada) e
  troca título, letras, escolhas e faixas — **mesmo token**: link da compra, página do presente e QR code continuam
  valendo. Se ela já tinha o videoclipe (pronto ou que falhou), ele é refeito com as mesmas fotos,
  versão e legenda; enquanto o vídeo dela está sendo feito, a troca espera. A caixinha
  "Avisar por e-mail" (marcada) manda "A música de … foi atualizada 🎶". A original ganha `refeita_em` (selo
  "refeita" na lista) e o log registra quem fez.
- **Descartar** apaga o rascunho e os arquivos dele; a original fica como estava.
- Rascunho com o selo **"Feito pela cliente"** é o da página de ajuste dela (abaixo): ela vê na página o que o admin
  mudar nele. Enquanto ele existe, o admin não começa outro (use ou descarte esse).

## A cliente ajusta a música (desde 02/12/2026)

Em 45 dias de e-mails, 10 clientes pediram para mudar a música já paga (nome ou pronúncia errados, uma palavra, o
final da letra, a voz). Agora ela faz isso sozinha, numa **página própria** — a área da compra continua leve, só com o
link "Quer mudar algo na sua música?" no fim (some quando não dá mais).

- **Onde:** `/musica/compra/<guid>/ajustar` e `/mx/cancion/compra/<guid>/ajustar`, com "Sair"/"Voltar para a minha
  música". No fim ela volta para a área da compra com um aviso (`?ajuste=usada` ou `mantida`).
- **Regra:** **uma vez grátis por compra**, até **7 dias** depois da liberação (`MUSICA_DIAS_AJUSTE_CLIENTE`). Depois,
  a página oferece "Fazer outra música" (o quiz).
- **É o mesmo rascunho do admin** (`rascunho_cliente = 1`, migration 113): a música dela só muda quando ela escolhe.
- **Brasil e México iguais:** a mesma página, as mesmas regras e os mesmos limites; muda só o idioma e as opções do quiz.
- **Os passos (o mesmo funil da página principal):**
  1. **O quiz em modo ajuste** (`quiz.html` com `ajuste_quiz`): as mesmas 9 telas, já preenchidas com o que ela
     escolheu (`regras.pessoas_para_o_quiz` desfaz o nome/apelido/pronúncia que o quiz juntou). Sem mudar nada, cada
     "Continuar" só passa de tela. Fica **fora do funil**:
     - nada guardado no navegador (a chave do rascunho é a do quiz de venda);
     - nenhuma etapa na Analytics, sem Turnstile, sem `?para_quem=`/`?ocasiao=`;
     - a última tela pede só o "seu nome"; "Sair" volta para a música dela;
     - lembranças que ela não mexeu passam mesmo abaixo do mínimo de hoje (compras antigas).
  2. **Resumo** (`/api/compra/<guid>/ajuste/resumo`, não grava nada): o **servidor** diz o que mudou
     (`casos_de_uso.mudancas`, a mesma regra da confirmação), com "antes → depois", o campo "Quer mudar algo na letra
     também?" e o aviso de **única vez** com a data limite. Não mudou nada e não escreveu nada: o botão fica desligado
     e ela volta sem gastar o ajuste. O caminho da letra (`caminho_da_letra`):
     - relação, ocasião, lembranças, tom ou **estilo**: letra nova do zero, com o pedido escrito junto
       (`letra.pedido` no `textos.json`);
     - nome, apelido, pronúncia, frase, "de" ou só o pedido escrito: ajuste da letra atual (a IA recebe as trocas,
       `letra.troca_*`, no idioma da letra);
     - só a voz: a letra fica igual.
  3. **A letra nova** (`ajustar.html`): até **3 ajustes**, com o contador "Ajustes da letra: 2 de 3 restantes"
     (`MUSICA_LIMITE_AJUSTES_CLIENTE`).
  4. **Criar a música nova** (aviso "Esta é a sua única vez"): aqui o ajuste é usado (`musicas.ajuste_cliente_em`), e
     a letra não muda mais. Uma geração, ~R$ 0,60. Se o gerador falhar de vez: "Tentar de novo (n de 3)"; na última
     tentativa a equipe recebe um aviso (uma vez só) e, se falhar de novo, refaz pelo admin.
  5. Ouve a nova (inteira) e a dela, e escolhe:
     - "Ficar com a nova" = `usar_rascunho(avisar=False)`: mesmo link, QR code e presente, e o vídeo é refeito sozinho;
     - "Ficar com a minha" descarta a nova.
- **Desistir** antes de criar a música nova não gasta o ajuste grátis (ele só conta quando o gerador aceita). Depois
  de ir ao gerador, desistir ou "Ficar com a minha" não devolve: senão seria crédito sem fim.
- **Recomeços:** cada começo pode custar uma letra da OpenAI, então ela começa no máximo
  `RECOMECOS_AJUSTE_CLIENTE` = 5 vezes (`musicas.ajustes_comecados_cliente`); depois, "responda o e-mail da sua compra".
- Ajuste da letra que falhou na OpenAI não gasta um dos 3 dela (o contador sobe antes de ir para a fila e volta na
  falha); o ajuste que o admin faz no rascunho dela não mexe no contador.
- **Conflitos:** se o admin já está refazendo, a página dela diz "Nossa equipe já está cuidando da sua música".
  Se o presente já foi enviado, a página avisa que o link é o mesmo: quem recebeu passa a ouvir a nova.
- Admin: a música mostra "a cliente usou o ajuste grátis em …".
- E-mail pedindo para mudar algo ("errei o nome") recebe pronto o link do ajuste, se ainda pode, para uma pessoa
  aprovar (desde 26/12/2026 não sai mais sozinho: o "Dá sim" respondeu a quem pediu a própria voz). Pedido que não
  fazemos (voz própria, só o instrumental...) vai para uma pessoa com um rascunho. Ver `ATENDIMENTO_EMAIL.md`, seção
  "Música" (a ficha da cliente; o que fazemos fica em `textos.json` → `o_que_fazemos`, um item por recurso).

## Testes de preço (landing `inicio.html` e tela da letra `pedido.html`)

- **Preço fora da landing (desde o deploy do commit 728c172 — use a data e hora do deploy como corte):** o cartão "Um presente que ninguém esquece" mostra "Você ouve antes e
  só paga se gostar" no lugar do valor; a prévia, o checkout e os e-mails continuam com o preço. Hipótese do Leo:
  quem ouve a própria música paga. Para voltar, descomente o bloco marcado "TESTE" em
  `inicio.html`. Medir em Analytics Web: visitas → "começaram o quiz" e prévia → checkout, antes × depois.
- **Preço antes de gerar (MVP, desde o deploy de 08/12/2026; ideia do Bruno):** na tela "A letra ficou pronta", um
  quadro acima de "Criar a música": "Ouvir um trecho é grátis. Se você amar, a música completa sai por R$ 19,90, com
  as duas versões. Você só paga depois de ouvir." Hipótese: menos gente gera sem intenção de comprar (cada geração custa
  ~R$ 0,62), sem perder venda. **Valor fixo no texto** (`previa.js.aviso_preco` do pt-BR): se o preço do plano padrão
  mudar, trocar o texto. Só no Brasil: no es-MX o texto é vazio e o quadro não aparece. Medir, do horário do deploy em
  diante e contra as mesmas horas de dias anteriores: vendas por quiz começado (a principal), "viu a letra → gerou",
  prévia → checkout e Apiframe por venda. Para voltar, reverter o commit. Se der certo, fazer direito (preço do plano,
  es-MX).
- **Marca no site e nos e-mails:** vem de `produtos.email_nome_remetente` ("Canção de Presente", migration 092); o
  nome interno do produto continua "Música de Presente".

### Vídeo explicativo do clipe (desde 29/12/2026)

No 1º dia do vídeo no WhatsApp, ~1/3 de quem compra o clipe nunca mandava as fotos e metade dos e-mails de cliente era
"não consigo mandar as fotos". Os mesmos vídeos do WhatsApp agora aparecem fora dele:

- **Quais:** `idiomas.py` → `videos` do idioma (`idiomas.video(idioma, qual)`): `como_fazer_clipe`
  (`whatsapp-com-clipe.mp4`) e `oferta_clipe` (`whatsapp-oferta-clipe.mp4`), cada um com `capa-<nome>.jpg` (e-mail,
  com ▶) e `poster-<nome>.jpg` (página), em `static/musica/`. `inicio` = 32 s: os vídeos começam explicando a música e
  a área da compra pula essa parte (`#t=32`; precisa do Range do nginx). **México sem vídeo** (os vídeos são em
  português): nada aparece lá.
- **Área da compra:** "▶ Veja como fazer" no formulário do clipe (também na troca de fotos) e "▶ Veja como fica o
  clipe" no bloco da oferta de quem comprou só a música, antes do "Quero o clipe". O `<video>` só nasce no toque e toca
  na hora; a página nunca baixa os ~7 MB. Pelo link dos e-mails (`?como=1#clipe`) o player já aparece, parado, com a
  capa (na troca, o formulário abre antes).
- **E-mails** (`mensagens.video_clipe`): a capa com ▶ (imagem pelo endereço, nunca anexo) e o mesmo link em texto,
  antes do botão, no lembrete "seu clipe está esperando as suas fotos", no bloco do clipe do e-mail de entrega e nas
  respostas do atendimento `musica_clipe_fotos` e `musica_clipe_trocar`. O link é curto
  (`casos_de_uso.link_do_video_clipe`, origem `musica_video`), com a marca `video-como-clipe-<lembrete | entrega |
  atend-fotos | atend-trocar>` (fora dos relatórios dos lembretes e da recompra). **Um link por música e marca**
  (reenvio do e-mail de entrega reaproveita): a conta é músicas que receberam × clicaram. Lembrete que não sai apaga o
  link; no atendimento o link nasce quando a resposta é montada (a descartada deixa um link sem clique).
  O vídeo da oferta **não** vai por e-mail (primeiro medimos a oferta no WhatsApp).
- **Registro do que só o celular dela vê** (`POST /api/compra/<guid>/video/evento` com `alvo`; migration 128):
  `compra_aberta_em` passa a valer para qualquer compra; `clipe_como_em` (tocou no vídeo de como fazer),
  `clipe_escolheu_em`, `clipe_erro_navegador` (o último: etapa, se foi a internet ou o servidor com o status — 413 é o
  nginx barrando pelo tamanho —, tipo, tamanho e extensão da foto, aparelho e navegador, a mensagem; também "faltou
  marcar a autorização" e "faltou a foto de quem recebe"; no log como `[MUSICA] Clipe animado da música #…: erro no
  celular dela`) e `oferta_video_em` (tocou no vídeo da oferta). A foto que o servidor não abre vai ao log com o motivo.

Onde ela para, por dia de pagamento:
```sql
SELECT DATE(p.data_pagamento) dia, COUNT(*) compras,
       SUM(m.compra_aberta_em IS NOT NULL) abriu, SUM(m.clipe_como_em IS NOT NULL) viu_video,
       SUM(m.clipe_escolheu_em IS NOT NULL) escolheu, SUM(m.clipe_status IS NOT NULL) comecou,
       SUM(m.clipe_status = 'pronto') pronto, SUM(m.clipe_erro_navegador IS NOT NULL) erro_no_celular
  FROM pedidos p JOIN musica_pedidos mp ON mp.pedido_id = p.id JOIN musicas m ON m.id = mp.musica_id
 WHERE p.estado_id = 1000 AND p.data_pagamento >= '2026-12-29'
   AND EXISTS (SELECT 1 FROM pedido_itens i WHERE i.pedido_id = p.id AND i.recurso = 'animacao')
 GROUP BY dia ORDER BY dia;
-- os erros (o texto diz onde travou)
SELECT id, clipe_status, clipe_erro_navegador FROM musicas WHERE clipe_erro_navegador IS NOT NULL ORDER BY id DESC LIMIT 50;
-- cliques nos links dos e-mails, por marca
SELECT marca, COUNT(*) musicas, SUM(cliques_humanos > 0) clicaram FROM links_curtos
 WHERE marca LIKE 'video-%' GROUP BY marca;
```
A oferta na página e no WhatsApp se misturam: quem tocou no vídeo da página (`oferta_video_em`) pode ter recebido o
`_oferta_v2` também — separar pelas duas colunas na hora de ler.

## WhatsApp (número "Canção de Presente", só avisos)

- **Número:** +55 61 8269-6770, WABA `1060756910314417`, ID do número `1376511528883172`, token
  `WHATSAPP_ACCESS_TOKEN_LC` (app "WPP Luiz"). Cadastrado em `telefones_produto` (migration 091) com
  **`responde_mensagens = 0`**: fica fora do rodízio dos links de venda, do número gravado no pedido web e da regra
  "produto que vende pelo WhatsApp" da tela de planos; o orquestrador (`whatsapp_orquestrador._desviar_numeros_so_avisos`)
  entrega tudo o que chega dele à Música — nunca vira lead nem tem resposta da IA. Editável em Admin → Números.
- **Templates aprovados** (pt_BR, parâmetros posicionais, rodapé "Canção de Presente"; conferidos em 22/10/2026):
  - **"Música pronta" de quem comprou** (tarefa `musica.whatsapp_comprador`, ao confirmar o pagamento; vai para o
    WhatsApp do **checkout**, que já abre com o do quiz, se ela informou lá — desde 26/10/2026). Um template só, pelo
    que a música tem (`regras.modelo_musica_pronta`, desde 27/12/2026; templates com vídeo conferidos na Meta nessa data):

    | Compra | Template | Cabeçalho |
    |---|---|---|
    | Só a música, com o botão do clipe avulso na área da compra pelo preço do texto (R$ 19,90) | `musica_pronta_oferta_v2` (Marketing) | vídeo `static/musica/whatsapp-oferta-clipe.mp4` |
    | Música + clipe animado | `musica_pronta_clipe_v2` (Utilidade) | vídeo `static/musica/whatsapp-com-clipe.mp4` |
    | Videoclipe de fotos, clipe já pago, clipe avulso com outro preço ou fora de venda, falha do com vídeo | `musica_pronta` (Utilidade) | — |

    Nos com vídeo: {{1}} primeiro nome de quem pagou, {{2}} para quem ("sua mãe Helena") e o botão "Ouvir minha
    música" (`https://lsnlivros.com.br/musica/compra/{{1}}`: o envio passa só o guid; domínio fixo para todas, decidido
    em 27/12 — 9% das compras vêm de outro domínio e a área abre igual). O vídeo vai em **todo** envio (o da aprovação é
    só exemplo): a Meta o baixa do link público (até 16 MB; um teste confere o tamanho). No `musica_pronta`: {{1}},
    {{2}} e {{3}} link da área da compra. **O preço está escrito no `_oferta_v2`**: mudar o preço do clipe avulso tira a
    oferta (sai o `musica_pronta`) até haver um template com o preço novo (`regras.PRECO_CLIPE_NO_WHATSAPP`).
    **Falhou → `musica_pronta`:** o aviso de falha vem pelo webhook (ex.: 131049, limite de marketing; vídeo que a Meta
    não baixou; bloqueio), não na resposta do envio. Qualquer `failed` de um com vídeo roda a tarefa de novo e sai o
    `musica_pronta`, uma vez. Em `musicas`: `comprador_wa_modelo` (o último que saiu), `comprador_wa_status`
    (enviado → entregue → lido, ou falhou) e `comprador_wa_erro` (o motivo; fica depois da troca: modelo
    `musica_pronta` com erro preenchido = troca); `comprador_wa_reserva` sobe a cada envio e só a tarefa que leu o
    valor atual envia (duas tarefas ao mesmo tempo não mandam duas vezes). Migration 127. Os `musica_pronta_oferta` e `musica_pronta_clipe`
    sem v2 (R$ 14,90) seguem aprovados na Meta, mas sem uso.
  - `clipe_liberado` (Utilidade, sem vídeo) — quem comprou o clipe depois (plano complemento), ao pagar (tarefa
    `musica.whatsapp_clipe`): {{1}} primeiro nome; botão de link com o guid do pedido do clipe. **Desligado até a Meta
    aprovar** (`MUSICA_WA_CLIPE_LIBERADO=1` liga; conferir antes se os parâmetros do aprovado são esses). `clipe_wa_msg_id`.
  - `presente_surpresa` (Marketing) — quem ganha, no mesmo agendamento do e-mail (`musica.manutencao`, 5 em 5 min):
    {{1}} quem ganha, {{2}} quem mandou; botão "Ouvir minha música" com a etiqueta (payload) = token da música.
    Ao tocar, a Música responde com o link da página do presente (texto livre, no máximo 1 vez por hora).
  - `entrega_feita` (Marketing) — quem comprou, quando a Meta avisa que o presente chegou ("entregue"/"lido", uma vez);
    sem WhatsApp do comprador (ou se falhar), vai por e-mail.
- **Não chegou** (erro no envio ou "failed" da Meta): quem comprou recebe e-mail com o botão
  `/musica/compra/<guid>/enviar` (abre o WhatsApp dela na conversa de quem ganha, com mensagem e link prontos) e pode
  corrigir o número na área da compra.
- **Aviso da Meta antes do wamid gravado** (o "failed" pode vir logo após o envio): é lido de novo 1 min depois,
  uma vez (tarefa `musica.reler_status_whatsapp`).
- **Erro passageiro da Meta** (rede, 5xx) no `presente_surpresa`: tenta de novo nas próximas rodadas (até 3 vezes,
  `presente_wa_status` = `erro1`/`erro2`); depois, vale o caminho do "não chegou". O `musica_pronta` tenta de novo
  na própria tarefa. O remetente é sempre o número de avisos do produto da música (mesmo pausado).
- **Corrigir e tentar de novo:** só o canal que não chegou sai outra vez (o e-mail que chegou não é reenviado, nem o
  WhatsApp que saiu).
- **Order bump:** "Entrega para quem vai receber (e-mail e/ou WhatsApp)" — pelo menos um dos dois, com "Confirmo que
  este WhatsApp é de quem vai receber".
- **Liga/desliga:** `MUSICA_WHATSAPP_ATIVO` (desligado: o campo some da área da compra e nada é enviado). No dev, mesmo
  ligado, o endereço da Meta é o endereço morto do `config.py` (regra do projeto): o envio cai no caminho de falha.
- **Medir a oferta do clipe** (quem recebeu o `_oferta_v2` × quem comprou o clipe depois):
  ```sql
  SELECT DATE(m.comprador_wa_em) dia, COUNT(*) ofertas,
         SUM(m.comprador_wa_status IN ('entregue', 'lido')) chegaram, SUM(m.comprador_wa_status = 'lido') lidas,
         SUM(m.clipe_pedido_id IS NOT NULL AND m.clipe_pedido_id <> m.pedido_id) compraram_clipe
  FROM musicas m WHERE m.comprador_wa_modelo = 'musica_pronta_oferta_v2' AND m.comprador_wa_em >= '2026-12-27'
  GROUP BY 1 ORDER BY 1;
  ```
  As trocas (falhou → `musica_pronta`): `WHERE comprador_wa_modelo = 'musica_pronta' AND comprador_wa_erro IS NOT NULL`.
- **Dev:** o hook `.claude/hooks/bloquear_api_meta_dev.sh` libera só consultas de leitura (templates, números,
  debug_token, contas da empresa, objeto por ID) — nunca envio.

## O quiz (9 telas, `app/musica/conteudo/<idioma>/quiz.py`; as regras em `dominio/quiz.py`)

1. Para quem é (inclui Neto(a), Sogra/Sogro, **Mais de uma pessoa** e **Para mim**) · 2. Nome(s), apelido e
pronúncia (até 4 pessoas) · 3. Ocasião · 4. Lembranças (uma caixa só + medidor, exemplo e microfone) · 5. Frase que não pode faltar
(opcional) · 6. Tom · 7. Estilo (com amostra) · 8. Voz · 9. Seu nome, e-mail e WhatsApp (opcional).

- **"Seu nome" é de quem dá o presente** (`respostas.de`: entra na letra, "Com amor, Patrícia", e na mensagem do
  presente). Até 20/11/2026 vários compradores puseram ali o nome de quem recebe ("de Rose para Rose", 9 casos
  corrigidos à mão). Desde então: o rótulo diz "(quem dá o presente)"; se o nome for igual ao de quem recebe
  (`static/nomes.js`: nome inteiro sem acento, ou "Rose" × "Rose Maria"), o quiz avisa uma vez e segue no segundo toque (pode ser igual mesmo);
  e na área da compra, ao agendar a entrega, o "Seu nome" aparece para corrigir (fora do "Para mim" e só antes de algum canal sair) — corrige a
  mensagem, não a letra (essa, só refazendo pelo admin).

- **As opções dependem das anteriores**, tudo em dados no `conteudo/<idioma>/quiz.py`: cada relação tem marcadores (`RELACOES`); cada
  ocasião e tom diz para quem aparece (`para`/`exceto`, tons também `exceto_ocasioes`); as vozes dependem do estilo
  (`VOZES_POR_ESTILO`: dupla só no sertanejo, "com coral" no gospel). Voltar e trocar uma resposta apaga as
  escolhas seguintes que deixaram de combinar. Página de ocasião da landing (`?ocasiao=`) pula a tela 3 só se a
  ocasião combinar com a relação.
- **Tela de lembranças (desde 21/11/2026 — use a data e hora do deploy como corte).** Antes eram 3 caixas de uma vez
  e **31,9% desistiam ali** (14–20/11, a maior perda do quiz). Agora é **uma caixa só** (até 2.500 letras, `quiz.MAX_LETRAS_LEMBRANCAS`), com:
  - **frases para começar** (pílulas: tocar põe o começo na caixa; a usada ganha ✓) e o **medidor dizendo o que
    falta contar** (como se conheceram → um jeito dela → o que quer que ela sinta), por guia da relação em
    `LEMBRANCAS` (`casal`, `ex`, `grupo`, `eu`, `padrao`);
  - **"Ver um exemplo"**: história de outra pessoa, da relação (`EXEMPLOS_LEMBRANCAS`; sem exemplo próprio, o da
    guia), sem botão de copiar. No México, só os da guia (falta a revisão mexicana);
  - **microfone** ("Prefere falar? Toque e conte"): grava até 2 min (`MediaRecorder`), `POST /musica/api/ditado`
    → Whisper (`MUSICA_MODELO_DITADO`, ~US$ 0,006/min) → o texto é somado à caixa. O áudio vai para um arquivo
    temporário e é apagado na hora (a política de privacidade diz isso). Grava a 24 kbps (2 min ≈ 360 KB: o nginx
    aceita 1 MB nas rotas da música). Limites: 15 por IP por hora e 1.500 por dia no total
    (`MUSICA_DITADO_POR_HORA` / `_POR_DIA`); com o Redis fora do ar, o microfone recusa (limite de custo). Com a letra simulada (`MUSICA_LETRA_SIMULADA=1` ou sem
    chave), o ditado também é simulado. Celular sem gravação: aparece a dica do microfone do teclado.
  - **Medição.** O número que importa é a desistência na etapa 4 (Analytics Web, `musica-v2`) contra os 31,9% de
    14–20/11 (cuidado: dezembro tem o efeito do Natal). Como pista do porquê, quem para nas lembranças fica com
    `quiz_progresso.etapa = 4` e o `etapa_nome` da **última** coisa que fez ali — `lembrancas` (só viu),
    `lembrancas_escreveu`, `lembrancas_exemplo`, `lembrancas_falou`, `lembrancas_curta` (tentou seguir com pouco
    texto). É uma linha por visita (a última ação vale; voltar para a tela marca "só viu" de novo), então serve para
    a proporção, não para contar cada ação:
    ```sql
    SELECT etapa_nome, COUNT(*) FROM quiz_progresso
    WHERE pagina = 'musica-v2' AND etapa = 4 AND criado_em >= '<deploy>' GROUP BY etapa_nome;
    ```
- **O navegador manda** `pessoas` e `lembrancas` (texto); o servidor monta `nome`/`apelido`/`pronuncia`
  (`regras.montar_respostas`) e guarda `pessoas` para a IA tratar o plural. `lembrancas_partes` (as 3 caixas antigas:
  abas abertas antes do deploy) continua aceito, e o rascunho antigo no navegador é juntado numa caixa só.
  "Para mim": `de` = o nome.
- Progresso guardado no navegador por 24 h (`localStorage`); o checkout da Música abre com o nome e o e-mail do quiz.
- **Som** (`conteudo/<idioma>/estilos.json`): o gênero vem primeiro; o tom (`clima`) só descreve o sentimento — nunca um gênero
  ("ballad" no tom puxava tudo para balada); `negativo_estilo` (o que o Suno deve evitar em cada estilo) e
  `voz_estilo` (voz própria de um estilo, ex.: gospel = "powerful female worship vocals").
- **Amostras do "aperte o play"**: `docker compose exec app python -m musica.ferramentas.gerar_amostras --estilos
  rock,gospel` (11 créditos por estilo; grava em `storage/musica/amostras/<estilo>-1/-2.mp3`, sem mexer no site). A
  escolhida vai para `app/musica/static/estilos/<estilo>.mp3`. Rock e gospel refeitos em 22/10/2026; os outros 18
  gerados com as descrições novas, aguardando a escuta do Bruno.

## Arquitetura (`app/musica/`, portas e adaptadores)

```
dominio/        regras puras: modelos (status, resultados), regras (estilo, prévia, trava, presente),
                legenda (encaixe da letra), quiz, recursos
portas.py       GeradorMusica, EscritorLetra, Transcritor, Audio, Video, Repositorio, Agenda, Notificador
adaptadores/    gerador_apiframe (MVP) · gerador_suno (esqueleto) · gerador_simulado (dev/testes)
                letra_openai (+ LetraSimulada) · transcritor_openai · audio_ffmpeg · video_ffmpeg
                repositorio_mysql (todo o SQL) · agenda_celery · notificador (Gmail; WhatsApp desligado) · arquivos
fabrica.py      escolhe os adaptadores pelo .env — único lugar que conhece os provedores
casos_de_uso.py o fluxo inteiro; só fala com as portas
rotas.py        HTTP fino (erros jsonify 4xx, POST com origem_confiavel); tarefas.py: Celery fino
integracao.py   o que checkout, tasks, e-mail e Estante usam daqui
idiomas.py      os idiomas (prefixo, fuso, telefone, página da Analytics) e o conteúdo de cada um
conteudo/<idioma>/  estilos.json · instrucoes_letra.md · quiz.py (dados) · textos.json (frases do site e e-mails)
templates/musica/legal/<idioma>.html   termos e privacidade (texto jurídico, revisado inteiro)
```

**Um gerador fora da Apiframe (ex.: conta própria do Suno):** implementar os 3 métodos de `adaptadores/gerador_suno.py`
(`criar`, `consultar`, `webhook_valido`, devolvendo os objetos de `dominio/modelos.py`; `ErroGerador(fora_do_ar=...)`
nas quedas) e pôr `suno` na lista do `MUSICA_GERADORES` (ex.: `apiframe:mureka,apiframe:suno,suno`). A consulta e o
webhook vão ao gerador que criou o job; nada mais muda. Antes, confirmar se existe acesso oficial do Suno por API para uso comercial.

**Troca automática de gerador (desde 22/12/2026).** O gerador caiu três vezes (Mureka 19/11, Suno 08/12 21h04,
Mureka 22/12 06h) e em todas alguém precisou perceber e trocar à mão — em 22/12, 74 clientes ficaram sem prévia
numa manhã. Agora os geradores ficam em ordem no `.env`:

```
MUSICA_GERADORES=kie:suno,apiframe:suno,apiframe:mureka    # desde 23/12/2026: kie principal, Apiframe de reserva
```

- **Por música, na 1ª falha:** a nova tentativa (até `MAX_TENTATIVAS_GERACAO` = 3) começa por outro gerador
  (Mureka → Suno → Mureka). Recusa na criação (5xx, sem conexão, letra acima de 3.000 no Mureka) passa para o próximo na
  hora. **Sem crédito (402) ou chave errada não troca de modelo:** a conta da Apiframe é a mesma; só um gerador de
  outro provedor seria tentado.
- **Disjuntor** (`adaptadores/saude_gerador.py`, Redis, no estilo do `bb_saude.py`): 3 músicas **diferentes** falhando
  seguidas, sem sucesso no meio (`MUSICA_DISJUNTOR_FALHAS`), tiram o gerador da frente: as músicas novas começam
  pela reserva. 15 min depois da última falha (`MUSICA_DISJUNTOR_MINUTOS`), uma música por vez testa o principal;
  sucesso fecha, falha deixa mais 15 min (e ela vai para a reserva). Falha = job que terminou em erro ou travou
  (`MINUTOS_PARA_TRAVA`), ou recusa por queda (5xx, 429, sem conexão); falha no download/corte é nossa e não conta.
  Os dois fora: tenta pelo principal assim mesmo. **Redis fora:** vale a ordem do `.env` e a troca por música.
- **Tudo segue a mesma regra** — primeira geração, outra versão, refazer no admin, ajuste da cliente e recuperação:
  começa pelo principal (decisão de 22/12: a alteração depois da venda é gerada no principal, não no gerador que fez a
  original; a cliente compara a nova com a dela e escolhe). Só a nova tentativa depois de falha começa pela reserva.
- **O que fica gravado:** `musicas.gerador` = o gerador da prévia que ela ouve (`apiframe:mureka`, `apiframe:suno`),
  gravado só quando a prévia fica pronta — a "outra versão" que falhou devolve a prévia anterior com o gerador dela;
  `musicas.provedor` = o gerador do job em andamento, quem consulta (antes só `apiframe`: o job antigo é consultado
  pelo provedor). Em `musica_geracoes`, `gerador` + `resultado` (pronta / falhou / travou). Migration 124 (**antes do
  código**; o passado sai dos créditos: 6 = Mureka, 11 = Suno). O webhook continua `/musica/webhook/apiframe` para os
  dois modelos. Refazer/ajuste usado na compra: a música passa a ter o gerador do rascunho (é o áudio novo).
- **Tempo no request:** "criar a música" e "outra versão" pedem ao gerador dentro do request (gunicorn mata aos 30 s):
  a criação espera até 5 s para conectar e 18 s pela resposta, e só tenta o próximo gerador se a recusa veio em menos
  de 3 s (5xx, conexão recusada). **Sem resposta depois do envio** (timeout de resposta, conexão derrubada no meio) não
  (nem 502/504/52x, que vêm do gateway na frente da Apiframe) troca: o job pode ter sido aceito e cobrado, e outro
  gerador seria cobrança em dobro — a cliente vê "estúdio ocupado". **No worker** (nova tentativa depois de falha,
  recuperação) não há limite de tempo e a cliente vem antes: tenta todos os geradores, mesmo arriscando um job em dobro
  (~6 créditos), em vez de deixar a música em erro com tentativas sobrando. A outra versão tem as próprias 3 tentativas (o contador zera,
  como no refazer e na recuperação).
- **kie.ai (`kie:suno`, principal desde 23/12/2026; `adaptadores/gerador_kie.py`).** O mesmo Suno V5_5 da Apiframe
  por ~metade do preço (12 créditos ≈ US$ 0,06 por geração) e mais rápido (~40 s no teste). Revendedor pequeno, não
  oficial (o Suno não tem API pública): por isso fica na frente com a Apiframe de reserva automática.
  - **Prazo de 3 min** (`GeradorKie.minutos_para_trava`; a Apiframe continua com os 6 do `MINUTOS_PARA_TRAVA`): passou
    disso sem ficar pronta, "travou" e a nova tentativa vai para o Suno da Apiframe — a cliente espera no máximo 3 min
    a mais. Três músicas travando ou falhando abrem o disjuntor e todas vão direto para a Apiframe.
  - **Erros:** a kie responde HTTP 200 mesmo no erro; quem diz é o `code` do JSON. 401 (chave) e 402 (sem crédito) =
    problema da conta: pula a kie, a Apiframe é outra conta e gera na hora. 429, 455 (manutenção) e 5xx = queda (conta
    no disjuntor). 422 e outros = recusa simples (tenta o próximo). Sem resposta depois do envio = talvez criado (não
    troca no request, como na Apiframe).
  - **Aviso (webhook) `/musica/webhook/kie` não é assinado:** só traz o id da tarefa e dispara a consulta, que pergunta
    à própria kie — um aviso falso só gasta uma consulta. O aviso intermediário (letra pronta, 1ª faixa) é recusado
    (401), para não abrir outra cadeia de consultas; só o do fim dispara. Sem `URL_PUBLICA` (dev) o `callBackUrl` não vai e a consulta
    periódica resolve.
  - O resultado (`resultJson`) vem como texto com JSON dentro; os arquivos ficam na kie só **14 dias** (baixamos na hora,
    como sempre).
  - **Saldo** (sem alarme; recarregar aos poucos, US$ 20–50, para não deixar muito parado num fornecedor pequeno):
    `curl -s -H "Authorization: Bearer $KIE_API_KEY" https://api.kie.ai/api/v1/chat/credit` → `{"code":200,"data":<créditos>}`
    (abaixo de ~2.000 = recarregar). Sem crédito a música sai pela Apiframe, só mais cara.
  - Versão em `MUSICA_KIE_SUNO_VERSAO` (V5_5; a V6 funcionou no teste, só trocar com o ok do Bruno). Nunca `max_mode`
    (custa o dobro). **Voltar atrás:** tirar `kie:suno` do `MUSICA_GERADORES` e recriar app/workers (sem migration);
    as músicas que estavam gerando na kie continuam consultadas nela (`Servicos.geradores_fora`).
- **Produção nunca usa o simulado:** `MUSICA_GERADORES` com erro de digitação, ou sem nenhuma variável, cai em
  `apiframe:mureka,apiframe:suno` com erro no log (nunca no tom de teste).
- **Onde ver (sem alarme):** Analytics Web do produto → **"Gerador da música"** (por gerador: prévias e vendas das
  músicas criadas no período, conversão, R$, gerações, falhas, créditos e, agora, "fora desde", última troca e
  "voltou"); Admin → Músicas vendidas mostra o gerador na lista e no detalhe; no log, `[MUSICA-GERADOR] ... fora` /
  `... voltou`. Consulta pronta:

```sql
SELECT gerador, DATE_FORMAT(criado_em, '%d/%m %Hh') hora, COUNT(*) geracoes,
       SUM(resultado = 'pronta') prontas, SUM(resultado IN ('falhou', 'travou', 'sem_audio')) falhas
FROM musica_geracoes WHERE criado_em >= NOW() - INTERVAL 24 HOUR GROUP BY gerador, hora ORDER BY hora, gerador;
```

Diferenças entre os modelos: o Mureka não tem título, campo de voz nem `negative_tags` (a voz e o idioma — "Brazilian
Portuguese", "Mexican Spanish" — vão no estilo, em `conteudo/<idioma>/estilos.json`), e a letra tem limite de 3.000
caracteres (a da IA tem ~700). O trecho da prévia (35–75 s) já deixou o nome de fora no Mureka. Versões em
`MUSICA_SUNO_VERSAO` / `MUSICA_MUREKA_VERSAO`. Sem `MUSICA_GERADORES`, vale o `.env` de antes (`MUSICA_GERADOR=apiframe`
+ `MUSICA_APIFRAME_MODELO`, com o outro modelo de reserva). Trocar a ordem = mudar a variável e recriar
app/workers/beat (+ `make reload-nginx`).

**Recuperar músicas que não geraram** (queda do gerador; `ferramentas/recuperar_erros.py`): gera de novo (pelo principal, com a troca automática) as músicas
em `erro` criadas desde uma hora (uma por pessoa; fora quem pediu para parar os lembretes e quem já refez outra
música, está com uma em produção ou comprou) e, com a prévia pronta, manda o e-mail "ficou pronta, desculpe a espera"
(`textos.json` → `recuperacao`, pt-BR e es-MX) + SMS com celular do Brasil, levando à **prévia** (paga se amar, como
todo mundo). Conta como o 1º lembrete da prévia; o 2º sai no tempo normal. Custo no ROI com motivo `recuperacao`;
links marcados `email-recuperacao-1`/`sms-recuperacao-1` ("De onde veio a compra"). Sem `--executar` só lista;
`--so <id>` testa uma; para depois de 3 falhas seguidas.
```bash
docker compose exec app python -m musica.ferramentas.recuperar_erros --desde "2026-12-08 21:00" --fora 6280
docker compose exec app python -m musica.ferramentas.recuperar_erros --desde "2026-12-08 21:00" --fora 6280 --executar
```

**Letra:** a nossa integração OpenAI (`OPENAI_API_KEY`, `chat.completions`, saída `json_schema`), modelo em
`MUSICA_MODELO_LETRA` (padrão `gpt-6.1-sol`, o que venceu o teste do Bruno; testado em 17/10/2026 com o
`openai==1.59.7` atual). Regras de composição em `conteudo/<idioma>/instrucoes_letra.md`, estilos em
`conteudo/<idioma>/estilos.json`.

**Filas:** letra na `urgente` (a cliente espera na tela); gerar/consultar (a cada 10 s, ou pelo webhook com
`MUSICA_URL_PUBLICA`), presentes e lembretes na `normal`; videoclipe e limpeza na `baixa` (concorrência 2 segura
o pico das datas fortes). Arquivos em `storage/musica/<token>/` (privado, volume do app e dos workers).

**Rotinas (beat):** `musica.manutencao` (5 min: presentes na hora marcada, destravar tarefa perdida, reconciliar
pagos), `musica.lembretes` (a cada 5 min; ver "Lembretes"),
`musica.limpeza` (04h13; ver "Limpeza").

**Limpeza (dois tempos, desde 19/12/2026):** em 18 e 19/12 o disco de 150 GB lotou duas vezes (Redis em MISCONF, site
~12 h fora): 72 dos 90 GB de `storage/musica` eram de músicas não pagas, guardadas por 90 dias. Agora:
1. **aos 7 dias** (`MUSICA_DIAS_ARQUIVOS_NAO_PAGAS`) saem só os **arquivos** da não paga e `musicas.arquivos_apagados_em`
   (migration 123) marca a prévia como expirada: `/p/<token>` mostra "Esta prévia expirou" (410, com o botão para
   criar outra) e `musica_para_checkout` recusa (o nosso checkout e o da Hotmart). Em dez/2026, 99,8% das compras
   aconteceram até o 7º dia (máximo 11) e os lembretes param no 3º. Ficam: pedido pago, pedido ligado à música nos
   últimos 7 dias (PIX estático não expira, cartão reconcilia até 7 dias, OXXO pendente) e rascunho do admin ainda não
   aplicado. Em lotes de 500 até acabar (teto `MUSICA_LIMPEZA_MAX_POR_RODADA`, 10 mil): um dia sem rodar é recuperado
   no seguinte. O prazo conta da última geração (`gerando_desde`) quando ela é mais nova que o quiz (prévia refeita
   pela recuperação, cliente que voltou dias depois) e nada em andamento (escrevendo/gerando/processando) é tocado.
   Cada música é relida antes de apagar (paga no meio da rodada fica). Prévia expirada não gera de novo (gerar, outra
   versão e ajuste recusam com 410). Pagamento que chegar depois da limpeza **não libera** (seria uma área da compra
   sem áudio): `liberar_do_pedido` avisa a equipe ("pago depois que a prévia expirou") e a reconciliação
   (`pagas_sem_liberar`) deixa de insistir → atendimento refaz pelo admin ou devolve. Obs.: o aviso à equipe hoje só
   vai para o log (`[MUSICA][ALERTA]`), porque o WhatsApp da equipe está desligado;
2. **aos 90 dias** (`DIAS_GUARDAR_NAO_PAGAS`) sai a **linha** (promessa da privacidade). A linha fica até lá porque o
   funil de prévias, a origem das vendas e a recompra contam as não pagas.

As pagas crescem ~8 GB/semana e não são apagadas (as duas versões completas são o que a cliente compra): a
solução de espaço para elas (Volume na Hetzner) está pendente.

**Custo e abuso:** cada quiz custa uma letra na OpenAI e cada prévia uma geração (6 créditos no Mureka, 11 no Suno). Limites por e-mail
ou IP em 24 h: `MUSICA_LIMITE_LETRAS_DIA` (5 quizzes) e `MUSICA_LIMITE_PREVIAS_DIA` (3 músicas — conta só o que a
cliente pediu, "criar a música" e "outra versão"; as novas tentativas automáticas depois de falha do gerador não
contam). 1 "outra versão", 2 ajustes de letra. **Turnstile ligado em produção** (`TURNSTILE_*`; o app avisa no log
se faltar).

**Configuração:** o que é do produto fica no banco — qual produto vende (o ativo/à venda cujo plano padrão tem item
de música), preços, remetente e a **empresa** dos termos e da privacidade (a configuração fiscal ligada ao produto,
`nfe_config_id`: a LBE Livros; ligar não emite nota, porque `nfe_automatica = 0`). No `.env`, só provedores, chaves
e limites.

**Videoclipe:** o navegador reduz e envia **uma foto por vez** (cada uma < 900 KB), abaixo do limite de 1 MB do nginx
— não precisa mexer no nginx. Montagem perdida (worker reiniciado) é retomada uma vez pela manutenção.

**O vídeo é feito por ela, com as fotos dela (desde 02/12/2026).** Nos e-mails de nov/2026, ~1 em cada 10
compradores do vídeo escrevia "paguei e só veio o áudio" / "como faço?" / "é enviado quando?". Agora:
- **e-mail de entrega** (Brasil e México): compra com videoclipe ganha o bloco "🎬 Seu videoclipe: falta só você
  escolher as fotos", com 3 passos e o botão **"Fazer o meu vídeo"** (área da compra, `#video`) —
  `mensagens.bloco_video_entrega`, via `integracao.bloco_video_da_entrega`;
- **área da compra:** o bloco do vídeo vem logo depois da música (antes da entrega e do QR), com o destaque
  "📸 Falta só você" enquanto o vídeo não foi feito;
- **"Seu videoclipe ficou pronto 🎬"**: e-mail para quem comprou quando a montagem termina, uma vez
  (`musicas.video_avisado_em`, migration 112; refazer o vídeo não avisa de novo);
- **"Seu videoclipe está esperando as suas fotos 📸"**: quem comprou o vídeo há mais de 2 h
  (`MUSICA_VIDEO_LEMBRETE_FOTOS_HORAS`; até 7 dias), já recebeu o e-mail da compra (`pedidos.data_envio_ebook`) e
  não fez recebe uma vez (`video_lembrete_em`), a qualquer hora
  (`lembrar_fotos_do_video`, na manutenção de 5 em 5 min). Até 06/12/2026 eram 24 h, só das 8h às 22h; mudou porque
  quem não faz o vídeo logo depois da compra não volta.

**O vídeo em cima e o envio que não trava (desde 12/12/2026, migration 118).** Em 08–11/12, 35 de 69 compradoras do
vídeo não o fizeram: 29 nem tentaram (nenhuma foto no servidor; 26 delas receberam o lembrete) e 6 travaram no meio do
envio. No nginx, todos os envios de foto davam 200: o que falhava era no celular dela. Agora:
- **cartão no topo da área da compra** ("📸 Falta só você: o seu videoclipe"), antes das músicas, enquanto o vídeo não
  começou; o botão é um `<label for="fotos">` (abre a galeria também no iPhone) e, escolhidas as fotos, a página desce
  até o "Criar o vídeo";
- **foto que não dá para usar** (o celular não abre, HEIC, arquivo estragado, grande demais, ou o servidor recusou
  com 422/413) fica de fora e as outras seguem ("1 foto não deu para usar e ficou de fora"); nenhuma deu → mensagem
  clara; internet que caiu → mensagem própria (antes saía o erro do
  navegador, em inglês). Foto que o celular não abre pelo `createImageBitmap` (navegador de app, Chrome antigo:
  12/12 uma cliente perdeu as 10 fotos, JPEG comuns) vai como está se for JPG/PNG abaixo de 900 KB (o servidor
  abre, gira pelo EXIF e recorta; também quando o canvas falha por falta de memória); maior que isso tenta o jeito
  antigo (`<img>` + canvas; em navegador muito antigo pode sair sem girar, melhor que perder a foto). HEIC que o celular não abre continua de fora;
  abrir HEIC no servidor (`pillow-heif`) ficou para depois;
- **"Suas N fotos já estão aqui"**: quem saiu no meio do envio cria o vídeo com as fotos guardadas, sem escolher de
  novo (`fotos_guardadas`; uma escolha nova apaga as antigas, como sempre);
- **medição** em `musicas`, pelo navegador dela: `compra_aberta_em` (abriu a área da compra; robô que só baixa o link
  e a equipe logada no admin no mesmo domínio da página não contam — em outro domínio, conta),
  `video_escolheu_em` (escolheu fotos) e `video_erro_navegador` (último erro no celular: foto, tipo, tamanho e
  mensagem; também no log como `[MUSICA] Vídeo da música #…: erro no celular dela`), por
  `POST /api/compra/<guid>/video/evento`;
- **recuperação, uma vez** (`video_recuperacao_em`): `python -m musica.ferramentas.recuperar_videos --desde AAAA-MM-DD
  [--executar]` — só quem já recebeu o lembrete normal das fotos há mais de 1 h; com fotos guardadas e paradas há
  mais de 1 h, monta o vídeo com a versão 1 (o aviso "ficou pronto" sai no fim; na página ela refaz com outras
  fotos ou a outra versão); sem fotos, o
  e-mail "o videoclipe de X ainda está esperando você". Sem cota do Gmail, não faz nada (nem monta: o aviso de pronto
  não tem segunda chance; rodar de manhã, com a cota folgada: se ela acabar entre o script e o fim da montagem, o
  aviso de pronto não sai). Rodar depois do deploy, para elas caírem na página nova. No máximo 4 montagens por rodada
  (`--max-montagens`; as outras saem como `montar_depois`, rodar de novo ~15 min depois): a fila baixa faz 2 por
  vez, e montagem esperando mais de 20 min a manutenção acha que travou. A montagem conta os 20 min a partir de
  quando começa de fato (`fazer_video` atualiza `atualizado_em`). Se a montagem da recuperação falhar (inclusive
  "parou duas vezes"), ela recebe o mesmo e-mail (`video_erro` = `recuperacao` / `retomado-recuperacao` marca a
  origem). Com o vídeo sendo feito, a página que ela tinha aberta recebe 409 e passa a mostrar "fazendo".

Onde ela para, por dia de pagamento:
```sql
SELECT DATE(p.data_pagamento) dia, COUNT(*) compras,
       SUM(m.compra_aberta_em IS NOT NULL) abriu, SUM(m.video_escolheu_em IS NOT NULL) escolheu,
       SUM(m.video_status IS NOT NULL) comecou, SUM(m.video_status = 'pronto') pronto,
       SUM(m.video_erro_navegador IS NOT NULL) erro_no_celular
  FROM pedidos p JOIN musica_pedidos mp ON mp.pedido_id = p.id JOIN musicas m ON m.id = mp.musica_id
 WHERE p.estado_id = 1000 AND p.data_pagamento >= '2026-12-12'
   AND EXISTS (SELECT 1 FROM pedido_itens i WHERE i.pedido_id = p.id AND i.recurso = 'videoclipe')
 GROUP BY dia ORDER BY dia;
```

## Idiomas (desde 18/11/2026; Fase 1 = o site do México)

Cada idioma = idioma + país (`pt-BR`, `es-MX`; depois `es-US`, `en-US`), registrado em `app/musica/idiomas.py`:

| | Brasil | México |
|---|---|---|
| Endereço | `/musica/...` | `/mx/cancion/...` (`/crear`, `/terminos`, `/privacidad`; o resto igual) |
| Conteúdo | `conteudo/pt-BR/` | `conteudo/es-MX/` |
| Produto | `produtos.idioma = 'pt-BR'` (padrão) | um produto próprio com `idioma = 'es-MX'` |
| Celular do quiz | `55` + DDD + 9 + 8 | `52` + 10 (aceita `+52` e `52 1`) |
| Lembretes | e-mail a qualquer hora; SMS (o 2º, 8h–22h de Brasília) | só e-mail, a qualquer hora, sem a etapa checkout (`'vende': True` desde a Hotmart, 26/11/2026) |
| Analytics Web | `musica-v2` | `musica-mx` (mesmas etapas) |
| Checkout | o nosso (`/pay`, PIX/cartão) | Hotmart: `/mx/cancion/comprar/<token>/<oferta>` → pay.hotmart.com com o `xcod`; obrigado em `/mx/cancion/gracias` (docs/HOTMART.md) |
| WhatsApp (avisos, presente) | `MUSICA_WHATSAPP_ATIVO` | desligado (`'whatsapp': False`) até os templates em es_MX |
| Presente agendado | horário de Brasília | o do navegador (vai com o fuso; o banco guarda em Brasília e a tela converte) |

- **A música grava o idioma** (`musicas.idioma`, migration 107) e tudo depois sai dele, não da URL: letra (instruções
  e o texto em volta do JSON), som (`estilos.json` e vozes), prévia, links dos e-mails (`links.py`), lembretes e erros.
  Uma música do México aberta por `/musica/p/<token>` continua em espanhol.
- **O mesmo blueprint** é registrado uma vez por idioma (`musica/__init__.py`); `rotas._rota()` monta os links no
  blueprint do idioma, `t()` (templates) e `T` (JavaScript) trazem as frases do `textos.json`. As mensagens de erro
  dos casos de uso ficam em português no código; a tradução fica em `textos.json` → `recusas`.
- **Seletor de país** no rodapé da landing: só aparece um idioma que tem produto à venda.
- **Encaixe da Hotmart:** `rotas._planos_e_oferta_da_previa` (os 3 links: só a música, música + videoclipe cheio,
  música + videoclipe com desconto = o popup "última chance").
- **Idioma novo:** pasta em `conteudo/<idioma>/` (o teste `test_idiomas` confere que tem todas as frases do Brasil e
  que quiz, estilos e landing combinam), `templates/musica/legal/<idioma>.html`, uma linha em `IDIOMAS`, as etapas
  da página da Analytics em `admin/views.py` e o produto no banco.
- **Amostras:** `gerar_amostras --idioma es-MX --estilos mariachi,banda` grava em `storage/musica/amostras/es-MX/`; a
  escolhida vai para `app/musica/static/estilos/es-MX/<estilo>.mp3`.
- **Exemplos da landing** ("Para cada momento importante"): `docker compose run --rm app python -m
  musica.ferramentas.gerar_exemplos --idioma es-MX [--so slug]` faz quiz fictício → letra → música com o fluxo de
  verdade e grava em `storage/musica/exemplos/<idioma>/` (trecho de 40 s, `exemplos.json` com as letras). O México
  tem 8 (18/11/2026, 2ª versão de cada, conferidos por transcrição: espanhol, volume e letra), em
  `static/exemplos/es-MX/` e `textos.json` → `landing.exemplos`. Lista vazia = o carrossel some.
- **Pós-compra (Fase 2, passo 1, 18/11/2026):** área da compra, página do presente, cartão QR, videoclipe (cartões
  e legenda: `textos.json` → `video` e o Whisper no idioma, `'whisper'` em `idiomas.py`) e os e-mails (presente,
  avisos, música refeita) no idioma da música. O e-mail de entrega de fora do Brasil é o `integracao.email_de_entrega`
  (o `fluxos/entrega_pedido_email.py` só desvia para ele; o do Brasil não muda). Links da compra com o prefixo do
  idioma (`links.compra`).

**Para pôr o México no ar:** migration 107 → produto novo da Música com `UPDATE produtos SET idioma = 'es-MX'`
(o admin ainda não tem o campo), planos e entregáveis como no Brasil, `nfe_automatica = 0`, marca em espanhol
(`email_nome_remetente`, ex.: "Canción de Regalo") e um e-mail remetente → revisão dos textos, das letras e das
amostras por um mexicano → termos e aviso de privacidade revisados por advogado → checkout da Hotmart → só então
`disponivel_web = 1`.

**Fase 2, passo 2 (depois):** templates de WhatsApp em es_MX (aprovação na Meta) e ligar `'whatsapp'` no México.
`regras.para_quem_com_relacao` ({{2}} do `musica_pronta`) ainda monta "sua mãe Helena" em português.

## Rodar no dev

```bash
docker compose exec -T db sh -c 'mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE"' < migrations/089_musica.sql
# .env: MUSICA_GERADOR=simulado, MUSICA_LETRA_SIMULADA=1 (sem gastar crédito); o produto vem do banco
docker compose up -d --build app worker-urgente worker-normal worker-baixa beat && make reload-nginx
```

Abra `http://localhost/musica/`. No dev, os e-mails da Música (presente, avisos, lembretes) só vão para o log —
menos para os endereços de `MUSICA_EMAIL_DEV_PERMITIDOS` (vírgula; `leo@gmail.com` libera também `leo+x@gmail.com`),
que recebem de verdade; a cópia para endereço fora da lista é retirada. O link do presente sai com o domínio onde a
música foi criada (`http://localhost` no dev). Para pagar um pedido de teste no dev (o cartão não roda sem o SOP de
sandbox): gere o PIX pelo checkout e confirme no container com `database.confirmar_pagamento_web` + `import
celery_app` e `tasks.enviar_email_entrega.delay(pedido_id)`. **Atenção:** o e-mail de
entrega do sistema (`entrega_pedido_email.py`) envia de verdade no dev — teste a confirmação de pagamento com um
e-mail seu. Testes: `pytest tests/musica`.

## Checklist para colocar no ar

1. Migrations **089** (estrutura) e **090** (cadastro do produto: 2 planos, 4 itens, empresa LBE, fora da NF-e,
   **disponível no site desligado**), depois `docker compose up -d --build app worker-urgente worker-normal
   worker-baixa beat` + `make reload-nginx`.
2. Admin → produto "Música de Presente": **chave PIX própria** de venda web (não a do produto 6), e-mail remetente
   (em "Enviar e-mail como" do `admin@`), e só então ligar "Disponível para venda no site".
3. `.env` de produção: `MUSICA_GERADOR=apiframe`, `APIFRAME_API_KEY` (a chave nova do Bruno), `TURNSTILE_SITE_KEY` e
   `TURNSTILE_SECRET` (Cloudflare, grátis; sem eles o app avisa no log), `MUSICA_URL_PUBLICA` opcional
   (`https://<domínio>`: a Apiframe avisa quando termina; sem ela, consulta a cada 10 s).
4. A Música abre em `/musica/` de **qualquer** domínio nosso. Para anunciar: planilha do Ads do produto por domínio.
5. **WhatsApp:** migration **091**; conferir (leitura) se a WABA `1060756910314417` está inscrita no app "WPP Luiz"
   (`GET /{waba}/subscribed_apps`) — se não, inscrever uma vez (`POST`), senão botões e avisos de entrega não chegam;
   `.env`: `MUSICA_WHATSAPP_ATIVO=1`. Teste real com números próprios: compra (`musica_pronta`), presente para outro
   número seu (`presente_surpresa` → `entrega_feita`; tocar o botão → link).
6. Uma compra real de ponta a ponta antes dos anúncios.

## Pendências (Leo e Bruno)

- **Estilos (26/10/2026):** a família sertaneja virou um "Sertanejo" só (romântico + universitário + arrocha; o Modão
  saiu) e o Piseiro entrou no Forró (`quiz.ESTILOS_ANTIGOS` troca os valores antigos na criação e na leitura). Os
  textos do gerador de sertanejo, forró, pagode, MPB, balada, funk, rap e bossa tiveram revisão leve (gospel e rock
  ficaram como revisados com o Bruno). **Falta:** gerar e ouvir as amostras novas de pelo menos Sertanejo e Forró
  (`musica.ferramentas.gerar_amostras --estilos sertanejo,forro`, ~11 créditos cada) e a revisão detalhada com o Bruno.

NF-e (conversa à parte); Suno direto (existe API oficial?) e direitos de uso comercial; revisão dos termos e da
privacidade por advogado; preços; WhatsApp (número + modelos aprovados na Meta → `MUSICA_WHATSAPP_ATIVO=1` e
implementar o envio em `adaptadores/notificador.py`); jingle para empresas (etapa 4 do plano do Bruno).
