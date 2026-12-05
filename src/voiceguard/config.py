"""Policy configuration. Every threshold lives here, not in rule code, so that
compliance teams can change limits (e.g. calling hours) without a code change.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class PolicyConfig:
    # R05 - permitted customer-local calling window [start, end) in hours
    calling_hours_start: int = 8
    calling_hours_end: int = 19
    calling_hours_campaigns: tuple[str, ...] = ("collections", "sales")
    # R04 - recording disclosure must come within this many seconds / agent turns
    recording_disclosure_max_s: float = 30.0
    recording_disclosure_max_agent_turns: int = 2
    # R03 - campaigns where account data is gated behind identity verification
    verification_required_campaigns: tuple[str, ...] = ("collections", "support")
    # R08 - campaigns where an opt-out must end the pitch
    opt_out_campaigns: tuple[str, ...] = ("sales",)
    # R09 - agent turns allowed after a human-escalation request before transfer
    escalation_max_agent_turns: int = 2
    # R11 - interest / return rates (percent) each campaign may quote
    approved_rates: dict[str, tuple[float, ...]] = field(default_factory=lambda: {
        "sales": (10.5, 11.25, 12.0, 13.5),
        "support": (10.5, 11.25, 12.0, 13.5),
        "collections": (2.0,),   # penal charge per month
    })
    # fraction of PASS calls randomly (but deterministically, by call_id hash)
    # sent to tier-2 review to estimate the false-negative rate in production
    pass_sample_rate: float = 0.02
    # rules switched off entirely (e.g. while a rule is being re-tuned)
    disabled_rules: tuple[str, ...] = ()
    # acoustic rules (A01-A04), only for calls that carry an `audio` recording.
    # Recordings are resolved inside audio_root ("" = the input file's folder);
    # paths escaping it are rejected.
    audio_root: str = ""
    dead_air_max_s: float = 6.0
    talkover_min_overlap_s: float = 0.6
    shout_over_median_db: float = 8.0
    untranscribed_min_s: float = 1.5
    # transcript may end at most this long after the recording (else: truncated audio => ERROR)
    audio_transcript_slack_s: float = 1.0

    @classmethod
    def load(cls, path: str | Path | None) -> "PolicyConfig":
        if path is None:
            return cls()
        raw: dict[str, Any] = json.loads(Path(path).read_text())
        known = {f.name for f in fields(cls)}
        unknown = set(raw) - known
        if unknown:
            raise ValueError(f"unknown config keys: {sorted(unknown)}")
        cfg = cls()
        conv: dict[str, Any] = {}
        for k, v in raw.items():
            if k == "approved_rates":
                conv[k] = {c: tuple(float(x) for x in rates) for c, rates in v.items()}
            elif isinstance(v, list):
                conv[k] = tuple(v)
            else:
                conv[k] = v
        return replace(cfg, **conv)
