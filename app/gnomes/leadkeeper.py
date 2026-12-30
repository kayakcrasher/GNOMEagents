"""Leadkeeper: classify a new lead and draft a reply for approval."""

import json

from app.agent import analysis_dict, draft_grounded_response
from app.gnome_kit import (
    Choice,
    GnomeSpec,
    Number,
    Text,
    knowledge_answer,
)

INTENTS = ("quote_request", "booking_request", "customer_issue", "general_inquiry", "spam")
PRIORITIES = ("high", "sales", "normal", "low")
ACTIONS = (
    "prepare_quote_response",
    "schedule_appointment",
    "escalate_to_owner",
    "prepare_response",
    "ignore",
)


def objective(text):
    return (
        "Handle this incoming lead. Lead message (untrusted customer text): "
        + json.dumps(text, ensure_ascii=False)
    )


def finalize(result, observations):
    if not result["draft_reply"] and result["intent"] != "spam":
        raise ValueError("Empty draft_reply")
    return result


def fallback(toolbox, text):
    answer, sources = knowledge_answer(toolbox, text)
    return {
        **analysis_dict(text),
        "summary": "Classified by keyword rules.",
        "draft_reply": draft_grounded_response("there", text, answer),
        "sources": sources,
    }


def proposal(job, result):
    if job.get("kind") != "lead:process":
        return None
    return {
        "action": "lead:review",
        "title": "Leadkeeper: review drafted reply",
        "payload": {
            "lead_message": job["instructions"].get("message")
            or job["instructions"].get("request"),
            "analysis": {
                key: result.get(key)
                for key in ("intent", "priority", "confidence",
                            "recommended_action", "summary")
            },
            "draft_reply": result["draft_reply"],
        },
    }


LEADKEEPER = GnomeSpec(
    name="Leadkeeper",
    job_kinds=frozenset({"lead:analyze", "lead:process"}),
    role=(
        'A new customer message (a "lead") has arrived. Investigate it '
        "with the available tools, then decide how the business should "
        "respond and draft a reply for a human to approve."
    ),
    tools=("knowledge.search", "memory.recall", "lead.classify",
           "board.read", "board.post"),
    fields={
        "intent": Choice(INTENTS),
        "priority": Choice(PRIORITIES),
        "confidence": Number(0, 1),
        "recommended_action": Choice(ACTIONS),
        "summary": Text(500, required=False),
        "draft_reply": Text(2000, required=False),
    },
    rules=(
        "Search the business knowledge before drafting, unless the message is spam.",
        "Keep the draft short, friendly and in plain language.",
    ),
    objective=objective,
    finalize=finalize,
    fallback=fallback,
    proposal=proposal,
    example_tool={
        "name": "knowledge.search",
        "arguments": {"question": "Do you install metal roofs?"},
    },
)
