"""Testes do instalador INTELIGENTE dos extratores (0.1.54).

Regra do usuário: o comando `install` (e o subcomando `tools install`) NÃO PODE
baixar ~71 MB novamente quando a dependência já existe e está atualizada. O
launcher deve:

1. verificar se `google-maps-scraper[.exe]` existe em `<home>/.runtime/bin/`;
2. ler a versão instalada no `manifest.json` dessa pasta;
3. consultar a API do GitHub (releases/latest) — aqui servida por um HTTP local;
4. só baixar se o binário não existe ou se a versão difere. Já atualizado:
   "Pulando download."

Falha quando o download É necessário (sem internet, release sem asset, arquivo
corrompido) aborta com código 1 e mensagem acionável. Sem internet COM binário
válido no disco, a instalação segue normalmente.

Motor: `node scripts/cli.mjs tools ...` (subcomando dedicado — sem kill switch,
sem build do frontend e sem pip, o que mantém o teste rápido e sem efeitos
colaterais).
"""

import json
import os
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CLI = REPO / "scripts" / "cli.mjs"

VERSAO_FAKE = "v9.9.9-test"
TAMANHO_BINARIO = 2_000_000  # acima do mínimo de 1 MB exigido pelo instalador

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js não disponível")


def _nome_binario() -> str:
    return "google-maps-scraper.exe" if os.name == "nt" else "google-maps-scraper"


def _bin_dir(home: Path) -> Path:
    return home / ".runtime" / "bin"


def _criar_binario(home: Path, conteudo: bytes = b"0" * TAMANHO_BINARIO) -> Path:
    pasta = _bin_dir(home)
    pasta.mkdir(parents=True, exist_ok=True)
    binario = pasta / _nome_binario()
    binario.write_bytes(conteudo)
    return binario


def _gravar_manifest(home: Path, versao: str) -> None:
    _bin_dir(home).mkdir(parents=True, exist_ok=True)
    (_bin_dir(home) / "manifest.json").write_text(
        json.dumps({"maps": {"versao": versao, "arquivo": _nome_binario()}}), encoding="utf-8"
    )


def _rodar_tools(home: Path, *extras: str, release_url: str | None = None, timeout: int = 300) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["LEADMASTER_HOME"] = str(home)
    if release_url is not None:
        env["LEADMASTER_MAPS_RELEASE_URL"] = release_url
    return subprocess.run(
        ["node", str(CLI), "tools", *extras],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


class _ServidorRelease:
    """Serve a release do GitHub (`/release`) e o binário (`/binario`)."""

    def __init__(self, versao: str = VERSAO_FAKE, conteudo: bytes = b"0" * TAMANHO_BINARIO) -> None:
        self.versao = versao
        self.conteudo = conteudo
        self.baixou = False
        servidor = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 — nome exigido pela stdlib
                if self.path == "/release":
                    corpo = json.dumps(
                        {
                            "tag_name": servidor.versao,
                            "assets": [
                                {
                                    "name": f"scraper-{plataforma}",
                                    "browser_download_url": f"http://127.0.0.1:{servidor.porta}/binario",
                                }
                                for plataforma in (
                                    "windows-amd64.exe",
                                    "linux-amd64",
                                    "darwin-amd64",
                                    "darwin-arm64",
                                )
                            ],
                        }
                    ).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                elif self.path == "/binario":
                    servidor.baixou = True
                    corpo = servidor.conteudo
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                else:
                    self.send_response(404)
                    corpo = b"nao encontrado"
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)

            def log_message(self, *args):  # silencia o log do servidor de teste
                return

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.porta = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.porta}/release"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


# ---------------------------------------------------------------------------
# Diagnóstico (tools status)
# ---------------------------------------------------------------------------

