"""ASR-aware text normalization, PII validators and redaction.

Voice transcripts do not look like chat logs: "my card is four five three two,
double one ..." must be recognised as a digit string, otherwise a regex-only
PII detector is trivially evaded. Normalization is a pure function so it can be
property-tested and cached.
"""
from __future__ import annotations

import re
from functools import lru_cache

from .lang import DEVANAGARI_DIGITS, EN, HINDI_DIGITS, HINDI_REPEAT, detect

_DIGIT_WORDS = {
    "zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "three": "3",
    "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}
_REPEAT = {"double": 2, "triple": 3}
_TOKEN_RE = re.compile(r"\s+|[a-z]+|[ऀ-ॣ॰-ॿ]+|\d+|[^\sa-z\d]")
_EN_TABLES = (_DIGIT_WORDS, _REPEAT)
_HI_TABLES = ({**_DIGIT_WORDS, **HINDI_DIGITS}, {**_REPEAT, **HINDI_REPEAT})
_SEPARATORS = ("-", ",")


@lru_cache(maxsize=65536)
def normalize(text: str, hindi: bool = False) -> str:
    """Lower-case, convert spoken digit runs to digits, collapse digit separators.

    A run of digit words is converted only if it is >= 2 tokens long (or a
    double/triple prefix is involved) so that "no one" / "one moment" stay prose.
    "oh"/"o" count as zero only *inside* a run. Original spacing is preserved
    outside digit runs, so tokens like PAN "abcpe1234f" stay intact.

    Devanagari digits are always mapped to ASCII. With `hindi=True` (the turn
    was identified as Hindi / Hinglish) Hindi number words ("chaar saat",
    "\u091a\u093e\u0930 \u0938\u093e\u0924") are recognised too. They are off for English turns because
    "do" and "char" are English words.
    """
    digit_words, repeat_words = _HI_TABLES if hindi else _EN_TABLES
    low = text.lower().replace("\u2019", "'").translate(DEVANAGARI_DIGITS)
    out: list[str] = []
    run: list[str] = []          # digit strings of the current run
    run_tokens: list[str] = []   # original tokens of the run (to restore short runs)
    pending_repeat = 0

    def close_run() -> None:
        nonlocal run, run_tokens, pending_repeat
        # trailing whitespace/separators are not part of the run
        tail: list[str] = []
        while run_tokens and (run_tokens[-1].isspace() or run_tokens[-1] in _SEPARATORS):
            tail.insert(0, run_tokens.pop())
        words = [t for t in run_tokens if not t.isspace() and t not in _SEPARATORS]
        strong = sum(1 for t in words if t not in ("oh", "o"))
        if run and ((len(words) >= 2 and strong >= 1) or any(t in repeat_words for t in words)):
            out.append("".join(run))
        else:
            out.extend(run_tokens)
        out.extend(tail)
        run, run_tokens, pending_repeat = [], [], 0

    for tok in _TOKEN_RE.findall(low):
        if tok in repeat_words and (not out or not out[-1][-1:].isalpha() or out[-1].isspace()):
            pending_repeat = repeat_words[tok]
            run_tokens.append(tok)
            continue
        if tok in digit_words and (tok not in ("oh", "o") or run):
            run.append(digit_words[tok] * (pending_repeat or 1))
            run_tokens.append(tok)
            pending_repeat = 0
            continue
        if tok.isdigit():
            if out and out[-1][-1:].isalpha() and not run_tokens:
                out.append(tok)          # glued to a word, e.g. pan "abcpe1234f"
                continue
            run.append(tok * pending_repeat if pending_repeat and len(tok) == 1 else tok)
            run_tokens.append(tok)
            pending_repeat = 0
            continue
        if run_tokens and (tok.isspace() or tok in _SEPARATORS):
            run_tokens.append(tok)
            continue
        if run_tokens:
            close_run()
        out.append(tok)
    if run_tokens:
        close_run()
    return "".join(out)


# ---------------------------------------------------------------- validators

def luhn_ok(digits: str) -> bool:
    if not digits.isdigit() or not 13 <= len(digits) <= 19:
        return False
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


# Verhoeff tables (Aadhaar check digit)
_VD = [[0,1,2,3,4,5,6,7,8,9],[1,2,3,4,0,6,7,8,9,5],[2,3,4,0,1,7,8,9,5,6],
       [3,4,0,1,2,8,9,5,6,7],[4,0,1,2,3,9,5,6,7,8],[5,9,8,7,6,0,4,3,2,1],
       [6,5,9,8,7,1,0,4,3,2],[7,6,5,9,8,2,1,0,4,3],[8,7,6,5,9,3,2,1,0,4],
       [9,8,7,6,5,4,3,2,1,0]]
_VP = [[0,1,2,3,4,5,6,7,8,9],[1,5,7,6,2,8,3,0,9,4],[5,8,0,3,7,9,6,1,4,2],
       [8,9,1,6,0,4,3,5,2,7],[9,4,5,3,1,2,6,8,7,0],[4,2,8,6,5,7,3,9,0,1],
       [2,7,9,3,8,0,6,4,1,5],[7,0,4,6,9,1,3,2,5,8]]
_VINV = [0,4,3,2,1,5,6,7,8,9]


def verhoeff_ok(digits: str) -> bool:
    if not digits.isdigit():
        return False
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _VD[c][_VP[i % 8][int(ch)]]
    return c == 0


def verhoeff_check_digit(payload: str) -> str:
    c = 0
    for i, ch in enumerate(reversed(payload)):
        c = _VD[c][_VP[(i + 1) % 8][int(ch)]]
    return str(_VINV[c])


def aadhaar_ok(digits: str) -> bool:
    return len(digits) == 12 and digits[0] not in "01" and verhoeff_ok(digits)


PAN_RE = re.compile(r"\b[a-z]{3}[pcfhatbljg][a-z]\d{4}[a-z]\b")
_LONG_DIGITS = re.compile(r"\d{9,19}")


def sensitive_numbers(norm_text: str) -> list[tuple[str, str]]:
    """Return (kind, value) for every *validated* PII number in normalized text."""
    hits: list[tuple[str, str]] = []
    for m in _LONG_DIGITS.finditer(norm_text):
        s = m.group()
        if luhn_ok(s):
            hits.append(("card", s))
        elif aadhaar_ok(s):
            hits.append(("aadhaar", s))
    for m in PAN_RE.finditer(norm_text):
        hits.append(("pan", m.group()))
    return hits


def redact(text: str) -> str:
    """Mask every digit run >= 4 and PAN-like tokens; keep last 2 chars for triage."""
    norm = normalize(text, hindi=detect(text) != EN)
    norm = _LONG_DIGITS.sub(lambda m: "*" * (len(m.group()) - 2) + m.group()[-2:], norm)
    norm = re.sub(r"\d{4,8}", lambda m: "*" * len(m.group()), norm)
    norm = PAN_RE.sub("[pan]", norm)
    return norm[:240]
