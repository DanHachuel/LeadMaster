"""Testes do Extrator de Leads (CNPJ) — POST /api/extractors/cnpj.

Sem provedor de busca configurado (placeholder padrão), a rota gera mock de
até 100 empresas fictícias e persiste em leads.json na coluna "Novos Leads".
LEADMASTER_HOME em diretório temporário.
"""

from fastapi.testclient import TestClient

import main


def _client(tmp_path, monkeypatch):
    monkeypatch.setenv("LEADMASTER_HOME", str(tmp_path))
    return TestClient(main.app)


def test_mock_gera_e_persiste(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        antes = len(client.get("/api/crm/leads").json())
        r = client.post(
            "/api/extractors/cnpj",
            json={"cnae": "6201-5/01", "uf": "SP", "limit": 10},
        )
        assert r.status_code == 201
        corpo = r.json()
        assert corpo["origem"] == "mock"
        assert 5 <= len(corpo["importados"]) <= 10

        for lead in corpo["importados"]:
            assert lead["fonte"] == "CNPJ"
            assert lead["etapa"] == "leads"  # coluna "Novos Leads"
            assert lead["nome"] and lead["cnpj"] and lead["telefone"]
            assert "/SP" in lead["cidade"]

        depois = client.get("/api/crm/leads").json()
        assert len(depois) == antes + len(corpo["importados"])


def test_limit_respeitado(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        r = client.post(
            "/api/extractors/cnpj",
            json={"cnae": "6202-3/01", "uf": "RJ", "limit": 6},
        )
        assert r.status_code == 201
        assert len(r.json()["importados"]) == 6


def test_mock_limitado_a_100_com_aviso(tmp_path, monkeypatch):
    # Limite grande em modo mock: nunca trava o servidor — 100 empresas + aviso.
    with _client(tmp_path, monkeypatch) as client:
        r = client.post(
            "/api/extractors/cnpj",
            json={"cnae": "6201-5/01", "uf": "SP", "limit": 5000},
        )
        assert r.status_code == 201
        corpo = r.json()
        assert corpo["origem"] == "mock"
        assert len(corpo["importados"]) == 100
        aviso = corpo["aviso"].lower()
        assert "mock" in aviso
        assert "5000" in corpo["aviso"]
        # CNPJs mockados continuam com formato válido de 14 dígitos.
        for lead in corpo["importados"]:
            assert len([c for c in lead["cnpj"] if c.isdigit()]) == 14


def test_limite_fora_da_faixa_422(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        base = {"cnae": "6201-5/01", "uf": "SP"}
        assert client.post("/api/extractors/cnpj", json={**base, "limit": 0}).status_code == 422
        assert client.post("/api/extractors/cnpj", json={**base, "limit": -2}).status_code == 422
        assert client.post("/api/extractors/cnpj", json={**base, "limit": 1_000_001}).status_code == 422


def test_limite_minimo_aceito(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        r = client.post("/api/extractors/cnpj", json={"cnae": "6201-5/01", "uf": "SP", "limit": 1})
        assert r.status_code == 201


def test_limite_maximo_aceito(tmp_path, monkeypatch):
    # 1.000.000 é aceito pela API; o mock tem teto próprio de 100.
    with _client(tmp_path, monkeypatch) as client:
        r = client.post("/api/extractors/cnpj", json={"cnae": "6201-5/01", "uf": "SP", "limit": 1_000_000})
        assert r.status_code == 201
        corpo = r.json()
        assert len(corpo["importados"]) == 100
        assert "mock" in corpo["aviso"].lower()


def test_uf_normalizada(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        r = client.post(
            "/api/extractors/cnpj",
            json={"cnae": "4711-3/02", "uf": "mg", "limit": 5},
        )
        assert r.status_code == 201
        leads = r.json()["importados"]
        assert all("/MG" in lead["cidade"] for lead in leads)


def test_payload_invalido(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        r = client.post("/api/extractors/cnpj", json={"uf": "SP", "limit": 5})
        assert r.status_code == 422
