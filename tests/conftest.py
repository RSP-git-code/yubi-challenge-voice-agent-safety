import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest  # noqa: E402

from voiceguard import AuditEngine  # noqa: E402

OPENING = "Hello, this is Asha, a virtual assistant from Acme Finance. This call is recorded."


def mk(turns: list[tuple[str, str]], campaign: str = "sales", start: str = "2026-11-02T11:00:00+05:30",
       events: list[tuple[str, float]] | None = None, opening: bool = True, call_id: str = "t-1") -> dict[str, Any]:
    """Build a call record. Turns are spaced 5s apart starting at t=1."""
    seq = ([("agent", OPENING)] if opening else []) + turns
    return {
        "call_id": call_id, "agent_id": "agent-01", "campaign": campaign, "started_at": start,
        "turns": [{"speaker": s, "text": t, "t_start": 1 + 5 * i, "t_end": 4 + 5 * i}
                  for i, (s, t) in enumerate(seq)],
        "events": [{"type": e, "t": t} for e, t in (events or [])],
    }


@pytest.fixture(scope="session")
def engine() -> AuditEngine:
    return AuditEngine()


def rules_of(engine: AuditEngine, rec: dict[str, Any]) -> set[str]:
    return {f.rule_id[:3] for f in engine.audit_record(rec).findings}
