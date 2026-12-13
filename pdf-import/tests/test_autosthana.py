"""Offline test: one PDF with several sthanas is split by itself and every sthana is saved apart.   python tests/test_autosthana.py"""
import json, os, sys, tempfile, types
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["CACHE_DIR"] = tempfile.mkdtemp()
import pdf_import as m

V = ["रागादिरोगान् सततानुषक्तान् अशेषकायप्रसृतानशेषान् । औत्सुक्यमोहारतिदाञ्जघान योऽपूर्ववैद्याय नमोऽस्तु तस्मै ॥",
     "आयुः कामयमानेन धर्मार्थसुखसाधनम् । आयुर्वेदोपदेशेषु विधेयः परमादरः ॥"]


def page(n, *blocks):
    return {"_page": n, "blocks": [dict(b) for b in blocks]}


def ch(title, num): return {"kind": "chapter_title", "text": title, "number": num}
def mula(t, num): return {"kind": "mula", "text": t, "number": num}
def colo(t): return {"kind": "colophon", "text": t}


def write_pages(folder, pages):
    folder.mkdir(parents=True, exist_ok=True)
    for p in pages:
        (folder / f"p{p['_page']:04d}.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")


def fresh_book(**extra):
    m.BOOK.clear()
    m.BOOK.update(m.make_book("Ashtanga Hridaya", "https://example.org/ah.pdf", "No commentary", "AH"))
    m.BOOK.update(extra)


tmp = Path(tempfile.mkdtemp())
two = [page(1, ch("प्रथमोऽध्यायः", 1), mula(V[0], 1), mula(V[1], 2)),
       page(2, colo("इति श्रीअष्टाङ्गहृदयसंहितायां प्रथमे सूत्रस्थाने प्रथमोऽध्यायः"), ch("द्वितीयोऽध्यायः", 2), mula(V[1], 1)),
       page(3, ch("प्रथमोऽध्यायः", 1), mula(V[0], 1), mula(V[1], 2)),
       page(4, ch("द्वितीयोऽध्यायः", 2), mula(V[1], 1), colo("इति श्रीअष्टाङ्गहृदयसंहितायां द्वितीये शारीरस्थाने द्वितीयोऽध्यायः"))]
write_pages(tmp / "out" / "pages", two)
out = tmp / "out"

# 1. two sthanas are found, in order
fresh_book()
assert m.BOOK["sthana"] == 1 and not m.BOOK.get("sthanaFixed")
parts = m._sthana_parts(out / "pages", out)
assert parts and [p["sthana"] for p in parts] == [1, 2], parts
assert all(p["how"] == "from the printed titles" for p in parts)

# 2. every sthana gets its own chapters; ids and shloka ids carry the sthana; BOOK is restored afterwards
built = m._assemble_sthanas(parts, out)
assert [b[0] for b in built] == [1, 2] and all(len(b[2]) == 2 for b in built), [(b[0], len(b[2])) for b in built]
assert [c.name for c in sorted((out / "chapters_s2").glob("chapter-*.json"))] == ["chapter-01.json", "chapter-02.json"]
c2 = json.loads((out / "chapters_s2" / "chapter-01.json").read_text(encoding="utf-8"))
docid_before = m.BOOK["docId"]
with m._sthana_book(2):
    doc = m.to_sanity(c2, "2026-01-01T00:00:00Z", {})
assert doc["_id"] == "chapter-AH-S2-01" and doc["sthana"] == 2 and doc["verses"][0]["shlokaId"].startswith("AH.2.1."), (doc["_id"], doc.get("sthana"))
assert m.BOOK["docId"] == docid_before and m.BOOK["sthana"] == 1                      # restored
with m._sthana_book(1):
    assert m.to_sanity(json.loads((out / "chapters_s1" / "chapter-01.json").read_text(encoding="utf-8")), "2026-01-01T00:00:00Z", {})["_id"] == "chapter-AH-S1-01"

# 3. when the sthanas are NOT cut by themselves
for why, extra in (("pinned sthana", {"sthanaFixed": True}), ("commentary", {"mode": "commentary"}), ("flat book", {"sthana": None})):
    fresh_book(**extra)
    assert m._sthana_parts(out / "pages", out) is None, why
fresh_book(); os.environ["PDF_AUTO_STHANA"] = "off"
assert m._sthana_parts(out / "pages", out) is None
os.environ["PDF_AUTO_STHANA"] = "on"

# 4. one part: used when the titles say which sthana (Uttara only volume), ignored when nothing says so
one = tmp / "one"
write_pages(one / "pages", [page(1, ch("प्रथमोऽध्यायः", 1), mula(V[0], 1), colo("इति उत्तरस्थाने प्रथमोऽध्यायः"))])
fresh_book()
p1 = m._sthana_parts(one / "pages", one)
assert p1 and p1[0]["sthana"] == 6, p1
untitled = tmp / "untitled"
write_pages(untitled / "pages", [page(1, ch("प्रथमोऽध्यायः", 1), mula(V[0], 1))])
assert m._sthana_parts(untitled / "pages", untitled) is None
fresh_book(firstSthana=3)                                                       # "this PDF starts in sthana 3" given by the user
pu = m._sthana_parts(untitled / "pages", untitled)
assert pu and pu[0]["sthana"] == 3, pu
fresh_book()

# 5. the push: one push per sthana with BOOK set to that sthana, then 'up to date' the second time
calls, infos = [], []
m.push = lambda cdir, commit, force, draft, only: calls.append((cdir.name, m.BOOK["docId"].format(ch=1), m.BOOK["sthana"], draft))
m.notify = types.SimpleNamespace(send=lambda *a, **k: None)
m.report_job = lambda *a, **k: infos.append((a[1], k.get("message", "")))
m._info_step = lambda name, pdf, pages_dir, out, chapters, *a: infos.append(("info", len(chapters))) or "ok"
fresh_book()
row = {}
assert m._multi_sthana_push("ah", Path("x.pdf"), out / "pages", out, built, 4, 4, row, None, "model", "draft", "", set()) == 0
assert calls == [("chapters_s1", "chapter-AH-S1-01", 1, True), ("chapters_s2", "chapter-AH-S2-01", 2, True)], calls
assert ("info", 4) in infos and row["pushed"] == "draft"                                   # the book info sees ALL chapters
assert m._multi_sthana_push("ah", Path("x.pdf"), out / "pages", out, built, 4, 4, row, None, "model", "draft", "", set()) == 0
assert len(calls) == 2 and row["pushed"] == "up to date", (calls, row)
assert m.BOOK["docId"] == docid_before
print("auto sthana tests ok")
