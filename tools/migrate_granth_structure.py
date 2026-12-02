#!/usr/bin/env python3
"""
One-time migration: granth-wide data moves out of `chapter` / `granthInfo` / `granthStats` into ONE `granth-<CODE>` document per book.

  python tools/migrate_granth_structure.py plan                        read only: shows exactly what would change
  python tools/migrate_granth_structure.py apply                       backs up first, then migrates
  python tools/migrate_granth_structure.py apply --keep-chapter-fields   same, but leaves the old values on the chapters
                                                                        (use it until your website reads the granth document)
  python tools/migrate_granth_structure.py undo                        puts everything back from the latest backup
  python tools/migrate_granth_structure.py undo --backup FILE.json     ... from a backup file instead
  python tools/migrate_granth_structure.py backups                     lists the backups saved in Sanity

What moves
  granthInfo-<CODE> + granthStats-<CODE>  ->  granth-<CODE>   (book details; counts go to `publicPage`)
  chapter.samhita / samhitaSanskrit       ->  granth.titleEn / titleSa      (only where the granth has no title yet)
  chapter.sthanaName                      ->  granth.sthanas[].nameSa        (only for sthanas structure.ts does not name)
  chapter.pdfImport.language              ->  granth.commentaryLanguage
  chapter.pdfImport.sourceUrl             ->  granth.source.url
  verse.samhitaSanskrit                   ->  (same value as granth.titleSa: dropped from every verse)
  structure.ts (names, category, order, sthanas, flat) is the base of every granth document.

Safety
  * `plan` never writes. `apply` writes the backup FIRST (a local file in backups/ and a `migrationBackup-...` document in Sanity);
    if that fails, nothing else is touched.
  * `undo` recreates the old granthInfo / granthStats documents, deletes the granth documents this run created, restores any granth
    document it overwrote, and puts every removed chapter value back. It marks the backup as undone (a second undo needs --force).
  * Anything you edited in a granth document AFTER `apply` is lost by `undo`; chapters imported after `apply` are not touched by it.
Env: SANITY_PROJECT_ID, SANITY_TOKEN (Editor), SANITY_DATASET (default production).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "review-app" / "lib" / "granth-catalog.json"
BACKUP_DIR = ROOT / "backups"
API = "v2024-01-01"
KIND = "granth-structure-migration"
OLD_TYPES = ("granthInfo", "granthStats")
SYSTEM = ("_id", "_type", "_rev", "_createdAt", "_updatedAt")
TOP_FIELDS = ("samhita", "samhitaSanskrit", "sthanaName")          # removed from every chapter
PDF_FIELDS = (("pdfImport.language", "language"), ("pdfImport.sourceUrl", "sourceUrl"))


# ------------------------------------------------------------------ pure part (tested offline)

def load_catalog(path: Path = CATALOG) -> list[dict]:
    """[{code, sa, en, group (id), flat, rank, sthanas: {"1": [sa, en]}}] in Studio sidebar order."""
    out = []
    for g in json.loads(path.read_text("utf-8")).get("groups", []):
        for b in g.get("books", []):
            out.append({**b, "group": g.get("id", ""), "rank": len(out)})
    return out


def _strip(doc: dict) -> dict:
    return {k: v for k, v in doc.items() if k not in SYSTEM}


def _common(values) -> str:
    c = Counter(v for v in values if v)
    return c.most_common(1)[0][0] if c else ""


def _sthana_list(pairs: dict) -> list[dict]:
    return [{"_key": f"s{k}", "number": int(k) if str(k).isdigit() else 0, "nameSa": v[0], "nameEn": v[1]}
            for k, v in sorted(pairs.items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0)]


def build_granth(code: str, cat: dict | None, info: dict | None, stats: dict | None, chapters: list[dict], rank: int) -> tuple[dict, list[str]]:
    """The merged document for one book + a list of warnings. Order of precedence:
    what a reviewer already wrote in granthInfo > structure.ts > values found on chapters (only to fill gaps)."""
    warns: list[str] = []
    doc: dict = {"_id": f"granth-{code}", "_type": "granth", "code": code}
    cat = cat or {}
    doc["titleSa"], doc["titleEn"] = cat.get("sa", ""), cat.get("en", "")
    doc["group"], doc["rank"] = cat.get("group", ""), cat.get("rank", rank)
    sth = {str(k): list(v) for k, v in (cat.get("sthanas") or {}).items()}
    # book details already written (PDF import / review site)
    if info:
        for k, v in _strip(info).items():
            if k in ("samhitaCode", "group"):          # `code` replaces samhitaCode; structure.ts decides the category
                continue
            if v in (None, "", [], {}):
                continue
            doc[k] = v
    # counts of the weekly job
    if stats:
        doc["publicPage"] = {k: v for k, v in {"ready": stats.get("publicReady"), "units": stats.get("units"),
                                               "updatedAt": stats.get("updatedAt"), "json": stats.get("json")}.items() if v is not None}
    # fill gaps from the chapters (these values are the same on every chapter of a granth: take the most common)
    names_en = [c.get("samhita") for c in chapters]
    names_sa = [c.get("samhitaSanskrit") for c in chapters] + [v for c in chapters for v in (c.get("vk") or {}).values()]
    for key, vals in (("titleEn", names_en), ("titleSa", names_sa)):
        distinct = {v for v in vals if v}
        if len(distinct) > 1:
            warns.append(f"{code}: chapters disagree on {key}: {sorted(distinct)[:3]} (kept '{doc.get(key) or _common(vals)}')")
        if not doc.get(key):
            doc[key] = _common(vals)
    for n in sorted({str(c["sthana"]) for c in chapters if c.get("sthana") not in (None, "")}):
        name = _common(c.get("sthanaName") for c in chapters if str(c.get("sthana")) == n)
        if name and n not in sth:
            sth[n] = [name, ""]
        elif name and sth[n][0] and name.strip() != sth[n][0].strip():
            warns.append(f"{code}: sthana {n} is '{name}' on chapters but '{sth[n][0]}' in structure.ts (structure.ts kept)")
    doc["sthanas"] = _sthana_list(sth)
    doc["flat"] = bool(cat.get("flat")) if cat else not sth
    lang = _common(c.get("language") for c in chapters)
    if lang and not doc.get("commentaryLanguage"):
        doc["commentaryLanguage"] = lang
    url = _common(c.get("sourceUrl") for c in chapters)
    if url and not (doc.get("source") or {}).get("url"):
        doc["source"] = {**(doc.get("source") or {}), "url": url}
    return doc, warns


def chapter_removals(c: dict) -> dict[str, object]:
    """{sanity path: old value} for everything this chapter loses."""
    out: dict[str, object] = {}
    for f in TOP_FIELDS:
        if c.get(f) not in (None, ""):
            out[f] = c[f]
    for path, field in PDF_FIELDS:
        if c.get(field) not in (None, ""):
            out[path] = c[field]
    for key, val in (c.get("vk") or {}).items():
        out[f'verses[_key=="{key}"].samhitaSanskrit'] = val
    return out


def compact_removals(rem: dict) -> dict:
    """Backup form: verse values grouped by value (a granth has one name, so this is tiny)."""
    top = {p: v for p, v in rem.items() if not p.startswith("verses[")}
    by_val: dict[str, list[str]] = {}
    for p, v in rem.items():
        if p.startswith("verses[_key=="):
            by_val.setdefault(v, []).append(p[len('verses[_key=="'):-len('"].samhitaSanskrit')])
    return {"top": top, "verses": [{"value": v, "keys": ks} for v, ks in by_val.items()]}


def expand_removals(c: dict) -> dict:
    out = dict(c["top"])
    for g in c["verses"]:
        for k in g["keys"]:
            out[f'verses[_key=="{k}"].samhitaSanskrit'] = g["value"]
    return out


def plan_migration(catalog: list[dict], old_docs: list[dict], existing_granth: dict[str, dict], chapters: list[dict], keep_chapter_fields: bool) -> dict:
    """Everything `apply` would do, as data (no network)."""
    cat = {b["code"]: b for b in catalog}
    info = {d["_id"].split("granthInfo-", 1)[1]: d for d in old_docs if d["_type"] == "granthInfo" and not d["_id"].startswith("drafts.")}
    stats = {d["_id"].split("granthStats-", 1)[1]: d for d in old_docs if d["_type"] == "granthStats" and not d["_id"].startswith("drafts.")}
    by_code: dict[str, list[dict]] = {}
    for c in chapters:
        if c.get("samhitaCode"):
            by_code.setdefault(c["samhitaCode"], []).append(c)
    codes = [b["code"] for b in catalog] + sorted({*info, *stats, *by_code} - set(cat))
    new_docs, warns = [], []
    for i, code in enumerate(codes):
        d, w = build_granth(code, cat.get(code), info.get(code), stats.get(code), by_code.get(code, []), i)
        new_docs.append(d); warns += w
    drafts_old = [d for d in old_docs if d["_id"].startswith("drafts.")]
    removals = [] if keep_chapter_fields else [(c["_id"], r) for c in chapters if (r := chapter_removals(c))]
    return {
        "granth": new_docs,
        "created": [d["_id"] for d in new_docs if d["_id"] not in existing_granth],
        "overwritten": [existing_granth[d["_id"]] for d in new_docs if d["_id"] in existing_granth],
        "deleted": old_docs,                       # published AND draft copies of granthInfo / granthStats
        "drafts_old": [d["_id"] for d in drafts_old],
        "removals": removals,
        "warnings": warns,
    }


def make_backup(plan: dict, stamp: str, project: str, dataset: str, kept: bool) -> dict:
    return {"kind": KIND, "version": 1, "createdAt": stamp, "project": project, "dataset": dataset, "status": "applying",
            "keptChapterFields": kept, "created": plan["created"], "overwritten": plan["overwritten"], "deleted": plan["deleted"],
            "chapters": [{"id": cid, **compact_removals(rem)} for cid, rem in plan["removals"]]}


def undo_mutations(bk: dict, existing_chapter_ids: set[str]) -> tuple[list[dict], list[str]]:
    """Mutations that restore the state saved in a backup. Returns (mutations, skipped chapter ids)."""
    muts = [{"delete": {"id": i}} for i in bk["created"]]
    muts += [{"createOrReplace": _strip_for_create(d)} for d in bk["overwritten"] + bk["deleted"]]
    skipped = []
    for c in bk["chapters"]:
        if c["id"] not in existing_chapter_ids:
            skipped.append(c["id"]); continue
        muts.append({"patch": {"id": c["id"], "set": expand_removals(c)}})
    return muts, skipped


def _strip_for_create(doc: dict) -> dict:
    return {k: v for k, v in doc.items() if k not in ("_rev", "_createdAt", "_updatedAt")}


def apply_mutations(plan: dict) -> list[dict]:
    muts = [{"createOrReplace": d} for d in plan["granth"]]
    muts += [{"delete": {"id": d["_id"]}} for d in plan["deleted"]]
    muts += [{"patch": {"id": cid, "unset": list(rem)}} for cid, rem in plan["removals"]]
    return muts


# ------------------------------------------------------------------ Sanity (network)

CHAPTER_Q = ('*[_type == "chapter" && (defined(samhita) || defined(samhitaSanskrit) || defined(sthanaName) || defined(pdfImport.language) '
             '|| defined(pdfImport.sourceUrl) || count(verses[defined(samhitaSanskrit)]) > 0)] | order(_id asc) [$from...$to]'
             '{_id, samhitaCode, sthana, samhita, samhitaSanskrit, sthanaName, "language": pdfImport.language, "sourceUrl": pdfImport.sourceUrl, '
             '"vk": verses[defined(samhitaSanskrit)]{_key, "v": samhitaSanskrit}}')
PAGE = 100


class Sanity:
    def __init__(self):
        import requests
        self.r = requests.Session()
        self.pid, self.ds = os.environ.get("SANITY_PROJECT_ID"), os.environ.get("SANITY_DATASET", "production")
        tok = os.environ.get("SANITY_TOKEN")
        if not (self.pid and tok):
            sys.exit("Set SANITY_PROJECT_ID and SANITY_TOKEN (an Editor token)")
        self.r.headers["Authorization"] = f"Bearer {tok}"
        self.base = f"https://{self.pid}.api.sanity.io/{API}/data"

    def query(self, q: str, params: dict | None = None):
        res = self.r.post(f"{self.base}/query/{self.ds}", json={"query": q, "params": params or {}}, timeout=180)
        if res.status_code >= 400:
            sys.exit(f"Sanity query failed {res.status_code}: {res.text[:400]}")
        return res.json().get("result")

    def mutate(self, muts: list[dict]):
        for i in range(0, len(muts), 40):
            res = self.r.post(f"{self.base}/mutate/{self.ds}", json={"mutations": muts[i:i + 40]}, timeout=180)
            if res.status_code >= 400:
                sys.exit(f"Sanity write failed {res.status_code}: {res.text[:500]}\n(nothing after this batch was written: run `undo` to restore the backup)")

    # --- the few reads the migration needs
    def chapters(self) -> list[dict]:
        out, start = [], 0
        while True:
            rows = self.query(CHAPTER_Q, {"from": start, "to": start + PAGE}) or []
            for r in rows:
                r["vk"] = {x["_key"]: x["v"] for x in (r.get("vk") or [])}
            out += rows
            if len(rows) < PAGE:
                return out
            start += PAGE

    def old_docs(self) -> list[dict]:
        return self.query('*[_type in $t]', {"t": list(OLD_TYPES)}) or []

    def granth_docs(self) -> dict[str, dict]:
        return {d["_id"]: d for d in (self.query('*[_type == "granth"]') or []) if not d["_id"].startswith("drafts.")}

    def existing_ids(self, ids: list[str]) -> set[str]:
        out: set[str] = set()
        for i in range(0, len(ids), 200):
            out |= set(self.query('*[_id in $ids]._id', {"ids": ids[i:i + 200]}) or [])
        return out

    def backups(self) -> list[dict]:
        return self.query(f'*[_type == "migrationBackup" && kind == "{KIND}"] | order(createdAt desc){{_id, createdAt, status, summary}}') or []

    def get(self, doc_id: str) -> dict | None:
        return self.query('*[_id == $id][0]', {"id": doc_id})


# ------------------------------------------------------------------ commands

def _summary(plan: dict) -> str:
    n_ch = len(plan["removals"]); n_v = sum(sum(1 for p in r if p.startswith("verses[")) for _, r in plan["removals"])
    return (f"{len(plan['granth'])} granth documents ({len(plan['created'])} new, {len(plan['overwritten'])} replaced); "
            f"{len(plan['deleted'])} old granthInfo/granthStats documents merged in; {n_ch} chapters lose granth-wide values ({n_v} verse values)")


def cmd_plan(sn, a) -> dict:
    catalog = load_catalog()
    plan = plan_migration(catalog, sn.old_docs(), sn.granth_docs(), sn.chapters(), a.keep_chapter_fields)
    print("\nPLAN (nothing has been written)\n  " + _summary(plan))
    codes_with_data = [d["code"] for d in plan["granth"] if d.get("reviewStatus") or d.get("publicPage")]
    print(f"  books that already had book details or counts: {', '.join(codes_with_data) or 'none'}")
    if plan["drafts_old"]:
        print(f"  NOTE: {len(plan['drafts_old'])} unpublished Studio draft(s) of granthInfo/granthStats will be removed too (kept in the backup): {plan['drafts_old'][:5]}")
    for w in plan["warnings"]:
        print("  WARNING:", w)
    return plan


def cmd_apply(sn, a):
    plan = cmd_plan(sn, a)
    if not (plan["created"] or plan["overwritten"] or plan["deleted"] or plan["removals"]):
        print("Nothing to do."); return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bk = make_backup(plan, stamp, getattr(sn, "pid", ""), getattr(sn, "ds", ""), a.keep_chapter_fields)
    bk["summary"] = _summary(plan)
    BACKUP_DIR.mkdir(exist_ok=True)
    f = BACKUP_DIR / f"granth-migration-{stamp}.json"
    f.write_text(json.dumps(bk, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nbackup file written: {f}")
    if not a.no_sanity_backup:
        doc = {"_id": f"migrationBackup-{stamp}", "_type": "migrationBackup", "kind": KIND, "createdAt": bk["createdAt"], "status": "applying",
               "summary": bk["summary"], "payload": json.dumps(bk, ensure_ascii=False)}
        sn.mutate([{"create": doc}])
        print(f"backup document saved in Sanity: {doc['_id']}")
    sn.mutate(apply_mutations(plan))
    if not a.no_sanity_backup:
        sn.mutate([{"patch": {"id": f"migrationBackup-{stamp}", "set": {"status": "applied"}}}])
    bk["status"] = "applied"; f.write_text(json.dumps(bk, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\nDONE. To go back:  python tools/migrate_granth_structure.py undo")


def cmd_undo(sn, a):
    doc_id = None
    if a.backup:
        bk = json.loads(Path(a.backup).read_text("utf-8"))
        doc_id = f"migrationBackup-{bk['createdAt']}"
    else:
        rows = [r for r in sn.backups() if a.force or r.get("status") != "undone"]
        if not rows:
            sys.exit("No backup to undo (all are already undone; use --force to undo one again, or --backup FILE).")
        doc = sn.get(rows[0]["_id"]); bk = json.loads(doc["payload"]); doc_id = doc["_id"]
    if bk.get("kind") != KIND:
        sys.exit("That is not a granth-structure migration backup.")
    ids = [c["id"] for c in bk["chapters"]]
    muts, skipped = undo_mutations(bk, sn.existing_ids(ids) if ids else set())
    print(f"UNDO of the migration made at {bk['createdAt']}: {bk.get('summary', '')}")
    print(f"  deletes {len(bk['created'])} granth documents, recreates {len(bk['deleted']) + len(bk['overwritten'])} documents, "
          f"restores values on {len(ids) - len(skipped)} chapters" + (f" ({len(skipped)} chapters no longer exist: skipped)" if skipped else ""))
    if a.dry_run:
        print("  (dry run: nothing written)"); return
    sn.mutate(muts)
    if sn.get(doc_id):
        sn.mutate([{"patch": {"id": doc_id, "set": {"status": "undone", "undoneAt": datetime.now(timezone.utc).isoformat(timespec="seconds")}}}])
    print("DONE. Everything is back as before the migration.")


def cmd_backups(sn, a):
    rows = sn.backups()
    for r in rows:
        print(f"{r['_id']}  {r.get('status', '?'):9}  {r.get('summary', '')}")
    if not rows:
        print("no backups in Sanity yet")
    if BACKUP_DIR.is_dir():
        for f in sorted(BACKUP_DIR.glob("granth-migration-*.json")):
            print("local file:", f)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["plan", "apply", "undo", "backups"])
    ap.add_argument("--keep-chapter-fields", action="store_true", help="do not remove the old values from the chapters")
    ap.add_argument("--no-sanity-backup", action="store_true", help="local backup file only")
    ap.add_argument("--backup", help="undo from this backup file")
    ap.add_argument("--force", action="store_true", help="undo again even if the backup is marked undone")
    ap.add_argument("--dry-run", action="store_true", help="undo: show what would be restored")
    a = ap.parse_args()
    {"plan": cmd_plan, "apply": cmd_apply, "undo": cmd_undo, "backups": cmd_backups}[a.command](Sanity(), a)


if __name__ == "__main__":
    main()
