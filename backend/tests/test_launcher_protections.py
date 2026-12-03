"""Gate de regressão da arquitetura do launcher (scripts/cli.mjs).

Modelo vigente (0.1.57): SPAWN DESACOPLADO + ÂNCORA INQUEBRÁVEL.
O terminal preso NÃO depende do processo filho:
  1. o Python nasce com `stdio: ['ignore', logFd, logFd]` (logs em
     storage/logs/backend.log), `detached: true` (grupo próprio) e
     `windowsHide: true` — nunca `stdio: 'inherit'`/`'pipe'`;
  2. `child.unref()` desata a vida do Node da vida do Python: a morte do
     servidor NÃO encerra mais o terminal;
  3. a âncora `const keepAlive = setInterval(() => {}, 1000*60*60*24)` (24h,
     sem unref no timer) é quem segura o terminal;
  4. o `child.on('exit')` APENAS registra que o servidor caiu (`servidorMorreu`)
     para o `waitForHealth` falhar na hora — NUNCA chama `process.exit()`;
  5. SIGINT/SIGTERM/SIGBREAK chamam `encerrarSessao`: limpam a âncora, matam a
     árvore do Python (`matarArvoreProcesso`/taskkill) e removem o lock;
  6. kill switch antes do spawn (`encerrarInstanciaAnterior` +
     `limparPortaAntesDoSpawn`): zumbi do LeadMaster confirmado (health,
     cmdline ou lock) é morto; processo de OUTRO projeto nunca é tocado.

São PROIBIDOS (falha do gate): `process.exit()` dentro do `child.on('exit')`
(amarrar a morte do Python à do Node), `readline`, dummy server
(`http.createServer`), `await new Promise`, `process.stdin.resume`,
`beforeExit`, `pararTudo` (função inexistente = ReferenceError em tempo de
execução) e o `exit` no start.bat (usa `pause`).
Continuam valendo: lock file, comando kill, kill switch, guarda da consola.
"""

import re
from pathlib import Path

CAMINHO = Path(__file__).resolve().parents[2] / "scripts" / "cli.mjs"


def _conteudo() -> str:
    assert CAMINHO.exists(), f"launcher não encontrado em {CAMINHO}"
    return CAMINHO.read_text(encoding="utf-8")


