"""SMASH CLI — GNOMEagents command center."""

import argparse
import json
import os
import signal
import subprocess
import sys

import httpx

from app.agent_memory import AgentMemory
from app.daemon import run_forever
from app.gnomedata import GNOMEdataClient
from app import models_cli
from app.gnome_kit import Gnome, Services
from app.gnomes import SPECS
from app.model_connections import (
    ConnectionSettingsError,
    ModelRouter,
    configured_connections,
)
from app.workstation_worker import WorkstationWorker


BANNER = """
╔══════════════════════════════════╗
║       GNOMEAGENTS // SMASH        ║
║       Agent Command Center       ║
╚══════════════════════════════════╝
"""


def model_client():
    """Saved connections (smash models), else GNOME_MODEL_URL, else none."""
    connections = configured_connections()
    return ModelRouter(connections) if connections else None


def gnomes(business=None):
    """Every gnome in app/gnomes, sharing one model client and services."""
    client = model_client()
    services = Services(
        knowledge=GNOMEdataClient(),
        memory=AgentMemory(),
        business=business,
        collection_id=os.environ.get("GNOMEDATA_COLLECTION", "default"),
    )
    return [Gnome(spec, client, services) for spec in SPECS]


def worker():
    return WorkstationWorker(
        base_url=os.getenv(
            "GNOMEBUSINESS_URL",
            "http://127.0.0.1:8000",
        ),
        token=os.environ.get("GNOME_AGENT_TOKEN"),
    )


def stop_on_sigterm():
    def handler(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, handler)


def models_summary():
    try:
        connections = configured_connections()
    except ConnectionSettingsError as error:
        return f"error: {error}"

    if not connections:
        return "none (keyword rules only): smash models add groq"

    return [c.describe() for c in connections]


def output(data):
    print(json.dumps(data, indent=2))


