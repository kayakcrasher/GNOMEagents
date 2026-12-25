"""Behaviour a client deployment depends on."""

import httpx
from fastapi.testclient import TestClient

import app.database as database
import app.main as main
from app.leadkeeper import process_lead
from app.leads import LeadCreate


class DownGNOMEdata:
    def query(self, question, collection_id="default"):
        raise httpx.ConnectError("connection refused")


class BrokenGNOMEdata:
    def query(self, question, collection_id="default"):
        raise KeyError("answer")


LEAD = {
    "name": "Sam",
    "contact": "sam@example.com",
    "message": "Can I get a quote for weekly lawn care?",
}


def use_tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "leads.db")
    database.initialize_database()


def test_lead_is_kept_when_gnomedata_is_down(tmp_path, monkeypatch):
    use_tmp_db(tmp_path, monkeypatch)

    result = process_lead(
        LeadCreate(**LEAD),
        knowledge_client=DownGNOMEdata(),
    )

    assert result.knowledge_available is False
    assert result.knowledge_answer is None
    assert result.evidence == []
    assert result.decision.action == "request_details"
    assert result.decision.requires_approval is True
    assert "Sam" in result.draft_response
    assert [lead.id for lead in database.get_leads()] == [result.lead.id]


def test_unusable_gnomedata_answer_falls_back(tmp_path, monkeypatch):
    use_tmp_db(tmp_path, monkeypatch)

    result = process_lead(
        LeadCreate(**LEAD),
        knowledge_client=BrokenGNOMEdata(),
    )

    assert result.knowledge_available is False


def test_api_returns_200_when_gnomedata_is_down(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "leads.db")
    monkeypatch.setenv("GNOMEDATA_URL", "http://127.0.0.1:9")
    monkeypatch.delenv("GNOME_AGENTS_API_KEY", raising=False)

    with TestClient(main.app) as client:
        response = client.post("/leadkeeper/process", json=LEAD)

    assert response.status_code == 200
    assert response.json()["knowledge_available"] is False


def test_api_key_is_enforced_when_set(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "leads.db")
    monkeypatch.setenv("GNOME_AGENTS_API_KEY", "s3cret")

    with TestClient(main.app) as client:
        assert client.get("/leads").status_code == 401
        assert client.get(
            "/leads", headers={"X-API-Key": "wrong"}
        ).status_code == 401
        assert client.get(
            "/leads", headers={"X-API-Key": "s3cret"}
        ).status_code == 200
        assert client.post(
            "/leads",
            json=LEAD,
            headers={"Authorization": "Bearer s3cret"},
        ).status_code == 201
        # Health checks stay open for load balancers and uptime monitors.
        assert client.get("/health").status_code == 200


def test_api_is_open_without_a_key(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "leads.db")
    monkeypatch.delenv("GNOME_AGENTS_API_KEY", raising=False)

    with TestClient(main.app) as client:
        assert client.get("/leads").status_code == 200


def test_default_database_lives_in_the_repo():
    import os

    if os.environ.get("GNOME_AGENTS_DB"):
        return
    assert database.DB_PATH.parent == database.ROOT / "data"


def test_banner_stays_out_of_json_output(monkeypatch, capsys):
    from app import smash

    monkeypatch.setenv("GNOME_AGENT_TOKEN", "t")
    monkeypatch.setattr(smash, "reachable", lambda url: False)

    smash.main(["doctor"])
    out = capsys.readouterr().out

    import json
    data = json.loads(out)
    assert data["server_reachable"] is False
    assert data["token_configured"] is True
