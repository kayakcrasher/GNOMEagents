"""Build and test OUTLAND, and describe the results.

Runs the steps from OUTLAND's README (configure, build, ctest), reads
ctest's JUnit report for structured results, and keeps the last reports in
.gnome/outland/. Nothing here edits the OUTLAND checkout.
"""

import json
import os
import subprocess
import time
import xml.etree.ElementTree as ET
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / ".gnome" / "outland"
DEFAULT_BUILD = "build/dev-raylib6"
KEEP = 20
TAIL = 60


def default_repo():
    env = os.getenv("OUTLAND_DIR")
    if env:
        return Path(env).expanduser()
    for candidate in (ROOT.parent / "OUTLAND", ROOT.parent / "outland", Path.home() / "OUTLAND"):
        if (candidate / "CMakeLists.txt").is_file():
            return candidate
    return None


def check_repo(repo):
    repo = Path(repo).expanduser().resolve()
    if not (repo / "CMakeLists.txt").is_file():
        raise ValueError(f"{repo} doesn't look like OUTLAND (no CMakeLists.txt)")
    return repo


def steps_for(repo, build_dir, jobs, build=True):
    build_path = repo / build_dir
    junit = build_path / "gnome-ctest.xml"
    steps = []
    if build:
        configured = (build_path / "CMakeCache.txt").is_file() and any(
            (build_path / name).is_file() for name in ("Makefile", "build.ninja")
        )
        if not configured:  # also covers a half-made folder from a failed configure
            steps.append(("configure", [
                "cmake", "-S", str(repo), "-B", str(build_path),
                "-DOUTLAND_DEV_TOOLS=ON", "-DCMAKE_BUILD_TYPE=Debug",
            ]))
        steps.append(("build", ["cmake", "--build", str(build_path), f"-j{jobs}"]))
    steps.append(("test", [
        "ctest", "--test-dir", str(build_path), "--output-on-failure",
        "--output-junit", str(junit), f"-j{jobs}",
    ]))
    return steps, junit


def git(repo, *args):
    try:
        return subprocess.run(
            ["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=10,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_junit(path):
    """Test results from ctest's --output-junit file."""
    tests = {"total": 0, "passed": 0, "failed": [], "skipped": []}
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    for case in root.iter("testcase"):
        name = case.get("name", "?")
        seconds = float(case.get("time") or 0)
        tests["total"] += 1
        failure = case.find("failure")
        if failure is None:
            failure = case.find("error")
        if failure is not None:
            output = (case.findtext("system-out") or failure.get("message") or "").strip()
            tests["failed"].append({
                "name": name,
                "seconds": round(seconds, 2),
                "output": "\n".join(output.splitlines()[-TAIL:]),
            })
        elif case.find("skipped") is not None:
            tests["skipped"].append(name)
        else:
            tests["passed"] += 1
    return tests


def run(repo=None, build_dir=DEFAULT_BUILD, jobs=None, build=True, on_line=None, timeout=3600):
    """Run the steps; return a report dict. on_line(str) gets live output."""
    repo = check_repo(repo or default_repo() or ".")
    jobs = jobs or max(1, (os.cpu_count() or 2) - 1)
    steps, junit = steps_for(repo, build_dir, jobs, build)
    if junit.exists():
        junit.unlink()

    report = {
        "repo": str(repo),
        "branch": git(repo, "rev-parse", "--abbrev-ref", "HEAD"),
        "commit": git(repo, "rev-parse", "--short", "HEAD"),
        "subject": git(repo, "log", "-1", "--format=%s"),
        "started": time.time(),
        "steps": [],
        "tests": None,
    }
    say = on_line or (lambda line: None)
    deadline = time.monotonic() + timeout

    for name, command in steps:
        say(f"$ {' '.join(command)}")
        began = time.monotonic()
        tail = deque(maxlen=TAIL)
        try:
            process = subprocess.Popen(
                command, cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace",
            )
        except OSError as error:
            report["steps"].append({"name": name, "ok": False, "seconds": 0, "tail": [str(error)]})
            say(f"could not start {command[0]}: {error}")
            break
        for line in process.stdout:
            line = line.rstrip("\n")
            tail.append(line)
            say(line)
            if time.monotonic() > deadline:
                process.kill()
                tail.append(f"(stopped: over {timeout}s)")
                break
        code = process.wait()
        step = {"name": name, "ok": code == 0, "code": code,
                "seconds": round(time.monotonic() - began, 1), "tail": list(tail)}
        report["steps"].append(step)
        # ctest exits non-zero when tests fail; that is a result, not a crash.
        if name == "test":
            report["tests"] = parse_junit(junit)
        if code != 0 and name != "test":
            break

    report["finished"] = time.time()
    report["ok"] = bool(
        report["steps"]
        and all(s["ok"] for s in report["steps"])
        and report["tests"] is not None
        and not report["tests"]["failed"]
    )
    report["verdict"] = verdict(report)
    return report


def verdict(report):
    """One plain sentence about the run."""
    failed_step = next((s for s in report["steps"] if not s["ok"] and s["name"] != "test"), None)
    if failed_step:
        return f"The {failed_step['name']} step failed, so no tests ran."
    tests = report.get("tests")
    if tests is None:
        return "The tests ran but left no results to read."
    if not tests["total"]:
        return "No tests were found."
    if tests["failed"]:
        names = ", ".join(f["name"] for f in tests["failed"][:5])
        more = "" if len(tests["failed"]) <= 5 else f" and {len(tests['failed']) - 5} more"
        return f"{len(tests['failed'])} of {tests['total']} tests failed: {names}{more}."
    return f"All {tests['total']} tests passed."


def explain_prompt(report):
    """Text for a model to explain the run in plain words."""
    lines = [
        "You are the Gnome, helping test the game OUTLAND (C++20, raylib). Explain this test run "
        "in plain words for the developer: what broke, the most likely cause, and the first thing "
        "to look at. Under 150 words. If everything passed, say so briefly. Only use what's below.",
        "",
        f"Commit {report.get('commit')} on {report.get('branch')}: {report.get('subject')}",
        f"Result: {report.get('verdict')}",
    ]
    for step in report["steps"]:
        if not step["ok"] and step["name"] != "test":
            lines += ["", f"Last output of the failed {step['name']} step:", *step["tail"][-40:]]
    for failure in (report.get("tests") or {}).get("failed", [])[:4]:
        lines += ["", f"Failed test {failure['name']}:", failure["output"][-2500:]]
    return "\n".join(lines)


def save(report, directory=REPORTS):
    directory.mkdir(parents=True, exist_ok=True)
    name = time.strftime("%Y%m%d-%H%M%S", time.localtime(report["started"]))
    (directory / f"{name}.json").write_text(json.dumps(report, indent=2))
    (directory / "last.json").write_text(json.dumps(report, indent=2))
    old = sorted(p for p in directory.glob("2*.json"))
    for path in old[:-KEEP]:
        path.unlink()
    return directory / f"{name}.json"


def history(directory=REPORTS):
    items = []
    for path in sorted(directory.glob("2*.json"), reverse=True):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        tests = data.get("tests") or {}
        items.append({
            "id": path.stem,
            "commit": data.get("commit"),
            "subject": data.get("subject"),
            "ok": data.get("ok"),
            "verdict": data.get("verdict"),
            "passed": tests.get("passed", 0),
            "failed": len(tests.get("failed", [])),
            "started": data.get("started"),
        })
    return items
