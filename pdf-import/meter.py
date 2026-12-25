"""Cheap automatic checks for OCR'd Sanskrit. Most verses in these texts are slokas (anushtubh: 4 x 8 = 32 syllables),
so a verse that is 1-2 syllables off almost always contains a misread letter. Returns flag names; nothing is changed."""
import re

_VOWEL = "\u0904-\u0914\u0960\u0961"
_CONS = "\u0915-\u0939\u0958-\u095f"
_SYL = re.compile(rf"[{_VOWEL}]|[{_CONS}](?!\u094d)")
_NUM = re.compile(r"[\u0966-\u096f0-9]+")
KNOWN = {16: "half-sloka", 32: "anushtubh", 44: "upajati", 56: "vasantatilaka", 68: "mandakranta", 76: "shardula"}
NEAR = (16, 32, 44)          # near-misses are only reported for these, the very common ones
_ODD = [
    re.compile(r"[\u093e-\u094c]{2}"),                 # two vowel signs in a row
    re.compile(r"\u094d[\u093e-\u094c]"),              # vowel sign right after a virama
    re.compile(r"[\u0904-\u0914][\u093e-\u094c]"),     # vowel sign after an independent vowel
    re.compile(r"(?:^|\s)[\u093e-\u094d\u0902\u0903]"),  # a sign or virama starting a word
    re.compile(r"\u0902\u0902|\u0903\u0903|\u094d\u094d"),
]


def syllables(text: str) -> int:
    t = _NUM.sub(" ", text.replace("।", " ").replace("॥", " "))
    return len(_SYL.findall(t))


def check_mula(text: str, numbered: bool = False) -> list[str]:
    """numbered: the verse had its closing ॥ N ॥ cut off by the OCR step (the number is stored separately), so a missing
    final danda is expected and is not a problem."""
    flags = []
    t = (text or "").strip()
    if not t:
        return flags
    if re.search(r"[A-Za-z]", t):
        flags.append("stray-latin")
    if any(r.search(t) for r in _ODD):
        flags.append("odd-akshara")
    if t[-1] not in "।॥" and not numbered:
        flags.append("no-end-danda")
    n = syllables(t)
    if "।" in t or "॥" in t:
        if n not in KNOWN:
            near = [k for k in NEAR if 0 < abs(n - k) <= 2]
            if near:
                flags.append(f"meter-{n}-of-{near[0]}")
    return flags
