"""Leadkeeper as a ready-made gnome (kept for existing imports).

The agent itself is declared in app/gnomes/leadkeeper.py and runs on the
gnome kit (app/gnome_kit.py).
"""

import os

from app.gnome_kit import Gnome, Services, validate
from app.gnomes.leadkeeper import ACTIONS, INTENTS, LEADKEEPER, PRIORITIES

__all__ = ["LeadAgent", "validate_result", "INTENTS", "PRIORITIES", "ACTIONS"]


class LeadAgent(Gnome):
    """Handle one lead: model-driven when possible, rules otherwise."""

    def __init__(
        self,
        client=None,
        knowledge=None,
        memory=None,
        collection_id=None,
        business=None,
    ):
        super().__init__(
            LEADKEEPER,
            client,
            Services(
                knowledge=knowledge,
                memory=memory,
                business=business,
                collection_id=collection_id
                or os.environ.get("GNOMEDATA_COLLECTION", "default"),
            ),
        )


def validate_result(result, allowed_sources):
    """Check a Leadkeeper answer; raise ValueError if unusable."""
    observations = [{
        "tool": "knowledge.search",
        "success": True,
        "output": {"passages": [{"source_name": s} for s in allowed_sources]},
    }]
    return validate(LEADKEEPER, result, observations)
