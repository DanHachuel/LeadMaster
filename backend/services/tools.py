"""Instalação automática das ferramentas dos extratores (scrapers).

- **Google Maps Scraper** (`gosom/google-maps-scraper`): binário Go baixado da
  release mais recente do GitHub para `<home>/.runtime/bin/` — `.exe` no
  Windows, binário puro no Linux/macOS (execução nativa nos dois sistemas).
- **igmapper** (`lucasoal/igmapper`): biblioteca Python instalada via
  `requirements.txt` (pip) — aqui apenas verificamos se é importável.

Regra de degradação: sem internet ou falha no download, o status acusa
"não instalado" e os extratores seguem em modo mock — nunca travamos a
instalação nem o app por causa disso.

Uso por linha de comando (launcher npx e diagnóstico):
    python -m services.tools status      # JSON com o estado atual
    python -m services.tools instalar    # baixa/verifica e devolve o estado
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import httpx

from . import flags as proc_flags
from . import storage

GITHUB_MAPS_LATEST = "https://api.github.com/repos/gosom/google-maps-scraper/releases/latest"
MAPS_TIMEOUT_SEGUNDOS = 600
# Tamanho mínimo aceitável para o binário do Maps (evita "instalado" falso
# quando o download gravou um HTML de erro ou arquivo truncado).
MAPS_TAMANHO_MINIMO = 1_000_000


def _nome_binario_maps() -> str:
    """Nome do binário por plataforma: .exe no Windows, puro no Linux/macOS."""
    return "google-maps-scraper.exe" if os.name == "nt" else "google-maps-scraper"


def bin_dir() -> Path:
    """Pasta dos binários: `<home>/.runtime/bin` — fonte única.

    O launcher sempre define LEADMASTER_HOME ao subir o servidor (e, no modo
    repositório, o home é a própria raiz do repo), então essa fórmula acerta
    tanto no pacote npx quanto em desenvolvimento.
    """
    return storage.get_home() / ".runtime" / "bin"


def caminho_bin_maps() -> Path:
    return bin_dir() / _nome_binario_maps()


def maps_instalado() -> bool:
    binario = caminho_bin_maps()
    try:
        return binario.exists() and binario.stat().st_size >= MAPS_TAMANHO_MINIMO
    except OSError:
        return False


def igmapper_instalado() -> bool:
    """igmapper é biblioteca Python: instalado = importável no ambiente."""
    try:
        return importlib.util.find_spec("igmapper") is not None
    except (ImportError, ValueError):
        return False


def status() -> dict:
    return {
        "maps": maps_instalado(),
        "instagram": igmapper_instalado(),
        "caminhos": {
            "maps": str(caminho_bin_maps()),
        },
        "bin_dir": str(bin_dir()),
    }


def _selecionar_asset(release: dict) -> str | None:
    """URL do asset da release que combina com esta plataforma/arquitetura."""
    import platform

    machine = platform.machine().lower()
    arm = "arm" in machine or "aarch64" in machine
    if os.name == "nt":
        alvos = ("windows-amd64.exe",)
    elif sys.platform == "darwin":
        alvos = ("darwin-arm64", "darwin-amd64") if arm else ("darwin-amd64", "darwin-arm64")
    else:
        alvos = ("linux-arm64", "linux-amd64") if arm else ("linux-amd64", "linux-arm64")
    for asset in release.get("assets", []):
        nome = asset.get("name") or ""
        if any(alvo in nome for alvo in alvos):
            return asset.get("browser_download_url")
    return None


def _baixar(url: str, destino: Path) -> None:
    with httpx.stream("GET", url, timeout=MAPS_TIMEOUT_SEGUNDOS, follow_redirects=True) as resposta:
        resposta.raise_for_status()
        destino.parent.mkdir(parents=True, exist_ok=True)
        with destino.open("wb") as fh:
            for chunk in resposta.iter_bytes():
                fh.write(chunk)
    if os.name != "nt":
        destino.chmod(0o755)


def instalar_maps() -> dict:
    """Baixa o binário do Google Maps Scraper da release mais recente."""
    release = httpx.get(
        GITHUB_MAPS_LATEST,
        timeout=60,
        headers={"User-Agent": "leadmaster-installer"},
    ).json()
    url = _selecionar_asset(release)
    if not url:
        raise ExtratorSemAsset(f"Nenhum binário compatível na release {release.get('tag_name', '?')}")
    _baixar(url, caminho_bin_maps())
    return {"versao": release.get("tag_name", "?"), "caminho": str(caminho_bin_maps())}


def instalar_igmapper() -> dict:
    """igmapper é pip: garante a instalação no ambiente do backend."""
    if igmapper_instalado():
        return {"instalado": True, "acao": "já instalado"}
    resultado = subprocess.run(
        [sys.executable, "-m", "pip", "install", "igmapper", "--quiet", "--disable-pip-version-check"],
        capture_output=True,
        text=True,
        timeout=300,
        creationflags=proc_flags.creationflags(),
    )
    if resultado.returncode != 0:
        raise ExtratorSemAsset(
            f"pip não conseguiu instalar o igmapper: {(resultado.stderr or '')[-200:]}"
        )
    return {"instalado": True, "acao": "instalado via pip"}


class ExtratorSemAsset(Exception):
    """Release sem binário compatível com esta plataforma."""


def instalar_scrapers() -> dict:
    """Instala o que faltar. NUNCA levanta exceção: degrada com aviso."""
    aviso = ""
    maps_ok = maps_instalado()
    ig_ok = igmapper_instalado()
    if not maps_ok:
        try:
            info = instalar_maps()
            maps_ok = maps_instalado()
            if not maps_ok:
                aviso = "Download do Google Maps Scraper não produziu um binário válido. "
        except Exception as e:  # sem internet, rate limit do GitHub, release quebrada...
            aviso = f"Não foi possível baixar o Google Maps Scraper ({e}). "
    if not ig_ok:
        try:
            instalar_igmapper()
            ig_ok = igmapper_instalado()
        except Exception as e:
            aviso += f"igmapper não pôde ser instalado ({e}). "
    if not (maps_ok and ig_ok):
        aviso += "Os extratores seguem em modo mock até as ferramentas serem instaladas."
    return {**status(), "aviso": aviso, "atualizado": True}


def _main() -> int:
    comando = sys.argv[1] if len(sys.argv) > 1 else "status"
    if comando == "instalar":
        print(json.dumps(instalar_scrapers()))
    else:
        print(json.dumps(status()))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())