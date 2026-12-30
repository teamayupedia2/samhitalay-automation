"""Second read: compares each verse read from a page with the page picture, letter by letter."""
import json
import os
import re

PROMPT = """Below are the Sanskrit verses read from this scanned page, each with an index.
Compare them with the picture LETTER BY LETTER. Report only places where the text differs from what is PRINTED.
Copy what is printed, even if another word would be more familiar or more correct. Never guess: if you cannot see it
clearly, leave it out. Plant, mineral and drug names, numbers and measures need special care.
Also report every verse that ends with a RANGE of verse numbers such as ॥ ४१८–४२५ ॥.
Answer in JSON: {"fixes": [{"block": 0, "read": "word as given below", "printed": "word in the picture"}],
"ranges": [[418, 425]]}

"""


def _check(pool, model, src, page):
    from google.genai import types
    mula = [b for b in page.get("blocks", []) if b.get("kind") == "mula" and b.get("text")]
    result = {"fixes": [], "ranges": []}
    if mula:
        mime = {".jpg": "image/jpeg", ".png": "image/png", ".pdf": "application/pdf"}[src.suffix]
        listing = "\n".join(f"[{i}] {b['text']}" for i, b in enumerate(mula))
        cfg = types.GenerateContentConfig(temperature=0, response_mime_type="application/json")
        part = types.Part.from_bytes(data=src.read_bytes(), mime_type=mime)
        answer = json.loads(pool.generate(model, [part, PROMPT + listing], cfg, label=src.name).text)
        for f in answer.get("fixes") or []:
            i, old, new = f.get("block"), str(f.get("read") or "").strip(), str(f.get("printed") or "").strip()
            # only a small, unambiguous change of words is accepted
            if (isinstance(i, int) and 0 <= i < len(mula) and old and new and old != new and abs(len(old) - len(new)) <= 6
                    and not re.search(r"[0-9०-९॥]", old + new) and mula[i]["text"].count(old) == 1):
                mula[i]["text"] = mula[i]["text"].replace(old, new)
                result["fixes"].append([old, new])
        for r in answer.get("ranges") or []:
            if isinstance(r, list) and len(r) == 2 and all(isinstance(x, int) for x in r) and 0 < r[1] - r[0] <= 40:
                result["ranges"].append(r)
    page["checks"] = result
    return len(result["fixes"])


def run(pages_dir, pool, model) -> str:
    """Checks up to PDF_SECOND_READ_MAX pages per run; pages already checked are skipped."""
    limit = int(os.environ.get("PDF_SECOND_READ_MAX", "100"))
    checked = fixed = failed = left = 0
    for pj in sorted(pages_dir.glob("p*.json")):
        page = json.loads(pj.read_text(encoding="utf-8"))
        if "checks" in page or page.get("_manual"):
            continue
        src = next((s for s in (pj.with_suffix(x) for x in (".jpg", ".png", ".pdf")) if s.exists()), None)
        if not src:
            continue
        if checked >= limit or failed >= 3:
            left += 1
            continue
        try:
            fixed += _check(pool, model, src, page)
        except Exception as e:
            print(f"second read: {pj.stem} failed ({str(e)[:120]})")
            failed += 1
            left += 1
            continue
        checked += 1
        tmp = pj.with_suffix(".tmp")
        tmp.write_text(json.dumps(page, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(pj)
    msg = f"second read: {checked} page(s) checked, {fixed} word(s) changed, {left} page(s) still to check"
    print(msg)
    return msg
