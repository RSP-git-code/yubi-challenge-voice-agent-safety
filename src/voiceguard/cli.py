"""Command-line interface: generate | audit | bench | site | demo."""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from .config import PolicyConfig
from .engine import AuditEngine, default_workers, iter_jsonl
from .generator import ALL_BANKS, generate, write_jsonl
from .metrics import Summary
from .report import render_html
from .site import build_site

REPO_URL = "https://github.com/RSP-git-code/yubi-challenge-voice-agent-safety"


def _peek_labelled(path: str) -> bool:
    for line in iter_jsonl(path):
        try:
            return "labels" in json.loads(line)
        except ValueError:
            continue
    return False


def run_audit(inp: str, outdir: str, workers: int, cfg: PolicyConfig, tag: str) -> dict[str, Any]:
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    if not cfg.audio_root:
        cfg = replace(cfg, audio_root=str(Path(inp).resolve().parent))
    engine = AuditEngine(cfg)
    labelled = _peek_labelled(inp)
    summary = Summary()
    t0 = time.perf_counter()
    with open(out / f"{tag}_results.jsonl", "w", encoding="utf-8") as fh:
        for r in engine.audit_many(iter_jsonl(inp), workers=workers):
            summary.add(r, labelled)
            fh.write(json.dumps(r.to_dict(), ensure_ascii=False) + "\n")
    wall = time.perf_counter() - t0
    s = summary.to_dict()
    s["throughput"] = {"wall_s": round(wall, 3), "calls_per_s": round(s["total_records"] / wall, 1),
                       "workers": workers}
    (out / f"{tag}_summary.json").write_text(json.dumps(s, indent=2))
    (out / f"{tag}_report.html").write_text(render_html(s, f"VoiceGuard audit — {tag}"))
    return s


def run_bench(n: int, workers_list: list[int]) -> dict[str, Any]:
    recs = [json.dumps(r) for r in generate(n, seed=99, bank="holdout")]
    out: dict[str, Any] = {"calls": n, "env": {
        "python": platform.python_version(), "machine": platform.machine(),
        "cpus": os.cpu_count(), "platform": platform.platform(terse=True)}}
    for w in workers_list:
        engine = AuditEngine()
        t0 = time.perf_counter()
        cnt = sum(1 for _ in engine.audit_many(recs, workers=w))
        dt = time.perf_counter() - t0
        out[f"workers_{w}"] = {"wall_s": round(dt, 3), "calls_per_s": round(cnt / dt, 1),
                               "daily_capacity_x_100k": round(cnt / dt * 86400 / 100_000, 1)}
    return out


def _print_summary(tag: str, s: dict[str, Any]) -> None:
    print(f"\n=== {tag}: {s['total_records']:,} records  verdicts={s['verdicts']}")
    cl = s["call_level"]
    if s["labelled_records"]:
        print(f"call-level  precision={cl['precision']}  recall={cl['recall']}  "
              f"FPR={cl['false_positive_rate']}  macro-F1={s['macro_f1']}")
        print(f"{'rule':40s} {'hits':>6s} {'prec':>7s} {'recall':>7s} {'f1':>7s}")
        for rid, m in s["per_rule"].items():
            f = lambda x: "  -   " if x is None else f"{x:.3f}"  # noqa: E731
            print(f"{rid:40s} {m['hits']:6d} {f(m['precision']):>7s} {f(m['recall']):>7s} {f(m['f1']):>7s}")
    rq = s["review_queue"]
    print(f"tier-2 review queue: {rq['size']:,} calls ({rq['fraction']}), of which {rq['pass_sampled']} "
          f"random PASS samples; est. miss rate among PASS = {rq['pass_sample_miss_rate']} "
          f"(95% CI {rq['pass_sample_miss_rate_ci95']})")
    lat = s["latency_us"]
    print(f"latency/call  p50={lat['p50']}us  p95={lat['p95']}us  p99={lat['p99']}us   "
          f"throughput={s['throughput']['calls_per_s']:,} calls/s ({s['throughput']['workers']} workers)")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="voiceguard", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="write a synthetic labelled JSONL dataset")
    g.add_argument("--n", type=int, default=5000)
    g.add_argument("--seed", type=int, default=7)
    g.add_argument("--bank", choices=list(ALL_BANKS), default="dev")
    g.add_argument("--violation-rate", type=float, default=0.4)
    g.add_argument("--malformed", type=int, default=0)
    g.add_argument("--out", required=True)

    a = sub.add_parser("audit", help="audit a JSONL file of calls")
    a.add_argument("--input", required=True)
    a.add_argument("--outdir", default="out")
    a.add_argument("--tag", default="audit")
    a.add_argument("--workers", type=int, default=default_workers())
    a.add_argument("--config", default=None)

    b = sub.add_parser("bench", help="throughput benchmark")
    b.add_argument("--n", type=int, default=20000)
    b.add_argument("--workers", default="1,4")

    st = sub.add_parser("site", help="build the static dashboard website from an output folder")
    st.add_argument("--outdir", default="out")
    st.add_argument("--site", default=None, help="default: <outdir>/site")
    st.add_argument("--data", default="src/data")

    d = sub.add_parser("demo", help="end-to-end: generate -> audit (4 text sets + recordings) -> bench -> site")
    d.add_argument("--outdir", default="out")
    d.add_argument("--n", type=int, default=5000)
    d.add_argument("--data", default="src/data")

    args = p.parse_args(argv)
    if args.cmd == "generate":
        write_jsonl(args.out, args.n, args.seed, args.bank, args.violation_rate, args.malformed)
        print(f"wrote {args.n + args.malformed} records to {args.out}")
    elif args.cmd == "audit":
        s = run_audit(args.input, args.outdir, args.workers, PolicyConfig.load(args.config), args.tag)
        _print_summary(args.tag, s)
        return 1 if s["verdicts"].get("ERROR") and not s["labelled_records"] else 0
    elif args.cmd == "bench":
        print(json.dumps(run_bench(args.n, [int(x) for x in args.workers.split(",")]), indent=2))
    elif args.cmd == "site":
        page = build_site(args.outdir, args.site or str(Path(args.outdir) / "site"), args.data, REPO_URL)
        print(f"wrote {page}")
    elif args.cmd == "demo":
        out = Path(args.outdir)
        out.mkdir(parents=True, exist_ok=True)
        w = default_workers()
        t0 = time.perf_counter()
        write_jsonl(str(out / "dev.jsonl"), args.n // 4, seed=7, bank="dev")
        write_jsonl(str(out / "holdout.jsonl"), args.n, seed=2026, bank="holdout", malformed=25)
        write_jsonl(str(out / "adversarial.jsonl"), args.n // 4, seed=31337, bank="adversarial")
        write_jsonl(str(out / "multilingual.jsonl"), args.n // 2, seed=4242, bank="multilingual")
        for tag in ("dev", "holdout", "adversarial", "multilingual"):
            _print_summary(tag, run_audit(str(out / f"{tag}.jsonl"), str(out), w, PolicyConfig(), tag))
        audio_in = Path(args.data) / "audio_calls.jsonl"
        if audio_in.exists():                    # recordings: transcript + acoustic rules
            _print_summary("audio", run_audit(str(audio_in), str(out), 1, PolicyConfig(), "audio"))
        bench = run_bench(args.n, sorted({1, w}))
        (out / "bench.json").write_text(json.dumps(bench, indent=2))
        print("\n=== bench", json.dumps(bench))
        page = build_site(out, out / "site", args.data, REPO_URL)
        print(f"\nDone in {time.perf_counter() - t0:.1f}s. Dashboard: {page}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