def test_status_sem_ferramentas_nao_instala_nada(tmp_path):
    r = _rodar_tools(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Google Maps Scraper: ❌ não instalado" in r.stdout
    assert "desconhecida (sem manifest.json)" in r.stdout


# ---------------------------------------------------------------------------
# Idempotência: já atualizado → NÃO baixa
# ---------------------------------------------------------------------------

def test_ja_atualizado_pula_download(tmp_path):
    _criar_binario(tmp_path, b"BINARIO-ORIGINAL" + b"0" * (TAMANHO_BINARIO - 15))
    _gravar_manifest(tmp_path, VERSAO_FAKE)

    with _ServidorRelease(versao=VERSAO_FAKE) as servidor:
        r = _rodar_tools(tmp_path, "install", release_url=servidor.url)

    assert r.returncode == 0, r.stdout + r.stderr
    assert "já está atualizado" in r.stdout
    assert "Pulando download" in r.stdout
    assert not servidor.baixou, "baixou mesmo já estando atualizado"
    # Binário original intacto (nada foi apagado/reescrito).
    assert (_bin_dir(tmp_path) / _nome_binario()).read_bytes().startswith(b"BINARIO-ORIGINAL")


def test_sem_rede_com_binario_valido_segue_sem_baixar(tmp_path):
    _criar_binario(tmp_path)
    _gravar_manifest(tmp_path, "v0.0.0-antiga")
    # Porta 1 não tem servidor: falha de conexão simulada.
    r = _rodar_tools(tmp_path, "install", release_url="http://127.0.0.1:1/release")

    assert r.returncode == 0, r.stdout + r.stderr
    assert "mantido" in r.stdout
    assert (_bin_dir(tmp_path) / _nome_binario()).stat().st_size == TAMANHO_BINARIO


# ---------------------------------------------------------------------------
# Download quando necessário
# ---------------------------------------------------------------------------

def test_versao_defasada_baixa_e_grava_manifest(tmp_path):
    _criar_binario(tmp_path, b"VELHO" + b"0" * (TAMANHO_BINARIO - 5))
    _gravar_manifest(tmp_path, "v0.0.0-antiga")

    with _ServidorRelease(versao=VERSAO_FAKE, conteudo=b"NOVO" + b"0" * (TAMANHO_BINARIO - 4)) as servidor:
        r = _rodar_tools(tmp_path, "install", release_url=servidor.url)

    assert r.returncode == 0, r.stdout + r.stderr
    assert servidor.baixou, "deveria ter baixado a versão defasada"
    binario = _bin_dir(tmp_path) / _nome_binario()
    assert binario.read_bytes().startswith(b"NOVO")
    manifest = json.loads((_bin_dir(tmp_path) / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["maps"]["versao"] == VERSAO_FAKE


def test_binario_ausente_e_com_rede_baixa(tmp_path):
    # Nada instalado: o instalador busca sozinho.
    with _ServidorRelease(versao=VERSAO_FAKE) as servidor:
        r = _rodar_tools(tmp_path, "install", release_url=servidor.url)

    assert r.returncode == 0, r.stdout + r.stderr
    assert servidor.baixou
    assert (_bin_dir(tmp_path) / _nome_binario()).stat().st_size == TAMANHO_BINARIO


def test_download_corrompido_aborta(tmp_path):
    # Release responde, mas o binário é minúsculo: instalador detecta e aborta.
    with _ServidorRelease(versao=VERSAO_FAKE, conteudo=b"<html>erro</html>") as servidor:
        r = _rodar_tools(tmp_path, "install", release_url=servidor.url)

    assert r.returncode == 1
    assert "Falha ao baixar dependência" in (r.stdout + r.stderr)
    assert "Rode o install novamente" in (r.stdout + r.stderr)
    assert not (_bin_dir(tmp_path) / _nome_binario()).exists(), "arquivo corrompido ficou no disco"


# ---------------------------------------------------------------------------
# Falha obrigatória: binário ausente + sem rede = aborta com código 1
# ---------------------------------------------------------------------------

def test_binario_ausente_e_sem_rede_aborta_com_codigo_1(tmp_path):
    r = _rodar_tools(tmp_path, "install", release_url="http://127.0.0.1:1/release")

    assert r.returncode == 1
    saida = r.stdout + r.stderr
    assert "Falha ao baixar dependência" in saida
    assert "Rode o install novamente" in saida


def test_release_sem_asset_da_plataforma_aborta(tmp_path):
    servidor = _ServidorRelease(versao=VERSAO_FAKE)

    class HandlerSemAsset(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            corpo = json.dumps({"tag_name": VERSAO_FAKE, "assets": [{"name": "scraper-plan9.risc"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def log_message(self, *args):
            return

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), HandlerSemAsset)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/release"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        r = _rodar_tools(tmp_path, "install", release_url=url)
    finally:
        httpd.shutdown()
        httpd.server_close()

    assert r.returncode == 1
    assert "Falha ao baixar dependência" in (r.stdout + r.stderr)
    assert "não tem binário compatível" in (r.stdout + r.stderr)