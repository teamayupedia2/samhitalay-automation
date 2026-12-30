#!/usr/bin/env python3
"""
Per-granth information for the PUBLIC page of every book (Samhitalaya web).

  python job/granth_info.py                 read Sanity, write public-data/granth/<CODE>.json + public-data/index.json
  python job/granth_info.py --push          also save the counts into each book's `granth-<CODE>` document in Sanity (see studio/schema/structure.ts)
  python job/granth_info.py --init-about    only add the books missing from job/granth-about.json (empty template), then stop
  python job/granth_info.py --book CS,SS    only these books

Two sources are merged, so nothing is invented:
  1. COUNTED from Sanity (read only): chapters, verses, verse groups, how much has sandhi-viccheda / anvaya / translations /
     teekas / chandas / word analysis / tags, which languages and which teekas exist, and the contents (sthana > adhyaya).
  2. WRITTEN BY YOU in job/granth-about.json: author, period, summary, edition credit, licence, cover image, links.
     The script never fills these; it lists what is still missing for each book under `todo`.

`publicReady` is true only when the book has content and the about-file has summary + licence/edition note,
so a half-finished book does not go public by accident.
Env: SANITY_PROJECT_ID, SANITY_TOKEN (a read token is enough, unless --push), SANITY_DATASET (default production).
"""
from __future__ import annotations

import sanity_guard  # noqa: F401  GUARD201: request tag and limit
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "review-app" / "lib" / "granth-catalog.json"
ABOUT = Path(__file__).resolve().parent / "granth-about.json"
OUT = ROOT / "public-data"
API = "v2024-01-01"
PAGE = 300

ABOUT_TEMPLATE = {
    "public": True,                 # false = never publish this book's page
    "author": "", "authorSa": "",
    "period": "",                   # as you want it shown, e.g. "c. 7th century CE"
    "tradition": "",                # e.g. Rasashastra, Kayachikitsa, Nighantu
    "summary": {"en": "", "hi": "", "mr": "", "sa": ""},
    "commentators": [],             # [{"name": "...", "work": "..."}]
    "edition": "",                  # the printed/online edition the text was taken from
    "sourceCredit": "",             # who must be credited (site, press, editor, translator)
    "license": "",                  # e.g. "Public domain", "CC BY-NC", "Permission from X"
    "cover": "",                    # image link
    "links": [],                    # [{"label": "...", "url": "..."}]
}

_U = 'coalesce(isGrouped, false) == false'                       # a verse that is not part of a group


def _units(expr: str) -> str:
    """count of verses + groups that satisfy `expr` (GROQ filter)."""
    return f"(count(verses[{_U} && ({expr})]) + count(groups[{expr}]))"


def _nonempty(f: str) -> str:
    return f'defined({f}) && {f} != ""'


QUERY = f"""*[_type == "chapter" && !(_id in path("drafts.**"))] | order(_id asc) [$from...$to] {{
  _id, title, chapterName, samhitaCode, sthana, chapter, source,
  "pdfStatus": pdfImport.reviewStatus,
  "verses": count(verses[{_U}]), "groups": count(groups),
  "sandhi": {_units(_nonempty("sandhiviccheda"))},
  "anvaya": {_units(_nonempty("anvaya"))},
  "reviewed": {_units('anvayaMeta.reviewStatus in ["approved", "edited"]')},
  "translated": {_units("count(translations) > 0")},
  "teeka": {_units("count(teekas) > 0")},
  "chandas": {_units(_nonempty("chandas"))},
  "words": {_units("count(words) > 0")},
  "tagged": {_units("count(tags) > 0")},
  "langs": coalesce(verses[].translations[].language, []) + coalesce(groups[].translations[].language, []),
  "teekaNames": coalesce(verses[].teekas[].name, []) + coalesce(groups[].teekas[].name, [])
}}"""


# ------------------------------------------------------------------ pure part (tested offline)

def _n(x) -> float:
    """sthana / chapter numbers may arrive as 3, "3" or None: sort them as numbers."""
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def pct(n: int, total: int) -> float:
    return round(100.0 * n / total, 1) if total else 0.0


def load_catalog(path: Path = CATALOG) -> list[dict]:
    """[{code, en, sa, group, groupId, rank, sthanas}] in the order of your Studio sidebar."""
    data = json.loads(path.read_text("utf-8"))
    out = []
    for g in data.get("groups", []):
        for b in g.get("books", []):
            out.append({**b, "group": g.get("title", ""), "groupId": g.get("id", ""), "rank": len(out)})
    return out


