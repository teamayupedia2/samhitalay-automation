"""Offline test for job/granth_info.py (no Sanity needed): python tests/test_granth_info.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "job"))
import granth_info as gi


def ok(cond, msg):
    assert cond, "FAIL " + msg
    print("ok  ", msg)


catalog = gi.load_catalog()
ok(len(catalog) == 63, f"catalog has 63 books (got {len(catalog)})")
ok(catalog[0]["code"] == "CS" and catalog[0]["rank"] == 0, "Studio order kept")

rows = [
    {"_id": "chapter-CS-1-2", "samhitaCode": "CS", "sthana": 1, "chapter": 2, "chapterName": "Apamarga", "verses": 8, "groups": 1, "sandhi": 9, "anvaya": 9,
     "reviewed": 4, "translated": 9, "teeka": 9, "chandas": 8, "words": 0, "tagged": 5, "langs": ["English", "Hindi", "English"], "teekaNames": ["Ayurveda Dipika"], "source": "NIIMH"},
    {"_id": "chapter-CS-1-1", "samhitaCode": "CS", "sthana": "1", "chapter": 1, "chapterName": "Dirghanjivita", "verses": 10, "groups": 0, "sandhi": 10, "anvaya": 10,
     "reviewed": 10, "translated": 10, "teeka": 10, "chandas": 10, "words": 10, "tagged": 10, "langs": ["English"], "teekaNames": ["Ayurveda Dipika", "Chakrapani"], "source": "NIIMH"},
    {"_id": "chapter-CS-2-1", "samhitaCode": "CS", "sthana": 2, "chapter": 1, "title": "Jvara", "verses": 5, "groups": 0, "sandhi": 0, "anvaya": 0,
     "reviewed": 0, "translated": 0, "teeka": 0, "chandas": 0, "words": 0, "tagged": 0, "langs": [], "teekaNames": []},
    {"_id": "chapter-RASENDRACINTAMANI-01", "samhitaCode": "RASENDRACINTAMANI", "chapter": 1, "title": "Adhyaya 1", "verses": 30, "groups": 0, "sandhi": 0, "anvaya": 0,
     "reviewed": 0, "translated": 30, "teeka": 0, "chandas": 0, "words": 0, "tagged": 0, "langs": ["Hindi"], "teekaNames": [], "pdfStatus": "unreviewed"},
    {"_id": "chapter-NEW-1", "samhitaCode": "NEWBOOK", "chapter": 1, "verses": 3, "groups": 0},
]
about = {"CS": {"author": "Charaka", "summary": {"en": "A foundational text."}, "license": "Public domain"}}
info = gi.aggregate(rows, catalog, about, "2026-12-02T00:00:00+00:00")

cs = info["CS"]
ok(cs["stats"] == {"sthanas": 2, "chapters": 3, "verses": 23, "groups": 1, "units": 24}, "CS totals")
ok(cs["coverage"]["sandhi"] == {"count": 19, "percent": 79.2}, "CS sandhi coverage")
ok(cs["languages"] == ["English", "Hindi"], "languages de-duplicated and sorted")
ok(cs["teekas"][0] == {"name": "Ayurveda Dipika", "chapters": 2}, "teekas counted by chapters")
ok([s["sthana"] for s in cs["contents"]] == ["1", "2"], "sthana order numeric, '1' and 1 merged")
ok([c["chapter"] for c in cs["contents"][0]["chapters"]] == [1, 2], "chapters sorted")
ok(cs["contents"][0]["sthanaEn"] == "Sutrasthana", "sthana label from the catalog")
ok(cs["contents"][1]["chapters"][0]["name"] == "Jvara", "chapter name falls back to title")
ok(cs["publicReady"] is True and cs["todo"] == [], "CS is public-ready")

rcm = info["RASENDRACINTAMANI"]
ok(rcm["publicReady"] is False, "RCM not public-ready (no about text)")
ok("1 PDF-imported chapter(s) not reviewed yet" in rcm["todo"], "unreviewed PDF chapter listed in todo")
ok(rcm["stats"]["sthanas"] == 1, "flat book counts as one section")

ok(info["AH"]["stats"]["units"] == 0 and "no chapters in Sanity yet" in info["AH"]["todo"], "empty book kept, flagged")
ok(info["NEWBOOK"]["nameEn"] == "NEWBOOK", "book missing from structure.ts still reported (named by its code)")
ok(list(info)[:2] == ["CS", "SS"] and list(info)[-1] == "NEWBOOK", "order: catalog first, unknown codes last")
ok(len(info) == 64, "63 catalog books + 1 unknown")

muts = gi.to_mutations(cs, catalog[0])
ok(muts[0]["createIfNotExists"]["_id"] == "granth-CS" and muts[0]["createIfNotExists"]["_type"] == "granth", "counts go into the one granth-<CODE> document")
patch = muts[1]["patch"]
ok(patch["id"] == "granth-CS" and json.loads(patch["set"]["publicPage"]["json"])["code"] == "CS", "public page data round-trips")
ok(patch["set"]["group"] == "Bruhattrayi", "category saved as the Studio group id (same as the importer writes)")
ok(patch["set"]["rank"] == 0 and patch["set"]["sthanas"][0] == {"_key": "s1", "number": 1, "nameSa": "सूत्रस्थानम्", "nameEn": "Sutrasthana"}, "sthana list comes from structure.ts")
ok(set(patch["set"]) == {"group", "rank", "flat", "sthanas", "publicPage"} and set(patch["setIfMissing"]) == {"titleEn", "titleSa"},
   "book information (author, edition ...) is never overwritten by the job")

import tempfile
with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "about.json"
    f.write_text(json.dumps({"CS": {"author": "kept"}}))
    n = gi.add_missing_about(catalog, f)
    cur = json.loads(f.read_text())
    ok(n == 62 and cur["CS"] == {"author": "kept"}, "init-about adds only missing books, keeps what you wrote")

print("ALL PASSED")
