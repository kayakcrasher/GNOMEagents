import re
from dataclasses import asdict, dataclass

# Friendly phrases that contain a complaint word but are not complaints.
NOT_COMPLAINTS = (
    "no problem",
    "not a problem",
    "no problems",
)


@dataclass
class LeadAnalysis:
    intent: str
    priority: str
    confidence: float
    recommended_action: str


def _mentions(text: str, words: tuple[str, ...]) -> bool:
    """True when any word or phrase appears as a whole word.

    Plain substring matching misread messages: "costume" contains
    "cost" and "estimates" should still count as "estimate".
    """
    return any(
        re.search(rf"\b{re.escape(word)}(s|es)?\b", text)
        for word in words
    )


def analyze_lead(message: str) -> LeadAnalysis:
    text = message.lower()

    for phrase in NOT_COMPLAINTS:
        text = text.replace(phrase, " ")

    quote_words = (
        "quote",
        "estimate",
        "price",
        "cost",
        "how much",
    )

    urgent_words = (
        "urgent",
        "emergency",
        "asap",
        "immediately",
    )

    complaint_words = (
        "complaint",
        "refund",
        "angry",
        "broken",
        "problem",
    )

    if _mentions(text, complaint_words):
        return LeadAnalysis(
            intent="customer_issue",
            priority="high",
            confidence=0.90,
            recommended_action="escalate_to_owner",
        )

    if _mentions(text, quote_words):
        priority = (
            "high"
            if _mentions(text, urgent_words)
            else "sales"
        )

        return LeadAnalysis(
            intent="quote_request",
            priority=priority,
            confidence=0.90,
            recommended_action="prepare_quote_response",
        )

    return LeadAnalysis(
        intent="general_inquiry",
        priority="normal",
        confidence=0.65,
        recommended_action="prepare_response",
    )


def analysis_dict(message: str) -> dict:
    return asdict(analyze_lead(message))


def draft_response(name: str, message: str) -> str:
    analysis = analyze_lead(message)

    if analysis.intent == "quote_request":
        return (
            f"Hi {name}, thanks for reaching out! "
            "We'd be happy to help with your request. "
            "Could you send us a few more details about the job "
            "so we can prepare an estimate?"
        )

    if analysis.intent == "customer_issue":
        return (
            f"Hi {name}, thanks for letting us know. "
            "I've flagged this for the business owner to review. "
            "Someone will follow up with you directly."
        )

    return (
        f"Hi {name}, thanks for reaching out! "
        "We've received your message and will follow up shortly."
    )


def draft_grounded_response(
    name: str,
    message: str,
    knowledge_answer: str | None,
) -> str:
    """Draft a reply using verified GNOMEdata knowledge."""

    analysis = analyze_lead(message)

    if analysis.intent == "customer_issue":
        return (
            f"Hi {name}, thanks for letting us know. "
            "I've flagged this for the business owner to review. "
            "Someone will follow up with you directly."
        )

    if knowledge_answer:
        return (
            f"Hi {name}, thanks for reaching out! "
            f"{knowledge_answer}"
        )

    return draft_response(name, message)
