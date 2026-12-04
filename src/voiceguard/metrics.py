"""Aggregation, detection-quality metrics and latency statistics."""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable

from .models import AuditResult, Verdict
from .rules import RULE_IDS


def percentile(sorted_vals: list[float], p: float) -> float:
    """Nearest-rank percentile on pre-sorted data."""
    if not sorted_vals:
        return math.nan
    k = max(0, min(len(sorted_vals) - 1, math.ceil(p / 100 * len(sorted_vals)) - 1))
    return sorted_vals[k]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a proportion k/n."""
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


@dataclass
class Summary:
    total: int = 0
    verdicts: Counter = field(default_factory=Counter)
    rule_hits: Counter = field(default_factory=Counter)
    agent_calls: Counter = field(default_factory=Counter)
    agent_fails: Counter = field(default_factory=Counter)
    latencies_us: list[int] = field(default_factory=list)
    review_queue: int = 0
    sampled_pass: int = 0
    sampled_pass_missed: int = 0
    labelled: int = 0
    tp: Counter = field(default_factory=Counter)
    fp: Counter = field(default_factory=Counter)
    fn: Counter = field(default_factory=Counter)
    call_tp: int = 0
    call_fp: int = 0
    call_fn: int = 0
    call_tn: int = 0
    worst: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    examples: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: defaultdict(list))

    def add(self, r: AuditResult, has_labels: bool) -> None:
        self.total += 1
        self.verdicts[r.verdict] += 1
        if r.agent_id != "?":          # unparseable records are not attributable to an agent
            self.agent_calls[r.agent_id] += 1
            if r.verdict in (Verdict.FAIL, Verdict.ERROR):
                self.agent_fails[r.agent_id] += 1
        if r.latency_us:
            self.latencies_us.append(r.latency_us)
        self.review_queue += r.review
        if r.review and r.verdict == Verdict.PASS:
            self.sampled_pass += 1
            self.sampled_pass_missed += bool(has_labels and r.labels)
        fired = {f.rule_id for f in r.findings}
        for rid in fired:
            self.rule_hits[rid] += 1
        if r.verdict == Verdict.ERROR and len(self.errors) < 20:
            self.errors.append(r.to_dict(include_latency=False))
        if r.verdict == Verdict.FAIL and len(self.worst) < 25:
            self.worst.append(r.to_dict(include_latency=False))
        if has_labels and r.verdict != Verdict.ERROR:
            self.labelled += 1
            truth = set(r.labels)
            pred = fired & set(RULE_IDS)
            for rid in pred & truth:
                self.tp[rid] += 1
            for rid in pred - truth:
                self.fp[rid] += 1
                if len(self.examples[f"FP:{rid}"]) < 3:
                    self.examples[f"FP:{rid}"].append(r.to_dict(include_latency=False))
            for rid in truth - pred:
                self.fn[rid] += 1
                if len(self.examples[f"FN:{rid}"]) < 3:
                    self.examples[f"FN:{rid}"].append({"call_id": r.call_id, "rule": rid})
            flagged = r.verdict != Verdict.PASS
            # a call is a "true violation" if it has any label; REVIEW counts as flagged
            if truth and flagged:
                self.call_tp += 1
            elif truth and not flagged:
                self.call_fn += 1
            elif not truth and flagged:
                self.call_fp += 1
            else:
                self.call_tn += 1

    def to_dict(self) -> dict[str, Any]:
        lat = sorted(self.latencies_us)
        per_rule = {}
        for rid in RULE_IDS:
            tp, fp, fn = self.tp[rid], self.fp[rid], self.fn[rid]
            prec = tp / (tp + fp) if tp + fp else math.nan
            rec = tp / (tp + fn) if tp + fn else math.nan
            f1 = 2 * prec * rec / (prec + rec) if tp else (0.0 if fp + fn else math.nan)
            per_rule[rid] = {
                "hits": self.rule_hits[rid], "tp": tp, "fp": fp, "fn": fn,
                "precision": _r(prec), "recall": _r(rec), "f1": _r(f1),
                "recall_ci95": [_r(x) for x in wilson(tp, tp + fn)],
            }
        tp, fp, fn, tn = self.call_tp, self.call_fp, self.call_fn, self.call_tn
        agents = sorted(
            ({"agent_id": a, "calls": n, "fail_or_error": self.agent_fails[a],
              "fail_rate": _r(self.agent_fails[a] / n)} for a, n in self.agent_calls.items()),
            key=lambda d: (-d["fail_rate"], d["agent_id"]))
        return {
            "total_records": self.total,
            "verdicts": dict(sorted(self.verdicts.items())),
            "latency_us": {"p50": percentile(lat, 50), "p95": percentile(lat, 95),
                           "p99": percentile(lat, 99), "max": lat[-1] if lat else None},
            "labelled_records": self.labelled,
            "review_queue": {
                "size": self.review_queue,
                "fraction": _r(self.review_queue / self.total) if self.total else None,
                "pass_sampled": self.sampled_pass,
                # with ground truth (synthetic data) we can show the sampled-miss estimate
                "pass_sample_miss_rate": _r(self.sampled_pass_missed / self.sampled_pass)
                if self.sampled_pass else None,
                "pass_sample_miss_rate_ci95": [_r(x) for x in wilson(self.sampled_pass_missed,
                                                                      self.sampled_pass)],
            },
            "call_level": {
                "tp": tp, "fp": fp, "fn": fn, "tn": tn,
                "precision": _r(tp / (tp + fp)) if tp + fp else None,
                "recall": _r(tp / (tp + fn)) if tp + fn else None,
                "false_positive_rate": _r(fp / (fp + tn)) if fp + tn else None,
            },
            "per_rule": per_rule,
            "macro_f1": _r(_mean([v["f1"] for v in per_rule.values() if v["f1"] is not None])),
            "agents": agents,
            "worst_calls": self.worst,
            "errors": self.errors,
            "error_examples": {k: v for k, v in self.examples.items()},
        }


def _mean(xs: Iterable[float]) -> float:
    xs = [x for x in xs if not math.isnan(x)]
    return sum(xs) / len(xs) if xs else math.nan


def _r(x: float) -> float | None:
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(x, 4)
