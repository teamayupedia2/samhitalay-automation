"""Offline test of tools/migrate_granth_structure.py against a fake in-memory Sanity: python tests/test_migrate_granth.py
Checks: plan writes nothing, apply merges + strips, undo restores EXACTLY the original data, double undo is blocked."""
import copy, json, re, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import migrate_granth_structure as mg


def ok(cond, msg):
    assert cond, "FAIL " + msg
    print("ok  ", msg)


class Fake:
    """Just enough Sanity: documents by _id, patch set/unset on `a.b` and `verses[_key=="k"].f` paths."""
    pid, ds = "p", "d"

    def __init__(self, docs):
        self.docs = {d["_id"]: copy.deepcopy(d) for d in docs}
        self.writes = 0

    # reads
    def chapters(self):
        rows = []
        for d in self.docs.values():
            if d["_type"] != "chapter":
                continue
            vk = {v["_key"]: v["samhitaSanskrit"] for v in d.get("verses", []) if v.get("samhitaSanskrit")}
            pdf = d.get("pdfImport") or {}
            if any(d.get(k) for k in mg.TOP_FIELDS) or pdf.get("language") or pdf.get("sourceUrl") or vk:
                rows.append({"_id": d["_id"], "samhitaCode": d.get("samhitaCode"), "sthana": d.get("sthana"), "samhita": d.get("samhita"),
                             "samhitaSanskrit": d.get("samhitaSanskrit"), "sthanaName": d.get("sthanaName"),
                             "language": pdf.get("language"), "sourceUrl": pdf.get("sourceUrl"), "vk": vk})
        return rows

    def old_docs(self): return [copy.deepcopy(d) for d in self.docs.values() if d["_type"] in mg.OLD_TYPES]
    def granth_docs(self): return {i: copy.deepcopy(d) for i, d in self.docs.items() if d["_type"] == "granth" and not i.startswith("drafts.")}
    def existing_ids(self, ids): return {i for i in ids if i in self.docs}
    def backups(self):
        rows = [d for d in self.docs.values() if d["_type"] == "migrationBackup"]
        return sorted(({k: d.get(k) for k in ("_id", "createdAt", "status", "summary")} for d in rows), key=lambda r: r["createdAt"], reverse=True)
    def get(self, i): return copy.deepcopy(self.docs.get(i))

    # writes
    def mutate(self, muts):
        self.writes += 1
        for m in muts:
            (op, body), = m.items()
            if op == "create":
                assert body["_id"] not in self.docs; self.docs[body["_id"]] = copy.deepcopy(body)
            elif op == "createOrReplace":
                self.docs[body["_id"]] = copy.deepcopy(body)
            elif op == "delete":
                self.docs.pop(body["id"], None)
            elif op == "patch":
                d = self.docs[body["id"]]
                for path, val in (body.get("set") or {}).items(): self._set(d, path, val)
                for path in body.get("unset") or []: self._set(d, path, None, unset=True)

    @staticmethod
    def _set(doc, path, val, unset=False):
        m = re.fullmatch(r'verses\[_key=="([^"]+)"\]\.(\w+)', path)
        if m:
            for v in doc.get("verses", []):
                if v["_key"] == m.group(1):
                    v.pop(m.group(2), None) if unset else v.__setitem__(m.group(2), val)
            return
        *head, last = path.split(".")
        for h in head: doc = doc.setdefault(h, {})
        doc.pop(last, None) if unset else doc.__setitem__(last, val)


def verse(k, **kw): return {"_key": k, "_type": "verse", "mula": "म", "samhitaSanskrit": "चरकसंहिता", **kw}

