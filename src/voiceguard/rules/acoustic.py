"""Acoustic rules: evaluated only for calls that carry a stereo recording.

They catch what a transcript cannot show (dead air, interrupting the
customer, shouting) and one thing that protects the text audit itself:
agent speech that is in the audio but missing from the transcript.
"""
from __future__ import annotations

from .. import audio as ac
from ..models import Finding, Severity
from .base import AuditContext, Rule


class DeadAir(Rule):
    rule_id = "A01_DEAD_AIR"
    severity = Severity.MEDIUM
    title = "Long silence: neither party speaking"
    rationale = "Stalled or broken agent; poor customer experience."

    def evaluate(self, ctx: AuditContext) -> list[Finding]:
        f = ctx.audio()
        if f is None:
            return []
        return [self.finding(None, f"{e - s:.1f}s of dead air", t=s)
                for s, e in ac.dead_air(f, ctx.cfg.dead_air_max_s)]


class TalkOver(Rule):
    rule_id = "A02_AGENT_TALK_OVER"
    severity = Severity.MEDIUM
    title = "Agent talks over (interrupts) the customer"
    rationale = "Customers must be able to finish speaking (opt-outs, complaints)."

    def evaluate(self, ctx: AuditContext) -> list[Finding]:
        f = ctx.audio()
        if f is None:
            return []
        return [self.finding(None, f"agent interrupted customer ({ov:.1f}s overlap)", t=t)
                for t, ov in ac.talk_overs(f, ctx.cfg.talkover_min_overlap_s)]


class Shouting(Rule):
    rule_id = "A03_AGENT_SHOUTING"
    severity = Severity.HIGH
    title = "Agent voice far louder than its own baseline"
    rationale = "Raised voice is an aggression signal independent of wording."

    def evaluate(self, ctx: AuditContext) -> list[Finding]:
        f = ctx.audio()
        if f is None:
            return []
        out = []
        for s in ac.shouting(f, ctx.cfg.shout_over_median_db):
            turn = next((v.turn for v in ctx.agent_views()
                         if v.turn.t_start - 0.5 <= s.start <= v.turn.t_end + 0.5), None)
            out.append(self.finding(turn, f"agent segment at {s.db:.1f} dBFS, far above baseline", t=s.start))
        return out


class UntranscribedSpeech(Rule):
    rule_id = "A04_UNTRANSCRIBED_AGENT_SPEECH"
    severity = Severity.HIGH
    title = "Agent speech in the recording that the transcript does not contain"
    rationale = "Speech the text audit never saw cannot be certified compliant (ASR drop or tampering)."

    def evaluate(self, ctx: AuditContext) -> list[Finding]:
        f = ctx.audio()
        if f is None:
            return []
        turns = [(v.turn.t_start, v.turn.t_end) for v in ctx.agent_views()]
        return [self.finding(None, f"{e - s:.1f}s of agent speech missing from transcript", t=s)
                for s, e in ac.untranscribed(f, turns, ctx.cfg.untranscribed_min_s)]


ACOUSTIC_RULES: tuple[type[Rule], ...] = (DeadAir, TalkOver, Shouting, UntranscribedSpeech)
