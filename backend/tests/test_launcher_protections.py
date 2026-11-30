"""Gate de regressão da arquitetura do launcher (scripts/cli.mjs).

Modelo vigente (0.1.49): LAUNCHER VIVO / FOREGROUND (padrão PandaNews
v0.6.12). A âncora inquebrável é um `setInterval` longo **sem `child.unref()`**
— o terminal fica preso, o prompt só volta pelo Ctrl+C e o `kill` é apenas
fallback para processos zumbis. O `start`:
  1. sobe o Python com `stdio: ['ignore', logFd, logFd]` (logs em
     storage/logs/backend.log), `detached: true` (grupo próprio) e
     `windowsHide: true` — e NUNCA com `child.unref()`;
  2. cria a âncora `const keepAlive = setInterval(() => {}, 1000*60*60*24)`;
  3. SIGINT/SIGTERM/SIGBREAK chamam `encerrarSessao`: limpam a âncora, matam a
     árvore do Python e removem o lock;
  4. confirma o health (crash na subida avisa com o fim do log e encerra com
     código — nunca finge sucesso);
  5. imprime o sucesso FOREGROUND ("pressione Ctrl+C"); o `kill` é citado
     apenas como limpeza de zumbis.

São PROIBIDOS (falha do gate): `child.unref()`, `readline`, dummy server
(`http.createServer`), `await new Promise`, `process.stdin.resume`, `beforeExit`
e o `exit` no start.bat (usa `pause`).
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


class TestLauncherProtections:
    # ------------------------------------------------------------------
    # Espinha dorsal do modelo descartável (PandaNews)
    # ------------------------------------------------------------------

    def test_spawn_desacoplado_stdio_em_arquivo(self):
        # Regra 0.1.48 (pedido do usuário): NENHUM pipe/inherit para o
        # terminal — stdout/stderr do Python vão direto para backend.log.
        corpo = _corpo_cmd_start()
        assert "fs.openSync(" in corpo
        assert "backend.log" in corpo
        assert "stdio: ['ignore', logFd, logFd]" in corpo
        assert "fs.closeSync(logFd)" in corpo
        assert "logFd" in corpo

    def test_unref_proibido_modelo_vivo(self):
        # Regra 0.1.49 (padrão PandaNews v0.6.12): launcher VIVO. `child.unref()`
        # liberaria o filho e esvaziaria o loop — o terminal voltaria ao prompt.
        codigo = _codigo_sem_comentarios()
        assert "child.unref" not in codigo, "child.unref() voltou (proibido no modelo vivo)"
        assert "fs.closeSync(logFd)" in codigo  # o fd é fechado, o child NÃO

    def test_worker_isolado(self):
        corpo = _corpo_cmd_start()
        assert "detached: true" in corpo  # grupo próprio: sobrevive ao terminal
        assert "windowsHide: true" in corpo  # nunca janela de console

    def test_mensagem_de_sucesso_foreground(self):
        # A mensagem final ensina: foreground, caminho do log, navegador e
        # encerramento pelo Ctrl+C (kill apenas para zumbis).
        corpo = _corpo_cmd_start()
        assert "LeadMaster rodando em foreground na porta" in corpo
        assert "Os logs do servidor estão em:" in corpo
        assert "Abra o navegador" in corpo
        assert "Para encerrar, pressione Ctrl+C." in corpo
        assert "kill" in corpo  # citado como limpeza de zumbis

    def test_ancora_inquebravel_obrigatoria(self):
        # Regra 0.1.49: a âncora é um setInterval longo (24h) — o terminal
        # fica preso; readline/dummy/await new Promise seguem proibidos.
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
        # Regra 0.1.49: SIGINT/SIGTERM/SIGBREAK encerram pai E filho com lock
        # limpo (encerrarSessao) — o kill é apenas fallback para zumbis.
        corpo = _corpo_cmd_start()
        assert "encerrarSessao" in corpo
        assert "process.on('SIGINT'" in corpo
        assert "matarArvoreProcesso" in corpo
        assert "removerLock(home)" in corpo
        # Após o sucesso, a morte do Python também encerra a sessão (com aviso).
        assert "sucessoAnunciado" in corpo
        assert "a sessão será encerrada" in corpo

    def test_exit_trace_sem_alarme_no_sucesso(self):
        # Saída com código 0 (inclusive no `start`, por design) não é alarme —
        # o trace só acusa encerramentos inesperados (código ≠ 0).
        c = _conteudo()
        assert "process.on('exit'" in c
        assert "O LAUNCHER ESTÁ ENCERRANDO COM CÓDIGO" in c
        assert "Stack trace do encerramento:" in c
        codigo = _codigo_sem_comentarios()
        assert "if (code === 0) return" in codigo
        assert "event loop esvaziou" not in codigo  # alarme do modelo preso saiu

    # ------------------------------------------------------------------
    # Nunca fingir sucesso (continua valendo)
    # ------------------------------------------------------------------

    def test_captura_de_erro_no_spawn(self):
        corpo = _corpo_cmd_start()
        # Sem listener, erro de spawn virava exceção silenciosa.
        assert "child.on('error'" in corpo
        assert "ERRO CRÍTICO AO INICIAR O PYTHON" in corpo
        inicio = corpo.index("child.on('error'")
        fim = corpo.index("});", inicio)
        handler = corpo[inicio:fim]
        assert "process.exit(1)" in handler

    def test_health_confirmado_antes_do_sucesso(self):
        corpo = _corpo_cmd_start()
        assert "waitForHealth(" in corpo
        assert "não respondeu" in corpo  # falha do health é acionável
        assert "backend.log" in corpo    # falha aponta para o log

    def test_runtime_verificado_antes_do_spawn(self):
        corpo = _corpo_cmd_start()
        assert "Runtime corrompido" in corpo  # mensagem acionável
        assert "backend', 'main.py'" in corpo or "backend', \"main.py\"" in corpo

    def test_handlers_globais_com_exit(self):
        c = _conteudo()
        # uncaughtException encerra com código (nunca silencioso).
        assert "process.on('uncaughtException'" in c
        assert "process.exit(1)" in c

    # ------------------------------------------------------------------
    # Lock file + comando kill + kill switch (continuam valendo)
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

    # ------------------------------------------------------------------
    # Isolamento e higiene
    # ------------------------------------------------------------------

    def test_kill_switch_mata_instancia_anterior(self):
        c = _conteudo()
        assert "encerrarInstanciaAnterior" in c
        assert "netstat" in c or "lsof" in c
        assert "já está rodando" not in c

    def test_start_bat_foreground(self):
        # Regra 0.1.47/0.1.49: o install gera um start.bat que roda o launcher
        # DIRETO pelo node (sem npx no meio) e termina com `pause` — após o
        # Ctrl+C a janela fica legível até uma tecla (modelo foreground).
        c = _conteudo()
        assert "gerarStartBat(" in c
        assert "async function cmdInstall(" in c
        install = c[c.index("async function cmdInstall(") : c.index("function cmdStart(")]
        assert "gerarStartBat(home)" in install
        assert 'node "%~dp0.runtime' in c
        assert "'pause'" in c  # pause (não exit): janela legível após o Ctrl+C
        # O `exit` do modelo descartável saiu do .bat gerado.
        bat_src = c[c.index("function gerarStartBat(") :]
        bat_src = bat_src[: bat_src.index("\n}\n")]
        assert "'exit'" not in bat_src, "o .bat ainda tem exit (modelo descartável)"