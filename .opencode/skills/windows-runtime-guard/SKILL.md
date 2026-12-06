# Skill: Runtime Guard — Windows + Linux (Execução Nativa Obrigatória)

**Propósito:** blindar o app contra ambientes hostis de terminal (Windows + MobaXterm
foi o binômio responsável por semanas de dor no Thunderbolt — app morrendo sozinho,
janelas de CMD piscando, EBUSY no npx) **e** garantir compatibilidade nativa em
Windows **e** Linux. As regras abaixo são **invioláveis** e estão no AGENTS.md.

## 0. npx.cmd tem bug conhecido no Windows — use o start.bat

O `npx.cmd` no Windows fecha a PTY e mata o processo Node **à força**
(SIGKILL/TerminateProcess) ao final da tarefa do wrapper — nenhum handler do
Node roda e o terminal devolve o prompt imediatamente. Foram mais de 10
tentativas de conviver com isso (stdio, readline, setInterval, dummy server,
promise congelada): **a morte vem de fora do processo e é inevitável.**

Para execução estável no dia a dia, o usuário DEVE usar o `start.bat` gerado
pelo `install` em `<home>/start.bat`:

```bat
@echo off
title LeadMaster
cd /d "%~dp0"
node "%~dp0.runtime\cli.mjs" start %*
pause
```

(O `pause` final mantém a janela legível até uma tecla depois do Ctrl+C — o
launcher é **vivo/foreground**, ver §1.)

O launcher é copiado pelo `install` para `<home>/.runtime/cli.mjs` (caminho
estável — o cache do `_npx` troca de hash a cada versão) e o `.bat` o executa
**direto pelo node**, sem o npx no meio. **O npx deve ser usado APENAS para
`install` ou atualização de versão.**

## 1. Launcher (`scripts/cli.mjs`) — FOREGROUND ESTRITO, regra de ouro (0.1.59)

**O terminal DEVE ficar preso. O usuário DEVE encerrar com Ctrl+C. Qualquer
código que libere o prompt (remover a âncora, usar `unref`, stdio em arquivo no
`start`) É PROIBIDO.**

- **Spawn com `stdio: 'inherit'` (ESSENCIAL):** o terminal HERDA o stdio — os
  logs do uvicorn aparecem ao vivo e o console é compartilhado, então o Ctrl+C
  alcança Node E Python. `detached: true` (grupo de processos próprio) e
  `windowsHide: true` (nunca janela de console) permanecem.
  **PROIBIDOS no `start`:** `stdio: ['ignore', logFd, logFd]` (stdio em arquivo
  deixava o terminal mudo e o Ctrl+C não alcançava o Python), `stdio: 'pipe'`,
  `child.unref()` e `detached: false`.
  **`unref()` foi a regressão da 0.1.57:** esvaziou a sessão, o prompt voltou e
  o servidor seguiu no ar.
- **Âncora inquebrável (OBRIGATÓRIA):** logo após o spawn,
  `const keepAlive = setInterval(() => {}, 1000 * 60 * 60 * 24);` (24h, **sem**
  unref no timer) — é ELA que segura o terminal, não o child.
  **PROIBIDOS no código:** `readline`, `http.createServer` (dummy server),
  `await new Promise(...)`, `process.stdin.resume()`, `beforeExit` e funções
  inexistentes chamadas por engano (ex.: `pararTudo`, que gerava
  `ReferenceError` justamente na falha de health).
- **Ctrl+C encerra pai E filho (OBRIGATÓRIO):** `encerrarSessao` (SIGINT/SIGTERM/
  SIGBREAK) faz `clearInterval(keepAlive)`, mata a árvore do worker
  (`matarArvoreProcesso` — `taskkill /T /F` no Windows) e remove o lock.
  **Nenhum `process.exit(0)` no caminho de sucesso** — depois do "✅" o processo
  só morre pelo Ctrl+C do usuário. A morte do servidor NÃO encerra a sessão: o
  `child.on('exit')` apenas registra `servidorMorreu` para o `waitForHealth`
  abortar na hora — nunca chama `process.exit()`.
- **Sem loop de retry:** uma porta limpa, um spawn. Se o servidor não sobe, o
  launcher mostra o motivo e para.
- **Kill switch IMEDIATAMENTE antes do spawn:** além do `encerrarInstanciaAnterior`
  no início do `start`, o launcher roda `limparPortaAntesDoSpawn(home, porta)`
  antes de cada spawn — existe corrida entre escolher a porta livre e o bind, e
  é aí que o uvicorn morria com "address already in use". Zumbi do LeadMaster é
  confirmado por **três camadas independentes**: `/api/health` com payload
  próprio, **cmdline do processo** (`uvicorn main:app` + caminho do LeadMaster)
  ou o **lock file**. As duas últimas pegam o zumbi morto/travado, que o health
  sozinho deixava escapar. Processo de OUTRO projeto nunca é tocado.
- **O `kill`/`stop` é APENAS fallback** para processos zumbis (janela fechada à
  força). Ensinar o `kill` como forma principal de encerramento é **PROIBIDO** —
  o padrão ouro é o Ctrl+C, e é o que a mensagem final do `start` ensina.