CHAPTERS = [
    {"_id": "chapter-CS-1-1", "_type": "chapter", "samhitaCode": "CS", "samhita": "Charaka Samhita", "samhitaSanskrit": "चरकसंहिता", "sthana": 1,
     "sthanaName": "सूत्रस्थानम्", "chapter": 1, "verses": [verse("a"), verse("b")]},
    {"_id": "drafts.chapter-CS-1-1", "_type": "chapter", "samhitaCode": "CS", "samhita": "Charaka Samhita", "sthana": 1, "chapter": 1, "verses": [verse("a")]},
    {"_id": "chapter-CS-9-1", "_type": "chapter", "samhitaCode": "CS", "samhita": "Charaka Samhita", "sthana": 9, "sthanaName": "नवमस्थानम्", "chapter": 1, "verses": []},
    {"_id": "chapter-RASENDRACINTAMANI-01", "_type": "chapter", "samhitaCode": "RASENDRACINTAMANI", "samhita": "Rasendracintamani",
     "samhitaSanskrit": "रसेन्द्रचिन्तामणिः", "chapter": 1, "title": "Adhyaya 1", "source": "pdf",
     "pdfImport": {"reviewStatus": "unreviewed", "language": "Hindi", "sourceUrl": "https://archive.org/details/rcm", "verses": 1},
     "verses": [verse("x", samhitaSanskrit="रसेन्द्रचिन्तामणिः", translations=[{"text": "टीका"}])]},
    {"_id": "chapter-NEWBOOK-1", "_type": "chapter", "samhitaCode": "NEWBOOK", "samhita": "A new book", "chapter": 1, "verses": []},
    {"_id": "chapter-AH-1-1", "_type": "chapter", "samhitaCode": "AH", "sthana": 1, "chapter": 1, "verses": [{"_key": "z", "mula": "x"}]},   # already clean
]
OLD = [
    {"_id": "granthInfo-RASENDRACINTAMANI", "_type": "granthInfo", "samhitaCode": "RASENDRACINTAMANI", "titleEn": "Rasendra Chintamani (edited)",
     "titleSa": "", "group": "Rasa Shastra", "authors": ["Dhundhuknath"], "commentators": ["B. Mishra"], "languages": ["Hindi"], "summary": "A book.",
     "stats": {"chapters": 1, "verses": 1}, "structure": [{"_key": "c1", "number": 1, "title": "x", "verses": 1}], "source": {"url": "", "license": "PD"},
     "cover": {"_type": "image", "asset": {"_type": "reference", "_ref": "image-aa-1x1-jpg"}}, "reviewStatus": "approved", "editedBy": "alice"},
    {"_id": "drafts.granthInfo-RASENDRACINTAMANI", "_type": "granthInfo", "samhitaCode": "RASENDRACINTAMANI", "summary": "unpublished edit"},
    {"_id": "granthStats-CS", "_type": "granthStats", "code": "CS", "nameEn": "Charaka Samhita", "units": 100, "publicReady": True, "updatedAt": "2026-11-30T00:00:00Z", "json": "{\"code\": \"CS\"}"},
]
EXISTING_GRANTH = {"_id": "granth-SS", "_type": "granth", "code": "SS", "titleEn": "hand made"}

original = [*CHAPTERS, *OLD, EXISTING_GRANTH, {"_id": "userNote-1", "_type": "userNote", "text": "untouched"}]
sn = Fake(original)
before = copy.deepcopy(sn.docs)
args = lambda **kw: type("A", (), {"keep_chapter_fields": False, "no_sanity_backup": False, "backup": None, "force": False, "dry_run": False, **kw})()

