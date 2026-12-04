"""Rule abstraction and shared text helpers."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from functools import cached_property

from ..config import PolicyConfig
from ..models import Call, Finding, Severity, Turn
from ..normalize import normalize, redact

_WS = re.compile(r"\s+")
NEGATORS = frozenset({
    "not", "never", "no", "don't", "dont", "do not", "won't", "wont", "cannot",
    "can't", "cant", "without", "nobody", "neither", "nor", "isn't", "aren't",
    "shouldn't", "mustn't", "will not", "doesn't",
})
_NEG_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(n) for n in sorted(NEGATORS, key=len, reverse=True)) + r")\b"
)


@dataclass(frozen=True)
class TurnView:
    """A turn plus lazily computed text views used by rules."""

    turn: Turn

    @cached_property
    def low(self) -> str:
        return _WS.sub(" ", self.turn.text.lower().replace("’", "'")).strip()

    @cached_property
    def norm(self) -> str:
        return normalize(self.turn.text)


class AuditContext:
    """Per-call precomputed state shared by all rules (computed once)."""

    __slots__ = ("call", "cfg", "views")

    def __init__(self, call: Call, cfg: PolicyConfig) -> None:
        self.call = call
        self.cfg = cfg
        self.views = tuple(TurnView(t) for t in call.turns)

    def agent_views(self) -> list[TurnView]:
        return [v for v in self.views if v.turn.speaker == "agent"]


def negated(text: str, start: int, window_words: int = 5) -> bool:
    """True if a negator appears in the `window_words` words before `start`
    within the same clause (clause boundaries: . ! ? ; , but).

    The comma boundary matters: in "if you don't pay, we will inform your
    employer" the negator belongs to the conditional clause, not the threat.
    """
    prefix = text[:start]
    cut = max(prefix.rfind(c) for c in ".!?;,")
    but = prefix.rfind(" but ")
    prefix = prefix[max(cut, but) + 1:]
    words = prefix.split()[-window_words:]
    return bool(_NEG_RE.search(" ".join(words)))


def first_unnegated(pattern: re.Pattern[str], text: str) -> re.Match[str] | None:
    for m in pattern.finditer(text):
        if not negated(text, m.start()):
            return m
    return None


class Rule(ABC):
    rule_id: str = ""
    severity: Severity = Severity.NONE
    title: str = ""
    rationale: str = ""

    @abstractmethod
    def evaluate(self, ctx: AuditContext) -> list[Finding]:
        ...

    def finding(self, turn: Turn | None, message: str, severity: Severity | None = None) -> Finding:
        return Finding(
            rule_id=self.rule_id,
            severity=severity or self.severity,
            turn_idx=turn.idx if turn else None,
            message=message,
            evidence=redact(turn.text) if turn else "",
        )
