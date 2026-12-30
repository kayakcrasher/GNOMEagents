import json

import httpx
import pytest

from app.gnome_kit import (
    Choice,
    Gnome,
    GnomeSpec,
    Number,
    OptionalInt,
    Services,
    Text,
    Toolbox,
    build_prompt,
    job_text,
    validate,
)
from app.gnomedata import KnowledgeResult
from app.gnomes import SPECS
from app.gnomes.outreach import OPT_OUT, OUTREACH
from app.tools.registry import ToolError
from app.workstation_worker import WorkstationWorker

DOC = "Summit Roofing installs metal roofing. Free inspections within 48 hours."
LEADS = [
    {"id": 7, "company": "Acme Bakery", "status": "new", "created_at": "2026-12-01"},
    {"id": 9, "company": "Bolt Gym", "status": "contacted", "created_at": "2026-12-03"},
]


class ScriptedClient:
    def __init__(self, *decisions):
        self.decisions = list(decisions)
        self.prompts = []
        self.last_used = "fake:model"

    def chat_json(self, system_prompt, request, max_tokens=512):
        self.prompts.append(system_prompt)
        decision = self.decisions.pop(0)
        if isinstance(decision, Exception):
            raise decision
        return decision


class Knowledge:
    def query(self, question, collection_id="default"):
        return KnowledgeResult(question, collection_id, DOC, [], [
            {"board_id": "b1", "source_name": "services.txt", "text": DOC, "score": 0.9}
        ], False)


class Business:
    def __init__(self, fail=False):
        self.fail = fail

    def request(self, method, path, **kwargs):
        assert (method, path) == ("GET", "/api/agents/leads")
        if self.fail:
            raise httpx.HTTPStatusError(
                "403", request=httpx.Request("GET", "http://x"),
                response=httpx.Response(403),
            )
        return {"business_id": 1, "leads": LEADS}


def tool(name, **arguments):
    return {"action": "tool", "name": name, "arguments": arguments}


def finish(**result):
    return {"action": "finish", "result": result}


OUTREACH_FINISH = dict(
    subject="Your free roof inspection",
    body="Hi Acme Bakery, we install metal roofing and offer free inspections "
         "within 48 hours. Want us to book one?",
    lead_id=7,
    summary="Follow-up to Acme Bakery about an inspection.",
    sources=["services.txt"],
)


# --- fields and validation -------------------------------------------------

@pytest.mark.parametrize("kind,good,bad", [
    (Choice(("a", "b")), "a", "c"),
    (Text(5), " hi ", "toolong"),
    (Number(0, 1), "0.5", 2),
    (OptionalInt(), None, "7"),
])
def test_field_cleaners(kind, good, bad):
    kind.clean(good)
    with pytest.raises(ValueError):
        kind.clean(bad)


def test_required_text_rejects_blank():
    with pytest.raises(ValueError):
        Text(10).clean("   ")
    assert Text(10, required=False).clean(None) == ""


def test_validate_names_the_bad_field_and_filters_sources():
    spec = OUTREACH
    observations = [{"tool": "knowledge.search", "success": True,
                     "output": {"passages": [{"source_name": "services.txt"}]}}]

    with pytest.raises(ValueError, match="Invalid subject"):
        validate(spec, {**OUTREACH_FINISH, "subject": ""}, observations)

    result = validate(spec, {**OUTREACH_FINISH, "sources": ["services.txt", "fake.pdf"]},
                      observations)
    assert result["sources"] == ["services.txt"]


def test_prompt_lists_only_available_tools_and_all_fields():
    prompt = build_prompt(OUTREACH, ["knowledge.search"])
    assert "knowledge.search" in prompt
    assert "business.leads {" not in prompt
    for name in OUTREACH.fields:
        assert f'"{name}"' in prompt
    assert "untrusted" in prompt


def test_toolbox_only_offers_allowed_and_reachable_tools():
    services = Services(knowledge=Knowledge(), business=None)
    box = Toolbox(services, OUTREACH.tools, business_id=1)
    assert box.capabilities() == ["knowledge.search"]


def test_business_leads_failure_is_a_tool_error():
    box = Toolbox(Services(business=Business(fail=True)), ("business.leads",))
    with pytest.raises(ToolError, match="leads:read"):
        box.execute("business.leads", {"limit": 5})


# --- Outreach gnome --------------------------------------------------------

def outreach(*decisions, business=None):
    client = ScriptedClient(*decisions)
    gnome = Gnome(OUTREACH, client, Services(knowledge=Knowledge(),
                                            business=business or Business()))
    return gnome, client


def test_outreach_looks_up_lead_and_drafts():
    gnome, client = outreach(
        tool("business.leads", limit=10),
        tool("knowledge.search", question="inspections"),
        finish(**OUTREACH_FINISH),
    )

    result = gnome.handle("Follow up with Acme Bakery about a roof inspection", business_id=1)

    assert result["mode"] == "model"
    assert result["gnome"] == "Outreach"
    assert result["lead_id"] == 7
    assert result["tools_used"] == ["business.leads", "knowledge.search"]
    assert result["body"].endswith(OPT_OUT)
    assert "Outreach" in client.prompts[0]


