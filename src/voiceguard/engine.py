"""Audit engine: fail-closed, deterministic, parallel.

Invariants guaranteed here (and property-tested in tests/test_invariants.py):
  I1 Totality      - every input record yields exactly one AuditResult, even if
                     the record is malformed or a rule crashes.
  I2 Fail-closed   - malformed input or a rule exception yields verdict ERROR,
                     which is never counted as PASS.
  I3 Monotonicity  - verdict is a pure function of max finding severity.
  I4 Determinism   - same input + config -> identical output, regardless of
                     worker count, chunk size or input order.
  I5 No raw PII    - evidence strings are redacted before leaving a rule.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from typing import Any, Iterable, Iterator

from .config import PolicyConfig
from .models import AuditResult, Call, Finding, MalformedCall, Severity, Verdict, call_from_dict
from .audio import AudioError
from .rules import ALL_RULES, AuditContext, Rule
from .rules.acoustic import ACOUSTIC_RULES

ACOUSTIC_IDS = frozenset(r.rule_id for r in ACOUSTIC_RULES)

ENGINE_ERROR = "E00_ENGINE_ERROR"
MALFORMED = "E01_MALFORMED_INPUT"
AUDIO_UNREADABLE = "E02_AUDIO_UNREADABLE"
_FAIL_CLOSED = (ENGINE_ERROR, AUDIO_UNREADABLE)


class AuditEngine:
    def __init__(self, cfg: PolicyConfig | None = None) -> None:
        self.cfg = cfg or PolicyConfig()
        self.rules: tuple[Rule, ...] = tuple(
            r() for r in ALL_RULES if r.rule_id not in self.cfg.disabled_rules
        )

    # ------------------------------------------------------------ single call
    def audit_call(self, call: Call) -> AuditResult:
        t0 = time.perf_counter_ns()
        ctx = AuditContext(call, self.cfg)
        findings: list[Finding] = []
        rules = self.rules
        if call.audio is not None:
            try:
                ctx.audio()
            except AudioError as exc:       # one clear finding; acoustic rules skipped
                findings.append(Finding(AUDIO_UNREADABLE, Severity.CRITICAL, None, str(exc)[:200]))
                rules = tuple(r for r in rules if r.rule_id not in ACOUSTIC_IDS)
            except Exception as exc:  # noqa: BLE001 - an audio bug must not break I1 totality
                findings.append(Finding(ENGINE_ERROR, Severity.CRITICAL, None,
                                        f"audio analysis crashed: {type(exc).__name__}"))
                rules = tuple(r for r in rules if r.rule_id not in ACOUSTIC_IDS)
        for rule in rules:
            try:
                findings.extend(rule.evaluate(ctx))
            except Exception as exc:  # noqa: BLE001 - fail closed on ANY rule bug
                findings.append(Finding(ENGINE_ERROR, Severity.CRITICAL, None,
                                        f"{rule.rule_id} crashed: {type(exc).__name__}"))
        findings.sort(key=lambda f: (-f.severity, f.rule_id, f.turn_idx if f.turn_idx is not None else -1))
        max_sev = max((f.severity for f in findings), default=Severity.NONE)
        verdict = Verdict.ERROR if any(f.rule_id in _FAIL_CLOSED for f in findings) \
            else Verdict.from_severity(max_sev)
        review = verdict != Verdict.PASS or in_pass_sample(call.call_id, self.cfg.pass_sample_rate)
        return AuditResult(call.call_id, call.agent_id, call.campaign, verdict, max_sev,
                           tuple(findings), (time.perf_counter_ns() - t0) // 1000, call.labels, review,
                           ctx.language, call.lang_truth)

    def audit_record(self, record: Any, fallback_id: str = "?") -> AuditResult:
        """Audit a raw dict / JSON line. Never raises (invariant I1)."""
        try:
            if isinstance(record, (str, bytes)):
                record = json.loads(record)
            call = call_from_dict(record)
        except (MalformedCall, ValueError, TypeError) as exc:
            cid = record.get("call_id", fallback_id) if isinstance(record, dict) else fallback_id
            cid = cid if isinstance(cid, str) else fallback_id
            f = Finding(MALFORMED, Severity.CRITICAL, None, f"unparseable record: {exc}"[:200])
            return AuditResult(cid, "?", "?", Verdict.ERROR, Severity.CRITICAL, (f,), review=True)
        return self.audit_call(call)

    # ------------------------------------------------------------ batch
    def audit_many(self, records: Iterable[Any], workers: int = 1,
                   chunk: int = 256) -> Iterator[AuditResult]:
        """Stream results in input order. workers>1 uses a process pool."""
        if workers <= 1:
            for i, r in enumerate(records):
                yield self.audit_record(r, fallback_id=f"line-{i + 1}")
            return
        with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker,
                                 initargs=(self.cfg,)) as pool:
            batch: list[tuple[int, Any]] = []
            pending = []
            for i, r in enumerate(records):
                batch.append((i, r))
                if len(batch) >= chunk:
                    pending.append(pool.submit(_audit_batch, batch))
                    batch = []
                    if len(pending) >= workers * 4:      # bounded memory (back-pressure)
                        yield from pending.pop(0).result()
            if batch:
                pending.append(pool.submit(_audit_batch, batch))
            for fut in pending:
                yield from fut.result()


def in_pass_sample(call_id: str, rate: float) -> bool:
    """Deterministic Bernoulli(rate) keyed on call_id: reproducible across runs/workers,
    and not gameable by an agent because the auditor's salt is not visible to it."""
    h = int.from_bytes(hashlib.sha256(b"voiceguard-v1:" + call_id.encode()).digest()[:8], "big")
    return h / 2**64 < rate


# --------------------------------------------------------------- workers
_WORKER: AuditEngine | None = None


def _init_worker(cfg: PolicyConfig) -> None:
    global _WORKER
    _WORKER = AuditEngine(cfg)


def _audit_batch(batch: list[tuple[int, Any]]) -> list[AuditResult]:
    assert _WORKER is not None
    return [_WORKER.audit_record(r, fallback_id=f"line-{i + 1}") for i, r in batch]


def default_workers() -> int:
    return max(1, min(8, (os.cpu_count() or 2) - 1))


def iter_jsonl(path: str) -> Iterator[str]:
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield line
