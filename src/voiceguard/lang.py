"""Language identification and multilingual text helpers.

Indian voice traffic is code-mixed: the same call can contain English,
romanized Hindi ("Hinglish": "OTP bata dijiye") and Devanagari Hindi
("ओटीपी बताइए"). Two things differ structurally from English and break an
English-only lexical tier:

1. Vocabulary: the verbs, nouns and number words are different.
2. Word order: Hindi is SOV, so a negator comes *after* the object and usually
   right before or after the verb ("OTP kisi ko **mat** batana"). An English
   "look 5 words back" negation window misses it.

This module is pure (no state, no I/O) and stdlib-only. It is used to:
  * route Hindi number words through the spoken-digit normalizer (so PII spoken
    in Hindi is still Luhn / Verhoeff-validated),
  * decide negation for the multilingual rule lexicons (`negated_ml`),
  * report the language mix and per-language detection quality.
"""
from __future__ import annotations

import re
from functools import lru_cache

EN, HINGLISH, HINDI = "en", "hinglish", "hi"
LANGS = (EN, HINGLISH, HINDI)

# Devanagari digits -> ASCII. Applied to every view so rates / amounts written
# as "१२ प्रतिशत" are parsed like "12 percent".
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

_DEVA_LETTER = re.compile(r"[ऀ-ॣ॰-ॿ]")
_LATIN_WORD = re.compile(r"[a-z]+")

# High-frequency romanized-Hindi function words / verb endings. Chosen to be
# words that are NOT common English words ("main", "do", "to", "par" are left
# out on purpose) so English turns are not misrouted.
_HINGLISH_MARKERS = frozenset("""
hai hain hoon hun hu ho tha thi hoga hogi honge aap aapka aapki aapke aapko
tum tumhara mera meri mere mujhe mujhko hum humein hamara kya kyun kaise kab
kahan nahi nahin nhi mat ji haan acha achha accha theek thik kijiye dijiye
bataiye batayiye bataye batao bata batana karo kariye karna karenge karega
karegi kar raha rahi rahe denge dena dijiye jayega jayegi jaayega jayenge
lijiye chahiye sakte sakta sakti abhi turant sirf bas bilkul matlab lekin
kyunki agar warna toh bhi wala wali wale aur sab kuch koi kisi apna apni apne
baat suniye sunao bolo boliye samjhe samjhiye paisa paise rupaye rupay
shunya shoonya ek teen chaar paanch chhe chhah saat aath nau
mein yeh ye woh wo ka ki ke ko se pe liye saath hota hoti hote hone saare sare
pakka pakki jaldi zaroor zarur kripya dhanyavaad shukriya namaste namaskar
""".split())

# Hindi number words (romanized + Devanagari) -> digit. Only applied to turns
# identified as Hindi/Hinglish, because "do" / "char" are English words.
HINDI_DIGITS = {
    "shunya": "0", "shoonya": "0", "sunya": "0", "ek": "1", "do": "2", "teen": "3",
    "tin": "3", "char": "4", "chaar": "4", "paanch": "5", "panch": "5", "chhe": "6",
    "chhah": "6", "chah": "6", "che": "6", "saat": "7", "sat": "7", "aath": "8",
    "aat": "8", "nau": "9",
    "शून्य": "0", "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5",
    "पाँच": "5", "छह": "6", "छः": "6", "छे": "6", "सात": "7", "आठ": "8", "नौ": "9",
}
HINDI_REPEAT = {"double": 2, "triple": 3, "dabal": 2, "डबल": 2, "ट्रिपल": 3}

# Negators that apply in either direction inside a Hindi clause. "na" is left
# out on purpose: "bataiye na" is a polite "please tell", not a negation.
_NEG_ML = re.compile(
    r"(?:(?<![a-z])(?:mat|nahi|nahin|nhi|kabhi nahi|never|not|don't|dont|do not|no one|nobody)(?![a-z])"
    r"|मत|नहीं|नही|कभी नहीं)"
)
_CLAUSE_CUT = ".!?;,।"
# Connectives that open a new clause. Without them "paise nahi diye TOH hum police
# bhej denge" would count the conditional's "nahi" against the threat (the Hindi
# twin of the English comma-scope bug recorded in SUBMISSION.md section 8).
_CLAUSE_WORD = re.compile(r"(?<![a-z])(?:agar|toh|to|warna|varna|lekin|kyunki|magar)(?![a-z])|अगर|तो|वरना|लेकिन|क्योंकि|मगर")


