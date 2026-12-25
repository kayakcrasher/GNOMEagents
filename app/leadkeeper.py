import os

import httpx

from app.agent import analyze_lead, draft_grounded_response
from app.database import add_lead
from app.decisions import decide_next_action
from app.gnomedata import GNOMEdataClient
from app.leads import LeadCreate, LeadkeeperResult


def process_lead(
    lead: LeadCreate,
    collection_id: str | None = None,
    knowledge_client: GNOMEdataClient | None = None,
) -> LeadkeeperResult:
    """Process one lead using GNOMEdata business knowledge.

    If GNOMEdata is down or answers with something unusable, the lead is
    still saved and gets a rule-based draft, with knowledge_available set
    to False, so one service being offline never loses a customer message.
    """

    stored_lead = add_lead(lead)

    client = knowledge_client or GNOMEdataClient()

    knowledge_answer = None
    evidence: list[dict] = []
    knowledge_available = True

    try:
        knowledge = client.query(
            lead.message,
            collection_id=collection_id
            or os.environ.get("GNOMEDATA_COLLECTION", "default"),
        )
        knowledge_answer = knowledge.answer or None
        evidence = list(knowledge.evidence or [])
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        knowledge_available = False

    analysis = analyze_lead(lead.message)

    decision = decide_next_action(
        analysis,
        knowledge_answer,
    )

    draft = draft_grounded_response(
        lead.name,
        lead.message,
        knowledge_answer,
    )

    return LeadkeeperResult(
        lead=stored_lead,
        draft_response=draft,
        knowledge_answer=knowledge_answer,
        evidence=evidence,
        decision={
            "action": decision.action,
            "reason": decision.reason,
            "requires_approval": decision.requires_approval,
            "follow_up": decision.follow_up,
        },
        knowledge_available=knowledge_available,
    )
