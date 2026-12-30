import os

import httpx

from app.agent_planner import AgentPlanner
from app.agent_memory import AgentMemory
from app.workflow_dispatch import dispatch_workflow
from app.gnome_kit import job_text
from app.workflow_approvals import (
    submit_gnome_proposal,
    submit_workflow_approval,
)

LEGACY_KINDS = {"lead:analyze", "lead:process"}


class WorkstationWorker:
    def __init__(
        self,
        base_url,
        token,
        transport=None,
        lead_agent=None,
        gnomes=None,
    ):
        if not token:
            raise ValueError("Agent token required")

        self.base_url = base_url.rstrip("/")
        self.headers = {
            "Authorization": f"Bearer {token}",
        }
        self.transport = transport
        self.gnomes = list(gnomes or [])
        if lead_agent is not None:
            self.gnomes.append(lead_agent)

    def routes(self):
        """Job kind -> the gnome that handles it (first declared wins)."""
        table = {}
        for gnome in self.gnomes:
            for kind in gnome.spec.job_kinds:
                table.setdefault(kind, gnome)
        return table

    def request(self, method, path, **kwargs):
        with httpx.Client(
            base_url=self.base_url,
            headers=self.headers,
            transport=self.transport,
            timeout=15,
        ) as client:
            response = client.request(
                method, path, **kwargs
            )
            response.raise_for_status()
            return response.json()

    def announce(self, job, worker_name, analysis, proposal_id):
        """Best-effort 'done' post on the team board (needs board:write)."""
        summary = ""
        if isinstance(analysis, dict):
            summary = str(analysis.get("summary") or "").strip()

        body = f"{worker_name} finished job {job['id']} ({job['kind']})"
        body += f" [{analysis.get('mode', 'rules')}]" if isinstance(analysis, dict) else ""
        body += f": {summary}" if summary else "."
        if proposal_id:
            body += f" Proposal #{proposal_id} awaits approval."

        try:
            self.request(
                "POST",
                "/api/agents/board",
                json={"topic": "jobs", "kind": "done", "body": body[:1000]},
            )
        except httpx.HTTPError:
            pass

    def run_once(self):
        self.request(
            "POST", "/api/agents/heartbeat"
        )

        data = self.request(
            "GET", "/api/workstation/jobs"
        )

        routes = self.routes()

        for job in data["jobs"]:
            if job["status"] != "queued":
                continue

            gnome = routes.get(job["kind"])

            if gnome is None and (
                self.gnomes or job["kind"] not in LEGACY_KINDS
            ):
                continue

            message = job_text(job)

            if message is None:
                continue

            job_id = job["id"]

            try:
                self.request(
                    "POST",
                    f"/api/workstation/jobs/{job_id}/claim",
                )
            except httpx.HTTPStatusError as error:
                if error.response.status_code == 409:
                    continue
                raise

            proposal_id = None
            worker_name = "Leadkeeper"

            if gnome is not None:
                worker_name = gnome.spec.name
                analysis = gnome.handle(
                    message,
                    business_id=job.get("business_id"),
                )

                proposal = (
                    gnome.spec.proposal(job, analysis)
                    if gnome.spec.proposal
                    else None
                )

                if proposal is not None:
                    proposal_id = submit_gnome_proposal(
                        self, job, proposal, analysis
                    )

            elif job["kind"] == "lead:process":
                workflow = dispatch_workflow(
                    "lead:process",
                    {"message": message},
                )

                if workflow["status"] != "awaiting_approval":
                    raise RuntimeError(
                        "Workflow did not reach approval"
                    )

                proposal_id = submit_workflow_approval(
                    self, job, workflow
                )
                analysis = workflow["result"]
            else:
                state = AgentPlanner().execute(
                    "Analyze assigned lead",
                    {"message": message},
                )

                if state.status != "completed":
                    raise RuntimeError(
                        "Agent execution failed"
                    )

                analysis = state.result

            self.request(
                "POST",
                f"/api/workstation/jobs/{job_id}/complete",
                json={
                    "result": {
                        "worker": worker_name,
                        "mode": (
                            analysis.get("mode", "rules")
                            if isinstance(analysis, dict)
                            else "rules"
                        ),
                        "analysis": analysis,
                        "requires_human_review": True,
                        "proposal_id": proposal_id,
                    }
                },
            )

            if gnome is not None:
                self.announce(job, worker_name, analysis, proposal_id)

            business_id = job.get("business_id")

            if isinstance(business_id, int) and business_id > 0:
                try:
                    AgentMemory().remember(
                        business_id=business_id,
                        objective=f"{worker_name}: {job['kind']}",
                        status="completed",
                        result={
                            "job_id": job_id,
                            "analysis": analysis,
                        },
                    )
                except Exception:
                    # The business job is already completed.
                    # Memory failure must not trigger another execution.
                    pass

            return {
                "job_id": job_id,
                "status": "completed",
                "analysis": analysis,
            }

        return {"status": "idle"}


def main():
    worker = WorkstationWorker(
        base_url=os.getenv(
            "GNOMEBUSINESS_URL",
            "http://127.0.0.1:8000",
        ),
        token=os.environ["GNOME_AGENT_TOKEN"],
    )

    print(worker.run_once())


if __name__ == "__main__":
    main()
