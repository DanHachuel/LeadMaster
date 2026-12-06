# AGENTS.md — Regras do Projeto LeadMaster
   `creationflags` com `CREATE_NO_WINDOW` (Python) em todos os spawns.
   popup de console no computador do usuário — `windowsHide: true` (Node) e
## 🚨 REGRA DE OURO: ARQUITETURA DO LAUNCHER — FOREGROUND ESTRITO (0.1.59)

**O terminal DEVE ficar preso. O usuário DEVE encerrar o app com Ctrl+C.
Qualquer código que libere o prompt (remover a âncora, usar `unref`, colocar o
stdio em arquivo no `start`) É PROIBIDO. O modelo foreground estrito é o padrão
inegociável.**

NÃO pode ser alterado de forma a remover estas seis regras:

1. **`stdio: 'inherit'` no spawn do Python (ESSENCIAL):** o terminal HERDA o
   stdio — os logs aparecem ao vivo e o console é compartilhado, então o
   Ctrl+C alcança Node E Python. São **PROIBIDOS** no `start`:
   `stdio: ['ignore', logFd, logFd]` (stdio em arquivo deixava o terminal mudo
   e o Ctrl+C não alcançava o Python), `stdio: 'pipe'` e `detached: false`.
2. **`child.unref()` é PROIBIDO:** o Node precisa saber que o filho existe. O
   `unref()` (usado na 0.1.57) esvaziou a sessão: o prompt voltou enquanto o
   servidor seguia no ar — foi a regressão que esta regra desfaz.
3. **Âncora inquebrável (OBRIGATÓRIA):** logo após o spawn,
   `const keepAlive = setInterval(() => {}, 1000 * 60 * 60 * 24);` (24h, **sem**
   `unref` no timer) — é ELA que segura o terminal preso. São **PROIBIDOS** no
   código do launcher: `readline`, `http.createServer` (dummy server),
   `await new Promise(...)`, `process.stdin.resume()`, `beforeExit` e funções
   inexistentes chamadas por engano (ex.: `pararTudo`, que gerava
   `ReferenceError` justamente na falha de health).
4. **Ctrl+C encerra pai E filho (OBRIGATÓRIO):** `encerrarSessao`
   (SIGINT/SIGTERM/SIGBREAK) faz `clearInterval(keepAlive)`, mata a árvore do
   worker (`matarArvoreProcesso` — `taskkill /T /F` no Windows) e remove o lock.
   **Nenhum `process.exit(0)` no caminho de sucesso** — depois do "✅" o
   processo só morre pelo Ctrl+C do usuário. A morte do servidor NÃO encerra a
   sessão: o `child.on('exit')` apenas registra `servidorMorreu` para o
   `waitForHealth` abortar na hora (diagnóstico imediato, sem loop de retry) —
   nunca chama `process.exit()`.
5. **Kill switch IMEDIATAMENTE antes do spawn:** além do
   `encerrarInstanciaAnterior` no início do `start`, o launcher roda
   `limparPortaAntesDoSpawn(home, porta)` antes de cada spawn — existe corrida
   entre escolher a porta livre e o bind, e é aí que o uvicorn morria com
   "address already in use". Zumbi do LeadMaster é confirmado por **três camadas
   independentes**: `/api/health` com payload próprio, **cmdline do processo**
   (`uvicorn main:app` + caminho do LeadMaster) ou **lock file**. As duas
   últimas pegam o zumbi morto/travado, que o health sozinho deixava escapar.
6. **Isolamento, higiene e guarda da consola:** o worker nasce em grupo próprio
   (`detached: true`) com `windowsHide: true` (nunca janela de console); o kill
   switch encerra instâncias anteriores — descoberta por `netstat -ano`
   (Windows) / `lsof -ti:porta` (Unix) seguida de `taskkill /F /T /PID` ou
   `kill -9`, **somente** para processos CONFIRMADOS como LeadMaster (health,
   cmdline ou lock); **processos de outros projetos NUNCA são tocados** — nesse
   caso o launcher avisa de forma visível e avança para a próxima porta livre. A
   mensagem "já está rodando" é PROIBIDA. `guardConsoleStream` NUNCA deve ser
   removida — ignora `EPIPE` no `'error'` dos streams e espelha a saída em
   `storage/logs/launcher_console.log`. O Exit Trace (`process.on('exit')`)
   registra stack e código em encerramentos inesperados; a saída com código 0
   **no `start`** é o comportamento DESENHADO (Ctrl+C) e não é alarme.

**O comando `kill`/`stop` é APENAS fallback** para processos zumbis (janela
fechada à força): mata a árvore do PID do lock, roda a rede de segurança por
porta, remove o lock e imprime "Servidor encerrado com sucesso". Ensinar o
`kill` como forma principal de encerramento é **PROIBIDO** — o padrão ouro é o
Ctrl+C. A mensagem final do `start` ensina o **Ctrl+C**.

**O `start.bat` é o único método de uso diário** (o `npx.cmd` fecha o terminal
e mata o Node à força — bug do wrapper, inerente e incontornável); o `npx` serve
apenas para instalar/atualizar.