def sthana_label(book: dict, key) -> tuple[str, str]:
    s = (book.get("sthanas") or {}).get(str(key))
    return (s[0], s[1]) if s else ("", "")


def aggregate(chapters: list[dict], catalog: list[dict], about: dict, now: str) -> dict:
    """chapters = rows returned by QUERY. Returns {code: info}. Books of the catalog that have no chapter yet are included (empty)."""
    by_code: dict[str, list[dict]] = {}
    for c in chapters:
        by_code.setdefault(c.get("samhitaCode") or "?", []).append(c)
    cat = {b["code"]: b for b in catalog}
    codes = [b["code"] for b in catalog] + sorted(k for k in by_code if k not in cat)
    result = {}
    for code in codes:
        b = cat.get(code) or {"code": code, "en": code, "sa": "", "group": "", "groupId": "", "rank": len(cat), "sthanas": {}}   # not in structure.ts yet
        rows = sorted(by_code.get(code, []), key=lambda c: (_n(c.get("sthana")), _n(c.get("chapter"))))
        verses = sum(c.get("verses") or 0 for c in rows)
        groups = sum(c.get("groups") or 0 for c in rows)
        units = verses + groups
        cov = {k: {"count": sum(c.get(k) or 0 for c in rows)} for k in ("sandhi", "anvaya", "reviewed", "translated", "teeka", "chandas", "words", "tagged")}
        for v in cov.values():
            v["percent"] = pct(v["count"], units)
        langs = sorted({x for c in rows for x in (c.get("langs") or []) if x})
        teekas: dict[str, int] = {}
        for c in rows:
            for n in c.get("teekaNames") or []:
                if n:
                    teekas[n] = teekas.get(n, 0) + 1
        sthanas: dict = {}
        for c in rows:
            key = str(c["sthana"]) if c.get("sthana") not in (None, "") else "0"
            s = sthanas.setdefault(key, {"sthana": key, "chapters": []})
            s["chapters"].append({"id": c["_id"], "chapter": c.get("chapter"), "name": c.get("chapterName") or c.get("title") or "",
                                  "units": (c.get("verses") or 0) + (c.get("groups") or 0)})
        contents = []
        for key in sorted(sthanas, key=_n):
            s = sthanas[key]
            sa, en = sthana_label(b, key)
            s["sthanaSa"], s["sthanaEn"] = sa, en
            s["units"] = sum(x["units"] for x in s["chapters"])
            contents.append(s)
        pending_pdf = sum(1 for c in rows if c.get("pdfStatus") == "unreviewed")
        man = {**ABOUT_TEMPLATE, **{k: v for k, v in (about.get(code) or {}).items() if not k.startswith("_")}}
        todo = []
        if not rows:
            todo.append("no chapters in Sanity yet")
        if not (man.get("summary") or {}).get("en"):
            todo.append("about: English summary")
        if not (man.get("license") or man.get("edition") or man.get("sourceCredit")):
            todo.append("about: licence / edition / source credit")
        if not man.get("author"):
            todo.append("about: author")
        if pending_pdf:
            todo.append(f"{pending_pdf} PDF-imported chapter(s) not reviewed yet")
        result[code] = {
            "code": code, "nameEn": b.get("en", ""), "nameSa": b.get("sa", ""), "group": b.get("group", ""), "groupId": b.get("groupId", ""),
            "rank": b.get("rank", 0),
            "stats": {"sthanas": len([k for k in sthanas if k != "0"]) or (1 if sthanas else 0), "chapters": len(rows), "verses": verses, "groups": groups, "units": units},
            "coverage": cov, "languages": langs,
            "teekas": [{"name": n, "chapters": k} for n, k in sorted(teekas.items(), key=lambda kv: -kv[1])],
            "sources": sorted({c["source"] for c in rows if c.get("source")}),
            "contents": contents, "about": man,
            "publicReady": bool(rows) and man.get("public", True) is not False and bool((man.get("summary") or {}).get("en"))
                           and bool(man.get("license") or man.get("edition") or man.get("sourceCredit")),
            "todo": todo, "updatedAt": now,
        }
    return result


def add_missing_about(catalog: list[dict], path: Path = ABOUT) -> int:
    cur = json.loads(path.read_text("utf-8")) if path.is_file() else {}
    added = 0
    for b in catalog:
        if b["code"] not in cur:
            cur[b["code"]] = {**ABOUT_TEMPLATE, "_name": b.get("en", "")}
            added += 1
    path.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
    return added


# ------------------------------------------------------------------ Sanity (network)

