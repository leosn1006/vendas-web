# Confirmação do Pix no site (desde dez/2026)

Por quê: em dezembro de 2026, 7 contestações (MED) de Pix na Música, todas de clientes que pagaram e ficaram sem
confirmação por um tempo. Três delas caíram na pane da API do BB em 20/12 (403 das 06h15 às 08h20). Nesse tempo
receberam o lembrete "falta só o pagamento". Erro do BB e "ainda não pagou" voltavam iguais (`None`), então o
sistema não sabia que o BB tinha caído.

## Quem confirma o Pix de um pedido 1002

| Caminho | Quando | Código |
|---|---|---|
| Tela do Pix (checkout e checkout-2) | a cada 8 s por **8 min**, com contagem "Conferindo o seu pagamento"; confere na hora ao voltar para a aba (`visibilitychange`) | `/api/v1/pix/status/<txid>` → `web.checkout.verificar_pagamento` |
| Página da música (só Música) | depois dos 8 min a tela leva para `/musica/compra/<guid>?de=pix`; confere a cada 20 s na 1ª meia hora, depois a cada 60 s, até 2 h | `/musica/compra/<guid>/status` → o mesmo `verificar_pagamento` |
| Reserva rápida | a cada 2 min, Pix gerados nos últimos 30 min | `tasks.reconciliar_pix_pendentes_web(minutos=30)` |
| Reserva completa | a cada 15 min, pendentes das últimas 24 h | `tasks.reconciliar_pix_pendentes_web()` |
| Varredura do dia | de hora em hora | `executar_pix_bb` |

`confirmar_pagamento_web` é compare-and-swap: se dois caminhos confirmam juntos, sai um e-mail de entrega só.

**Retomada (`?pedido=`, `/api/v1/pix/pedido/<id>`):** no QR estático o txid é o próprio `pedido_id` (devolvido para o
pedido 1002 com QR). Assim o "Voltar para o QR Code", o "Abrir o pagamento" e o lembrete do checkout reabrem o
**mesmo** QR. Antes eles caíam no formulário. A API só devolve o `guid` de pedido **pago**: o id é sequencial e o guid
abre a página da música em espera. Quem gerou o Pix recebe o guid no `gerar_pix`, e o checkout e a página de espera
guardam no localStorage (`guidPedido:<id>`). Na retomada, a tela do QR mostra logo **"✏️ Mudar a compra ou os meus dados"**: a cliente que voltou ao
`/pay` (o cookie redireciona para `?pedido=`) para trocar o bump, pagar com cartão ou corrigir o e-mail não fica presa
no QR antigo. Gerar de novo cria outro pedido, como sempre foi: `get_pedido_nao_finalizado` não reaproveita 1002.

## Saúde do BB (`app/bb_saude.py`, Redis, por conta `lsn-livros` / `lbe-livros`)

Toda consulta de Pix ao BB (`bb_pix._consultar`, e o token em `_get_token`) registra o resultado:
- **falha** (timeout/conexão, 401, 403, 429, 5xx): `bb_pix:erro_desde:<conta>` é gravado só se ainda não existe (a
  1ª falha); `bb_pix:ultimo_erro_em:<conta>` é sempre regravado;
- **sucesso** (o BB respondeu, achando o Pix ou 404): **apaga** `erro_desde`. Ele só volta na próxima falha;
- **reserva completa** que termina sem falha da conta (nem dela, nem de outro caminho durante a rodada) grava
  `bb_pix:rodada_ok_em:<conta>`. Sem pendentes, também conta.

O que isso liga:
- **Banco lento** (`bb_lento`: falha sem nenhum sucesso há mais de 1 min). A tela do Pix e a página da música mostram
  o aviso âmbar: "o banco está demorando… se você já fez o Pix, não precisa pagar de novo".
- **Não martelar o BB** (proteção dos workers: numa pane, cada pergunta fica até 15 s pendurada e o site inteiro, com
  o webhook do WhatsApp, fica lento). Depois de uma falha, 1 min sem a tela perguntar ao BB (`esperar_para_consultar`;
  ela só lê o nosso banco, que a reserva vai preenchendo). E cada pedido pergunta no máximo a cada 20 s
  (`reservar_consulta`), mesmo com várias abas abertas. Com o BB em falha, passada a pausa, só **uma** tela por conta
  testa o BB a cada 30 s (`pode_sondar`). As outras leem o banco, para que o fim da pausa não solte todas juntas. A reserva rápida respeita a espera e para na 1ª falha. A
  completa não pula: é ela que prova que o BB voltou.
- **Cobrança segurada** (`pode_avisar_cobranca`): os lembretes de pagamento só saem se a conta nunca falhou (24 h) ou
  se, depois da última falha, o BB já respondeu (`erro_desde` apagado) **e** uma reserva completa rodou sem erro. Aí
  quem pagou durante a pane já foi confirmado. Uma reserva sem nada para perguntar não prova que o BB voltou. Quem
  apaga a marca, nesse caso, é a varredura de hora em hora.
  Hoje vale para o lembrete do checkout da Música (e-mail e SMS, `docs/MUSICA.md`). A cobrança do WhatsApp é a
  Fase 2.
- **Redis fora:** tudo volta ao comportamento de antes (pergunta sempre, sem aviso, lembretes normais, reserva sem
  lock). Nunca deixamos de confirmar nem de cobrar por causa do Redis.

Para ver o estado na produção:
`docker compose exec -T redis redis-cli --scan --pattern 'bb_pix:*'`

## E-mail digitado errado (`web/email_validacao.py` + `static/js/email-validacao.js`)

Além de formato e domínio, o validador marca dois casos como suspeitos (`confirmar` + `sugestao_email`). Eles **não
bloqueiam**:
1. provedor antes do @: `fulanaoutlook.com@gmail.com` → `fulana@outlook.com` (a cliente do MED de 20/12);
2. a 1 letra de um dos grandes (`GRANDES`): `gemail.com`, `gmai.com`, `hotmial.com`…

Na hora de avançar ou pagar, `EmailValidacao.confirmarSeSuspeito` mostra "Confira o seu e-mail… Você quis dizer X?"
com **[Usar este e-mail]** e **[Está certo, continuar]**. O valor confirmado não pergunta de novo (localStorage). A
caixa está no checkout, checkout-2, quiz e área da compra da Música (e-mail do presente) e na Estante.
`tests/web/test_email_validacao_js.py` confere que Python e JS dão o mesmo resultado (roda o JS no node).
