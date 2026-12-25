"""Matches a book name to your Studio's structure (catalog.json, made from structure.ts)."""
import difflib, json, re
from pathlib import Path

_FILE = Path(__file__).with_name("catalog.json")


def _norm(s: str) -> str:
    s = re.sub(r"[^a-z]", "", (s or "").lower())
    return s.replace("ch", "c").replace("sh", "s").replace("aa", "a").replace("v", "w").replace("kh", "k").replace("th", "t")


def books() -> list[dict]:
    return json.loads(_FILE.read_text(encoding="utf-8"))["books"] if _FILE.is_file() else []


def match(name: str, code: str = "") -> dict | None:
    """Exact code first, then the closest English name / code (>= 0.84 similarity)."""
    bs = books()
    if code:
        hit = next((b for b in bs if b["code"].upper() == code.strip().upper()), None)
        if hit:
            return hit
    n = _norm(name)
    best, score = None, 0.0
    for b in bs:
        for cand in (b["en"], b["code"]):
            r = difflib.SequenceMatcher(None, n, _norm(cand)).ratio()
            if r > score:
                best, score = b, r
    return best if score >= 0.84 else None
