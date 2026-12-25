"""Deterministic Sanskrit helpers. No AI, no network, no quota.

  analyze_prosody(mula)        -> {"chandas", "note", "laghuGuru", "syllables"} or None   (laghu/guru + meter name)
  transliterate(text, scheme)  -> IAST, Harvard-Kyoto (ASCII), Bengali, Gujarati, Telugu, Kannada, Malayalam, Odia
  check_analysis(m, sandhi, a) -> list of quality flags (sandhi letters do not match, words missing in the anvaya)
  base_forms(word)             -> crude stems used to look a word up in a lexicon (Koshalaya export)

Everything here is a heuristic that only RAISES FLAGS for a human; none of it rewrites text.
"""
import os
import re
import unicodedata
from difflib import SequenceMatcher

# ------------------------------------------------------------------ Devanagari character classes
INDEP_V = {"अ": 0, "आ": 1, "इ": 0, "ई": 1, "उ": 0, "ऊ": 1, "ऋ": 0, "ॠ": 1, "ऌ": 0, "ॡ": 1,
           "ए": 1, "ऐ": 1, "ओ": 1, "औ": 1}
MATRA = {"ा": 1, "ि": 0, "ी": 1, "ु": 0, "ू": 1, "ृ": 0, "ॄ": 1, "ॢ": 0, "ॣ": 1, "े": 1, "ै": 1, "ो": 1, "ौ": 1}
VIRAMA, NUKTA = "्", "़"
ANUSVARA, VISARGA, CANDRABINDU, AVAGRAHA = "ं", "ः", "ँ", "ऽ"
DANDA = "।॥"
DEV_LETTER = re.compile(r"[\u0900-\u0963]")


def is_cons(ch):
    return "\u0915" <= ch <= "\u0939" or "\u0958" <= ch <= "\u095f"


# ------------------------------------------------------------------ PROSODY
def _elements(seg):
    """Devanagari -> [('V', long?) | ('C',) | ('M',)]  (vowel nucleus / consonant / anusvara-visarga)."""
    els, i, n = [], 0, len(seg)
    while i < n:
        c = seg[i]
        if c in INDEP_V:
            els.append(("V", INDEP_V[c]))
        elif is_cons(c):
            j = i + 1
            if j < n and seg[j] == NUKTA:
                j += 1
            els.append(("C",))
            if j < n and seg[j] in MATRA:
                els.append(("V", MATRA[seg[j]]))
                j += 1
            elif j < n and seg[j] == VIRAMA:
                j += 1
            else:
                els.append(("V", 0))               # inherent short a
            i = j
            continue
        elif c in (ANUSVARA, VISARGA):
            els.append(("M",))
        i += 1
    return els


def _weights(seg):
    """'G'/'L' per syllable. Guru = long vowel, or followed by anusvara/visarga, or by two consonants."""
    els = _elements(seg)
    v_idx = [k for k, e in enumerate(els) if e[0] == "V"]
    out = []
    for n, k in enumerate(v_idx):
        end = v_idx[n + 1] if n + 1 < len(v_idx) else len(els)
        gap = els[k + 1:end]
        heavy = els[k][1] == 1 or any(e[0] == "M" for e in gap) or sum(1 for e in gap if e[0] == "C") >= 2
        out.append("G" if heavy else "L")
    return "".join(out)


def _segments(mula):
    """Split a verse into its lines / half-verses (newline or danda)."""
    segs = [s for s in re.split(r"[\n।॥|]+", mula or "") if _elements(s)]
    return [_weights(s) for s in segs]


GANA = {"ya": "LGG", "ma": "GGG", "ta": "GGL", "ra": "GLG", "ja": "LGL", "bha": "GLL", "na": "LLL", "sa": "LLG",
        "l": "L", "g": "G"}


def _v(*names):
    return "".join(GANA[n] for n in names)


