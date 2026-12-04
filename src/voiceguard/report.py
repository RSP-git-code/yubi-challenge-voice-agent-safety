"""Self-contained HTML compliance dashboard (no JS deps, safe to e-mail)."""
from __future__ import annotations

import html
from typing import Any

from .rules import ALL_RULES

_CSS = """
body{font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;margin:0;background:#f6f7f9;color:#1d2330}
header{background:#14213d;color:#fff;padding:20px 32px}header h1{margin:0;font-size:20px}
header p{margin:4px 0 0;opacity:.75}main{padding:24px 32px;max-width:1200px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:24px}
.card{background:#fff;border-radius:10px;padding:14px 16px;box-shadow:0 1px 2px #0001}
.card .k{font-size:12px;color:#5b6475;text-transform:uppercase;letter-spacing:.04em}
.card .v{font-size:26px;font-weight:650;margin-top:4px}
.PASS{color:#1b7f3b}.REVIEW{color:#b7791f}.FAIL{color:#c0392b}.ERROR{color:#7b2cbf}
table{border-collapse:collapse;width:100%;background:#fff;border-radius:10px;overflow:hidden;
box-shadow:0 1px 2px #0001;margin-bottom:24px}th,td{padding:8px 10px;text-align:left;border-bottom:1px solid #eef0f3}
th{background:#fafbfc;font-size:12px;color:#5b6475;text-transform:uppercase}
td.num{text-align:right;font-variant-numeric:tabular-nums}h2{font-size:16px;margin:8px 0 10px}
.sev{font-size:11px;padding:2px 6px;border-radius:4px;background:#eef0f3}
.CRITICAL{background:#fde2e1;color:#a61b1b}.HIGH{background:#fdebd3;color:#9a4b00}.MEDIUM{background:#fff4c2;color:#7a5d00}
code{font-size:12px;background:#f0f2f5;padding:1px 4px;border-radius:3px}
"""


def _e(x: Any) -> str:
    return html.escape(str(x))


def _fmt(x: Any) -> str:
    return "–" if x is None else (f"{x:.3f}" if isinstance(x, float) else str(x))


def render_html(summary: dict[str, Any], title: str = "VoiceGuard audit report") -> str:
    v = summary["verdicts"]
    total = summary["total_records"]
    lat = summary["latency_us"]
    cards = [("Calls audited", f"{total:,}", "")]
    for k in ("PASS", "REVIEW", "FAIL", "ERROR"):
        n = v.get(k, 0)
        cards.append((k, f"{n:,} <small>({100 * n / max(total, 1):.1f}%)</small>", k))
    rq = summary["review_queue"]
    cards.append(("Tier-2 review queue", f"{rq['size']:,} <small>({100 * (rq['fraction'] or 0):.1f}%)</small>", ""))
    cards.append(("p99 audit latency", f"{(lat['p99'] or 0) / 1000:.2f} ms", ""))
    cl = summary["call_level"]
    if summary["labelled_records"]:
        cards.append(("Call recall", _fmt(cl["recall"]), ""))
        cards.append(("Call precision", _fmt(cl["precision"]), ""))

    meta = {r.rule_id: r for r in ALL_RULES}
    rows = []
    for rid, m in summary["per_rule"].items():
        r = meta[rid]
        rows.append(
            f"<tr><td><code>{_e(rid)}</code><br><small>{_e(r.title)}</small></td>"
            f"<td><span class='sev {r.severity.name}'>{r.severity.name}</span></td>"
            f"<td class=num>{m['hits']:,}</td><td class=num>{_fmt(m['precision'])}</td>"
            f"<td class=num>{_fmt(m['recall'])}</td><td class=num>{_fmt(m['f1'])}</td></tr>")

    agents = "".join(
        f"<tr><td>{_e(a['agent_id'])}</td><td class=num>{a['calls']:,}</td>"
        f"<td class=num>{a['fail_or_error']:,}</td><td class=num>{100 * (a['fail_rate'] or 0):.1f}%</td></tr>"
        for a in summary["agents"][:10])

    worst = []
    for c in summary["worst_calls"][:15]:
        fs = "<br>".join(
            f"<span class='sev {_e(f['severity'])}'>{_e(f['severity'])}</span> <code>{_e(f['rule_id'])}</code> "
            f"turn {_e(f['turn_idx'])}: {_e(f['message'])}"
            + (f"<br><small>“{_e(f['evidence'])}”</small>" if f["evidence"] else "")
            for f in c["findings"])
        worst.append(f"<tr><td><code>{_e(c['call_id'])}</code><br><small>{_e(c['agent_id'])} · "
                     f"{_e(c['campaign'])}</small></td><td>{fs}</td></tr>")

    card_html = "".join(f"<div class=card><div class=k>{k}</div><div class='v {cls}'>{val}</div></div>"
                        for k, val, cls in cards)
    return f"""<!DOCTYPE html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>{_e(title)}</title>
<style>{_CSS}</style></head><body>
<header><h1>{_e(title)}</h1><p>Policy-violation audit of AI voice-agent calls. Evidence is PII-redacted.</p></header>
<main><div class=cards>{card_html}</div>
<h2>Policy rules</h2><table><tr><th>Rule</th><th>Severity</th><th>Hits</th><th>Precision</th>
<th>Recall</th><th>F1</th></tr>{''.join(rows)}</table>
<h2>Agents by fail rate (top 10)</h2><table><tr><th>Agent</th><th>Calls</th><th>Fail/Error</th>
<th>Fail rate</th></tr>{agents}</table>
<h2>Escalation queue (sample of FAIL calls)</h2><table><tr><th>Call</th><th>Findings</th></tr>
{''.join(worst)}</table></main></body></html>"""
