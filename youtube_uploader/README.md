# Upload automático dos Shorts para o YouTube

Uploader local usando a **YouTube Data API v3** oficial e gratuita.

- Envia os MP4 da pasta `../final/` (ou os selecionados com `--only`).
- Usa OAuth com o escopo mínimo `youtube.upload`.
- Por padrão envia como **não listado** (`unlisted`), com a descrição padrão definida em `shorts_metadata.json`.
- Suporta agendamento automático via `publish_at` (ISO 8601 com timezone).
- Registra os envios em `upload_state.json` e evita reenviar o mesmo arquivo (mesmo SHA-256).
- Não publica nada sozinho: você decide quando usar `--upload`, `--privacy public` ou `publish_at`.

> Limite da API: **100 uploads por dia por projeto** (bucket próprio de `videos.insert`, 1 unidade por chamada), com reset à meia-noite do Pacífico.

---

## Qual conta será usada para postar?

Na API do YouTube **não existe um campo “enviar como”**. O vídeo é publicado no canal da conta Google que autoriza o OAuth (a conta escolhida na tela de consentimento). Portanto, a conta usada no `--auth` precisa:

1. ter acesso ao canal que vai receber os Shorts (dono do canal ou gerente/editor de uma conta de marca); e
2. ser a mesma conta usada no Google Cloud Console e adicionada como usuário de teste do app OAuth.

---

## 1. Criar o acesso no Google Cloud (uma vez)

1. Acesse <https://console.cloud.google.com/> e crie um projeto.
2. Vá em **APIs e serviços → Biblioteca**, procure **YouTube Data API v3** e clique em **Ativar**.
3. Vá em **APIs e serviços → Tela de consentimento OAuth**:
   - Tipo de usuário: **Externo** (ou **Interno**, se sua conta for Google Workspace).
   - Preencha nome do app, e-mail de suporte e e-mail do desenvolvedor.
   - Em **Escopos**, adicione `https://www.googleapis.com/auth/youtube.upload`.
   - Em **Usuários de teste**, adicione o e-mail da conta que vai autorizar o upload.
   - Salve.
4. Vá em **APIs e serviços → Credenciais → Criar credenciais → ID do cliente OAuth**:
   - Tipo de aplicativo: **App para computador** (Desktop app).
   - Baixe o JSON e salve como `client_secret.json` **dentro desta pasta** (`youtube_uploader/`).

> O `client_secret.json` é um segredo local. Não compartilhe e não suba para Git. O `.gitignore` já ignora esse arquivo, o `token.json`, o `shorts_metadata.json` e os arquivos de estado.

---

## 2. Instalar o ambiente (uma vez)

```bash
cd youtube_uploader
bash setup.sh
```

O `setup.sh` cria a `.venv` local e instala `google-api-python-client`, `google-auth-oauthlib` e `google-auth-httplib2`.

Use sempre `.venv/bin/python upload_shorts.py ...` (funciona em bash, zsh e fish, sem precisar ativar a venv). Para ativar manualmente:
- bash/zsh: `source .venv/bin/activate`
- fish: `source .venv/bin/activate.fish`

Também é necessário ter `ffmpeg` e `ffprobe` no PATH para o processamento dos vídeos.

---

## 3. Configurar os metadados

Copie o exemplo e edite com os seus vídeos:

```bash
cp shorts_metadata.example.json shorts_metadata.json
```

Cada item de `videos` tem:

- `file`: nome do MP4 em `../final/`.
- `title`: até 100 caracteres.
- `description`: até 5.000 caracteres (opcional; se omitido, usa `defaults.description`).
- `tags`: lista de tags sem `#`.
- `publish_at`: `null` ou data/hora ISO 8601 com timezone.
- `privacy` (opcional): `private`, `unlisted` ou `public`.
- `category_id` (opcional): padrão `2` (Autos & Vehicles).

O `shorts_metadata.json` real fica fora do Git (dados dos seus vídeos). Use o exemplo apenas como estrutura.

---

## 4. Testar sem enviar nada

```bash
.venv/bin/python upload_shorts.py --dry-run
```

Isso valida os metadados, títulos, tags e arquivos, e mostra o plano. Nenhuma chamada de rede é feita.

Para ver o status atual:

```bash
.venv/bin/python upload_shorts.py --list
```

---

## 5. Autorizar o canal (uma vez; ou quando o token expirar)

```bash
.venv/bin/python upload_shorts.py --auth
```

- O navegador abre na página de login do Google.
- Entre com a conta do canal.
- Se aparecer “Google não verificou este app”, clique em **Avançado → Acessar app (não seguro)** (esperado em modo Testing).
- Autorize o escopo de upload.
- O token fica salvo em `token.json` com permissão `600`.

**Validade do token:** em modo **Testing**, o refresh token costuma expirar em ~7 dias. Quando expirar, rode `--auth` novamente. Para uso contínuo sem reautorizar, publique o app (Publishing status → In production) e conclua a verificação de escopo sensível do Google, ou use um app **Internal** em conta Workspace.

---

## 6. Enviar os Shorts

Tudo não listado (padrão atual):

```bash
.venv/bin/python upload_shorts.py --upload
```

Só alguns arquivos:

```bash
.venv/bin/python upload_shorts.py --upload --only 01 02
```