VRITTAS = [
    ("Indravajra", _v("ta", "ta", "ja", "g", "g")),
    ("Upendravajra", _v("ja", "ta", "ja", "g", "g")),
    ("Vamshastha", _v("ja", "ta", "ja", "ra")),
    ("Indravamsha", _v("ta", "ta", "ja", "ra")),
    ("Vasantatilaka", _v("ta", "bha", "ja", "ja", "g", "g")),
    ("Malini", _v("na", "na", "ma", "ya", "ya")),
    ("Mandakranta", _v("ma", "bha", "na", "ta", "ta", "g", "g")),
    ("Shikharini", _v("ya", "ma", "na", "sa", "bha", "l", "g")),
    ("Shardulavikridita", _v("ma", "sa", "ja", "sa", "ta", "ta", "g")),
    ("Sragdhara", _v("ma", "ra", "bha", "na", "ya", "ya", "ya")),
    ("Drutavilambita", _v("na", "bha", "bha", "ra")),
    ("Rathoddhata", _v("ra", "na", "ra", "l", "g")),
    ("Shalini", _v("ma", "ta", "ta", "g", "g")),
    ("Totaka", _v("sa", "sa", "sa", "sa")),
    ("Bhujangaprayata", _v("ya", "ya", "ya", "ya")),
]


