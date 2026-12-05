"""Draws .github/assets/architecture.svg (draw.io-style boxes, lanes and legend).

Usage: python src/tools/make_architecture_svg.py .github/assets/architecture.svg
"""
import sys
from html import escape

OUT = sys.argv[1]
W, H = 1200, 845
FONT = "Segoe UI, Helvetica, Arial, sans-serif"
STY = {   # fill, stroke, text, stroke-width
    "input": ("#d9d9d9", "#8c8c8c", "#1a1a1a", 1.5),
    "engine": ("#d5c8f5", "#8a6fd1", "#1a1a1a", 1.5),
    "rules": ("#64b5f6", "#2f7fc1", "#0d1b2a", 1.5),
    "out": ("#c4e9f9", "#5aa9c9", "#1a1a1a", 1.5),
    "data": ("#b5e3b0", "#5c9f55", "#1a1a1a", 1.5),
    "ci": ("#f28c28", "#c46a12", "#ffffff", 1.5),
    "human": ("#fff8dc", "#8b1a1a", "#5a0f0f", 2.5),
    "PASS": ("#d6f5da", "#0aac23", "#0b5d18", 2),
    "REVIEW": ("#fff1cc", "#d99a00", "#6b4a00", 2),
    "ERROR": ("#fde3d6", "#e0713c", "#7a3010", 2),
    "FAIL": ("#fbdada", "#dc3c3d", "#7a1414", 2),
}
parts: list[str] = []


def box(x, y, w, h, kind, title, *lines):
    f, s, t, sw = STY[kind]
    parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{f}" stroke="{s}" stroke-width="{sw}"/>')
    n = 1 + len(lines)
    y0 = y + h / 2 - (n - 1) * 8 + 4
    parts.append(f'<text x="{x + w / 2}" y="{y0}" text-anchor="middle" font-weight="700" font-size="13.5" fill="{t}">{escape(title)}</text>')
    for i, ln in enumerate(lines):
        parts.append(f'<text x="{x + w / 2}" y="{y0 + 16 * (i + 1)}" text-anchor="middle" font-size="11.5" fill="{t}">{escape(ln)}</text>')


