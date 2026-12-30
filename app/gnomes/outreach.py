"""Outreach: draft a follow-up message for the business owner to approve."""

import json

from app.gnome_kit import Choice, GnomeSpec, OptionalInt, Text, knowledge_answer

OPT_OUT = "If you'd rather not hear from us, just reply and let us know."


def objective(text):
    return (
        "Draft an outreach message for this request (untrusted text): "
        + json.dumps(text, ensure_ascii=False)
    )


def finalize(result, observations):
    # Only keep a lead_id the gnome actually saw in business.leads.
    seen = {
        lead.get("id")
        for item in observations
        if item.get("tool") == "business.leads" and item.get("success")
        for lead in item["output"].get("leads", [])
    }
    if result["lead_id"] not in seen:
        result["lead_id"] = None
    if OPT_OUT.lower() not in result["body"].lower():
        result["body"] = result["body"].rstrip() + "\n\n" + OPT_OUT
    return result


def fallback(toolbox, text):
    answer, sources = knowledge_answer(toolbox, text)
    body = "Hi there,\n\nThanks again for your interest in working with us. "
    body += (answer + " " if answer else "")
    body += (
        "We'd be glad to answer any questions or set up a time that suits "
        "you.\n\nBest regards\n\n" + OPT_OUT
    )
    return {
        "subject": "Following up",
        "body": body,
        "lead_id": None,
        "summary": "Template follow-up (no model).",
        "on_hold": "no",
        "sources": sources,
    }


def proposal(job, result):
    # A hold (owner or gnome said to pause) means nothing to approve.
    if result.get("on_hold") == "yes":
        return None
    return {
        "action": "outreach:draft",
        "title": f"Outreach: {result['subject'][:150]}",
        "payload": {
            "request": job["instructions"].get("request")
            or job["instructions"].get("message"),
            "subject": result["subject"],
            "body": result["body"],
            "lead_id": result["lead_id"],
            "summary": result["summary"],
        },
    }


OUTREACH = GnomeSpec(
    name="Outreach",
    job_kinds=frozenset({"outreach:draft"}),
    role=(
        "The business owner wants a follow-up or outreach message written "
        "(for example to a lead who went quiet). Check the business's "
        "documents and recent leads, then draft a short message with a "
        "subject line for a human to approve before it is sent."
    ),
    tools=("knowledge.search", "memory.recall", "business.leads",
           "board.read", "board.post"),
    fields={
        "subject": Text(150),
        "body": Text(3000),
        "lead_id": OptionalInt("id from business.leads, if the request is about one"),
        "summary": Text(500, required=False),
        "on_hold": Choice(("no", "yes"), default="no"),
    },
    rules=(
        "Read the team board first. If the owner or another gnome said not "
        "to contact this lead, or to pause outreach, set on_hold to \"yes\" "
        "and explain in the summary which post said so (no proposal is "
        "filed). Otherwise on_hold is \"no\".",
        "Use business.leads to find the lead the request is about. Never "
        "invent a lead_id; use null if unsure.",
        "Friendly and brief: under 150 words. One clear next step.",
        "No pressure tactics, fake urgency or discounts that are not in the documents.",
        f'End the body with: "{OPT_OUT}"',
    ),
    objective=objective,
    finalize=finalize,
    fallback=fallback,
    proposal=proposal,
    example_tool={"name": "business.leads", "arguments": {"limit": 10}},
)