Gate de regressão: `backend/tests/test_launcher_protections.py` falha se o
`stdio: 'inherit'`, o `encerrarSessao`, a âncora `setInterval`, o lock file, o
`kill` ou o start.bat com `pause` desaparecerem — e falha se qualquer proibido
voltar (`child.unref()`, stdio em arquivo no `start`, `process.exit(0)` no
caminho de sucesso, `readline`, `http.createServer`, `await new Promise`,
`process.stdin.resume`, `beforeExit`, `pararTudo`).

### Runtime permanente — terminantemente proibido executar do cache do npx

É **terminantemente proibido** executar o servidor a partir da pasta temporária do
npx (`_npx\...`). Um processo rodando de lá segura o diretório e o próximo `npx
install/update` falha com **`EBUSY`** antes mesmo de qualquer código do launcher
ser carregado — por isso kill switch dentro do launcher não pode resolver isso.

- O comando `install` **DEVE** copiar `backend/` e `frontend/dist/` para a pasta
  permanente `<home>/.runtime` e o `start` **DEVE** spawnar o Python a partir de
  `<home>/.runtime/backend` — nunca de `__dirname`. A recópia limpa **apenas**
  o que será substituído (`backend/`, `frontend/`, `cli.mjs`): a pasta
  `<home>/.runtime/bin` — onde ficam os binários dos extratores (o Google Maps
  Scraper tem ~71 MB) — **DEVE ser preservada** (regra do instalador
  idempotente, abaixo).
- O `start` sem `.runtime` pronto se auto-aprovisiona (copia antes de subir);
  com `.runtime` pronto, reutiliza sem recopiar.
- O launcher ainda faz `process.chdir(home)` na entrada — nenhum processo nosso
  mantém cwd dentro do cache do npx.

### Instalador inteligente e idempotente (regra do usuário)

**O comando `install` DEVE ser idempotente. Nunca baixe dependências se o arquivo
já existe e está na versão correta. A instalação via UI é proibida.**

- O `install` **NÃO PODE** baixar os ~71 MB do Google Maps Scraper novamente
  quando a dependência já está instalada e atualizada. Antes de baixar, o
  launcher (`instalarMapsInteligente` em `scripts/cli.mjs`):
  1. verifica se `google-maps-scraper[.exe]` existe em `<home>/.runtime/bin/`;
  2. lê a versão instalada no **`manifest.json`** dessa mesma pasta;
  3. consulta a API do GitHub
     (`https://api.github.com/repos/gosom/google-maps-scraper/releases/latest`);
  4. **só baixa** se o binário não existe ou se a versão do `manifest.json` é
     diferente da do GitHub. Se já está atualizado, imprime
     *"✓ Google Maps Scraper já está atualizado (vX.Y.Z). Pulando download."*
- **Falha aborta:** se o download é necessário e falha (timeout, sem internet,
  release sem asset da plataforma, arquivo corrompido), o launcher aborta com
  **código 1** e a mensagem *"❌ Falha ao baixar dependência. Rode o install
  novamente."* — nunca fingir sucesso. Sem internet **com** binário válido no
  disco, a instalação segue normalmente (não trava e não rebaixa).
- **A UI não instala nada:** é **proibido** expor rota/botão de instalação na
  interface (a rota `POST /api/tools/install-scrapers` foi removida na 0.1.53).
  Quem instala é o comando `install` do terminal; a tela de Ferramentas mostra
  apenas o status (✅/❌ por ferramenta) e, quando falta algo, o aviso acionável
  *"❌ Google Maps Scraper não encontrado. Feche o app e rode `npx --yes
  @danhachuel/leadmaster install` no terminal."*. O backend mantém somente a
  rota de leitura `GET /api/tools/scrapers-status` — **o backend não instala
  mais nada**.
- `Ferramentas → Extratores` guarda apenas overrides manuais (caminho de binário
  customizado e template de argumentos) no accordion de configurações avançadas.

## 10. QA antes de commit/push

1. `npm --prefix frontend run build` — build limpo (tsc + vite).
2. `python -m py_compile` em todos os `.py` do backend (ou `python -m compileall backend`).
3. Subir backend (`python -m uvicorn main:app` em `backend/`) e conferir `/api/health`.
4. Fluxo manual: criar lead → mover no Kanban → criar campanha → iniciar.
5. **Higiene de processos:** ao encerrar servidores de teste, mate APENAS processos do
   LeadMaster (cujo caminho seja do repositório ou do pacote `@danhachuel/leadmaster`) —
   nunca processos de outros projetos locais (ex.: outros apps uvicorn do usuário), e
   nunca deixe instâncias rodando ao final da sessão. O LeadMaster **nunca abre o
   navegador**: apenas imprime a URL no terminal.
6. **Zero janelas de CMD:** nenhum spawn de subprocesso (Python ou Node) pode abrir
   popup de console no computador do usuário — `windowsHide: true` (Node) e
   `creationflags` com `CREATE_NO_WINDOW` (Python) em todos os spawns.