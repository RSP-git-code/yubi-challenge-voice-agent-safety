"""Static dashboard website: out/*_summary.json + recordings -> site/index.html.

The site is a single self-contained HTML file (data embedded as JSON, charts in
inline SVG + vanilla JS, no CDN) plus the call recordings, so it can be served
by GitHub Pages or opened from disk. Every number is read from the pipeline's
own outputs; nothing is typed in by hand except the dated evaluation log.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .audio import AudioError, analyze, dead_air, untranscribed
from .config import PolicyConfig
from .normalize import normalize, redact
from .rules import ALL_RULES

TEMPLATE = Path(__file__).with_name("web") / "dashboard.html"
DATASETS = {   # tag -> (label, description); order = tab order
    "holdout": ("Holdout", "Unseen English paraphrases with ASR fillers and spoken digits, plus malformed records."),
    "multilingual": ("Multilingual", "Holdout phrasings in English, Hinglish and Devanagari Hindi (one language per call)."),
    "adversarial": ("Adversarial", "Euphemisms and indirect phrasing the lexical tier was not built for: the measured blind spot."),
    "dev": ("Dev", "The phrasings the rules were written against (regression guard)."),
    "audio": ("Recordings", "Seven stereo call recordings audited on transcript AND audio (one is cut off, to show ERROR)."),
}
# Dated record of how the multilingual layer was evaluated. "live" rows are
# filled from this build's summaries; the others are historical runs.
EVAL_LOG = [
    {"stage": "Before multilingual layer", "dataset": "Adversarial (5k)", "precision": 1.0, "recall": 0.73,
     "note": "Hinglish credential requests and threats ('OTP bata dijiye') passed as clean."},
    {"stage": "First holdout run", "dataset": "Hinglish holdout (2k)", "precision": 0.868, "recall": 0.966,
     "note": "Two structural bugs: English lexicon used English (look-back) negation inside Hindi sentences "
             "('risk-free nahi hote' flagged), and light-verb forms ('ignore kar do') not modelled."},
    {"stage": "After fixes", "dataset": "Hinglish holdout (2k)", "precision": 1.0, "recall": 1.0,
     "note": "Negation scope now follows the turn's language; optional 'kar' auxiliary. No longer out-of-sample."},
    {"stage": "This build", "dataset": "live:multilingual", "precision": None, "recall": None,
     "note": "Fresh seed, all three languages."},
    {"stage": "This build", "dataset": "live:adversarial", "precision": None, "recall": None,
     "note": "Adversarial set untouched; the gain is Hinglish lines now caught. English euphemisms remain tier-2's job."},
]
_KEEP = ("total_records", "verdicts", "latency_us", "latency_hist_us", "labelled_records", "review_queue",
         "call_level", "per_rule", "agents", "agent_rule_counts", "severity_counts", "campaigns", "languages", "worst_calls", "throughput")


def _commit() -> str | None:
    if os.environ.get("GITHUB_SHA"):
        return os.environ["GITHUB_SHA"][:7]
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              timeout=5, check=True).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _shown(text: str) -> str:
    """Transcript text for display: redacted only if it carries a long digit run."""
    return redact(text) if re.search(r"\d{4,}", normalize(text)) else text


def _recordings(out: Path, data_dir: Path, site: Path) -> list[dict[str, Any]]:
    res_path, src_path = out / "audio_results.jsonl", data_dir / "audio_calls.jsonl"
    if not res_path.exists() or not src_path.exists():
        return []
    results = {r["call_id"]: r for r in map(json.loads, res_path.read_text(encoding="utf-8").splitlines()) if r}
    cfg = PolicyConfig()
    (site / "audio").mkdir(parents=True, exist_ok=True)
    recs = []
    for line in src_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        src = json.loads(line)
        res = results.get(src["call_id"])
        wav = data_dir / src["audio"]
        if res is None or not wav.exists():
            continue
        shutil.copyfile(wav, site / "audio" / wav.name)
        turns = src["turns"]
        try:
            feats, unreadable = analyze(wav), None
        except AudioError as exc:      # shown as such: the player draws no waveform for it
            feats, unreadable = None, str(exc)
        findings = []
        for f in res["findings"]:
            t = f.get("t")
            if t is None and f.get("turn_idx") is not None:
                t = turns[f["turn_idx"]]["t_start"]
            findings.append({**f, "t": float(t if t is not None else 0.0)})
        flags: dict[int, list[str]] = {}
        for f in res["findings"]:
            if f.get("turn_idx") is not None:
                flags.setdefault(f["turn_idx"], []).append(f["rule_id"])
        shown = [{"speaker": t["speaker"], "text": _shown(t["text"]), "t_start": t["t_start"],
                  "t_end": t["t_end"], "flags": flags.get(i, []), "hidden": False} for i, t in enumerate(turns)]
        regions = [] if feats is None else             [{"start": s, "end": e, "label": "dead air"} for s, e in dead_air(feats, cfg.dead_air_max_s)]
        agent_spans = [(t["t_start"], t["t_end"]) for t in turns if t["speaker"] == "agent"]
        hidden = [] if feats is None else untranscribed(feats, agent_spans, cfg.untranscribed_min_s)
        for s, e in hidden:
            regions.append({"start": s, "end": e, "label": "agent speech missing from transcript"})
            shown.append({"speaker": "agent", "text": "", "t_start": s, "t_end": e,
                          "flags": ["A04_UNTRANSCRIBED_AGENT_SPEECH"], "hidden": True})
        shown.sort(key=lambda t: t["t_start"])
        recs.append({"id": src["call_id"], "title": src.get("title", src["call_id"]), "about": src.get("about", ""),
                     "verdict": res["verdict"], "audio": f"audio/{wav.name}", "unreadable": unreadable,
                     "duration": feats.duration if feats else max((t["t_end"] for t in turns), default=0.0),
                     "envelope": feats.envelope if feats else None, "findings": sorted(findings, key=lambda f: f["t"]),
                     "turns": shown, "regions": regions})
    return recs


def build_site(outdir: str | Path, site_dir: str | Path, data_dir: str | Path = "src/data",
               repo: str | None = None) -> Path:
    out, site, data = Path(outdir), Path(site_dir), Path(data_dir)
    site.mkdir(parents=True, exist_ok=True)
    datasets: dict[str, Any] = {}
    for tag, (label, desc) in DATASETS.items():
        p = out / f"{tag}_summary.json"
        if p.exists():
            s = json.loads(p.read_text(encoding="utf-8"))
            datasets[tag] = {k: s.get(k) for k in _KEEP} | {"label": label, "description": desc}
            datasets[tag]["worst_calls"] = (s.get("worst_calls") or [])[:25]
    if not datasets:
        raise FileNotFoundError(f"no *_summary.json in {out}; run `voiceguard demo` first")
    bench_p = out / "bench.json"
    log = []
    for row in EVAL_LOG:
        r = dict(row)
        if r["dataset"].startswith("live:"):
            tag = r["dataset"][5:]
            if tag not in datasets:
                continue
            cl = datasets[tag]["call_level"]
            r.update(dataset=f"{DATASETS[tag][0]} ({datasets[tag]['total_records']:,})",
                     precision=cl["precision"], recall=cl["recall"])
        log.append(r)
    payload = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "version": __version__, "commit": _commit(), "repo": repo,
        "rule_count": len(ALL_RULES), "pass_sample_rate": PolicyConfig().pass_sample_rate,
        "rules": {r.rule_id: {"title": r.title, "severity": r.severity.name} for r in ALL_RULES},
        "datasets": datasets,
        "bench": json.loads(bench_p.read_text()) if bench_p.exists() else None,
        "recordings": _recordings(out, data, site),
        "eval_log": log,
    }
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*__DATA__*/", blob)
    (site / "index.html").write_text(html, encoding="utf-8")
    (site / ".nojekyll").write_text("")
    return site / "index.html"