def arrow(pts, dashed=False, color="#333", label=None, lx=None, ly=None, anchor="middle"):
    d = "M" + " L".join(f"{x},{y}" for x, y in pts)
    dash = ' stroke-dasharray="5,4"' if dashed else ""
    parts.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.6"{dash} marker-end="url(#a{"r" if color != "#333" else ""})"/>')
    if label:
        note(lx, ly, label, anchor=anchor, color=color)


def note(x, y, text, anchor="start", color="#444", size=11, italic=True, bold=False):
    st = ' font-style="italic"' if italic else ""
    fw = ' font-weight="700"' if bold else ""
    parts.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" fill="{color}"{st}{fw}>{escape(text)}</text>')


def lane(y, h, num, title, sub):
    parts.append(f'<rect x="20" y="{y}" width="1160" height="{h}" rx="10" fill="#f6f4fd" stroke="#5b6fd6" stroke-width="1.4" stroke-dasharray="6,4"/>')
    parts.append(f'<text x="22" y="{y - 10}" font-size="16" font-weight="700" fill="#111">{num} · {escape(title)}'
                 f'<tspan font-size="12" font-weight="400" fill="#555" dx="10">{escape(sub)}</tspan></text>')


RED = "#b3261e"
# ------------------------------------------------------------- lane 1
lane(42, 352, 1, "Audit every call (tier 1)", "Python standard library only · deterministic · ~1 ms per call")
box(40, 82, 150, 66, "input", "Call record", "JSONL: turns, events,", "campaign, start time")
box(225, 82, 150, 66, "engine", "Strict parser", "schema + types", "checked")
box(410, 82, 175, 66, "engine", "Per-turn views", "language: en · hinglish · hi", "spoken digits → numbers")
box(625, 70, 180, 66, "rules", "13 text rules", "temporal monitors +", "detectors, EN + Hindi")
box(625, 158, 180, 56, "rules", "L01 language guard", "Telugu, Tamil, … ⇒ review")
box(40, 290, 150, 66, "input", "Stereo recording", "WAV (optional): agent", "left, customer right")
box(225, 290, 210, 66, "engine", "Audio features", "20 ms loudness → voice", "activity → utterances")
box(625, 290, 180, 66, "rules", "4 acoustic rules", "dead air · talk-over ·", "shouting · hidden speech")
box(845, 170, 150, 76, "engine", "Findings", "severity, redacted", "evidence, timestamp")
arrow([(190, 115), (225, 115)])
arrow([(375, 115), (410, 115)])
arrow([(585, 103), (625, 103)])
arrow([(585, 125), (605, 125), (605, 186), (625, 186)])
arrow([(190, 323), (225, 323)])
arrow([(435, 323), (625, 323)])
arrow([(805, 103), (825, 103), (825, 190), (845, 190)])
arrow([(805, 186), (845, 208)])
arrow([(805, 323), (825, 323), (825, 228), (845, 228)])
note(300, 166, "malformed ⇒ ERROR", anchor="middle", color=RED)
note(330, 374, "unreadable or path escape ⇒ ERROR", anchor="middle", color=RED)
note(715, 236, "any rule crash ⇒ ERROR", anchor="middle", color=RED)
note(498, 166, "language chosen per turn,", anchor="middle")
note(498, 180, "negation follows the language", anchor="middle")
# verdict stack
note(1095, 76, "verdict = worst severity", anchor="middle", color="#222", italic=False, bold=True, size=11.5)
vy = {"PASS": 86, "REVIEW": 158, "ERROR": 230, "FAIL": 302}
box(1030, vy["PASS"], 135, 58, "PASS", "✓ PASS", "nothing found")
box(1030, vy["REVIEW"], 135, 58, "REVIEW", "◐ REVIEW", "worst is medium")
box(1030, vy["ERROR"], 135, 58, "ERROR", "! ERROR", "could not check")
box(1030, vy["FAIL"], 135, 58, "FAIL", "✕ FAIL", "high or critical")
arrow([(995, 208), (1018, 208), (1018, 115), (1030, 115)])
arrow([(1018, 187), (1030, 187)])
arrow([(1018, 208), (1018, 259), (1030, 259)])
arrow([(1018, 259), (1018, 331), (1030, 331)])

# ------------------------------------------------------------- lane 2
lane(440, 132, 2, "Route and review (tier 2)", "")
box(1020, 474, 145, 66, "human", "Escalate", "FAIL calls go to", "compliance now")
box(560, 474, 240, 66, "human", "Review queue", "human or LLM reviewer", "checks each call")
box(300, 474, 210, 66, "out", "Miss-rate estimate", "PASS-sample misses,", "with a 95% interval")
arrow([(1097, 360), (1097, 474)], color=RED)
arrow([(1030, 276), (996, 276), (996, 507), (800, 507)], dashed=True)
note(902, 498, "REVIEW + ERROR +", anchor="middle", color="#333")
note(902, 527, "2% random PASS sample", anchor="middle", color="#333")
arrow([(560, 507), (510, 507)])
note(48, 500, "The random PASS sample is keyed on", color="#444")
note(48, 515, "the call id, so an agent cannot game it.", color="#444")

# ------------------------------------------------------------- lane 3
lane(618, 132, 3, "Measure and publish", "")
box(40, 652, 175, 66, "data", "Results", "one verdict per call", "(results.jsonl)")
box(255, 652, 210, 66, "engine", "Metrics", "precision/recall, Wilson CIs,", "agent ranking, latency")
box(505, 652, 200, 66, "out", "Dashboard website", "charts, call player,", "escalation queue")
box(745, 652, 200, 66, "ci", "GitHub Actions", "tests → demo → deploy", "to GitHub Pages")
box(985, 652, 180, 66, "human", "Reviewers", "read the live site", "and SUBMISSION.md")
arrow([(262, 394), (262, 634), (127, 634), (127, 652)])
note(270, 592, "every verdict", color="#444")
arrow([(215, 685), (255, 685)])
arrow([(465, 685), (505, 685)])
arrow([(705, 685), (745, 685)])
arrow([(945, 685), (985, 685)])

# ------------------------------------------------------------- legend
legend = [("input", "Input data"), ("engine", "Audit engine (Python)"), ("rules", "Policy rules"),
          ("out", "Output to you"), ("data", "Stored results"), ("ci", "Automation (CI)"),
          ("human", "A person decides")]
lx = 40
for k, label in legend:
    f, s, _, sw = STY[k]
    parts.append(f'<rect x="{lx}" y="784" width="22" height="16" rx="3" fill="{f}" stroke="{s}" stroke-width="{sw}"/>')
    note(lx + 30, 797, label, italic=False, color="#222", size=12)
    lx += 34 + len(label) * 6.6 + 18
note(40, 828, "Fail-closed: anything the auditor cannot check becomes ERROR or REVIEW, never PASS.",
     italic=False, color=RED, size=12, bold=True)

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="{FONT}">'
       '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
       '<path d="M0,0 L10,5 L0,10 z" fill="#333"/></marker>'
       f'<marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
       f'<path d="M0,0 L10,5 L0,10 z" fill="{RED}"/></marker></defs>'
       f'<rect width="{W}" height="{H}" fill="#ffffff"/>' + "".join(parts) + "</svg>")
open(OUT, "w", encoding="utf-8").write(svg)
print("wrote", OUT)
