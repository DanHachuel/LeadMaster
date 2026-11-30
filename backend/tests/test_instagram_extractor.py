"""Testes do Extrator de Leads (Instagram) — POST /api/extractors/instagram.

Sem igmapper configurado, a rota gera mock (até 100 leads) e persiste em
leads.json na coluna "Novos Leads". LEADMASTER_HOME em diretório temporário.
"""

import pytest
from fastapi.testclient import TestClient

import main
from services import tools


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LEADMASTER_HOME", str(tmp_path))
    # Este arquivo testa o MODO MOCK: a presença da biblioteca igmapper no
    # ambiente (ou não) não pode decidir o destino dos testes.
    monkeypatch.setattr(tools, "igmapper_instalado", lambda: False)
    with TestClient(main.app) as c:
        yield c


def test_mock_gera_e_persiste(client):
    antes = len(client.get("/api/crm/leads").json())
    r = client.post(
        "/api/extractors/instagram",
        json={"profile_url": "https://instagram.com/nike", "limit": 10},
    )
    assert r.status_code == 201
    corpo = r.json()
    assert corpo["origem"] == "mock"
    assert 5 <= len(corpo["importados"]) <= 10

    for lead in corpo["importados"]:
        assert lead["fonte"] == "Instagram"
        assert lead["etapa"] == "leads"  # coluna "Novos Leads"
        assert lead["nome"] and lead["telefone"]

    depois = client.get("/api/crm/leads").json()
    assert len(depois) == antes + len(corpo["importados"])


def test_limit_respeitado(client):
    r = client.post(
        "/api/extractors/instagram",
        json={"profile_url": "https://instagram.com/perfil", "limit": 6},
    )
    assert r.status_code == 201
    assert len(r.json()["importados"]) == 6


def test_mock_limitado_a_100_com_aviso(client):
    # Limite grande em modo mock: nunca trava o servidor — 100 leads + aviso.
    r = client.post(
        "/api/extractors/instagram",
        json={"profile_url": "https://instagram.com/nike", "limit": 5000},
    )
    assert r.status_code == 201
    corpo = r.json()
    assert corpo["origem"] == "mock"
    assert len(corpo["importados"]) == 100
    assert "mock" in corpo["aviso"].lower()
    assert "5000" in corpo["aviso"]


def test_limite_fora_da_faixa_422(client):
    base = {"profile_url": "https://instagram.com/nike"}
    assert client.post("/api/extractors/instagram", json={**base, "limit": 0}).status_code == 422
    assert client.post("/api/extractors/instagram", json={**base, "limit": -3}).status_code == 422
    assert client.post("/api/extractors/instagram", json={**base, "limit": 1_000_001}).status_code == 422


def test_limite_minimo_aceito(client):
    r = client.post(
        "/api/extractors/instagram",
        json={"profile_url": "https://instagram.com/nike", "limit": 1},
    )
    assert r.status_code == 201


def test_limite_maximo_aceito(client):
    # 1.000.000 é aceito pela API; o mock tem teto próprio de 100.
    r = client.post(
        "/api/extractors/instagram",
        json={"profile_url": "https://instagram.com/nike", "limit": 1_000_000},
    )
    assert r.status_code == 201
    corpo = r.json()
    assert len(corpo["importados"]) == 100
    assert "mock" in corpo["aviso"].lower()


def test_payload_invalido(client):
    r = client.post("/api/extractors/instagram", json={"limit": 5})
    assert r.status_code == 422