- **Nunca fingir sucesso (obrigatório):**
  - **`child.on('error')`** no spawn — erro de subida do Python imprime
    "ERRO CRÍTICO AO INICIAR O PYTHON" com comando tentado, diretório e a dica
    do `doctor` + exit 1;
  - **`waitForHealth`** confere `/api/health` antes do "✅" — servidor que não
    sobe (ou que morreu na janela de startup) mostra o motivo + a saída visível
    no terminal e encerra com código;
  - **verificação do runtime antes do spawn** (`<runtime>/backend/main.py`) com a
    mensagem acionável *"Runtime corrompido. Rode o comando install novamente"*;
  - `process.on('uncaughtException')` loga **e encerra com código 1**.
- **Exit Trace** (`process.on('exit')`) registra stack e código em
  encerramentos inesperados; código 0 no `start` é o comportamento DESENHADO
  (Ctrl+C) e não é alarme.
- **start.bat** gerado pelo install roda o launcher DIRETO pelo node (sem npx
  no meio) e termina com **`pause`** (janela legível após o Ctrl+C) — nunca
  `exit`. **O start.bat é o único método de uso diário: o `npx` sempre fecha o
  terminal do usuário.**
- **Validado ao vivo (0.1.59):** `start` em home isolado → Node vivo após 45 s
  (terminal preso), uvicorn servindo `/api/health` com os logs impressos no
  terminal, e `taskkill /T /F` no PID do Node (o mesmo comando do handler)
  derrubando Node **e** Python e liberando a porta.

## 2. Subprocessos Python

- Todo `subprocess.run`/`Popen` no backend DEVE usar
  `creationflags=proc_flags.creationflags()` (`services/flags.py`), que aplica
  `CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW` no Windows e 0 no Unix.
- Timeout de segurança sempre que houver chamada externa (scrapers, gateways, LLM).

## 3. Caminhos e execução

- Sempre `path.join` (Node) ou `pathlib`/`os.path.join` (Python) — nunca concatenação
  com `\` ou `/` na mão.
- **Proibido executar o servidor a partir do cache do `npx`** (regra do `.runtime`):
  `install` copia para `<home>/.runtime`, `start` executa de lá, `kill` encerra via
  lock file.
- npm no Windows: dentro de PowerShell use sempre **`npm.cmd`** (o `npm.ps1` está
  bloqueado pela execution policy).

## 4. Execução nativa Windows + Linux (regra absoluta)

- O código deve ser compatível com **Windows e Linux** — caminhos sempre com
  `path.join` (Node) ou `pathlib` (Python); nunca concatenar com `\` ou `/` na mão.
- **É proibido exigir Docker** (ou WSL, Kubernetes, contêineres) para rodar o app —
  a execução nativa é obrigatória nos dois sistemas. Se um banco de dados for
  necessário no futuro, use **SQLite (nativo)** ou instalação direta, nunca
  contêiner como requisito. Contêineres seguem como opção extra do usuário.

## 5. Instalador inteligente e idempotente (`install`) — regra inviolável

**O comando `install` DEVE ser idempotente. Nunca baixe dependências se o arquivo
já existe e está na versão correta. A instalação via UI é proibida.**

- O `install` **não pode** baixar os ~71 MB do Google Maps Scraper de novo quando
  a dependência já está instalada e atualizada. Antes de baixar, o launcher
  (`instalarMapsInteligente` em `scripts/cli.mjs`):
  1. verifica se `google-maps-scraper[.exe]` existe em `<home>/.runtime/bin/`;
  2. lê a versão instalada no **`manifest.json`** dessa pasta;
  3. consulta `https://api.github.com/repos/gosom/google-maps-scraper/releases/latest`;
  4. **só baixa** se o binário não existe ou se a versão difere da do GitHub. Já
     atualizado → *"✓ Google Maps Scraper já está atualizado (vX.Y.Z). Pulando
     download."*
- **A recópia do `.runtime` preserva `.runtime/bin`**: `copiarParaRuntime` limpa
  apenas `backend/`, `frontend/` e `cli.mjs` — apagar o runtime inteiro fazia
  todo install rebaixar 71 MB sem necessidade.
- **Falha aborta com código 1** e a mensagem *"❌ Falha ao baixar dependência.
  Rode o install novamente."* quando o download é necessário e falha (timeout,
  sem internet, release sem asset da plataforma, arquivo corrompido). Sem
  internet **com** binário válido no disco, a instalação segue normalmente.
- **A UI não instala nada:** não existe rota nem botão de instalação no painel
  (`POST /api/tools/install-scrapers` foi removida na 0.1.53). A tela de
  Ferramentas mostra só o status (✅/❌ por ferramenta) e o aviso acionável para
  rodar o `install` no terminal. O backend mantém apenas
  `GET /api/tools/scrapers-status` — **o backend não instala mais nada**.

## 6. Diagnóstico rápido

```cmd
node scripts/cli.mjs doctor
```

Mostra: versão, pasta de dados, runtime, Python, dependências, status do servidor e
integrações. Falhou? Veja `<home>/storage/logs/`.