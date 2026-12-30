class WorkflowApprovalError(RuntimeError):
    pass


def submit_workflow_approval(worker, job, workflow):
    """Submit a prepared lead workflow for human review."""

    if job.get("kind") != "lead:process":
        raise WorkflowApprovalError(
            "Unsupported approval workflow"
        )

    if workflow.get("status") != "awaiting_approval":
        raise WorkflowApprovalError(
            "Workflow is not ready for approval"
        )

    result = workflow.get("result")

    if not isinstance(result, dict):
        raise WorkflowApprovalError(
            "Workflow result missing"
        )

    decision = result.get("decision", {})

    if not decision.get("requires_human_review"):
        raise WorkflowApprovalError(
            "Human review was not requested"
        )

    response = worker.request(
        "POST",
        "/api/approvals/proposals",
        json={
            "action": "lead:review",
            "title": "Leadkeeper workflow review",
            "idempotency_key": (
                f"lead:process:job:{job['id']}"
            ),
            "idempotency_key": (
                f"lead:process:job:{job['id']}"
            ),
            "payload": {
                "job_id": job["id"],
                "analysis": result.get("analysis"),
                "decision": decision,
                "requires_human_approval": True,
            },
        },
    )

    if response.get("status") != "pending":
        raise WorkflowApprovalError(
            "Approval proposal not accepted"
        )

    proposal_id = response.get("id")

    if not isinstance(proposal_id, int) or proposal_id < 1:
        raise WorkflowApprovalError(
            "Invalid approval proposal ID"
        )

    return proposal_id



def submit_gnome_proposal(worker, job, proposal, result):
    """File a gnome's proposal for human approval in GNOMEbusiness."""

    if not isinstance(proposal, dict) or not proposal.get("action"):
        raise WorkflowApprovalError("Invalid gnome proposal")

    response = worker.request(
        "POST",
        "/api/approvals/proposals",
        json={
            "action": proposal["action"],
            "title": proposal["title"][:200],
            "idempotency_key": f"{job['kind']}:job:{job['id']}",
            "payload": {
                "job_id": job["id"],
                **proposal.get("payload", {}),
                "sources": result.get("sources", []),
                "gnome": result.get("gnome"),
                "mode": result.get("mode"),
                "model": result.get("model"),
                "requires_human_approval": True,
            },
        },
    )

    if response.get("status") != "pending":
        raise WorkflowApprovalError(
            "Approval proposal not accepted"
        )

    proposal_id = response.get("id")

    if not isinstance(proposal_id, int) or proposal_id < 1:
        raise WorkflowApprovalError(
            "Invalid approval proposal ID"
        )

    return proposal_id
