import json

import httpx
import pytest

from app.gnome_kit import Gnome, Services, Toolbox
from app.gnomes.outreach import OUTREACH
from app.tools.registry import ToolError
from app.workstation_worker import WorkstationWorker


class Business:
    """Fake GNOMEbusiness board endpoints."""

    def __init__(self, posts=(), status=200):
        self.posts = list(posts)
        self.status = status
        self.sent = []

    def request(self, method, path, **kwargs):
        if self.status != 200:
            raise httpx.HTTPStatusError(
                "denied", request=httpx.Request(method, "http://x"),
                response=httpx.Response(self.status),
            )
        if path == "/api/agents/board" and method == "GET":
            topic = kwargs["params"].get("topic")
            return {"posts": [p for p in self.posts if not topic or p["topic"] == topic]}
        if path == "/api/agents/board" and method == "POST":
            self.sent.append(kwargs["json"])
            return {"id": 100 + len(self.sent)}
        if path == "/api/agents/leads":
            return {"leads": [{"id": 7, "company": "Acme Bakery", "status": "new"}]}
        raise AssertionError(path)


PAUSE = {"id": 1, "author_name": "owner", "author_kind": "owner", "topic": "outreach",
         "kind": "note", "body": "Pause outreach until Monday", "created_at": "now"}


def box(business):
    return Toolbox(Services(business=business), OUTREACH.tools, business_id=1)


def test_board_read_filters_by_topic():
    tools = box(Business([PAUSE, {**PAUSE, "id": 2, "topic": "leads"}]))

    posts = tools.execute("board.read", {"topic": "outreach"})["posts"]

    assert [p["id"] for p in posts] == [1]


def test_board_post_once_per_job():
    business = Business()
    tools = box(business)

    tools.execute("board.post", {"topic": "leads", "body": "Lead 7 asked not to be emailed"})
    with pytest.raises(ToolError, match="Only one"):
        tools.execute("board.post", {"topic": "leads", "body": "again"})

    assert business.sent == [{"topic": "leads", "kind": "note",
                              "body": "Lead 7 asked not to be emailed"}]


@pytest.mark.parametrize("args", [
    {"topic": "x", "body": "y", "kind": "done"},   # gnomes can't mark done
    {"topic": "", "body": "y"},
    {"topic": "x", "body": " "},
])
def test_board_post_rejects_bad_input(args):
    with pytest.raises(ToolError):
        box(Business()).execute("board.post", args)


def test_missing_scope_is_a_tool_error():
    with pytest.raises(ToolError, match="board:read"):
        box(Business(status=403)).execute("board.read", {})


class Scripted:
    last_used = "fake:model"

    def __init__(self, *decisions):
        self.decisions = list(decisions)

    def chat_json(self, system_prompt, request, max_tokens=512):
        self.system_prompt = system_prompt
        return self.decisions.pop(0)


def test_outreach_reads_owner_instructions_from_board():
    client = Scripted(
        {"action": "tool", "name": "board.read", "arguments": {"topic": "outreach"}},
        {"action": "finish", "result": {
            "subject": "Note for owner", "body": "Outreach is paused until Monday.",
            "lead_id": None, "summary": "Owner paused outreach; nothing sent.",
            "sources": []}},
    )
    gnome = Gnome(OUTREACH, client, Services(business=Business([PAUSE])))

    result = gnome.handle("Follow up with Acme")

    assert result["tools_used"] == ["board.read"]
    assert "paused" in result["summary"]
    assert "Read the team board first" in client.system_prompt


def test_worker_announces_finished_jobs(tmp_path, monkeypatch):
    monkeypatch.setenv("GNOME_AGENT_MEMORY_DB", str(tmp_path / "m.db"))
    posts = []

    def handler(request):
        path = request.url.path
        if path == "/api/workstation/jobs":
            return httpx.Response(200, json={"jobs": [{
                "id": 3, "business_id": 1, "status": "queued", "kind": "outreach:draft",
                "instructions": {"request": "Follow up with Acme"}}]})
        if path == "/api/approvals/proposals":
            return httpx.Response(201, json={"id": 44, "status": "pending"})
        if path == "/api/agents/board":
            posts.append(json.loads(request.content))
            return httpx.Response(201, json={"id": 1})
        return httpx.Response(200, json={})

    worker = WorkstationWorker("http://t", "token", transport=httpx.MockTransport(handler),
                               gnomes=[Gnome(OUTREACH)])

    worker.run_once()

    [done] = posts
    assert done["kind"] == "done" and done["topic"] == "jobs"
    assert done["body"].startswith("Outreach finished job 3 (outreach:draft) [rules]")
    assert "Proposal #44 awaits approval." in done["body"]


def test_board_failure_never_breaks_a_job(tmp_path, monkeypatch):
    monkeypatch.setenv("GNOME_AGENT_MEMORY_DB", str(tmp_path / "m.db"))

    def handler(request):
        path = request.url.path
        if path == "/api/workstation/jobs":
            return httpx.Response(200, json={"jobs": [{
                "id": 3, "business_id": 1, "status": "queued", "kind": "outreach:draft",
                "instructions": {"request": "Follow up"}}]})
        if path == "/api/approvals/proposals":
            return httpx.Response(201, json={"id": 44, "status": "pending"})
        if path == "/api/agents/board":
            return httpx.Response(403, json={"detail": "Permission denied"})
        return httpx.Response(200, json={})

    worker = WorkstationWorker("http://t", "token", transport=httpx.MockTransport(handler),
                               gnomes=[Gnome(OUTREACH)])

    assert worker.run_once()["status"] == "completed"


def test_outreach_on_hold_files_no_proposal():
    client = Scripted(
        {"action": "tool", "name": "board.read", "arguments": {"topic": "outreach"}},
        {"action": "finish", "result": {
            "subject": "Following up", "body": "Hi Acme",
            "lead_id": None, "summary": "Owner paused outreach (post #1).",
            "on_hold": "yes", "sources": []}},
    )
    gnome = Gnome(OUTREACH, client, Services(business=Business([PAUSE])))

    result = gnome.handle("Follow up with Acme")

    assert result["on_hold"] == "yes"
    assert OUTREACH.proposal({"instructions": {"request": "x"}}, result) is None
    assert OUTREACH.proposal({"instructions": {"request": "x"}},
                             {**result, "on_hold": "no"})["action"] == "outreach:draft"