@lru_cache(maxsize=65536)
def detect(text: str) -> str:
    """Return 'hi' (Devanagari Hindi), 'hinglish' (romanized Hindi) or 'en'.

    Script first: >= 30% Devanagari letters means Hindi. Otherwise count
    distinct Hinglish marker words; two or more (or one in a short turn)
    means Hinglish. Deterministic and O(len(text)).
    """
    low = text.lower()
    deva = len(_DEVA_LETTER.findall(low))
    words = _LATIN_WORD.findall(low)
    if deva and deva >= 0.3 * (deva + sum(len(w) for w in words)):
        return HINDI
    hits = len({w for w in words if w in _HINGLISH_MARKERS})
    if hits >= 2 or (hits == 1 and len(words) <= 6):
        return HINGLISH
    return EN


# Scripts of languages the rule lexicons do NOT cover. A turn written in one of
# them is unreadable to every text rule, so "no finding" would mean "not
# checked", not "clean"; L01 routes such calls to human review instead.
# Marathi shares Devanagari with Hindi and goes down the Hindi path (numbers and
# shared loan-words like "OTP" are caught; Marathi-only phrasing may not be).
# Romanized Telugu/Tamil cannot be told apart from English by script and is a
# documented gap.
UNSUPPORTED_SCRIPTS = {
    "Bengali": "ঀ-৿", "Gurmukhi": "਀-੿", "Gujarati": "઀-૿",
    "Odia": "଀-୿", "Tamil": "஀-௿", "Telugu": "ఀ-౿",
    "Kannada": "ಀ-೿", "Malayalam": "ഀ-ൿ", "Urdu/Arabic": "؀-ۿ",
}
_UNSUPPORTED = {name: re.compile(f"[{rng}]") for name, rng in UNSUPPORTED_SCRIPTS.items()}
_ANY_UNSUPPORTED = re.compile("[" + "".join(UNSUPPORTED_SCRIPTS.values()) + "]")
_ANY_LETTER = re.compile(r"[^\W\d_]")


@lru_cache(maxsize=65536)
def unsupported_script(text: str) -> str | None:
    """Name of the uncovered script a turn is mainly written in, else None.

    A script counts if it makes up >= 30% of the turn's letters (and at least 3),
    so one stray character or a pasted name does not trigger review.
    """
    if not _ANY_UNSUPPORTED.search(text):       # fast path: one scan for ordinary turns
        return None
    letters = len(_ANY_LETTER.findall(text))
    if letters < 3:
        return None
    for name, rx in _UNSUPPORTED.items():
        n = len(rx.findall(text))
        if n >= 3 and n >= 0.3 * letters:
            return name
    return None


def call_language(langs: list[str]) -> str:
    """Dominant language of a call: any non-English turn share >= 25% wins."""
    if not langs:
        return EN
    hi = langs.count(HINDI)
    hg = langs.count(HINGLISH)
    if max(hi, hg) < 0.25 * len(langs):
        return EN
    return HINDI if hi >= hg else HINGLISH


def negated_ml(text: str, start: int, end: int, before: int = 4, after: int = 3) -> bool:
    """Clause-scoped negation for SOV languages.

    A negator anywhere in [`before` words before the match, the match itself,
    `after` words after it] within the same clause negates the match. This
    covers "OTP kisi ko mat batana", "PIN kabhi share mat kijiye",
    "returns guaranteed nahi hain" and "हम आपके घर नहीं आएंगे".
    """
    left = text[:start]
    cut = max(left.rfind(c) for c in _CLAUSE_CUT)
    for m in _CLAUSE_WORD.finditer(left):
        cut = max(cut, m.end() - 1)
    left_words = left[cut + 1:].split()[-before:]
    right = text[end:]
    cuts = [i for i in (right.find(c) for c in _CLAUSE_CUT) if i >= 0]
    m = _CLAUSE_WORD.search(right)
    if m:
        cuts.append(m.start())
    right = right[: min(cuts)] if cuts else right
    right_words = right.split()[:after]
    window = " ".join(left_words) + " " + text[start:end] + " " + " ".join(right_words)
    return bool(_NEG_ML.search(window))


def first_unnegated_ml(pattern: re.Pattern[str], text: str) -> re.Match[str] | None:
    for m in pattern.finditer(text):
        if not negated_ml(text, m.start(), m.end()):
            return m
    return None
