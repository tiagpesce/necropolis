# Monitor de CCT no Mediador (MTE)

Vigia diariamente o sistema Mediador do Ministério do Trabalho e Emprego em
busca do registro da próxima Convenção/Acordo Coletivo do **Sindicato do
Comércio Atacadista e Distribuidor** (CNPJ `06.037.567/0001-19`), e avisa por
push (celular) e e-mail assim que ela aparecer.

## Por quê

Quando uma nova CCT/ACT é registrada, existe um prazo (10 dias corridos, a
contar do registro) pra protocolar renúncia da contribuição sindical
patronal. A empresa/contabilidade não avisa a tempo de forma confiável, e não
há como pedir esse acesso formalmente sem depender de terceiros. Este script
substitui esse aviso por monitoramento direto da fonte pública.

## Como funciona (mecanismo real, validado manualmente)

O Mediador tem duas rotas de busca na mesma tela ("Consultar Instrumentos
Coletivos Registrados"):

1. **Busca por CNPJ/Razão Social** ("Consulta Básica" padrão) — exige
   reCAPTCHA de verdade. **Não é automatizável.**
2. **Busca por Número de Registro/Processo/Solicitação** — via
   `POST /sistemas/mediador/ConsultarInstColetivo/getConsultaBasica`,
   **sem CAPTCHA nenhum**. É a base deste script.

Resposta dessa segunda rota:
- **Existe**: HTTP 200, corpo contém `window.open(...ResumoVisualizar?nrSolicitacao=...)`
- **Não existe**: HTTP 500, corpo JSON `{"message": "Nenhum registro encontrado."}`

### Por que uma faixa de números, não um número fixo

O número de registro segue o padrão `UF+sequencial/ano` (ex.: `SC002001/2026`).
Testamos a hipótese de que `002001` seria fixo pro nosso sindicato — **é
falsa**: `SC002001/2025` e `SC002001/2026` são entidades completamente
diferentes entre si (contador sequencial do estado inteiro, reiniciado todo
ano, coincidência de número). O que se confirmou é outra coisa: o histórico
de datas de registro do número `002001` em cada ano variou de **30/07 a
22/10** (2020–2026) — perto o bastante pra apostar que o contador de SC passa
pela faixa ~2000 todo ano, mas espalhado demais pra travar numa janela de
mês. Por isso o script:

- Varre uma **faixa** de números (`SC001751` a `SC002251/2027`, configurável)
- Roda **todo dia, o ano inteiro**, sem filtro de temporada — "martelo burro"
  de propósito, pra nunca falhar por suposição errada de quando a janela
  "deveria" abrir
- Pra cada número que existir na faixa, busca o resumo e confere se
  **qualquer um** dos CNPJs configurados (separados por vírgula em
  `CCT_CNPJ_ALVO`) aparece no texto — não dá pra saber de antemão qual dos
  CNPJs ligados ao sindicato vai ser citado no registro, então é OR entre
  eles, não um fixo

### Deduplicação (não repetir o alerta todo dia)

O scan roda diariamente e re-varreria a mesma faixa pra sempre — sem
controle, o mesmo registro achado seria realertado todo dia depois de
encontrado. Pra evitar isso, ao achar o match o script cria uma issue
`[alerta-enviado] CCT {ano}` (label `alerta-enviado`) neste repositório.
Toda execução futura checa essa issue **antes** de varrer; se ela existir
(aberta ou fechada), o scan é pulado — já foi avisado. Essa issue é só um
carimbo de estado, não precisa fazer nada com ela.

## Arquivos

- `check_cct.py` — o script. Roda com `python check_cct.py`, tudo configurado
  por variável de ambiente (ver seção Configuração).
- `.github/workflows/check-cct.yml` — o agendamento (GitHub Actions).

## Agendamento

Cron `0 12 * * *` (12:00 UTC = 09:00 horário de Brasília), todo dia, ano
inteiro. Roda sozinho — não depende de nenhuma máquina ligada.

## Configuração (GitHub Actions Secrets)

Em `Settings > Secrets and variables > Actions` deste repositório:

| Secret | Valor |
|---|---|
| `NTFY_TOPIC` | nome do tópico ntfy.sh que você assinou no app (celular) |
| `SMTP_HOST` | `smtp.gmail.com` |
| `SMTP_PORT` | `587` |
| `SMTP_USER` | e-mail Gmail que envia o alerta |
| `SMTP_PASSWORD` | senha de app (16 caracteres, gerada em `myaccount.google.com/apppasswords`, exige verificação em 2 etapas ativa) |
| `ALERT_EMAIL_TO` | `marketing@strokmatic.com` |

## Como mais gente pode receber o alerta

**Push (ntfy)**: já é auto-serviço. Basta compartilhar o nome do tópico
(`cct-sindicato-atacadistas-99fgtp4`) — quem instalar o app ntfy e assinar
esse tópico recebe, sem precisar de conta nem acesso a este repositório.

**E-mail**: opt-in via **GitHub Issue**, sem site externo nem Google Forms:

1. Abre uma issue neste repositório usando o template
   ["Inscrever no alerta de CCT"](../../issues/new?template=inscricao-alerta.yml)
2. Preenche o e-mail e envia
3. Pronto — na próxima execução do monitor (todo dia, 09h), esse e-mail já
   entra na lista de destinatários automaticamente

O script lê todas as issues abertas com a label `alerta-cct` antes de cada
alerta e extrai os e-mails do corpo. Não precisa editar secret nem pedir pra
mim. Exige apenas ter uma conta GitHub (gratuita) pra abrir a issue.

## Rodar um teste manual

O teste dispara um alerta **falso** (dados inventados) pelos mesmos canais
(ntfy + e-mail), sem consultar o Mediador de verdade — serve só pra confirmar
que o pipeline (secrets, envio) está funcionando.

**Pela interface do GitHub** (mais simples, não precisa de nada instalado):

1. Vai na aba **Actions** deste repositório
2. Clica no workflow **"Monitor CCT Mediador"** na lista à esquerda
3. Clica no botão **"Run workflow"** (canto direito)
4. Em `test_mode`, escolhe **`true`**
5. Clica **"Run workflow"** de novo pra confirmar
6. Acompanha o andamento na lista de execuções — quando terminar (~10s),
   deve chegar o push no celular e o e-mail

**Pela linha de comando** (se tiver o `gh` instalado e autenticado):

```bash
gh workflow run check-cct.yml -f test_mode=true

# acompanhar a execução mais recente:
gh run watch --exit-status
```

## Rodar localmente (sem GitHub Actions)

```bash
pip install --upgrade pip  # so precisa da biblioteca padrao do Python, nada externo
CCT_TEST_MODE=1 \
NTFY_TOPIC=seu-topico \
SMTP_HOST=smtp.gmail.com SMTP_PORT=587 SMTP_USER=voce@gmail.com SMTP_PASSWORD="xxxx xxxx xxxx xxxx" \
ALERT_EMAIL_TO=marketing@strokmatic.com \
python check_cct.py
```

Pra rodar o scan real fora do modo teste, só omite `CCT_TEST_MODE` (ou
define como `0`/`false`).

## Variáveis de configuração do scan

| Variável | Default | O que é |
|---|---|---|
| `CCT_UF` | `SC` | unidade da federação |
| `CCT_ANO` | `2027` | ano alvo da busca |
| `CCT_BASE` | `2001` | centro da faixa de números escaneada |
| `CCT_RANGE` | `250` | quantos números pra cada lado de `CCT_BASE` (faixa total = `2*RANGE+1`) |
| `CCT_CNPJ_ALVO` | `06.037.567/0001-19,84.714.237/0001-24` | CNPJ(s) do sindicato que disparam o alerta (separados por vírgula, é OR — qualquer um que aparecer no resumo dispara) |
| `CCT_TEST_MODE` | (vazio) | `1`/`true`/`yes` ativa o modo teste |

## Limitações conhecidas

- A busca por CNPJ (que listaria todos os instrumentos de uma vez, sem
  precisar adivinhar número) está bloqueada por reCAPTCHA real — sem
  contorno. Por isso a estratégia é escanear uma faixa, não perguntar
  diretamente.
- O scan diário gera ~500 requisições/dia ao Mediador (faixa de 501
  números). É tráfego real, embora modesto pra um serviço público; não é
  ataque, mas vale saber que existe.
- Se o Mediador mudar a URL/formato de resposta desse endpoint, o script
  para de funcionar silenciosamente (só aparece como run vermelha na aba
  Actions) — vale checar a aba de vez em quando.
