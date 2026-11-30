"""Testes do Extrator de Leads (Google Maps) — POST /api/extractors/maps.

Sem scraper configurado, a rota gera mock (até 100 leads) e persiste em
leads.json na coluna "Novos Leads". LEADMASTER_HOME em diretório temporário.
"""

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LEADMASTER_HOME", str(tmp_path))
    with TestClient(main.app) as c:
        yield c


def test_mock_gera_e_persiste(client):
    antes = len(client.get("/api/crm/leads").json())
    r = client.post("/api/extractors/maps", json={"keyword": "pizzaria", "location": "São Paulo, SP", "limit": 10})
    assert r.status_code == 201
    corpo = r.json()
    assert corpo["origem"] == "mock"
    assert 5 <= len(corpo["importados"]) <= 10

    for lead in corpo["importados"]:
        assert lead["fonte"] == "Google Maps"
        assert lead["etapa"] == "leads"  # coluna "Novos Leads"
        assert lead["nome"] and lead["telefone"]

    depois = client.get("/api/crm/leads").json()
    assert len(depois) == antes + len(corpo["importados"])


def test_limit_respeitado(client):
    r = client.post("/api/extractors/maps", json={"keyword": "dentista", "location": "Rio de Janeiro, RJ", "limit": 7})
    assert r.status_code == 201
    assert len(r.json()["importados"]) == 7


def test_mock_limitado_a_100_com_aviso(client):
    # Limite grande em modo mock NUNCA trava o servidor: gera no máximo 100
    # leads e avisa que o mock foi limitado (o scraper real tentaria os 5000).
    r = client.post("/api/extractors/maps", json={"keyword": "pizzaria", "location": "São Paulo, SP", "limit": 5000})
    assert r.status_code == 201
    corpo = r.json()
    assert corpo["origem"] == "mock"
    assert len(corpo["importados"]) == 100
    aviso = corpo["aviso"].lower()
    assert "mock" in aviso
    assert "5000" in corpo["aviso"]


def test_limite_fora_da_faixa_422(client):
    base = {"keyword": "dentista", "location": "São Paulo, SP"}
    # Negativo/zero e acima de 1.000.000 → 422 (validado pelo modelo).
    assert client.post("/api/extractors/maps", json={**base, "limit": 0}).status_code == 422
    assert client.post("/api/extractors/maps", json={**base, "limit": -5}).status_code == 422
    assert client.post("/api/extractors/maps", json={**base, "limit": 1_000_001}).status_code == 422


def test_limite_minimo_aceito(client):
    r = client.post("/api/extractors/maps", json={"keyword": "dentista", "location": "São Paulo, SP", "limit": 1})
    assert r.status_code == 201


def test_limite_maximo_aceito(client):
    # 1.000.000 é aceito pela API; o mock tem teto próprio de 100.
    r = client.post("/api/extractors/maps", json={"keyword": "dentista", "location": "São Paulo, SP", "limit": 1_000_000})
    assert r.status_code == 201
    corpo = r.json()
    assert len(corpo["importados"]) == 100
    assert "mock" in corpo["aviso"].lower()


def test_payload_invalido(client):
    r = client.post("/api/extractors/maps", json={"keyword": "x"})
    assert r.status_code == 422
