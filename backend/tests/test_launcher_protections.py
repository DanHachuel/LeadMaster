"""Gate de regressão da arquitetura do launcher (scripts/cli.mjs).

Modelo vigente (0.1.59): FOREGROUND ESTRITO — regra de ouro do usuário.
O terminal NUNCA é liberado e o app é encerrado com **Ctrl+C**.

  1. spawn do Python com **`stdio: 'inherit'`** — os logs aparecem no terminal
     e o console é compartilhado, então o Ctrl+C alcança Node E Python;
  2. `detached: true` (grupo de processos próprio) + `windowsHide: true`
     (nunca janela de console);
  3. **`child.unref()` é PROIBIDO** — o Node referencia o filho; usá-lo fez o
     prompt voltar enquanto o servidor seguia no ar (regressão da 0.1.57);
  4. âncora **`const keepAlive = setInterval(() => {}, 1000*60*60*24)`** (24h,
     sem unref no timer) mantém o terminal preso;
  5. **SIGINT/SIGTERM/SIGBREAK** chamam `encerrarSessao`: limpam a âncora, matam
     a árvore do Python (`matarArvoreProcesso`/`taskkill /T /F`) e removem o
     lock;
  6. **nenhum `process.exit(0)` no caminho de sucesso** — o processo só morre
     pelo Ctrl+C do usuário ou por erro fatal.

São PROIBIDOS (falha do gate): `child.unref()`, stdio em arquivo no `start`
(`stdio: ['ignore', logFd, logFd]`), `process.exit(0)` após o sucesso,
`readline`, dummy server (`http.createServer`), `await new Promise`,
`process.stdin.resume`, `beforeExit` e funções inexistentes chamadas por
engano (`pararTudo`). Continuam valendo: lock file, comando kill, kill switch,
guarda da consola e start.bat com `pause`.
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


def _trecho_do_spawn() -> str:
    """Do spawn até a âncora — onde valem as regras de stdio/unref."""
    corpo = _corpo_cmd_start()
    inicio = corpo.index("const child = spawn(")
    return corpo[inicio : corpo.index("child.on('error'")]


def _pos_sucesso() -> str:
    """Trecho entre o anúncio de sucesso e o `.catch()` de erro fatal.

    É o caminho "servidor no ar": aí nenhuma saída de processo é permitida — o
    app só morre pelo Ctrl+C do usuário."""
    corpo = _corpo_cmd_start()
    inicio = corpo.index("sucessoAnunciado = true")
    fim = corpo.index("})().catch(")
    return corpo[inicio:fim]


class TestLauncherProtections:
    # ------------------------------------------------------------------
    # Espinha dorsal do FOREGROUND ESTRITO (0.1.59)
    # ------------------------------------------------------------------

    def test_stdio_inherit_obrigatorio(self):
        # Regra de ouro: o terminal HERDA o stdio — logs na tela e Ctrl+C
        # alcança Node e Python. Stdio em arquivo enterrava o terminal mudo.
        assert "stdio: 'inherit'" in _trecho_do_spawn(), "stdio: 'inherit' desapareceu do start"

    def test_child_unref_proibido(self):
        # A regressão da 0.1.57: unref esvaziou a sessão e o prompt voltou
        # enquanto o servidor seguia no ar.
        codigo = _codigo_sem_comentarios()
        assert "child.unref" not in codigo, "child.unref() voltou (proibido no foreground estrito)"

    def test_worker_isolado_sem_janela(self):
        trecho = _trecho_do_spawn()
        assert "detached: true" in trecho    # grupo de processos próprio
        assert "windowsHide: true" in trecho  # nunca abre janela de console

    def test_ancora_inquebravel_obrigatoria(self):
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

    def test_ctrl_c_mata_pai_e_filho(self):
        corpo = _corpo_cmd_start()
        assert "encerrarSessao" in corpo
        assert "process.on('SIGINT'" in corpo
        assert "matarArvoreProcesso" in corpo
        assert "taskkill" in _conteudo()  # matarArvoreProcesso usa taskkill /T /F
        assert "removerLock(home)" in corpo
        # O handler do Ctrl+C limpa a âncora e encerra o Node de propósito.
        handler = corpo[corpo.index("const encerrarSessao =") : corpo.index("process.on('SIGINT'")]
        assert "clearInterval(keepAlive)" in handler
        assert "process.exit(codigo)" in handler

    def test_sem_exit_no_caminho_de_sucesso(self):
        # Depois do "✅" o processo só morre pelo Ctrl+C ou por erro fatal.
        # `process.exit(1)` no `.catch()` do IIFE permanece permitido (erro
        # inesperado) — o que não pode é sair no caminho de sucesso.
        assert "process.exit(" not in _pos_sucesso(), "process.exit() no caminho de sucesso libera o terminal"

    def test_sem_stdio_em_arquivo_no_start(self):
        codigo = _codigo_sem_comentarios()
        assert "stdio: ['ignore', logFd, logFd]'" not in codigo, "stdio em arquivo voltou no start"

    def test_health_falha_sem_loop_de_retry(self):
        codigo = _codigo_sem_comentarios()
        assert "waitForHealth(porta" in codigo
        assert "servidorMorreu !== null" in codigo  # aborta na hora
        assert "pararTudo" not in codigo, "pararTudo não existe (ReferenceError) e não pode voltar"

    # ------------------------------------------------------------------
    # Kill switch antes do spawn (0.1.57)
    # ------------------------------------------------------------------

    def test_kill_switch_limpa_zumbi_antes_do_spawn(self):
        c = _conteudo()
        assert "async function encerrarInstanciaAnterior(" in c
        assert "async function limparPortaAntesDoSpawn(" in c
        assert "await limparPortaAntesDoSpawn(home, porta)" in c
        assert "async function confirmarLeadmaster(" in c
        assert "processoEhLeadmaster" in c
        assert "pidLeadmasterPeloLock" in c
        assert "netstat" in c or "lsof" in c
        assert "já está rodando" not in c
        assert "NÃO é do LeadMaster" in c  # higiene: outro projeto é respeitado

    # ------------------------------------------------------------------
    # Nunca fingir sucesso (continua valendo)
    # ------------------------------------------------------------------

    def test_captura_de_erro_no_spawn(self):
        corpo = _corpo_cmd_start()
        assert "child.on('error'" in corpo
        assert "ERRO CRÍTICO AO INICIAR O PYTHON" in corpo
        handler = corpo[corpo.index("child.on('error'") : corpo.index("});", corpo.index("child.on('error'"))]
        assert "process.exit(1)" in handler

    def test_health_confirmado_antes_do_sucesso(self):
        corpo = _corpo_cmd_start()
        assert "waitForHealth(" in corpo
        assert "não respondeu" in corpo
        assert "terminal" in corpo  # a falha aponta a saída visível no terminal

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