def _codigo_sem_comentarios() -> str:
    """Código efetivo (comentários removidos) — regras valem para o CÓDIGO:
    menções em comentários/explicativos não contam."""
    sem_bloco = re.sub(r"/\*.*?\*/", "", _conteudo(), flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", sem_bloco)


def _corpo_cmd_start() -> str:
    c = _conteudo()
    assert "function cmdStart(" in c, "função cmdStart não encontrada"
    inicio = c.index("function cmdStart(")
    fim = c.index("async function cmdKill(")
    return c[inicio:fim]


def _corpo_child_on_exit() -> str:
    # Comentários removidos: a menção em comentário não pode mascarar o handler.
    c = _codigo_sem_comentarios()
    assert "child.on('exit'" in c, "handler de exit do servidor não encontrado"
    inicio = c.index("child.on('exit'")
    return c[inicio : c.index("});", inicio)]


class TestLauncherProtections:
    # ------------------------------------------------------------------
    # Espinha dorsal: spawn desacoplado + âncora (0.1.57)
    # ------------------------------------------------------------------

    def test_spawn_desacoplado_stdio_em_arquivo(self):
        corpo = _corpo_cmd_start()
        assert "fs.openSync(" in corpo
        assert "backend.log" in corpo
        assert "stdio: ['ignore', logFd, logFd]" in corpo
        assert "fs.closeSync(logFd)" in corpo

    def test_child_unref_obrigatorio(self):
        # Regra 0.1.57: a vida do Node NÃO depende da vida do Python — a morte
        # do servidor não pode enterrar o terminal do usuário.
        codigo = _codigo_sem_comentarios()
        assert "child.unref()" in codigo, "child.unref() voltou a faltar (modelo 0.1.57)"

    def test_worker_isolado(self):
        corpo = _corpo_cmd_start()
        assert "detached: true" in corpo  # grupo próprio: sobrevive ao terminal
        assert "windowsHide: true" in corpo  # nunca janela de console

    def test_ancora_inquebravel_obrigatoria(self):
        # A âncora (timer de 24h) é a ÚNICA coisa que segura o terminal.
        codigo = _codigo_sem_comentarios()
        assert "const keepAlive = setInterval(() => {}, 1000 * 60 * 60 * 24)" in codigo
        assert "clearInterval(keepAlive)" in codigo
        for proibido in (
            "readline",
            "http.createServer",
            "await new Promise",
            "process.stdin.resume",
            "beforeExit",
        ):
            assert proibido not in codigo, f"keep-alive proibido voltou: {proibido}"

    def test_exit_do_child_nao_mata_o_node(self):
        # Regra 0.1.57 (razão da versão): o handler de exit APENAS registra a
        # morte do servidor (`servidorMorreu`) — quem encerra é o fluxo
        # principal (falha de start) ou o Ctrl+C do usuário.
        corpo = _corpo_child_on_exit()
        assert "servidorMorreu" in corpo, "exit do child não registra servidorMorreu"
        assert "process.exit" not in corpo, "child.on('exit') volta a matar o Node"

    def test_health_falha_na_hora_sem_loop_de_retry(self):
        # Sem loop de retry: uma falha de startup mostra o motivo e para.
        codigo = _codigo_sem_comentarios()
        assert "waitForHealth(porta" in codigo
        assert "servidorMorreu !== null" in codigo  # aborta na hora
        assert "pararTudo" not in codigo, "pararTudo não existe (ReferenceError) e não pode voltar"

    def test_ctrl_c_mata_pai_e_filho(self):
        corpo = _corpo_cmd_start()
        assert "encerrarSessao" in corpo
        assert "process.on('SIGINT'" in corpo
        assert "matarArvoreProcesso" in corpo
        assert "removerLock(home)" in corpo
        assert "taskkill" in _conteudo()  # matarArvoreProcesso usa taskkill /T /F

    # ------------------------------------------------------------------
    # Kill switch antes do spawn (0.1.57)
    # ------------------------------------------------------------------

    def test_kill_switch_limpa_zumbi_antes_do_spawn(self):
        c = _conteudo()
        # Varre as portas candidatas E limpa a porta escolhida na hora.
        assert "async function encerrarInstanciaAnterior(" in c
        assert "async function limparPortaAntesDoSpawn(" in c
        assert "await limparPortaAntesDoSpawn(home, porta)" in c
        # Confirmação tripla: health, cmdline do processo e lock file.
        assert "async function confirmarLeadmaster(" in c
        assert "processoEhLeadmaster" in c
        assert "pidLeadmasterPeloLock" in c
        assert "netstat" in c or "lsof" in c
        assert "já está rodando" not in c
        # Higiene: processo de outro projeto é respeitado, nunca morto.
        assert "NÃO é do LeadMaster" in c

    # ------------------------------------------------------------------
    # Nunca fingir sucesso (continua valendo)
    # ------------------------------------------------------------------

    def test_captura_de_erro_no_spawn(self):
        corpo = _corpo_cmd_start()
        assert "child.on('error'" in corpo
        assert "ERRO CRÍTICO AO INICIAR O PYTHON" in corpo
        inicio = corpo.index("child.on('error'")
        handler = corpo[inicio : corpo.index("});", inicio)]
        assert "process.exit(1)" in handler

    def test_health_confirmado_antes_do_sucesso(self):
        corpo = _corpo_cmd_start()
        assert "waitForHealth(" in corpo
        assert "não respondeu" in corpo  # falha do health é acionável
        assert "backend.log" in corpo    # falha aponta para o log

    def test_runtime_verificado_antes_do_spawn(self):
        corpo = _corpo_cmd_start()
        assert "Runtime corrompido" in corpo
        assert "backend', 'main.py'" in corpo or 'backend", "main.py"' in corpo

    def test_handlers_globais_com_exit(self):
        c = _conteudo()
        assert "process.on('uncaughtException'" in c
        assert "process.exit(1)" in c

    # ------------------------------------------------------------------
    # Lock file + comando kill + guarda da consola
    # ------------------------------------------------------------------

    def test_lock_file_global(self):
        codigo = _codigo_sem_comentarios()
        assert "leadmaster.pid" in codigo
        assert "escreverLock(" in codigo
        assert "lerLock(" in codigo
        assert "removerLock(" in codigo

    def test_comando_kill(self):
        c = _conteudo()
        assert "'kill'" in c and "'stop'" in c
        assert "async function cmdKill(" in c
        assert "taskkill" in c
        kill = c[c.index("async function cmdKill(") : c.index("async function cmdDoctor(")]
        assert "matarArvoreProcesso" in kill
        assert "encerrarInstanciaAnterior" in kill
        assert "removerLock" in kill
        assert "Servidor encerrado com sucesso" in kill

    def test_guarda_da_consola_e_exit_trace(self):
        c = _conteudo()
        assert "function guardConsoleStream(" in c
        assert "EPIPE" in c
        assert "process.on('exit'" in c
        assert "O LAUNCHER ESTÁ ENCERRANDO COM CÓDIGO" in c
        assert "if (code === 0) return" in _codigo_sem_comentarios()

    def test_start_bat_foreground(self):
        # O install gera um start.bat que roda o launcher DIRETO pelo node (sem
        # npx no meio) e termina com `pause` — janela legível após o Ctrl+C.
        c = _conteudo()
        assert "gerarStartBat(" in c
        assert "async function cmdInstall(" in c
        install = c[c.index("async function cmdInstall(") : c.index("function cmdStart(")]
        assert "gerarStartBat(home)" in install
        assert 'node "%~dp0.runtime' in c
        assert "'pause'" in c
        bat_src = c[c.index("function gerarStartBat(") :]
        bat_src = bat_src[: bat_src.index("\n}\n")]
        assert "'exit'" not in bat_src, "o .bat ainda tem exit (fecha a janela)"