#!/usr/bin/env python3
"""Rename a book's code in Sanity: chapters (and their drafts), the granth-<CODE> document and the import cards.

  python rename_code.py OLD NEW            preview only (nothing written)
  python rename_code.py OLD NEW --apply    do it. Every document is saved to backups/ first (also uploaded by the workflow).
  python rename_code.py --undo backups/rename-OLD-to-NEW.json    put the old documents back

What changes: `samhitaCode`; the document _id when it starts with chapter-OLD- / granth-OLD; shloka and group IDs that
start with "OLD."  Verse text, translations and everything else are copied unchanged.
Safety: stops if NEW is already used, or if another document points at a chapter whose _id would change.
It does NOT touch your Studio list (studio/schema/structure.ts + review-app/lib/granth-catalog.json): change the code there too.
"""
import sanity_guard  # noqa: F401  GUARD201: request tag and limit
import argparse, json, re, sys, os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pdf_import import Sanity

CODE_RE = re.compile(r"^[A-Z0-9_]{2,40}$")


def new_id(i: str, old: str, new: str) -> str:
    d = i.startswith("drafts.")
    core = i[7:] if d else i
    for pre in (f"chapter-{old}-", f"granth-{old}", f"pdfImportJob-{old}"):
        if core.startswith(pre):
            core = core.replace(f"{pre}", pre.replace(old, new), 1)
            break
    return ("drafts." if d else "") + core


def fix_ids(x, old: str, new: str):
    """shlokaId / groupId / shlokaIds that start with 'OLD.' (walks the whole document)."""
    if isinstance(x, dict):
        for k, v in list(x.items()):
            if k in ("shlokaId", "groupId") and isinstance(v, str) and v.startswith(old + "."):
                x[k] = new + v[len(old):]
            elif k == "shlokaIds" and isinstance(v, list):
                x[k] = [new + s[len(old):] if isinstance(s, str) and s.startswith(old + ".") else s for s in v]
            else:
                fix_ids(v, old, new)
    elif isinstance(x, list):
        for v in x:
            fix_ids(v, old, new)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old", nargs="?"); ap.add_argument("new", nargs="?")
    ap.add_argument("--apply", action="store_true"); ap.add_argument("--undo", default="")
    a = ap.parse_args()
    s = Sanity()
    if a.undo:
        data = json.loads(Path(a.undo).read_text("utf-8"))
        for d in data["new"]:
            s.mutate([{"delete": {"id": d}}])
        for d in data["docs"]:
            s.mutate([{"createOrReplace": d}])
        print(f"restored {len(data['docs'])} document(s)"); return 0
    old, new = (a.old or "").strip().upper(), (a.new or "").strip().upper()
    if not (CODE_RE.match(old) and CODE_RE.match(new)) or old == new:
        sys.exit("Codes: capital letters, digits and _ only (2-40 characters), and the two codes must differ.")
    if s.query('count(*[_type=="chapter" && samhitaCode==$c]) + count(*[_type=="granth" && code==$c]) + count(*[_id==$g])', {"c": new, "g": f"granth-{new}"}):
        sys.exit(f"{new} is already used by another book in Sanity. Choose a different code.")
    chapters = s.query('*[_type=="chapter" && samhitaCode==$c]', {"c": old}) or []
    others = s.query('*[(_type=="granth" && code==$c) || _id==$g || (_type=="pdfImportJob" && code==$c)]', {"c": old, "g": f"granth-{old}"}) or []
    docs = chapters + [d for d in others if d["_id"] not in {c["_id"] for c in chapters}]
    plan = [(d, new_id(d["_id"], old, new)) for d in docs]
    changing = [d["_id"] for d, n in plan if n != d["_id"]]
    for i in changing:
        base = i[7:] if i.startswith("drafts.") else i
        refs = [r for r in (s.query('*[references($i) && !(_id in $ids)]._id', {"i": base, "ids": changing}) or [])]
        if refs:
            sys.exit(f"Stopped: {refs[:5]} point to {base}; its ID would change. Nothing was written.")
    print(f"{old} -> {new}: {len(chapters)} chapter document(s) (incl. drafts), {len(others)} other document(s); {len(changing)} get a new _id")
    if not a.apply:
        print("Preview only. Nothing written."); return 0
    out = Path("backups"); out.mkdir(exist_ok=True)
    bk = out / f"rename-{old}-to-{new}.json"
    bk.write_text(json.dumps({"docs": docs, "new": [n for d, n in plan if n != d["_id"]]}, ensure_ascii=False), "utf-8")
    done = 0
    for d, nid in plan:                                   # create the new document first, then delete the old one
        nd = json.loads(json.dumps(d)); nd["_id"] = nid
        for k in ("_rev", "_createdAt", "_updatedAt"):
            nd.pop(k, None)
        if "samhitaCode" in nd: nd["samhitaCode"] = new
        if "code" in nd and nd.get("code") == old: nd["code"] = new
        fix_ids(nd, old, new)
        muts = [{"createOrReplace": nd}] + ([{"delete": {"id": d["_id"]}}] if nid != d["_id"] else [])
        s.mutate(muts); done += 1
    print(f"done: {done} document(s). Backup: {bk}. Now change {old} to {new} in structure.ts and granth-catalog.json too.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