class Sanity:
    def __init__(self):
        import requests
        self.r = requests.Session()
        self.pid, self.ds = os.environ.get("SANITY_PROJECT_ID"), os.environ.get("SANITY_DATASET", "production")
        tok = os.environ.get("SANITY_TOKEN")
        if not (self.pid and tok):
            sys.exit("Set SANITY_PROJECT_ID and SANITY_TOKEN")
        self.r.headers["Authorization"] = f"Bearer {tok}"

    def chapters(self, only: set[str] | None = None) -> list[dict]:
        out, start = [], 0
        while True:
            res = self.r.get(f"https://{self.pid}.api.sanity.io/{API}/data/query/{self.ds}",
                             params={"query": QUERY, "$from": start, "$to": start + PAGE}, timeout=180)
            if res.status_code >= 400:
                sys.exit(f"Sanity query failed {res.status_code}: {res.text[:400]}")
            rows = res.json().get("result") or []
            out += [r for r in rows if not only or r.get("samhitaCode") in only]
            print(f"  read {start + len(rows)} chapters", flush=True)
            if len(rows) < PAGE:
                return out
            start += PAGE

    def mutate(self, mutations: list[dict]):
        for i in range(0, len(mutations), 20):
            res = self.r.post(f"https://{self.pid}.api.sanity.io/{API}/data/mutate/{self.ds}",
                              json={"mutations": mutations[i:i + 20]}, timeout=120)
            if res.status_code >= 400:
                sys.exit(f"Sanity write failed {res.status_code}: {res.text[:400]}")


def to_mutations(info: dict, book: dict | None = None) -> list[dict]:
    """Save the counts into the book's ONE `granth-<CODE>` document (created if missing).
    Structure fields that come from structure.ts (order, category, sthana list) are refreshed every time; names only when empty
    (a scholar may have edited them); book information (author, edition ...) is never touched here."""
    code, book = info["code"], book or {}
    sthanas = [{"_key": f"s{k}", "number": int(k) if str(k).isdigit() else 0, "nameSa": v[0], "nameEn": v[1]}
               for k, v in sorted((book.get("sthanas") or {}).items(), key=lambda kv: _n(kv[0]))]
    return [
        {"createIfNotExists": {"_id": f"granth-{code}", "_type": "granth", "code": code}},
        {"patch": {"id": f"granth-{code}",
                   "setIfMissing": {"titleEn": info["nameEn"], "titleSa": info["nameSa"]},
                   "set": {"group": info.get("groupId") or info["group"], "rank": info["rank"], "flat": book.get("flat", not sthanas), "sthanas": sthanas,
                           "publicPage": {"ready": info["publicReady"], "units": info["stats"]["units"], "updatedAt": info["updatedAt"],
                                          "json": json.dumps(info, ensure_ascii=False)}}}},
    ]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--push", action="store_true", help="also save the counts into the granth-<CODE> documents in Sanity")
    ap.add_argument("--init-about", action="store_true", help="add missing books to job/granth-about.json and stop")
    ap.add_argument("--book", default="", help="only these samhitaCodes, comma separated")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    catalog = load_catalog()
    if a.init_about:
        print(f"added {add_missing_about(catalog)} book(s) to {ABOUT}"); return
    only = {x.strip() for x in a.book.split(",") if x.strip()} or None
    about = json.loads(ABOUT.read_text("utf-8")) if ABOUT.is_file() else {}
    sn = Sanity()
    rows = sn.chapters(only)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    info = aggregate(rows, [b for b in catalog if not only or b["code"] in only], about, now)
    (a.out / "granth").mkdir(parents=True, exist_ok=True)
    for code, d in info.items():
        (a.out / "granth" / f"{code}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    index = [{k: d[k] for k in ("code", "nameEn", "nameSa", "group", "groupId", "rank", "publicReady")} | {"units": d["stats"]["units"], "chapters": d["stats"]["chapters"],
             "languages": d["languages"]} for d in info.values()]
    (a.out / "index.json").write_text(json.dumps({"updatedAt": now, "books": index}, ensure_ascii=False, indent=1), encoding="utf-8")
    ready = sum(1 for d in info.values() if d["publicReady"])
    print(f"{len(info)} books written to {a.out} ({ready} public-ready, {sum(1 for d in info.values() if d['stats']['units'])} with content)")
    for d in info.values():
        if d["stats"]["units"] and d["todo"]:
            print(f"  {d['code']}: " + "; ".join(d["todo"]))
    if a.push:
        by_code = {b["code"]: b for b in catalog}
        sn.mutate([m for d in info.values() for m in to_mutations(d, by_code.get(d["code"]))])
        print(f"pushed {len(info)} granth documents")


if __name__ == "__main__":
    main()
