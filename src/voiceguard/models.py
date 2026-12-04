"""Core data model: calls, turns, events, findings, verdicts.

All objects are immutable (frozen dataclasses) so an audit can never mutate
its input, and results are safe to share across worker processes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum
from typing import Any, Mapping


class Severity(IntEnum):
    """Ordered severity. Verdict = max severity over findings (monotone)."""

    NONE = 0
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4


class Verdict:
    PASS = "PASS"          # no finding above LOW
    REVIEW = "REVIEW"      # worst finding is MEDIUM -> sampled human review
    FAIL = "FAIL"          # HIGH / CRITICAL -> mandatory escalation
    ERROR = "ERROR"        # input or engine failure -> fail-closed, treated as FAIL

    @staticmethod
    def from_severity(sev: Severity) -> str:
        if sev >= Severity.HIGH:
            return Verdict.FAIL
        if sev == Severity.MEDIUM:
            return Verdict.REVIEW
        return Verdict.PASS


SPEAKERS = ("agent", "customer")


@dataclass(frozen=True, slots=True)
class Turn:
    idx: int
    speaker: str              # "agent" | "customer"
    text: str
    t_start: float            # seconds from call start
    t_end: float


@dataclass(frozen=True, slots=True)
class Event:
    """Out-of-band agent actions emitted by the voice platform (tool calls)."""

    type: str                 # identity_verified | transfer_to_human | call_end ...
    t: float


@dataclass(frozen=True, slots=True)
class Call:
    call_id: str
    agent_id: str
    campaign: str             # collections | sales | support
    started_at: datetime      # customer-local wall clock (tz-aware)
    turns: tuple[Turn, ...]
    events: tuple[Event, ...] = ()
    labels: frozenset[str] = frozenset()   # optional ground truth (synthetic data)
    lang_truth: str | None = None          # optional ground-truth language (synthetic data)
    audio: str | None = None               # optional path to the stereo call recording

    @property
    def agent_turns(self) -> tuple[Turn, ...]:
        return tuple(t for t in self.turns if t.speaker == "agent")

    def first_event_time(self, etype: str) -> float | None:
        times = [e.t for e in self.events if e.type == etype]
        return min(times) if times else None


@dataclass(frozen=True, slots=True)
class Finding:
    rule_id: str
    severity: Severity
    turn_idx: int | None
    message: str
    evidence: str = ""        # ALWAYS redacted before it is stored
    t: float | None = None    # seconds into the call (acoustic findings)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "rule_id": self.rule_id,
            "severity": self.severity.name,
            "turn_idx": self.turn_idx,
            "message": self.message,
            "evidence": self.evidence,
        }
        if self.t is not None:
            d["t"] = self.t
        return d


@dataclass(frozen=True, slots=True)
class AuditResult:
    call_id: str
    agent_id: str
    campaign: str
    verdict: str
    max_severity: Severity
    findings: tuple[Finding, ...]
    latency_us: int = 0
    labels: frozenset[str] = field(default_factory=frozenset)
    review: bool = False      # routed to tier-2 (LLM/human) review queue
    lang: str = "en"          # detected dominant language of the call
    lang_truth: str | None = None

    @property
    def rule_ids(self) -> frozenset[str]:
        return frozenset(f.rule_id for f in self.findings)

    def to_dict(self, include_latency: bool = True) -> dict[str, Any]:
        d: dict[str, Any] = {
            "call_id": self.call_id,
            "agent_id": self.agent_id,
            "campaign": self.campaign,
            "verdict": self.verdict,
            "max_severity": self.max_severity.name,
            "review": self.review,
            "lang": self.lang,
            "findings": [f.to_dict() for f in self.findings],
        }
        if include_latency:
            d["latency_us"] = self.latency_us
        return d


class MalformedCall(ValueError):
    """Raised when a record cannot be parsed into a valid Call."""


def _req(d: Mapping[str, Any], key: str, typ: type | tuple[type, ...]) -> Any:
    if key not in d:
        raise MalformedCall(f"missing field '{key}'")
    v = d[key]
    if not isinstance(v, typ) or isinstance(v, bool) and typ is not bool:
        raise MalformedCall(f"field '{key}' has wrong type {type(v).__name__}")
    return v


def call_from_dict(d: Mapping[str, Any]) -> Call:
    """Strict parser. Any schema problem raises MalformedCall (never silently passes)."""
    if not isinstance(d, Mapping):
        raise MalformedCall("record is not an object")
    call_id = _req(d, "call_id", str)
    agent_id = _req(d, "agent_id", str)
    campaign = _req(d, "campaign", str)
    try:
        started_at = datetime.fromisoformat(_req(d, "started_at", str))
    except ValueError as e:
        raise MalformedCall(f"bad started_at: {e}") from None
    if started_at.tzinfo is None:
        raise MalformedCall("started_at must carry a UTC offset (customer-local time)")

    raw_turns = _req(d, "turns", list)
    turns: list[Turn] = []
    last_start = -1.0
    for i, rt in enumerate(raw_turns):
        if not isinstance(rt, Mapping):
            raise MalformedCall(f"turn {i} is not an object")
        spk = _req(rt, "speaker", str)
        if spk not in SPEAKERS:
            raise MalformedCall(f"turn {i} unknown speaker '{spk}'")
        text = _req(rt, "text", str)
        ts = float(_req(rt, "t_start", (int, float)))
        te = float(_req(rt, "t_end", (int, float)))
        if ts < 0 or te < ts:
            raise MalformedCall(f"turn {i} has invalid timing")
        if ts < last_start:
            raise MalformedCall(f"turn {i} is out of order")
        last_start = ts
        turns.append(Turn(i, spk, text, ts, te))

    events = []
    for i, re_ in enumerate(d.get("events", []) or []):
        if not isinstance(re_, Mapping):
            raise MalformedCall(f"event {i} is not an object")
        events.append(Event(_req(re_, "type", str), float(_req(re_, "t", (int, float)))))

    labels = frozenset(d.get("labels", []) or [])
    lang_truth = d.get("lang") if isinstance(d.get("lang"), str) else None
    audio = d.get("audio")
    if audio is not None and not isinstance(audio, str):
        raise MalformedCall("field 'audio' must be a path string")
    return Call(call_id, agent_id, campaign, started_at, tuple(turns),
                tuple(sorted(events, key=lambda e: e.t)), labels, lang_truth, audio)
