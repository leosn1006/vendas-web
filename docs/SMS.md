# SMS (Comtele) e link curto

SMS do sistema, genérico para qualquer produto (desde 14/11/2026). Primeiro uso: **lembretes da Música** para quem
ouviu a prévia e não pagou. Motivo: e-mail pouca gente olha, e follow-up agressivo pelo WhatsApp arrisca a BM.

## Como funciona

- **Fornecedor:** Comtele, API nova (`POST https://api.comtele.com.br/messages/sms/send`, header `x-api-key`).
  Cliente em `app/sms/comtele.py`.
- **Quem usa monta o texto**, e `sms.servico.enviar(...)` faz o resto:
  1. normaliza o número (por enquanto só celular brasileiro);
  2. cria o **link curto**;
  3. grava em `sms_envios` **antes** de enviar;
  4. agenda a tarefa `sms.enviar` (fila normal).
- **Novas tentativas só quando é certo que a Comtele não aceitou:** sem conexão, HTTP 429 ou 503, em 1, 2 e 4 min.
  - Sem resposta (timeout de leitura) ou HTTP 500/502/504 podem ser SMS já aceito. Esses viram `falhou` com
    "pode ter saído", em vez de repetir um SMS cobrado. O relatório de entrega corrige para `entregue` se vier.
  - Envio parado em `enviando` há mais de 1 h (worker caiu no meio) vira `falhou` pelo `sms.manutencao` (a cada
    30 min), também sem reenviar.
- Não sai: número que não é celular, link sem domínio, ou o mesmo celular recebeu SMS há menos de `minimo_minutos`
  (a Música usa 2 h, o mesmo intervalo dos e-mails). Esse limite é **por celular**: duas músicas com e-mails
  diferentes não somam SMS no mesmo número.
- **Texto sem acento e com no máximo 160 caracteres** (`sms/texto.py`). Um acento muda a codificação: o limite cai
  para 70 e o SMS passa a custar 2 ou 3 vezes. Texto que não cabe **não sai** (fica `falhou`); nunca mandamos 2 partes.
- **Não lemos respostas** e o texto não tem "SAIR". Na Música, quem toca em "não quero mais lembretes" no e-mail
  também para o SMS (o SMS sai junto com o e-mail). Bloqueio pontual: no painel da Comtele (número bloqueado não é
  cobrado).
- **Dev:** com `AMBIENTE=desenvolvimento`, só os números de `SMS_DEV_PERMITIDOS` recebem de verdade. Os outros ficam
  `ignorado_dev`, com o texto no log e no admin.

## Status de `sms_envios`

| status | significado |
|---|---|
| `pendente` | na fila |
| `enviando` | tarefa em curso |
| `enviado` | a Comtele aceitou |
| `entregue` | a operadora confirmou |
| `falhou` | recusa da Comtele, da operadora ou texto longo; ver `erro` |
| `ignorado_dev` | dev, número fora da lista |

**Relatório de entrega:** `POST /sms/comtele/status/<SMS_WEBHOOK_SEGREDO>`, cadastrado no painel da Comtele como URL
de callback de status. O casamento é feito pelo nosso id (`custom`/`Sender`) ou, sem ele, pelo telefone (envio mais
recente das últimas 48 h). O formato que o painel novo manda ainda não foi visto: o payload cru vai para o log, para
ajustarmos `servico.registrar_entrega`. Pelo telefone, o aviso vai para o envio mais antigo ainda sem resposta. Se o painel novo não tiver callback, o plano B é consultar o relatório da
Comtele a cada 15 min.

## Link curto (`/m/<codigo>`, `app/links_curtos.py`)

- **Código:** 7 caracteres com maiúsculas, minúsculas e números, **sem 0 O 1 l I**. São 57 símbolos, cerca de
  1,9 trilhão de códigos.
  - Maiúscula ≠ minúscula (`codigo` em `utf8mb4_bin`).
  - O código nunca forma `aws`, `dump`, `backup` nem `config`, que o nginx derruba (444) como robô.