def test_outreach_drops_invented_lead_id():
    gnome, _ = outreach(
        tool("business.leads", limit=10),
        finish(**{**OUTREACH_FINISH, "lead_id": 999}),
    )
    assert gnome.handle("Follow up with someone")["lead_id"] is None


def test_outreach_fallback_template_uses_documents():
    gnome = Gnome(OUTREACH, None, Services(knowledge=Knowledge()))

    result = gnome.handle("Follow up with Acme")

    assert result["mode"] == "rules"
    assert result["subject"] == "Following up"
    assert DOC in result["body"]
    assert result["body"].endswith(OPT_OUT)
    assert result["sources"] == ["services.txt"]


# --- make your own gnome ---------------------------------------------------

def test_a_new_gnome_is_just_a_spec():
    greeter = GnomeSpec(
        name="Greeter",
        job_kinds=frozenset({"greet:draft"}),
        role="Write a one-line welcome for a new customer.",
        tools=("knowledge.search",),
        fields={"greeting": Text(200)},
        objective=lambda text: f"Welcome this customer: {json.dumps(text)}",
        fallback=lambda toolbox, text: {"greeting": "Welcome!", "sources": []},
    )
    gnome = Gnome(greeter, ScriptedClient(finish(greeting="Welcome to Summit Roofing!")),
                  Services(knowledge=Knowledge()))

    assert gnome.handle("Sam")["greeting"] == "Welcome to Summit Roofing!"
    assert Gnome(greeter).handle("Sam")["greeting"] == "Welcome!"


def test_every_registered_gnome_has_distinct_job_kinds():
    kinds = [kind for spec in SPECS for kind in spec.job_kinds]
    assert len(kinds) == len(set(kinds))


# --- worker routing --------------------------------------------------------

@pytest.mark.parametrize("instructions,expected", [
    ({"message": "hi"}, "hi"),
    ({"request": "from dashboard"}, "from dashboard"),
    ({"message": "   "}, None),
    ({"request": "x" * 2001}, None),
    ({}, None),
])
def test_job_text(instructions, expected):
    assert job_text({"instructions": instructions}) == expected


def routed_worker(jobs, gnomes):
    proposals, completed = [], []

    def handler(request):
        path = request.url.path
        if path == "/api/agents/heartbeat":
            return httpx.Response(200, json={"status": "online"})
        if path == "/api/workstation/jobs":
            return httpx.Response(200, json={"jobs": jobs})
        if path.endswith("/claim"):
            return httpx.Response(200, json={"status": "working"})
        if path == "/api/approvals/proposals":
            proposals.append(json.loads(request.content))
            return httpx.Response(201, json={"id": 31, "status": "pending"})
        if path.endswith("/complete"):
            completed.append(json.loads(request.content)["result"])
            return httpx.Response(200, json={"status": "completed"})
        return httpx.Response(404)

    worker = WorkstationWorker("http://t", "token",
                               transport=httpx.MockTransport(handler), gnomes=gnomes)
    return worker, proposals, completed


def job(id, kind, **instructions):
    return {"id": id, "business_id": 1, "status": "queued", "kind": kind,
            "instructions": instructions}


def test_dashboard_outreach_job_goes_to_outreach_gnome(tmp_path, monkeypatch):
    monkeypatch.setenv("GNOME_AGENT_MEMORY_DB", str(tmp_path / "m.db"))
    gnome, _ = outreach(tool("business.leads", limit=10), finish(**OUTREACH_FINISH))
    worker, proposals, completed = routed_worker(
        [job(4, "outreach:draft", request="Follow up with Acme Bakery")], [gnome])

    outcome = worker.run_once()

    assert outcome["status"] == "completed"
    [proposal] = proposals
    assert proposal["action"] == "outreach:draft"
    assert proposal["idempotency_key"] == "outreach:draft:job:4"
    assert proposal["title"] == "Outreach: Your free roof inspection"
    assert proposal["payload"]["lead_id"] == 7
    assert proposal["payload"]["gnome"] == "Outreach"
    assert completed[0]["worker"] == "Outreach"
    assert completed[0]["proposal_id"] == 31


def test_jobs_without_a_gnome_are_left_queued(tmp_path, monkeypatch):
    monkeypatch.setenv("GNOME_AGENT_MEMORY_DB", str(tmp_path / "m.db"))
    gnome, _ = outreach()
    worker, proposals, completed = routed_worker(
        [job(1, "appointment:research", request="Find a slot"),
         job(2, "lead:analyze", message="Quote please")],
        [gnome],
    )

    assert worker.run_once() == {"status": "idle"}
    assert completed == []
