"""Testes da instalação automática dos scrapers (0.1.52).

Cobre: status das ferramentas (pelo disco e pela biblioteca), a rota de
instalação sob demanda (download mockado e falha de rede degradando com
aviso — nunca 500), a seleção do caminho padrão (binário interno do Maps e
runner da biblioteca igmapper) com o config como override, e o runner do
Instagram com a igmapper mockada (mocado na borda, lógica real).
"""

import json
import subprocess
import sys
import types
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

import main
from services import instagram_runner, tools

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LEADMASTER_HOME", str(tmp_path))
    with TestClient(main.app) as c:
        yield c


def _criar_binario_maps(tamanho: int = 2_000_000) -> Path:
    caminho = tools.caminho_bin_maps()
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(b"0" * tamanho)
    return caminho


@pytest.fixture()
def binario_maps():
    caminho = _criar_binario_maps()
    yield caminho
    caminho.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Status (GET /api/tools/scrapers-status)
# ---------------------------------------------------------------------------

def test_status_maps_reflete_o_disco(client, binario_maps):
    r = client.get("/api/tools/scrapers-status")
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["maps"] is True
    assert corpo["caminhos"]["maps"] == str(tools.caminho_bin_maps())

    binario_maps.unlink()
    r = client.get("/api/tools/scrapers-status")
    assert r.json()["maps"] is False


def test_status_maps_falso_para_arquivo_minusculo(client, tmp_path, monkeypatch):
    # Download truncado/HTML de erro não pode contar como "instalado".
    caminho = _criar_binario_maps(tamanho=10)
    r = client.get("/api/tools/scrapers-status")
    assert r.json()["maps"] is False
    caminho.unlink(missing_ok=True)


def test_status_instagram_pela_biblioteca(client, monkeypatch):
    monkeypatch.setattr(tools, "igmapper_instalado", lambda: True)
    assert client.get("/api/tools/scrapers-status").json()["instagram"] is True
    monkeypatch.setattr(tools, "igmapper_instalado", lambda: False)
    assert client.get("/api/tools/scrapers-status").json()["instagram"] is False


# ---------------------------------------------------------------------------
# Instalação sob demanda (POST /api/tools/install-scrapers)
# ---------------------------------------------------------------------------

def test_install_scrapers_baixa_binario(client, monkeypatch):
    def falso_instalar_maps():
        _criar_binario_maps()
        return {"versao": "v9.9.9", "caminho": str(tools.caminho_bin_maps())}

    monkeypatch.setattr(tools, "instalar_maps", falso_instalar_maps)
    monkeypatch.setattr(tools, "igmapper_instalado", lambda: True)

    r = client.post("/api/tools/install-scrapers")
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["maps"] is True
    assert corpo["instagram"] is True
    assert "mock" not in (corpo.get("aviso") or "").lower()
    # Estado consistente pelo disco depois da instalação.
    assert client.get("/api/tools/scrapers-status").json()["maps"] is True


def test_install_scrapers_sem_internet_degrada_com_aviso(client, monkeypatch):
    monkeypatch.setattr(tools, "instalar_maps", lambda: (_ for _ in ()).throw(httpx.ConnectError("sem internet")))
    monkeypatch.setattr(tools, "igmapper_instalado", lambda: False)

    r = client.post("/api/tools/install-scrapers")
    # Degradação graciosa: 200 (não 500), status falso e aviso acionável.
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["maps"] is False
    assert corpo["instagram"] is False
    assert "mock" in (corpo.get("aviso") or "").lower()
    assert "sem internet" in (corpo.get("aviso") or "")