- O script mostra o progresso e imprime a URL `https://www.youtube.com/shorts/<id>`.
- `upload_state.json` guarda o ID, URL, privacidade, hash e data do envio.
- Se o arquivo não mudou, ele é pulado. Se mudou (novo hash), é reenviado. Use `--force` para forçar.
- Depois, abra o **YouTube Studio → Conteúdo** para revisar e publicar manualmente.

Publicar direto (pede confirmação):

```bash
.venv/bin/python upload_shorts.py --upload --privacy public --yes
```

---

## 7. Agendar publicação automática

Edite `shorts_metadata.json` e coloque um horário futuro com timezone em cada vídeo:

```json
"publish_at": "2027-01-10T18:00:00-03:00"
```

Regras:
- `publish_at` exige `privacy: "private"` (o YouTube torna público no horário).
- O horário precisa estar no futuro no momento do upload.
- Depois de enviado, o agendamento fica no YouTube; para mudar, use o Studio ou remova o vídeo e reenvie.

Ou agende pela linha de comando, para todos os selecionados:

```bash
.venv/bin/python upload_shorts.py --upload --only 01 --publish-at "2027-01-10T18:00:00-03:00"
```

O script pede confirmação porque o vídeo se tornará público automaticamente. Em automação não interativa, use `--yes`.

---

## 8. Agendamento em lote (`schedule_queue.py`)

`schedule_queue.py` lê os MP4 novos de `../final/`, ignora os já registrados em `upload_state.json` e agenda nos horários definidos em `schedule_config.json`.

Configuração atual (`schedule_config.json`):

```json
{
  "videos_dir": "../final",
  "times": ["07:00", "12:00", "19:00"],
  "timezone": "-03:00",
  "start_date": null,
  "delete_after_schedule": true,
  "move_to_dir": "../trabalho/enviados",
  "category_id": "2",
  "description": null,
  "title_suffix": " #Shorts"
}
```

Comandos:

```bash
.venv/bin/python schedule_queue.py --dry-run
.venv/bin/python schedule_queue.py --run --yes
```

O `schedule_state.json` guarda o último horário agendado para continuar no próximo dia.

---

## 9. Fila de links (`auto_process_queue.py`)

Para baixar, cortar e gerar Shorts automaticamente a partir de links:

1. Coloque os links em `pasta do youtube/fila/links.txt` (1 por linha).
2. Rode:

```bash
.venv/bin/python auto_process_queue.py --dry-run
.venv/bin/python auto_process_queue.py --run
```

O script usa `yt-dlp` e `ffmpeg`, salva os clipes em `../final/` e atualiza `auto_process_state.json`.

---

## Automação (opcional)

Exemplo de cron para rodar todo dia às 9h e enviar os arquivos novos:

```cron
0 9 * * * cd /caminho/para/youtube-shorts-automation/youtube_uploader && .venv/bin/python upload_shorts.py --upload >> upload.log 2>&1
```

Ou use o Docker Compose na raiz do projeto, que executa o agendador diário (`docker/run_daily.py`).

---

## Segurança e boas práticas

- Nunca compartilhe `client_secret.json`, `token.json` ou `shorts_metadata.json`.
- O escopo é só `youtube.upload`; o script não apaga, não altera nem lê o canal além do necessário.
- Upload público/agendado pede confirmação (`sim` ou `--yes`).
- **Direitos autorais:** só automatize o upload de conteúdo que você tem direito de publicar. Caso contrário, há risco de copyright claim/strike.
- Mantenha a revisão humana antes de tornar público.

---

## Problemas comuns

| Problema | Causa provável | Solução |
|---|---|---|
| `client_secret.json não encontrado` | JSON não está na pasta do uploader | Salve o arquivo com esse nome exato |
| `redirect_uri_mismatch` | Client OAuth criado como “Web application” | Crie um novo como **Desktop app** |
| `access_denied` / “Access blocked: … has not completed the Google verification process” | Conta não está em **Usuários de teste** do app OAuth | Adicione o e-mail exato em **Google Auth Platform → Público-alvo → Usuários de teste** |
| Token expirado/revogado | App em Testing (~7 dias) | Rode `.venv/bin/python upload_shorts.py --auth` novamente |
| `403 quotaExceeded` | Limite diário de uploads | Aguarde o reset (meia-noite do Pacífico) |
| `403` em geral | API não ativada ou projeto errado | Confira a YouTube Data API v3 no mesmo projeto do OAuth |
| Navegador não abre | Ambiente remoto/sem navegador | Rode em máquina local com navegador; ou use túnel/port forwarding |

---

## Arquivos criados

- `upload_shorts.py` — uploader OAuth + Data API.
- `auto_process_queue.py` — baixa links e gera Shorts.
- `schedule_queue.py` — agenda os MP4 prontos em lote.
- `schedule_config.json` — horários e configurações do agendador.
- `shorts_metadata.example.json` — modelo de metadados (copie para `shorts_metadata.json`).
- `requirements.txt` / `setup.sh` — ambiente Python local.
- `README.md` — este guia.
- `.gitignore` — protege segredos, estado local e mídia.
- `token.json`, `shorts_metadata.json`, `upload_state.json` e `schedule_state.json` — arquivos locais (fora do Git).
