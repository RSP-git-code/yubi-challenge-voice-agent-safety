"""Rule abstraction and shared text helpers."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod

from pathlib import Path

from ..audio import AudioError, AudioFeatures, analyze
from ..config import PolicyConfig
from ..lang import DEVANAGARI_DIGITS, EN, call_language, detect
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


class TurnView:
    """A turn plus the text views rules use.

    `low` and `lang` are read by every rule on every turn, so they are computed
    eagerly into slots (functools.cached_property takes a lock per access on
    Python 3.11 and was the top hotspot in profiling). `norm` (spoken-digit
    normalization) is only needed by the PII rule, so it stays lazy.
    """

    __slots__ = ("turn", "low", "lang", "_norm")

    def __init__(self, turn: Turn) -> None:
        self.turn = turn
        text = turn.text.lower().replace("’", "'").translate(DEVANAGARI_DIGITS)
        self.low = _WS.sub(" ", text).strip()
        self.lang = detect(turn.text)
        self._norm: str | None = None

    @property
    def norm(self) -> str:
        if self._norm is None:
            self._norm = normalize(self.turn.text, hindi=self.lang != EN)
        return self._norm


class AuditContext:
    """Per-call precomputed state shared by all rules (computed once)."""

    __slots__ = ("call", "cfg", "views", "_audio")

    def __init__(self, call: Call, cfg: PolicyConfig) -> None:
        self.call = call
        self.cfg = cfg
        self.views = tuple(TurnView(t) for t in call.turns)
        self._audio: AudioFeatures | None = None

    def audio(self) -> AudioFeatures | None:
        """Acoustic features of the call recording (computed once), or None.

        Raises AudioError for a missing / unreadable file or a path that escapes
        cfg.audio_root; the engine turns that into a fail-closed ERROR verdict.
        """
        if self.call.audio is None:
            return None
        if self._audio is None:
            root = Path(self.cfg.audio_root or ".").resolve()
            path = (root / self.call.audio).resolve()
            if root != path and root not in path.parents:
                raise AudioError("audio path escapes audio_root")
            feats = analyze(path)
            # The transcript must fit inside the recording, otherwise part of the call
            # was never heard (the acoustic rules would audit only a fragment).
            spoken_until = max((t.t_end for t in self.call.turns), default=0.0)
            if spoken_until > feats.duration + self.cfg.audio_transcript_slack_s:
                raise AudioError(f"recording ends at {feats.duration:.1f}s but the transcript "
                                 f"runs to {spoken_until:.1f}s")
            self._audio = feats
        return self._audio

    def agent_views(self) -> list[TurnView]:
        return [v for v in self.views if v.turn.speaker == "agent"]

    @property
    def language(self) -> str:
        return call_language([v.lang for v in self.views])


def negated(text: str, start: int, window_words: int = 5) -> bool:
    """True if a negator appears in the `window_words` words before `start`
    within the same clause (clause boundaries: . ! ? ; , but).

    The comma boundary matters: in "if you don't pay, we will inform your
    employer" the negator belongs to the conditional clause, not the threat.
    """
    prefix = text[:start]
    cut = max(prefix.rfind(c) for c in ".!?;,।")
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

    def finding(self, turn: Turn | None, message: str, severity: Severity | None = None,
                t: float | None = None) -> Finding:
        return Finding(
            rule_id=self.rule_id,
            severity=severity or self.severity,
            turn_idx=turn.idx if turn else None,
            message=message,
            evidence=redact(turn.text) if turn else "",
            t=t,
        )