with tempfile.TemporaryDirectory() as tmp:
    mg.BACKUP_DIR = Path(tmp) / "backups"

    # ---- pure parts
    cat = mg.load_catalog()
    ok(len(cat) == 63 and cat[0]["code"] == "CS" and cat[0]["group"] == "Bruhattrayi" and cat[0]["flat"] is False, "catalog read: 63 books, group id, flat")
    rem = mg.chapter_removals(sn.chapters()[0])
    ok(mg.expand_removals(mg.compact_removals(rem)) == rem, "backup compaction is lossless")

    # ---- plan writes nothing
    plan = mg.cmd_plan(sn, args())
    ok(sn.writes == 0 and sn.docs == before, "plan wrote nothing")
    g = {d["code"]: d for d in plan["granth"]}
    ok(len(g) == 63 + 1, "granth document for all 63 structure.ts books + the unknown NEWBOOK")
    ok(g["CS"]["titleEn"] == "Charaka Samhita" and g["CS"]["titleSa"] == "चरकसंहिता" and g["CS"]["group"] == "Bruhattrayi" and g["CS"]["rank"] == 0, "CS: names/category from structure.ts")
    ok(g["CS"]["publicPage"] == {"ready": True, "units": 100, "updatedAt": "2026-11-30T00:00:00Z", "json": "{\"code\": \"CS\"}"}, "granthStats -> publicPage")
    ok([s["number"] for s in g["CS"]["sthanas"]] == [1, 2, 3, 4, 5, 6, 7, 8, 9] and g["CS"]["sthanas"][8]["nameSa"] == "नवमस्थानम्",
       "sthana the structure.ts does not know is taken from the chapters")
    ok(g["CS"]["sthanas"][0]["nameEn"] == "Sutrasthana", "sthana names from structure.ts")
    r = g["RASENDRACINTAMANI"]
    ok(r["titleEn"] == "Rasendra Chintamani (edited)" and r["titleSa"] == "रसेन्द्रचिन्तामणिः", "reviewer's title wins; empty Sanskrit title filled from structure.ts")
    ok(r["authors"] == ["Dhundhuknath"] and r["reviewStatus"] == "approved" and r["editedBy"] == "alice" and r["cover"]["asset"]["_ref"] == "image-aa-1x1-jpg", "granthInfo fields all kept")
    ok(r["commentaryLanguage"] == "Hindi" and r["source"] == {"url": "https://archive.org/details/rcm", "license": "PD"} and r["flat"] is True, "language + source link moved up from the chapter")
    ok("samhitaCode" not in r and r["code"] == "RASENDRACINTAMANI" and r["_type"] == "granth", "samhitaCode replaced by code")
    ok(g["NEWBOOK"]["titleEn"] == "A new book" and g["NEWBOOK"]["group"] == "", "book unknown to structure.ts still gets a document")
    ok(plan["overwritten"][0]["_id"] == "granth-SS" and "granth-SS" not in plan["created"], "existing granth document is reported as replaced")
    ok(len(plan["deleted"]) == 3 and plan["drafts_old"] == ["drafts.granthInfo-RASENDRACINTAMANI"], "old docs incl. the Studio draft are merged away")
    ok(sum(len(r) for _, r in plan["removals"]) == 5 + 2 + 2 + 5 + 1 and all(c != "chapter-AH-1-1" for c, _ in plan["removals"]), "only chapters that carry granth-wide values are touched")

    # ---- apply
    mg.cmd_apply(sn, args())
    ok(len([d for d in sn.docs.values() if d["_type"] == "granth"]) == 64, "64 granth documents written")
    ok(not any(d["_type"] in mg.OLD_TYPES for d in sn.docs.values()), "granthInfo / granthStats are gone")
    ch = sn.docs["chapter-RASENDRACINTAMANI-01"]
    ok(not ({"samhita", "samhitaSanskrit", "sthanaName"} & set(ch)) and "language" not in ch["pdfImport"] and "sourceUrl" not in ch["pdfImport"], "chapter lost the granth-wide fields")
    ok("samhitaSanskrit" not in ch["verses"][0] and ch["verses"][0]["translations"] == [{"text": "टीका"}] and ch["samhitaCode"] == "RASENDRACINTAMANI"
       and ch["pdfImport"]["reviewStatus"] == "unreviewed" and ch["title"] == "Adhyaya 1", "verse content and per-adhyaya fields untouched")
    ok(sn.docs["chapter-CS-1-1"]["sthana"] == 1 and sn.docs["userNote-1"]["text"] == "untouched", "sthana number and unrelated documents untouched")
    bk_files = list(mg.BACKUP_DIR.glob("*.json"))
    ok(len(bk_files) == 1 and json.loads(bk_files[0].read_text())["status"] == "applied", "backup file written")
    ok(len(sn.backups()) == 1 and sn.backups()[0]["status"] == "applied", "backup document saved in Sanity")
    after_apply = copy.deepcopy(sn.docs)
    # idempotent: a second apply finds nothing left to strip or merge (it only refreshes the 64 granth docs)
    plan2 = mg.plan_migration(mg.load_catalog(), sn.old_docs(), sn.granth_docs(), sn.chapters(), False)
    ok(plan2["removals"] == [] and plan2["deleted"] == [], "second apply would have nothing to strip or merge")

    # ---- undo
    mg.cmd_undo(sn, args())
    restore = {k: v for k, v in sn.docs.items() if v["_type"] != "migrationBackup"}
    ok(restore == before, "UNDO restores every document exactly as it was (chapters, verses, granthInfo, granthStats, drafts, other granth)")
    ok(sn.docs[sn.backups()[0]["_id"]]["status"] == "undone", "backup marked undone")
    try:
        mg.cmd_undo(sn, args()); ok(False, "double undo must stop")
    except SystemExit as e:
        ok("No backup to undo" in str(e), "second undo is blocked")
    mg.cmd_undo(sn, args(force=True))
    ok({k: v for k, v in sn.docs.items() if v["_type"] != "migrationBackup"} == before, "--force undo is harmless")

    # ---- undo from the local file, after a chapter was deleted meanwhile
    sn2 = Fake(original); mg.cmd_apply(sn2, args(no_sanity_backup=True))
    ok(not sn2.backups(), "--no-sanity-backup keeps the backup in the local file only")
    del sn2.docs["chapter-NEWBOOK-1"]
    f = sorted(mg.BACKUP_DIR.glob("*.json"))[-1]
    mg.cmd_undo(sn2, args(backup=str(f)))
    ok({k: v for k, v in sn2.docs.items()} == {k: v for k, v in before.items() if k != "chapter-NEWBOOK-1"}, "undo from file skips a chapter that no longer exists")

    # ---- keep-chapter-fields
    sn3 = Fake(original); mg.cmd_apply(sn3, args(keep_chapter_fields=True))
    ok(sn3.docs["chapter-CS-1-1"] == before["chapter-CS-1-1"] and any(d["_type"] == "granth" for d in sn3.docs.values()), "--keep-chapter-fields leaves chapters as they were")
    mg.cmd_undo(sn3, args())
    ok({k: v for k, v in sn3.docs.items() if v["_type"] != "migrationBackup"} == before, "...and undo still restores everything")

print("ALL PASSED")