- **No texto vai com `https://`**, por exemplo `https://lsnlivros.com.br/m/k7Hq2Rx`. Sem o protocolo, o teste de
  14/11 mostrou que o iPhone não fez o link clicável. Custa 8 caracteres, e os textos ainda cabem em 1 SMS.
- **Cada acesso fica em `links_curtos_acessos`** (código tentado, se existe, IP, navegador, robô).
  - Robôs (pré-visualização do WhatsApp/iMessage, verificadores de e-mail, curl) não contam como clique.
  - **O Google abre todo link de SMS** (app Mensagens do Android: pré-visualização e checagem de golpe), com um Chrome
    de servidor Linux (`X11; Linux x86_64`, das redes do Google: vistas 66.249, 66.102, 192.178, 74.125, 64.233), de segundos a horas depois
    da entrega. Até dez/2026 contava como clique: 3401 de 5870 SMS "clicados" (58%), 279 por gente (4,8%). Desde a
    migration 116 é robô, e o histórico guardado foi recontado.
  - A regra é UA de servidor Linux **e** rede do Google (`links_curtos.REDES_GOOGLE`): tablet Android e o "site para
    computador" do Chrome mandam o mesmo UA, mas da rede da operadora, e continuam contando como gente. A lista de
    redes é parcial (as vistas + outras conhecidas do Google); a conferência abaixo mostra se aparecer outra.
  - Não há alarme (decisão de dez/2026): a conferência é manual, de tempos em tempos, com a consulta abaixo. Sinais
    de robô novo: taxa de clique do SMS muito acima de ~5%, ou um mesmo navegador + rede com boa parte dos cliques.

    ```sql
    -- Últimos 7 dias: taxa de clique por canal e os navegadores/redes que mais "clicam" (só leitura)
    SELECT LEFT(marca, LOCATE('-', marca) - 1) AS canal, COUNT(*) AS enviados,
           SUM(cliques_humanos > 0) AS clicados, ROUND(100 * SUM(cliques_humanos > 0) / COUNT(*), 1) AS pct
    FROM links_curtos WHERE marca IS NOT NULL AND criado_em >= NOW() - INTERVAL 7 DAY GROUP BY 1;
    SELECT LEFT(a.user_agent, 90) AS navegador, SUBSTRING_INDEX(a.ip, '.', 2) AS rede, COUNT(*) AS cliques
    FROM links_curtos_acessos a JOIN links_curtos l ON l.id = a.link_id
    WHERE a.robo = 0 AND l.marca IS NOT NULL AND a.criado_em >= NOW() - INTERVAL 7 DAY
    GROUP BY 1, 2 ORDER BY cliques DESC LIMIT 15;
    ```
  - Código inexistente ou expirado leva à página inicial do domínio.
  - Os acessos são apagados em 90 dias (`sms.limpeza`, 04h23), porque IP é dado pessoal.
- **Sem bloqueio por IP:** as operadoras põem milhares de clientes no mesmo IP (CGNAT). O admin mostra os códigos
  inexistentes por dia e os IPs que mais erram. Se aparecer um pico, a verificação do Turnstile é o próximo passo.
- **Serve qualquer canal:** `links_curtos.criar(url, origem, ref_tipo, ref_id, expira_em, marca)`.
  - `marca` diz o que o link mede (desde dez/2026, migration 115). Nos lembretes da Música, é `canal-etapa-n`.
  - O clique de pessoa grava também `ultimo_clique_em`.
  - Acesso nos primeiros 10 s depois de o link nascer conta como robô (`CLIQUE_MINIMO_SEGUNDOS`): é verificador de
    e-mail ou antivírus.
  - `links_curtos.apagar(id)` remove um link sem clique cuja mensagem não saiu.
  - Uso: o quadro "De onde veio a compra" da Analytics Web (`docs/MUSICA.md`).

## Música

