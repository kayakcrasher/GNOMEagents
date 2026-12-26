"""Follow-ups to the client-ready work, found by running the whole stack."""

import json

import httpx
import pytest

from app.agent import analyze_lead
from app.leads import LeadCreate
from app.leadkeeper import process_lead
from app.workstation_worker import WorkstationWorker


@pytest.fixture
def lead_db(tmp_path, monkeypatch):
    import app.database as database

    monkeypatch.setattr(database, "DB_PATH", tmp_path / "leads.db")
    database.initialize_database()
    return database


@pytest.mark.parametrize("message,intent", [
    ("No problem if you're busy, what's the price for a tent?", "quote_request"),
    ("I need a costume for the party", "general_inquiry"),
    ("Can you send estimates?", "quote_request"),
    ("The gate you fitted is broken", "customer_issue"),
    ("I have a problem and want a refund.", "customer_issue"),
])
def test_classifier_matches_whole_words(message, intent):
    assert analyze_lead(message).intent == intent



class RecordingKnowledge:
    def __init__(self):
        self.collections = []

    def query(self, question, collection_id="default"):
        self.collections.append(collection_id)
        raise ValueError("bad answer")


def test_process_lead_uses_configured_collection(lead_db, monkeypatch):
    monkeypatch.setenv("GNOMEDATA_COLLECTION", "acme_roofing")
    knowledge = RecordingKnowledge()

    process_lead(
        LeadCreate(name="A", contact="a@example.com", message="hi"),
        knowledge_client=knowledge,
    )

    assert knowledge.collections == ["acme_roofing"]




def test_serve_refuses_public_host_without_key(monkeypatch):
    from app import smash

    monkeypatch.delenv("GNOME_AGENTS_API_KEY", raising=False)

    assert smash.main(["serve", "--host", "0.0.0.0"]) == 1


def stuck_job_worker(proposal_status=201, recover_status=200):
    calls, completed = [], []

    def handler(request):
        path = request.url.path
        calls.append(path)
        if path == "/api/agents/heartbeat":
            return httpx.Response(200, json={"status": "online"})
        if path == "/api/workstation/jobs":
            return httpx.Response(200, json={"jobs": [{
                "id": 8, "business_id": 3, "status": "working",
                "claimed_by": 1, "kind": "lead:process",
                "instructions": {"message": "Need a quote"},
            }]})
        if path.endswith("/recover"):
            return httpx.Response(recover_status, json={})
        if path == "/api/approvals/proposals":
            if proposal_status == 409:
                return httpx.Response(409, json={
                    "detail": "Idempotency key conflict"
                })
            return httpx.Response(201, json={"id": 4, "status": "pending"})
        if path.endswith("/complete"):
            completed.append(json.loads(request.content)["result"])
            return httpx.Response(200, json={})
        return httpx.Response(404)

    class RulesAgent:
        def handle(self, message, business_id=None):
            return {
                **analyze_lead(message).__dict__,
                "summary": "s", "draft_reply": "Hi", "mode": "rules",
            }

    worker = WorkstationWorker(
        "http://testserver", "token",
        transport=httpx.MockTransport(handler),
        lead_agent=RulesAgent(),
    )
    return worker, calls, completed


def test_worker_recovers_stuck_job(tmp_path, monkeypatch):
    monkeypatch.setenv("GNOME_AGENT_MEMORY_DB", str(tmp_path / "m.db"))
    worker, calls, completed = stuck_job_worker()

    outcome = worker.run_once()

    assert outcome["recovered"] is True
    assert "/api/workstation/jobs/8/recover" in calls
    assert completed[0]["proposal_id"] == 4


def test_worker_leaves_recent_working_job(tmp_path, monkeypatch):
    monkeypatch.setenv("GNOME_AGENT_MEMORY_DB", str(tmp_path / "m.db"))
    worker, calls, completed = stuck_job_worker(recover_status=409)

    assert worker.run_once() == {"status": "idle"}
    assert completed == []


def test_recovered_job_keeps_proposal_already_filed(tmp_path, monkeypatch):
    monkeypatch.setenv("GNOME_AGENT_MEMORY_DB", str(tmp_path / "m.db"))
    worker, calls, completed = stuck_job_worker(proposal_status=409)

    outcome = worker.run_once()

    assert outcome["status"] == "completed"
    assert completed[0]["proposal_already_filed"] is True