def test_cli_do_modulo_tools_status(tmp_path, monkeypatch):
    monkeypatch.setenv("LEADMASTER_HOME", str(tmp_path))
    r = subprocess.run(
        [sys.executable, "-m", "services.tools", "status"],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert r.returncode == 0, r.stderr
    dados = json.loads(r.stdout.strip().splitlines()[-1])
    assert dados["maps"] is False  # home novo: nada instalado
    assert "caminhos" in dados


# ---------------------------------------------------------------------------
# Seleção de caminho nos extratores
# ---------------------------------------------------------------------------

def _capturar_run(monkeypatch, modulo):
    chamada = {}
    original = modulo.subprocess.run

    def falso_run(cmd, **kwargs):
        chamada["cmd"] = cmd
        chamada["kwargs"] = kwargs
        return modulo.subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(modulo.subprocess, "run", falso_run)
    return chamada, original


def test_maps_usa_binario_interno_por_padrao(client, binario_maps, monkeypatch):
    chamada, _ = _capturar_run(monkeypatch, main.extractors)
    monkeypatch.setattr(main.extractors, "_parse_resultados_diretorio", lambda outdir, fonte: [
        {"nome": "Pizzaria X", "telefone": "(11) 91111-1111", "email": "x@pizzaria.com"}
    ])

    r = client.post("/api/extractors/maps", json={"keyword": "pizzaria", "location": "São Paulo, SP", "limit": 5})
    assert r.status_code == 201
    assert r.json()["origem"] == "cli"
    assert chamada["cmd"][0] == str(tools.caminho_bin_maps())
    assert "--max" in chamada["cmd"] and "5" in chamada["cmd"]


def test_maps_config_customizado_tem_prioridade(client, monkeypatch):
    chamada, _ = _capturar_run(monkeypatch, main.extractors)
    monkeypatch.setattr(main.extractors, "_parse_resultados_diretorio", lambda outdir, fonte: [
        {"nome": "Clínica Y", "telefone": "(21) 92222-2222"}
    ])
    client.put("/api/config", json={"extratores": {"google_maps_cli": sys.executable}})

    r = client.post("/api/extractors/maps", json={"keyword": "dentista", "location": "Rio, RJ", "limit": 3})
    assert r.status_code == 201
    assert r.json()["origem"] == "cli"
    assert chamada["cmd"][0] == sys.executable


def test_maps_sem_binario_fica_no_mock(client):
    r = client.post("/api/extractors/maps", json={"keyword": "pizzaria", "location": "Campinas, SP", "limit": 7})
    assert r.status_code == 201
    assert r.json()["origem"] == "mock"


def test_instagram_usa_runner_da_biblioteca(client, monkeypatch):
    monkeypatch.setattr(tools, "igmapper_instalado", lambda: True)
    chamada, _ = _capturar_run(monkeypatch, main.extractors)
    monkeypatch.setattr(main.extractors, "_parse_resultados_diretorio", lambda outdir, fonte: [
        {"nome": "@perfil", "username": "perfil", "full_name": "Perfil Teste"}
    ])

    r = client.post(
        "/api/extractors/instagram",
        json={"profile_url": "https://instagram.com/perfil", "limit": 6},
    )
    assert r.status_code == 201
    assert r.json()["origem"] == "cli"
    cmd = chamada["cmd"]
    assert cmd[1] == "-m"
    assert cmd[2] == "services.instagram_runner"
    assert "https://instagram.com/perfil" in cmd
    assert chamada["kwargs"].get("cwd") == str(main.extractors.Path(__file__).resolve().parents[1])


def test_instagram_cli_customizada_tem_prioridade(client, monkeypatch):
    chamada, _ = _capturar_run(monkeypatch, main.extractors)
    monkeypatch.setattr(main.extractors, "_parse_resultados_diretorio", lambda outdir, fonte: [
        {"nome": "Seguidor Z", "username": "seguidor"}
    ])
    client.put("/api/config", json={"extratores": {"igmapper_cli": sys.executable}})

    r = client.post(
        "/api/extractors/instagram",
        json={"profile_url": "https://instagram.com/perfil", "limit": 4},
    )
    assert r.status_code == 201
    assert chamada["cmd"][0] == sys.executable
    assert "--profile" in chamada["cmd"]


def test_instagram_sem_ferramenta_fica_no_mock(client, monkeypatch):
    monkeypatch.setattr(tools, "igmapper_instalado", lambda: False)
    r = client.post(
        "/api/extractors/instagram",
        json={"profile_url": "https://instagram.com/perfil", "limit": 6},
    )
    assert r.status_code == 201
    assert r.json()["origem"] == "mock"


# ---------------------------------------------------------------------------
# Runner do Instagram (lógica real, igmapper mockada na borda)
# ---------------------------------------------------------------------------

@pytest.fixture()
def igmapper_falso(monkeypatch):
    pacote = types.ModuleType("igmapper")
    modelos = types.ModuleType("igmapper.models")

    class ProfileData:
        @staticmethod
        def parse_instagram_json(cru):
            return types.SimpleNamespace(
                username="perfil",
                full_name="Perfil Teste",
                business_phone_number="(11) 99999-8888",
                business_email="contato@perfil.com",
                biography="bio do perfil",
                follower_count=1234,
                external_url="https://perfil.com",
            )

    class CommentsData:
        @staticmethod
        def parse_response(resp):
            return types.SimpleNamespace(
                comments=[
                    types.SimpleNamespace(username="ana", full_name="Ana Silva"),
                    types.SimpleNamespace(username="bruno", full_name=""),
                ]
            )

    class InstaClient:
        def __init__(self, csrftoken, ds_user_id, sessionid, proxy=None, use_curl=False):
            self.csrftoken = csrftoken

        def get_profile_info(self, username):
            return {"user": {"username": username}}

        def get_feed(self, username, max_id=""):
            return {"items": [{"pk": "1"}], "more_available": False, "next_max_id": ""}

        def get_comments(self, media_id, next_min_id=None):
            return {"comments": []}

    pacote.InstaClient = InstaClient
    modelos.ProfileData = ProfileData
    modelos.CommentsData = CommentsData
    pacote.models = modelos
    monkeypatch.setitem(sys.modules, "igmapper", pacote)
    monkeypatch.setitem(sys.modules, "igmapper.models", modelos)
    return pacote


def test_runner_extrai_perfil_e_comentaristas(igmapper_falso):
    leads = instagram_runner.extrair("https://instagram.com/perfil", limit=10, csrftoken="")
    usernames = [lead.get("username") for lead in leads]
    assert "perfil" in usernames  # o próprio perfil vira lead
    assert "ana" in usernames  # comentaristas do feed
    perfil = next(lead for lead in leads if lead.get("username") == "perfil")
    assert perfil["phone"] == "(11) 99999-8888"
    assert perfil["business_email"] == "contato@perfil.com"
    assert perfil["followers"] == 1234


def test_runner_respeita_o_limite(igmapper_falso):
    leads = instagram_runner.extrair("https://instagram.com/perfil", limit=2, csrftoken="")
    assert len(leads) == 2


def test_runner_rejeita_url_invalida(igmapper_falso):
    with pytest.raises(SystemExit):
        instagram_runner.extrair("https://twitter.com/perfil", limit=5, csrftoken="")


def test_runner_sem_igmapper_avisa(tmp_path, monkeypatch):
    # Borda externa ausente: o runner acusa com código ≠ 0 (nunca silêncio).
    r = subprocess.run(
        [sys.executable, "-m", "services.instagram_runner", "--url", "https://instagram.com/x",
         "--limit", "3", "--outdir", str(tmp_path)],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        timeout=120,
        env={"PATH": "", "LEADMASTER_HOME": str(tmp_path)},
    )
    # igmapper pode ou não estar instalado no ambiente; se estiver, o runner
    # falha na consulta real ao Instagram — os dois caminhos são ≠ 0.
    if r.returncode == 0:
        pytest.skip("igmapper instalado no ambiente e consulta real funcionou")
    assert r.stderr.strip()