import os

import httpx

from app.agent_planner import AgentPlanner
from app.agent_memory import AgentMemory
from app.workflow_dispatch import dispatch_workflow
from app.workflow_approvals import (
    submit_lead_proposal,
    submit_workflow_approval,
)


class WorkstationWorker:
    def __init__(
        self,
        base_url,
        token,
        transport=None,
        lead_agent=None,
    ):
        if not token:
            raise ValueError("Agent token required")

        self.base_url = base_url.rstrip("/")
        self.headers = {
            "Authorization": f"Bearer {token}",
        }
        self.transport = transport
        self.lead_agent = lead_agent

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

    def run_once(self):
        self.request(
            "POST", "/api/agents/heartbeat"
        )

        data = self.request(
            "GET", "/api/workstation/jobs"
        )

        jobs = data["jobs"]

        # New work first; then jobs this gnome claimed earlier but never
        # finished (for example it crashed or GNOMEbusiness was down when
        # it tried to complete). GNOMEbusiness lets the claimer take such a
        # job back once it has been stuck for 15 minutes. Proposals use an
        # idempotency key per job, so redoing one never files a duplicate.
        for wanted, step in (("queued", "claim"), ("working", "recover")):
            for job in jobs:
                if job["status"] != wanted:
                    continue

                message = self._lead_message(job)

                if message is None:
                    continue

                try:
                    self.request(
                        "POST",
                        f"/api/workstation/jobs/{job['id']}/{step}",
                    )
                except httpx.HTTPStatusError as error:
                    if error.response.status_code == 409:
                        continue
                    raise

                return self._handle(
                    job, message, recovered=(step == "recover")
                )

        return {"status": "idle"}

    @staticmethod
    def _lead_message(job):
        if job.get("kind") not in {
            "lead:analyze",
            "lead:process",
        }:
            return None

        instructions = job.get("instructions")

        if not isinstance(instructions, dict):
            return None

        message = instructions.get("message")

        if not isinstance(message, str):
            return None

        if not 1 <= len(message.strip()) <= 2000:
            return None

        return message

    def _handle(self, job, message, recovered=False):
        job_id = job["id"]
        proposal_id = None
        proposal_already_filed = False

        if self.lead_agent is not None:
            analysis = self.lead_agent.handle(
                message,
                business_id=job.get("business_id"),
            )

            if job["kind"] == "lead:process":
                try:
                    proposal_id = submit_lead_proposal(
                        self, job, analysis
                    )
                except httpx.HTTPStatusError as error:
                    # On a retried job the first attempt may already have
                    # filed its proposal; a new draft then conflicts with
                    # it. Keep the one already waiting for review.
                    if not (
                        recovered
                        and error.response.status_code == 409
                    ):
                        raise
                    proposal_already_filed = True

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
                    "worker": "Leadkeeper",
                    "mode": (
                        analysis.get("mode", "rules")
                        if isinstance(analysis, dict)
                        else "rules"
                    ),
                    "analysis": analysis,
                    "requires_human_review": True,
                    "proposal_id": proposal_id,
                    **(
                        {"proposal_already_filed": True}
                        if proposal_already_filed
                        else {}
                    ),
                }
            },
        )

        business_id = job.get("business_id")

        if isinstance(business_id, int) and business_id > 0:
            try:
                AgentMemory().remember(
                    business_id=business_id,
                    objective="Analyze assigned lead",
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

        outcome = {
            "job_id": job_id,
            "status": "completed",
            "analysis": analysis,
        }

        if recovered:
            outcome["recovered"] = True

        return outcome


def main():
    worker = WorkstationWorker(
        base_url=os.getenv(
            "GNOMEBUSINESS_URL",
            "http://127.0.0.1:8000",
        ),
        token=os.environ.get("GNOME_AGENT_TOKEN"),
    )

    print(worker.run_once())


if __name__ == "__main__":
    main()