def outland_command(args):
    from app import outland_tests

    if args.history:
        output(outland_tests.history())
        return 0

    try:
        repo = outland_tests.check_repo(args.repo or outland_tests.default_repo() or ".")
    except ValueError as error:
        print(error)
        print("Point at your checkout with --repo PATH or OUTLAND_DIR=PATH.")
        return 2

    print(f"Testing OUTLAND at {repo}")
    report = outland_tests.run(
        repo, args.build_dir, args.jobs, build=not args.no_build,
        on_line=None if args.quiet else print,
    )
    path = outland_tests.save(report)
    print()
    print("Gnome says:", report["verdict"])

    if args.explain:
        client = model_client()
        if client is None:
            print("(No model connection for --explain. Try: smash models add groq)")
        else:
            try:
                answer = client.chat_json(
                    'You explain software test results plainly. Reply as JSON: {"explanation": "..."}',
                    outland_tests.explain_prompt(report),
                    max_tokens=500,
                )
                explanation = str(answer.get("explanation", "")).strip() if isinstance(answer, dict) else ""
                if not explanation:
                    raise ValueError("empty explanation")
                report["explanation"] = explanation
                path.write_text(json.dumps(report, indent=2))
                print()
                print(explanation)
            except Exception as error:  # a model problem must not hide the results
                print(f"(Couldn't get an explanation: {error})")

    if args.post:
        try:
            agent = worker()
            body = f"OUTLAND {report['commit']} ({report['branch']}): {report['verdict']}"
            if report.get("explanation"):
                body += " " + report["explanation"]
            agent.request("POST", "/api/agents/board", json={
                "topic": "outland",
                "kind": "done" if report["ok"] else "blocked",
                "body": body[:1000],
            })
            print("Posted to the team board (topic: outland).")
        except Exception as error:
            print(f"(Couldn't post to the board: {error})")

    print(f"Report: {path}")
    return 0 if report["ok"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="smash",
        description="GNOMEagents command center",
    )

    commands = parser.add_subparsers(
        dest="command",
        required=True,
    )

    for name in (
        "status",
        "agents",
        "jobs",
        "run",
        "heartbeat",
        "doctor",
        "test",
        "gnomes",
    ):
        commands.add_parser(name)

    work = commands.add_parser(
        "work",
        help="keep running: claim and handle jobs until stopped",
    )
    work.add_argument("--interval", type=float, default=5.0)
    work.add_argument("--max-interval", type=float, default=60.0)

    models_cli.add_parser(commands)

    outland = commands.add_parser(
        "outland",
        help="build and test OUTLAND, and explain the results",
    )
    outland.add_argument("--repo", help="OUTLAND checkout (default: $OUTLAND_DIR or ../OUTLAND)")
    outland.add_argument("--build-dir", default="build/dev-raylib6")
    outland.add_argument("--jobs", type=int)
    outland.add_argument("--no-build", action="store_true", help="only run ctest")
    outland.add_argument("--explain", action="store_true", help="have the model explain failures")
    outland.add_argument("--post", action="store_true", help="post the result to the team board")
    outland.add_argument("--quiet", action="store_true", help="don't stream build output")
    outland.add_argument("--history", action="store_true", help="list recent runs")

    gnome = commands.add_parser(
        "gnome",
        help="open the Gnome companion on this computer (works with local models)",
    )
    gnome.add_argument("--port", type=int, default=8765)
    gnome.add_argument(
        "--host", default="127.0.0.1",
        help="interface to listen on (default: this computer only)",
    )
    gnome.add_argument(
        "--outland", metavar="PATH",
        help="let the Gnome's Workshop tab build and test this OUTLAND checkout",
    )

    board = commands.add_parser(
        "board",
        help="read or post to the team board (needs board:read / board:write)",
    )
    board.add_argument("--topic")
    board.add_argument("--since", type=int, default=0, help="only posts after this id")
    board.add_argument("--limit", type=int, default=20)
    board.add_argument("--post", metavar="TEXT", help="post TEXT instead of reading")
    board.add_argument(
        "--kind", default="note",
        choices=["note", "claim", "done", "blocked", "question", "answer"],
    )

    args = parser.parse_args(argv)

    print(BANNER)

    if args.command == "models":
        return models_cli.run(args)

    if args.command == "gnome":
        from app.gnome_server import serve
        return serve(args.host, args.port, outland=args.outland)

    if args.command == "outland":
        return outland_command(args)

    if args.command == "doctor":
        url = os.getenv(
            "GNOMEBUSINESS_URL",
            "http://127.0.0.1:8000",
        )
        token = os.getenv("GNOME_AGENT_TOKEN")

        output({
            "server": url,
            "token_configured": bool(token),
            "gnomedata": GNOMEdataClient().base_url,
            "models": models_summary(),
            "python": sys.version.split()[0],
        })
        return 0 if token else 1

    if args.command == "gnomes":
        output([
            {
                "name": spec.name,
                "job_kinds": sorted(spec.job_kinds),
                "tools": list(spec.tools),
                "answer_fields": list(spec.fields) + ["sources"],
                "files_approval": spec.proposal is not None,
            }
            for spec in SPECS
        ])
        return 0

    if args.command == "test":
        return subprocess.call([
            sys.executable,
            "-m",
            "pytest",
            "-q",
        ])

    try:
        agent = worker()

        if args.command in {"run", "work"}:
            agent.gnomes = gnomes(business=agent)

        if args.command == "work":
            stop_on_sigterm()
            run_forever(
                agent,
                interval=args.interval,
                max_interval=args.max_interval,
            )
            return 0

        if args.command == "board":
            if args.post:
                output(agent.request("POST", "/api/agents/board", json={
                    "topic": args.topic or "general",
                    "kind": args.kind,
                    "body": args.post,
                }))
            else:
                params = {"limit": args.limit, "since_id": args.since}
                if args.topic:
                    params["topic"] = args.topic
                data = agent.request("GET", "/api/agents/board", params=params)
                for item in data["posts"]:
                    print(
                        f"#{item['id']} [{item['topic']}] {item['kind']:8} "
                        f"{item['author_name']}: {item['body']}"
                    )
                if not data["posts"]:
                    print("(no posts)")
            return 0

        if args.command == "status":
            output(agent.request(
                "GET", "/api/health"
            ))

        elif args.command == "agents":
            output(agent.request(
                "GET", "/api/agents/me"
            ))

        elif args.command == "jobs":
            output(agent.request(
                "GET", "/api/workstation/jobs"
            ))

        elif args.command == "heartbeat":
            output(agent.request(
                "POST", "/api/agents/heartbeat"
            ))

        elif args.command == "run":
            output(agent.run_once())

        return 0

    except (
        httpx.HTTPError,
        ValueError,
    ) as error:
        print(
            f"SMASH ERROR: {error}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