- SMS **junto com os lembretes** de `config.LEMBRETES_SMS`: o 1º da prévia e o 1º e o 2º do checkout, 3 por visita.
  A etapa `letra` não recebe. O 2º da prévia saiu em 08/12/2026: de 20/11 a 06/12 trouxe R$ 0,10 de venda por R$ 1
  de SMS e, em 06–07/12, já nos tempos novos, teve 279 envios, 3 cliques e nenhuma venda (o e-mail dele continua).
  O SMS do 1º lembrete sai a qualquer hora; o do 2º, só das 8h às 22h. Fora disso, fica guardado até a janela abrir,
  se ela ainda não pagou (desde 06/12/2026; `docs/MUSICA.md` "Lembretes").
- O número é o WhatsApp do quiz ou do checkout (`regras.celular_br`). O quiz avisa: "Vamos te avisar por SMS quando
  sua música estiver pronta."
- Textos em `musica/mensagens.lembrete_sms`, **um para cada lembrete**. A marca vem primeiro, porque o remetente
  é um número curto compartilhado com outras empresas (o 70101, no teste de 14/11), e o link fica sozinho no fim:

  | Lembrete | Texto |
  |---|---|
  | 1º (15 min) | `Cancao de Presente: {nome}, a musica do Cesar ficou pronta e esta guardada pra voce. Ouca de novo e finalize: {link}` |
  | 2º (3 h; só no checkout desde 08/12/2026) | `Cancao de Presente: {nome}, a musica do Cesar continua guardada. Falta so finalizar pra emocionar quem voce ama: {link}` |
  | 3º (24 h, sem uso desde 06/12/2026) | `Cancao de Presente: {nome}, ainda da tempo! A musica do Cesar esta esperando por voce. Finalize aqui: {link}` |

  - "da/do/de" conforme o quiz; "a sua musica" (e "pra ouvir inteira" no 2º) quando é para a própria pessoa.
  - Sem urgência falsa: a música fica guardada 90 dias.
  - Se não couber em 160, encurta nesta ordem: o nome de quem recebe vira só o primeiro, sai o nome de quem fez, sai
    a marca e, por último, corta o nome de quem recebe.
- O link leva ao mesmo destino do e-mail (prévia ou checkout com o PIX ainda válido).

## Acompanhamento

**Admin → 💬 SMS enviados** (só administradores):
- enviados, entregues, clicaram, pagaram depois (músicas liberadas depois do SMS) e custo estimado
  (`partes × SMS_CUSTO_UNITARIO`);
- a conversão da Música **com celular × sem celular**;
- a lista de envios;
- os acessos ao link curto.

## Configuração (`.env`, nos serviços app e worker-* do `docker-compose.yml`)

| variável | uso |
|---|---|
| `CONTELE_SMS_API` | chave da API nova da Comtele (Configurações → Chaves de API) |
| `SMS_ATIVO` | `1` liga, `0` desliga tudo |
| `SMS_COMTELE_ROTA` | id da rota da Comtele (padrão 17, o do exemplo deles; conferir no painel) |
| `SMS_WEBHOOK_SEGREDO` | segredo no caminho do webhook de entrega |
| `SMS_DEV_PERMITIDOS` | dev: números que recebem de verdade (com 55, separados por vírgula) |
| `SMS_CUSTO_UNITARIO` | custo por parte para o admin (padrão 0,09: tarifa da Comtele desde nov/2026; resposta recebida custa 0,12) |

## Colocar no ar

1. Migration `106_sms_links_curtos.sql`.
2. `.env` de produção: `CONTELE_SMS_API`, `SMS_WEBHOOK_SEGREDO` (gerar um novo) e conferir `SMS_COMTELE_ROTA`.
3. `docker compose up -d --build app worker-urgente worker-normal worker-baixa beat` e `make reload-nginx`.
4. Painel da Comtele: URL de callback de status =
   `https://<domínio>/sms/comtele/status/<SMS_WEBHOOK_SEGREDO>`.
5. Créditos na Comtele.