def _padas(segs):
    """Four pada weight-strings, or None."""
    n = len(segs)
    if n == 4:
        return segs
    if n == 2 and all(len(s) % 2 == 0 for s in segs):
        return [p for s in segs for p in (s[:len(s) // 2], s[len(s) // 2:])]
    whole = "".join(segs)
    if n in (1, 3) and len(whole) % 4 == 0:
        q = len(whole) // 4
        return [whole[i * q:(i + 1) * q] for i in range(4)]
    return None


def _match(pada, pattern):
    """The last syllable of a pada is free (laghu or guru)."""
    return len(pada) == len(pattern) and pada[:-1] == pattern[:-1]


def _matras(w):
    return sum(1 if c == "L" else 2 for c in w)


def analyze_prosody(mula):
    segs = _segments(mula)
    if not segs:
        return None
    total = sum(len(s) for s in segs)
    base = {"chandas": "", "note": "", "laghuGuru": " / ".join(segs), "syllables": total}
    pa = _padas(segs)

    if pa and all(len(p) == 8 for p in pa):                      # Anushtubh (Shloka)
        ok56 = all(p[4] == "L" and p[5] == "G" for p in pa)
        if ok56:
            pathya = all(p[6] == ("G" if i % 2 == 0 else "L") for i, p in enumerate(pa))
            return {**base, "chandas": "Anushtubh", "note": "pathya" if pathya else "vipula/variant (7th syllable differs)"}
        bad = sum(1 for p in pa if not (p[4] == "L" and p[5] == "G"))
        return {**base, "chandas": "Anushtubh", "note": f"irregular in {bad} pada(s): check the text"}

    if pa:
        found = []
        for p in pa:
            hit = [name for name, pat in VRITTAS if _match(p, pat)]
            found.append(hit)
        if all(found):
            common = set(found[0])
            for h in found[1:]:
                common &= set(h)
            if common:
                return {**base, "chandas": sorted(common)[0], "note": ""}
            names = {h[0] for h in found}
            if names <= {"Indravajra", "Upendravajra"}:
                return {**base, "chandas": "Upajati", "note": "Indravajra + Upendravajra"}
            if names <= {"Vamshastha", "Indravamsha"}:
                return {**base, "chandas": "Upajati", "note": "Vamshastha + Indravamsha"}

    if len(segs) in (2, 4):                                      # Arya: 12+18 / 12+15 matras
        m = [_matras(s) for s in segs]
        if len(segs) == 2 and 29 <= m[0] <= 30 and 26 <= m[1] <= 27:
            return {**base, "chandas": "Arya", "note": ""}
        if len(segs) == 4 and 11 <= m[0] <= 12 and 17 <= m[1] <= 18 and 11 <= m[2] <= 12 and 14 <= m[3] <= 15:
            return {**base, "chandas": "Arya", "note": ""}
    return base                                                  # prose, or a metre not in the list, or a damaged text


# ------------------------------------------------------------------ TRANSLITERATION
_IAST_V = {"अ": "a", "आ": "ā", "इ": "i", "ई": "ī", "उ": "u", "ऊ": "ū", "ऋ": "ṛ", "ॠ": "ṝ", "ऌ": "ḷ", "ॡ": "ḹ",
           "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au"}
_IAST_M = {"ा": "ā", "ि": "i", "ी": "ī", "ु": "u", "ू": "ū", "ृ": "ṛ", "ॄ": "ṝ", "ॢ": "ḷ", "ॣ": "ḹ",
           "े": "e", "ै": "ai", "ो": "o", "ौ": "au"}
_IAST_C = {"क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ṅ", "च": "c", "छ": "ch", "ज": "j", "झ": "jh", "ञ": "ñ",
           "ट": "ṭ", "ठ": "ṭh", "ड": "ḍ", "ढ": "ḍh", "ण": "ṇ", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
           "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v",
           "श": "ś", "ष": "ṣ", "स": "s", "ह": "h", "ळ": "ḷ"}
_IAST_OTHER = {ANUSVARA: "ṃ", VISARGA: "ḥ", CANDRABINDU: "m̐", AVAGRAHA: "'", "ॐ": "oṃ", "।": "|", "॥": "||"}
_DIGITS = {chr(0x966 + i): str(i) for i in range(10)}
_HK = [("ā", "A"), ("ī", "I"), ("ū", "U"), ("ṝ", "RR"), ("ṛ", "R"), ("ḹ", "LL"), ("ḷ", "lR"), ("ṃ", "M"), ("ḥ", "H"),
       ("ṅ", "G"), ("ñ", "J"), ("ṭ", "T"), ("ḍ", "D"), ("ṇ", "N"), ("ś", "z"), ("ṣ", "S"), ("m̐", "M")]
_BRAHMIC = {"bengali": 0x0980, "gujarati": 0x0A80, "odia": 0x0B00, "telugu": 0x0C00, "kannada": 0x0C80, "malayalam": 0x0D00}
SCRIPTS = ["iast", "hk"] + list(_BRAHMIC)       # Tamil is left out on purpose: it cannot spell Sanskrit's aspirates/voiced stops


def _to_iast(s):
    out, i, n = [], 0, len(s)
    while i < n:
        c = s[i]
        if c in _IAST_C:
            j = i + 1
            if j < n and s[j] == NUKTA:
                j += 1
            out.append(_IAST_C[c])
            if j < n and s[j] in _IAST_M:
                out.append(_IAST_M[s[j]])
                j += 1
            elif j < n and s[j] == VIRAMA:
                j += 1
            else:
                out.append("a")
            i = j
            continue
        if c in _IAST_V:
            out.append(_IAST_V[c])
        elif c in _IAST_OTHER:
            out.append(_IAST_OTHER[c])
        elif c in _DIGITS:
            out.append(_DIGITS[c])
        elif c in (NUKTA,):
            pass
        else:
            out.append(c)
        i += 1
    return unicodedata.normalize("NFC", "".join(out))


def transliterate(text, scheme):
    text = text or ""
    if scheme == "iast":
        return _to_iast(text)
    if scheme == "hk":
        t = unicodedata.normalize("NFC", _to_iast(text))
        for a, b in _HK:
            t = t.replace(a, b)
        return t
    if scheme in _BRAHMIC:
        base, out = _BRAHMIC[scheme], []
        for ch in text:
            o = ord(ch)
            if 0x0901 <= o <= 0x0963 or 0x0966 <= o <= 0x096f:   # letters, signs, digits; danda stays as it is
                if scheme == "bengali" and ch == "व":              # Bengali has no separate va: ব is used for both
                    out.append("\u09ac")
                    continue
                t = chr(o - 0x0900 + base)
                out.append(t if unicodedata.name(t, "") else ch)  # a letter the script lacks stays Devanagari
            else:
                out.append(ch)
        return "".join(out)
    raise ValueError(f"unknown script {scheme!r}; choose from {SCRIPTS}")


# ------------------------------------------------------------------ CONSISTENCY CHECKS
# "Skeleton" = the consonants that survive sandhi. Vowels, nasals, semivowels and anusvara/visarga are dropped
# (sandhi rewrites them: देहं/देहम्, आयुः-वेद/आयुर्वेद, इ+अ=य), voiced/aspirate pairs are folded (तत्+च = तच्च).
_FOLD = {"ख": "क", "ग": "क", "घ": "क", "छ": "च", "ज": "च", "झ": "च", "ठ": "ट", "ड": "ट", "ढ": "ट",
         "थ": "त", "द": "त", "ध": "त", "फ": "प", "ब": "प", "भ": "प", "ष": "श", "स": "श", "ळ": "ल"}
_DROP = set("ङञणनमयरव")


def skeleton(s):
    out = []
    for ch in s or "":
        if is_cons(ch):
            ch = _FOLD.get(ch, ch)
            if ch not in _DROP:
                out.append(ch)
    return "".join(out)


def _outside_brackets(s):
    return re.sub(r"\([^)]*\)", "", s or "")


SANDHI_MIN = float(os.environ.get("SANDHI_MIN_RATIO") or 0.95)   # run `enrich_daily.py --mode calibrate` to tune
ANVAYA_MAX_MISSING = float(os.environ.get("ANVAYA_MAX_MISSING") or 0.25)


def wskel(s):
    """Word skeleton: consonants only, voicing/aspiration folded. Keeps nasals and semivowels (word-level, no sandhi)."""
    return "".join(_FOLD.get(c, c) for c in (s or "") if is_cons(c))


def _tokens(s, drop_brackets=False):
    s = _outside_brackets(s) if drop_brackets else (s or "")
    s = re.sub(r"[-\u2010\u2011]", "", s)                          # join compound members
    return [t for t in re.split(r"[^\u0900-\u0963]+", s) if t]


def sandhi_ratio(mula, sandhi):
    """1.0 = the consonants of the split follow the verse exactly (None: verse too short to judge)."""
    sm, ss = skeleton(mula), skeleton(sandhi)
    return SequenceMatcher(None, sm, ss, autojunk=False).ratio() if len(sm) >= 8 else None


def missing_fraction(sandhi, anvaya):
    """Share of the split's words that cannot be found in the anvaya (None: too few words to judge)."""
    have = [wskel(t) for t in _tokens(anvaya, drop_brackets=True)]
    want = [w for w in (wskel(t) for t in _tokens(sandhi)) if len(w) >= 2]
    if len(want) < 4:
        return None
    missing = sum(1 for w in want if not any(w == h or SequenceMatcher(None, w, h).ratio() >= 0.8 for h in have))
    return missing / len(want)


def check_analysis(mula, sandhi, anvaya):
    """Flags: 'sandhi-letters' (the consonants of the split do not follow the verse: a dropped or invented word),
    'anvaya-words' (words of the split that cannot be found in the anvaya)."""
    flags = []
    r = sandhi_ratio(mula, sandhi)
    if r is not None and r < SANDHI_MIN:
        flags.append("sandhi-letters")
    m = missing_fraction(sandhi, anvaya)
    if m is not None and m > ANVAYA_MAX_MISSING:
        flags.append("anvaya-words")
    return flags


# ------------------------------------------------------------------ LEXICON (Koshalaya export)
_ENDINGS = sorted(["ः", "म्", "ं", "ेन", "ेण", "स्य", "ाय", "ात्", "ाः", "ान्", "ानि", "ाणि", "ौ", "े", "ा", "ी", "ू", "ि", "ु",
                   "ेषु", "ैः", "ाम्", "ानाम्", "ेभ्यः", "भ्यः", "ोः", "स्", "त्"], key=len, reverse=True)


def devanagari_words(s):
    return [w for w in re.split(r"[^\u0900-\u0963]+", s or "") if w]


def base_forms(word):
    """The word plus the stems you get by stripping one common case/verb ending. Crude on purpose."""
    forms = {word}
    for e in _ENDINGS:
        if word.endswith(e) and len(word) - len(e) >= 2:
            forms.add(word[:-len(e)])
    return forms


def unknown_words(sandhi, lexicon):
    """Words (compound members separated) that are in none of the lexicon's headwords. Informational only."""
    if not lexicon:
        return []
    miss = []
    for w in devanagari_words((sandhi or "").replace("-", " ")):
        if len(w) < 3:
            continue
        if not (base_forms(w) & lexicon):
            miss.append(w)
    return sorted(set(miss))
