import json
import shutil
import threading
import time
import urllib.error
import urllib.request

import pytest

from app import outland_tests
from app.gnome_server import make_server

needs_cmake = pytest.mark.skipif(
    not (shutil.which("cmake") and shutil.which("ctest")), reason="cmake/ctest not installed"
)


def mini_project(root, broken=False, failing=True):
    """A tiny CMake project: one passing test, optionally one failing."""
    (root / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.16)\nproject(mini C)\nenable_testing()\n"
        "add_executable(pass pass.c)\nadd_test(NAME passes COMMAND pass)\n"
        + ("add_executable(fail fail.c)\nadd_test(NAME fails COMMAND fail)\n" if failing else "")
    )
    (root / "pass.c").write_text("int main(void){return 0;}\n")
    (root / "fail.c").write_text(
        '#include <stdio.h>\nint main(void){puts("expected 3 wheels, got 2");return 1;}\n'
    )
    if broken:
        (root / "pass.c").write_text("int main(void){ this is not C }\n")
    return root


@needs_cmake
def test_run_reads_failures_from_junit(tmp_path):
    repo = mini_project(tmp_path)
    lines = []

    report = outland_tests.run(repo, "build", jobs=2, on_line=lines.append)

    assert [s["name"] for s in report["steps"]] == ["configure", "build", "test"]
    assert report["tests"]["total"] == 2
    assert report["tests"]["passed"] == 1
    [failure] = report["tests"]["failed"]
    assert failure["name"] == "fails"
    assert "expected 3 wheels, got 2" in failure["output"]
    assert report["ok"] is False
    assert report["verdict"] == "1 of 2 tests failed: fails."
    assert any(line.startswith("$ cmake") for line in lines)

    # Second run reuses the build folder: no configure step.
    again = outland_tests.run(repo, "build", jobs=2)
    assert [s["name"] for s in again["steps"]] == ["build", "test"]


@needs_cmake
def test_all_passing(tmp_path):
    report = outland_tests.run(mini_project(tmp_path, failing=False), "build", jobs=2)
    assert report["ok"] is True
    assert report["verdict"] == "All 1 tests passed."


@needs_cmake
def test_build_failure_stops_before_tests(tmp_path):
    report = outland_tests.run(mini_project(tmp_path, broken=True), "build", jobs=2)

    assert [s["name"] for s in report["steps"]] == ["configure", "build"]
    assert report["tests"] is None
    assert report["verdict"] == "The build step failed, so no tests ran."
    prompt = outland_tests.explain_prompt(report)
    assert "Last output of the failed build step" in prompt


@needs_cmake
def test_half_configured_folder_is_configured_again(tmp_path):
    repo = mini_project(tmp_path, failing=False)
    (repo / "build").mkdir()
    (repo / "build" / "CMakeCache.txt").write_text("")  # left by a failed configure

    report = outland_tests.run(repo, "build", jobs=2)

    assert report["steps"][0]["name"] == "configure"
    assert report["ok"] is True


def test_check_repo_rejects_other_folders(tmp_path):
    with pytest.raises(ValueError, match="doesn't look like OUTLAND"):
        outland_tests.check_repo(tmp_path)


def test_save_keeps_history(tmp_path):
    for n in range(3):
        report = {"started": 1_700_000_000 + n * 60, "ok": n != 1, "verdict": f"run {n}",
                  "commit": f"c{n}", "tests": {"passed": 2, "failed": [{"name": "x"}] if n == 1 else []}}
        outland_tests.save(report, tmp_path)

    items = outland_tests.history(tmp_path)

    assert [i["verdict"] for i in items] == ["run 2", "run 1", "run 0"]
    assert items[1]["failed"] == 1 and items[1]["ok"] is False
    assert json.loads((tmp_path / "last.json").read_text())["verdict"] == "run 2"


# --- the Gnome server's Workshop endpoints ---

def fake_runner(repo, build=True, on_line=None):
    on_line("$ ctest")
    on_line("1/1 Test #1: passes ... Passed")
    return {"started": time.time(), "ok": True, "verdict": "All 1 tests passed.",
            "steps": [{"name": "test", "ok": True}], "tests": {"total": 1, "passed": 1, "failed": []},
            "commit": "abc", "subject": "x", "branch": "main"}


@pytest.fixture
def workshop_server(tmp_path, monkeypatch):
    monkeypatch.setattr(outland_tests, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(outland_tests.save, "__defaults__", (tmp_path / "reports",))
    monkeypatch.setattr(outland_tests.history, "__defaults__", (tmp_path / "reports",))
    repo = tmp_path / "OUTLAND"
    repo.mkdir()
    (repo / "CMakeLists.txt").write_text("")
    server = make_server(port=0, outland=repo, runner=fake_runner)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server, server.server_address[1]
    server.shutdown()
    server.server_close()


def call(port, path, method="GET", headers=None, body=None):
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", method=method,
        headers=headers or {}, data=json.dumps(body).encode() if body is not None else None,
    )
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def test_workshop_runs_with_token(workshop_server):
    server, port = workshop_server
    status, session = call(port, "/api/session")
    assert status == 200 and session["outland"].endswith("OUTLAND")
    auth = {"X-Gnome-Token": session["token"]}

    assert call(port, "/api/outland/run", "POST", auth, {"build": False})[0] == 202
    for _ in range(50):
        status, data = call(port, "/api/outland/run?since=0", headers=auth)
        if data["state"] == "done":
            break
        time.sleep(0.02)

    assert data["lines"] == ["$ ctest", "1/1 Test #1: passes ... Passed"]
    assert data["report"]["verdict"] == "All 1 tests passed."
    assert call(port, "/api/outland/run?since=2", headers=auth)[1]["lines"] == []
    assert call(port, "/api/outland/history", headers=auth)[1][0]["verdict"] == "All 1 tests passed."


@pytest.mark.parametrize("headers", [
    {},                                                   # no token
    {"X-Gnome-Token": "wrong"},
    {"X-Gnome-Token": "TOKEN", "Origin": "https://evil.example"},
    {"X-Gnome-Token": "TOKEN", "Host": "evil.example:8765"},  # DNS rebinding
])
def test_workshop_refuses_untrusted_requests(workshop_server, headers):
    server, port = workshop_server
    token = server.gnome_handler.token
    headers = {k: (token if v == "TOKEN" else v) for k, v in headers.items()}

    assert call(port, "/api/outland/run", "POST", headers, {})[0] == 403
    assert call(port, "/api/outland/run", headers=headers)[0] == 403


def test_session_refuses_unknown_host(workshop_server):
    _, port = workshop_server
    assert call(port, "/api/session", headers={"Host": "evil.example"})[0] == 403


def test_cors_preflight_is_never_approved(workshop_server):
    _, port = workshop_server
    request = urllib.request.Request(f"http://127.0.0.1:{port}/api/outland/run", method="OPTIONS")
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request)
    assert error.value.code == 403
    assert "Access-Control-Allow-Origin" not in error.value.headers


def test_without_outland_the_workshop_is_off(tmp_path):
    server = make_server(port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        _, session = call(port, "/api/session")
        assert session["outland"] is None
        status, _ = call(port, "/api/outland/run", "POST", {"X-Gnome-Token": session["token"]}, {})
        assert status == 404
    finally:
        server.shutdown()
        server.server_close()
