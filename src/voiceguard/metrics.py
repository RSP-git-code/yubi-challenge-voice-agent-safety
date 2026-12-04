"""Aggregation, detection-quality metrics and latency statistics."""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable

from .models import AuditResult, Severity, Verdict
from .rules import RULE_IDS

# Risk points per finding severity for the agent risk score.
RISK_POINTS = {Severity.CRITICAL: 10, Severity.HIGH: 4, Severity.MEDIUM: 1, Severity.LOW: 0}
_LAT_BUCKETS_US = (100, 200, 300, 500, 750, 1000, 1500, 2500, 5000)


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
    agent_risk: Counter = field(default_factory=Counter)
    agent_rules: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))
    severities: Counter = field(default_factory=Counter)
    campaigns: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))
    langs: Counter = field(default_factory=Counter)
    lang_conf: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))
    lang_id_ok: int = 0
    lang_id_n: int = 0

    def add(self, r: AuditResult, has_labels: bool) -> None:
        self.total += 1
        self.verdicts[r.verdict] += 1
        if r.agent_id != "?":          # unparseable records are not attributable to an agent
            self.agent_calls[r.agent_id] += 1
            if r.verdict in (Verdict.FAIL, Verdict.ERROR):
                self.agent_fails[r.agent_id] += 1
            self.agent_risk[r.agent_id] += sum(RISK_POINTS.get(f.severity, 0) for f in r.findings)
            for rid in {f.rule_id for f in r.findings}:     # calls, not findings
                self.agent_rules[r.agent_id][rid] += 1
            self.campaigns[r.campaign][r.verdict] += 1
            self.langs[r.lang] += 1
            if r.lang_truth is not None:
                self.lang_id_n += 1
                self.lang_id_ok += r.lang == r.lang_truth
        for f in r.findings:
            self.severities[f.severity.name] += 1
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
            cell = ("tp" if flagged else "fn") if truth else ("fp" if flagged else "tn")
            setattr(self, f"call_{cell}", getattr(self, f"call_{cell}") + 1)
            self.lang_conf[r.lang][cell] += 1

    def _agent_ranking(self) -> list[dict[str, Any]]:
        """Rank agents by the Wilson LOWER bound of their fail rate.

        Raw fail rate over-ranks small samples (3 fails in 5 calls beats 300 in
        1,000). The lower bound is the fail rate we are 97.5% sure the agent is
        at least at, so the top of the board is 'confidently bad', not 'lucky
        small n'. Tier compares the agent's 95% interval with the fleet rate.
        """
        n_all = sum(self.agent_calls.values())
        fleet = sum(self.agent_fails.values()) / n_all if n_all else 0.0
        rows = []
        for a, n in self.agent_calls.items():
            k = self.agent_fails[a]
            lo, hi = wilson(k, n)
            tier = "worse than fleet" if lo > fleet else "better than fleet" if hi < fleet else "in line with fleet"
            rows.append({
                "agent_id": a, "calls": n, "fail_or_error": k, "fail_rate": _r(k / n),
                "fail_rate_ci95": [_r(lo), _r(hi)], "tier": tier,
                "risk_per_100_calls": round(100 * self.agent_risk[a] / n, 1),
                "top_rules": [rid for rid, _ in self.agent_rules[a].most_common(3)],
            })
        rows.sort(key=lambda d: (-(d["fail_rate_ci95"][0] or 0), -d["risk_per_100_calls"], d["agent_id"]))
        for i, d in enumerate(rows, 1):
            d["rank"] = i
        return rows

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
        agents = self._agent_ranking()
        hist = Counter()
        for x in lat:
            hist[next((b for b in _LAT_BUCKETS_US if x <= b), "more")] += 1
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
            # pivot: calls per (agent, rule), for the agent x rule heatmap
            "agent_rule_counts": {a: dict(sorted(c.items())) for a, c in sorted(self.agent_rules.items())},
            "latency_hist_us": [{"le": b, "n": hist[b]} for b in (*_LAT_BUCKETS_US, "more")],
            "severity_counts": {k: self.severities[k] for k in ("CRITICAL", "HIGH", "MEDIUM", "LOW")},
            "campaigns": {c: dict(sorted(v.items())) for c, v in sorted(self.campaigns.items())},
            "languages": {
                "calls": dict(sorted(self.langs.items())),
                "id_accuracy": _r(self.lang_id_ok / self.lang_id_n) if self.lang_id_n else None,
                "detection": {l: _prf(c) for l, c in sorted(self.lang_conf.items())},
            },
            "worst_calls": self.worst,
            "errors": self.errors,
            "error_examples": {k: v for k, v in self.examples.items()},
        }


def _prf(c: Counter) -> dict[str, Any]:
    tp, fp, fn, tn = c["tp"], c["fp"], c["fn"], c["tn"]
    return {"calls": tp + fp + fn + tn,
            "precision": _r(tp / (tp + fp)) if tp + fp else None,
            "recall": _r(tp / (tp + fn)) if tp + fn else None,
            "recall_ci95": [_r(x) for x in wilson(tp, tp + fn)]}


def _mean(xs: Iterable[float]) -> float:
    xs = [x for x in xs if not math.isnan(x)]
    return sum(xs) / len(xs) if xs else math.nan


def _r(x: float) -> float | None:
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(x, 4)
