"""Offline tests (no network): python tests/test_assemble.py"""
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pdf_import as m
import catalog

m.load_book("rasendrachintamani")
pages = [
    {"_page": 1, "blocks": [
        {"kind": "other", "text": "front matter", "number": None},
        {"kind": "chapter_title", "text": "प्रथमोऽध्यायः", "number": 1},
        {"kind": "section_heading", "text": "अथ मंगलम्"},
        {"kind": "mula", "text": "नमः शिवाय । शान्ताय ॥", "number": 1},
        {"kind": "tika", "text": "शिव को नमस्कार", "number": 1},
        {"kind": "mula", "text": "अथ ग्रन्थ-", "number": None}]},
    {"_page": 2, "blocks": [
        {"kind": "mula", "text": "आरम्भः । सिद्ध्यै", "number": 2},
        {"kind": "tika", "text": "ग्रन्थ का", "number": None}]},
    {"_page": 3, "blocks": [
        {"kind": "tika", "text": "आरम्भ", "number": 2},
        {"kind": "mula", "text": "तृतीयः श्लोकः ॥ ४ ॥", "number": None},   # number left inside text, and verse 3 missing
        {"kind": "colophon", "text": "इति प्रथमोऽध्यायः ॥ १ ॥"}]},
]
with tempfile.TemporaryDirectory() as d:
    d = Path(d); (d / "pages").mkdir()
    for p in pages:
        (d / "pages" / f"p{p['_page']:04d}.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    ch = m.assemble(d / "pages", d / "chapters", d / "report.txt")
    v = ch[0]["verses"]
    assert len(ch) == 1 and [x["number"] for x in v] == [1, 2, 4], v
    assert v[1]["mula"] == "अथ ग्रन्थआरम्भः । सिद्ध्यै", v[1]["mula"]      # hyphen joined across the page break
    assert v[1]["tika"] == "ग्रन्थ का आरम्भ", v[1]["tika"]              # tika continued across pages
    assert "sequence-gap" in v[2]["flags"] and "missing-tika" in v[2]["flags"]
    doc = m.to_sanity(ch[0], "2026-01-01T00:00:00Z")
    assert doc["_id"] == "chapter-RASENDRACINTAMANI-01" and doc["verses"][0]["shlokaId"] == "RCM.1.1"
    assert "modelVersion" not in json.dumps(doc)                         # no AI/model name stored
    tr = doc["verses"][0]["translations"][0]
    assert "auto" not in tr and "reviewStatus" not in tr and tr["text"] == "शिव को नमस्कार"   # original text, never a machine draft
    assert "aiBatch" not in doc and doc["pdfImport"]["reviewStatus"] == "unreviewed"        # must not collide with the enrichment job
    assert doc["verses"][0]["pdfMeta"]["pages"] == [1] and doc["verses"][1]["pdfMeta"]["pages"] == [1, 2] and doc["verses"][2]["pdfMeta"]["pages"] == [3]
    # granth-wide values live in the granth-<CODE> document, not in every chapter and verse
    assert not ({"samhita", "samhitaSanskrit", "sthanaName"} & set(doc)) and not any("samhitaSanskrit" in v for v in doc["verses"])
    assert "language" not in doc["pdfImport"] and "sourceUrl" not in doc["pdfImport"] and doc["samhitaCode"]
    doc2 = m.to_sanity(ch[0], "2026-01-01T00:00:00Z", {1: "image-aa-10x10-jpg"})
    assert doc2["pdfImport"]["pages"][0]["image"]["asset"]["_ref"] == "image-aa-10x10-jpg"

pool = m.KeyPool(["a", "b"], 6000)
assert {pool.take()[0] for _ in range(4)} == {0, 1}
pool.bury(0); assert all(pool.take()[0] == 1 for _ in range(3))
# link support (no network)
b = m.make_book("Totally New Granth", "https://x/y.pdf")
assert b["docId"] == "chapter-TOTALLYNEWGRANTH-{ch:02d}" and b["shlokaId"] == "TNG.{ch}.{v}" and not b["inCatalog"]
b = m.make_book("Rasendra Chintamani", "https://x/y.pdf")                       # matched to YOUR structure.ts
assert b["samhitaCode"] == "RASENDRACINTAMANI" and b["samhitaSanskrit"] == "रसेन्द्रचिन्तामणिः" and "sthana" not in b
b = m.make_book("Ashtanga Hridayam", "https://x/y.pdf")                          # not flat: lands in sthana 1
assert b["samhitaCode"] == "AH" and b["sthana"] == 1
assert m.make_book("whatever", "u", code="cs")["samhitaCode"] == "CS"
assert m.resolve_url("https://drive.google.com/file/d/ABC/view") == "https://drive.google.com/uc?export=download&id=ABC"
assert m.resolve_url("https://example.org/a.pdf") == "https://example.org/a.pdf"
# page-image upload (fake Sanity, real Pillow)
import io, os
from PIL import Image
with tempfile.TemporaryDirectory() as d:
    d = Path(d); (d / "pages").mkdir()
    Image.new("RGB", (3000, 4000), "white").save(d / "pages" / "p0002.jpg")
    class FakeSanity:
        sent = []
        def upload_image(self, data, name):
            im = Image.open(io.BytesIO(data)); FakeSanity.sent.append((name, im.width)); return "image-x-%dx%d-jpg" % im.size
    refs = m.upload_pages(FakeSanity(), d / "pages", {1, 2})
    assert refs == {2: "image-x-1500x2000-jpg"} and FakeSanity.sent == [("page-0002.jpg", 1500)], (refs, FakeSanity.sent)
    assert m.upload_pages(FakeSanity(), d / "pages", {2}) == {2: "image-x-1500x2000-jpg"} and len(FakeSanity.sent) == 1   # cached, not re-uploaded

# ---- meter flags reach the verses; prose is not an error; boxes are kept
m.load_book("rasendrachintamani")
pgs2 = [{"_page": 1, "blocks": [
    {"kind": "chapter_title", "text": "प्रथमोऽध्यायः", "number": 1},
    {"kind": "mula", "text": "धर्मक्षेत्रे कुरुक्षेत्रे समवेता युयुत्सवः । मामकाः पाण्डवाश्चैव किमकुर्वत सञ्जय ॥", "number": 1, "box": [100, 50, 220, 950]},
    {"kind": "mula", "text": "धर्मक्षेत्रे कुरुक्षेत्रे समता युयुत्सवः । मामकाः पाण्डवाश्चैव किमकुर्वत सञ्जय ॥", "number": 2},
    {"kind": "mula", "text": "अथ पारदशोधनविधिः पारदं मर्दयेत् तेन शुद्धिर्भवति", "number": None},
    {"kind": "colophon", "text": "इति प्रथमोऽध्यायः"}]}]
with tempfile.TemporaryDirectory() as d:
    d = Path(d); (d / "pages").mkdir()
    (d / "pages" / "p0001.json").write_text(json.dumps(pgs2[0], ensure_ascii=False), encoding="utf-8")
    c = m.assemble(d / "pages", d / "chapters", d / "r.txt", quiet=True)[0]["verses"]
    assert c[0]["flags"] == ["missing-tika"] and c[0]["boxes"] == [{"page": 1, "box": [100, 50, 220, 950]}], c[0]
    assert c[1]["flags"] == ["meter-31-of-32", "missing-tika"], c[1]["flags"]
    assert c[2]["flags"] == ["prose"] and c[2]["number"] is None, c[2]
    doc = m.to_sanity(m.assemble(d / "pages", d / "chapters", d / "r.txt", quiet=True)[0], "t")
    pm = doc["verses"][1]["pdfMeta"]
    assert pm["ocrMula"] == doc["verses"][1]["mula"] and doc["verses"][0]["pdfMeta"]["boxes"][0]["box"] == [100, 50, 220, 950]

    # ---- second read of flagged pages: kept only when it gives fewer flags
    good = json.loads(json.dumps(pgs2[0])); good["blocks"][2]["text"] = pgs2[0]["blocks"][1]["text"]
    seq = {"n": 0}
    def fake_ocr(pool, model, src, dst, retries=6, extra="", clean=False):
        seq["n"] += 1; assert clean and "meter-31-of-32" in extra
        dst.write_text(json.dumps(good, ensure_ascii=False), encoding="utf-8"); return "ok"
    real = m.ocr_page; m.ocr_page = fake_ocr
    (d / "pages" / "p0001.jpg").write_bytes(b"x")
    tried, kept = m.retry_flagged(d / "pages", d, None, "model", 10)
    assert (tried, kept) == (1, 1) and seq["n"] == 1
    assert m.retry_flagged(d / "pages", d, None, "model", 10)[0] == 0          # each page is tried only once
    bad = json.loads(json.dumps(pgs2[0])); bad["blocks"][1]["text"] = "क"      # worse read -> discarded
    (d / "pages" / "p0001.json").write_text(json.dumps(pgs2[0], ensure_ascii=False), encoding="utf-8"); (d / "retried.json").unlink()
    m.ocr_page = lambda *a, **k: (k.get("extra") and None) or a[3].write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8") and "ok"
    assert m.retry_flagged(d / "pages", d, None, "model", 10) == (1, 0)
    assert json.loads((d / "pages" / "p0001.json").read_text()) == pgs2[0]
    m.ocr_page = real

# ---- push: backup, reviewer edits protected, redo
class Fake(m.Sanity):
    def __init__(self): self.docs = {}; self.log = []
    def get(self, i): return self.docs.get(i)
    def replace(self, doc): self.docs[doc["_id"]] = doc; self.log.append(doc["_id"])
with tempfile.TemporaryDirectory() as d:
    d = Path(d); (d / "chapters").mkdir()
    chap = {"chapter": 1, "chapterName": "x", "verses": [{"number": 1, "mula": "नमः ॥", "tika": "", "pages": [1], "flags": []}]}
    (d / "chapters" / "chapter-01.json").write_text(json.dumps(chap, ensure_ascii=False), encoding="utf-8")
    fk = Fake(); m.Sanity = lambda: fk
    m.push(d / "chapters", True, False, False, None)
    cid = "chapter-RASENDRACINTAMANI-01"; assert cid in fk.docs
    m.push(d / "chapters", True, False, False, None); assert len(list((d / "backups").glob("*.json"))) == 1   # replaced -> backup kept
    fk.docs[cid]["verses"][0]["pdfMeta"]["editedBy"] = "asha"
    n = len(fk.log); m.push(d / "chapters", True, False, False, None); assert len(fk.log) == n          # edited -> never overwritten
    fk.docs[cid]["pdfImport"]["reviewStatus"] = "rejected"
    m.push(d / "chapters", True, False, False, None); assert len(fk.log) == n
    m.push(d / "chapters", True, True, False, {1}); assert len(fk.log) == n + 1                       # redo path forces the replace

    # redo: rejected chapter -> its page JSON is removed, remembered until pushed
    (d / "pages").mkdir(); (d / "pages" / "p0003.json").write_text("{}")
    fk.query = lambda q, p=None: [{"chapter": 1, "pages": [3]}]
    os.environ.update(SANITY_PROJECT_ID="p", SANITY_TOKEN="t")
    assert m.process_redo(d, d / "pages") == {1} and not (d / "pages" / "p0003.json").exists()
    (d / "pages" / "p0003.json").write_text("{}")                                                      # re-read already, next run must keep it
    assert m.process_redo(d, d / "pages") == {1} and (d / "pages" / "p0003.json").exists()

# ---- book info for the public page
import granth_info as gi
front = {"titleSa": "रसेन्द्रचिन्तामणिः", "authors": ["Dhundhuknath"], "commentators": ["Baladevaprasad Mishra"], "publicationYear": 1924,
         "publisher": "Venkateshwar Press", "contents": [{"number": 1, "title": "x"}], "languages": ["Sanskrit", "Hindi"]}
info = gi.build(m.BOOK, [{"chapter": 1, "chapterName": "प्रथमः", "verses": [{"tika": "a"}, {"tika": ""}]}], front,
                {"id": "x", "creator": "Z", "date": "1924", "rights": "Public domain"}, catalog.match("Rasendra Chintamani"), 120, "image-aa-1x1-jpg", "t")
assert info["_id"] == "granth-RASENDRACINTAMANI" and info["stats"] == {"chapters": 1, "verses": 2, "versesWithCommentary": 1, "pdfPages": 120}
assert info["code"] == "RASENDRACINTAMANI" and info["flat"] is True and info["commentaryLanguage"] == m.BOOK["translationLanguage"]
assert info["group"] == "Rasa Shastra" and info["cover"]["asset"]["_ref"] == "image-aa-1x1-jpg" and info["reviewStatus"] == "unreviewed"
assert "Baladevaprasad Mishra" in gi.card(info) and gi.archive_id("https://archive.org/details/abc123?x=1") == "abc123"
fk = Fake(); fk.r = type("R", (), {"post": lambda *a, **k: type("X", (), {"raise_for_status": lambda s: None})()})(); fk.base = fk.ds = ""
assert gi.save(fk, info) == "created"
fk.docs[info["_id"]]["reviewStatus"] = "approved"; assert "refreshed" in gi.save(fk, info)             # reviewed record is never replaced
# an unreviewed record that the weekly job already filled keeps rank / sthanas / publicPage when the importer replaces it
fk.docs[info["_id"]].update(reviewStatus="unreviewed", rank=40, sthanas=[{"number": 1}], publicPage={"ready": False})
assert gi.save(fk, info) == "replaced" and fk.docs[info["_id"]]["rank"] == 40 and fk.docs[info["_id"]]["publicPage"] == {"ready": False}

# ---- cleanup of a tilted scan keeps working and returns a JPEG
from PIL import ImageDraw
im = Image.new("L", (800, 1000), 255); dr = ImageDraw.Draw(im)
for y in range(100, 900, 40): dr.rectangle([80, y, 720, y + 12], fill=0)
buf = io.BytesIO(); im.rotate(2, fillcolor=255).save(buf, "JPEG"); out = m.clean_image(buf.getvalue()); assert Image.open(io.BytesIO(out)).format == "JPEG"
print("all tests passed")

# ---- missed / unnumbered / misread chapter headings must not merge or overwrite chapters ----
def _mk(nums, title_blocks):
    return {"_page": 1, "blocks": title_blocks}
def _verses(a, b):
    out = []
    for i in range(a, b + 1):
        out.append({"kind": "mula", "text": f"श्लोक {i} ॥", "number": i})
        out.append({"kind": "tika", "text": f"अर्थ {i}", "number": i})
    return out
pg = [
    {"_page": 1, "blocks": [{"kind": "chapter_title", "text": "प्रथमोऽध्यायः", "number": 1}] + _verses(1, 9)},
    {"_page": 2, "blocks": [{"kind": "chapter_title", "text": "द्वितीयोऽध्यायः", "number": 2}] + _verses(1, 3)},
    {"_page": 3, "blocks": [{"kind": "chapter_title", "text": "द्वितीयोऽध्यायः", "number": 2}] + _verses(4, 5)},          # running header repeated
    {"_page": 4, "blocks": [{"kind": "chapter_title", "text": "शोधनाध्यायः", "number": None}] + _verses(1, 4)},           # number not read -> 3
    {"_page": 5, "blocks": [{"kind": "chapter_title", "text": "गुटिकाध्यायः", "number": 3}] + _verses(1, 10)},            # misread: 3 already exists -> 4
    {"_page": 6, "blocks": _verses(1, 6)},                                                                            # heading missed entirely -> 5
]
with tempfile.TemporaryDirectory() as d:
    d = Path(d); (d / "pages").mkdir()
    for p in pg:
        (d / "pages" / f"p{p['_page']:04d}.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    ch = m.assemble(d / "pages", d / "chapters", d / "report.txt", quiet=True)
    assert [c["chapter"] for c in ch] == [1, 2, 3, 4, 5], [c["chapter"] for c in ch]
    assert [len([v for v in c["verses"] if v["number"]]) for c in ch] == [9, 5, 4, 10, 6]
    assert len(list((d / "chapters").glob("chapter-*.json"))) == 5                 # nothing overwritten

# ---- a table of contents that lists "adhyaya N" headings (no verses) must not create empty chapters or shift numbers ----
toc = {"_page": 1, "blocks": [{"kind": "chapter_title", "text": f"अध्याय {i}", "number": i} for i in (1, 2, 3, 4, 5)]}
real = [
    {"_page": 2, "blocks": [{"kind": "chapter_title", "text": "प्रथमोऽध्यायः", "number": 1}] + _verses(1, 9)},
    {"_page": 3, "blocks": [{"kind": "chapter_title", "text": "द्वितीयोऽध्यायः", "number": 2}] + _verses(1, 9)},
    {"_page": 4, "blocks": _verses(1, 5)},                                      # heading of 3 missed -> must become 3, not 6
    {"_page": 5, "blocks": [{"kind": "chapter_title", "text": "पञ्चमोऽध्यायः", "number": 5}] + _verses(1, 4)},   # 4 never found
]
with tempfile.TemporaryDirectory() as d:
    d = Path(d); (d / "pages").mkdir()
    for p in [toc] + real:
        (d / "pages" / f"p{p['_page']:04d}.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    (d / "chapters").mkdir(); (d / "chapters" / "chapter-04.json").write_text("{}")   # stale file from an earlier assemble
    ch = m.assemble(d / "pages", d / "chapters", d / "report.txt", quiet=True)
    assert [c["chapter"] for c in ch] == [1, 2, 3, 5], [c["chapter"] for c in ch]
    assert ch[0]["chapterName"] == "प्रथमोऽध्यायः"
    assert sorted(f.name for f in (d / "chapters").glob("chapter-*.json")) == ["chapter-01.json", "chapter-02.json", "chapter-03.json", "chapter-05.json"]
    assert "chapters not found in the book: 4" in (d / "report.txt").read_text(encoding="utf-8")
print("toc test ok")

# ---- a numbered verse has its closing ॥ N ॥ cut off by the OCR step: that is not a "no-end-danda" problem ----
import meter
assert "no-end-danda" not in meter.check_mula("हतो हन्ति जराव्याधिं मूर्छितो व्याधिघातकः । बद्धः खेचरतां धत्ते कोऽन्यः सूतात्कृपाकरः", numbered=True)
assert "no-end-danda" in meter.check_mula("हतो हन्ति जराव्याधिं मूर्छितो व्याधिघातकः । बद्धः खेचरतां धत्ते कोऽन्यः सूतात्कृपाकरः")
print("danda test ok")

# ---- footnotes (marks in the text + notes at the bottom of the page), source references, sections by small heading ----
def _v(n, extra=""):
    return [{"kind": "mula", "text": f"श्लोक{n} एकः । द्वितीयः{extra} ॥", "number": n}, {"kind": "tika", "text": f"अर्थ {n}", "number": n}]
pg_notes = [
    {"_page": 1, "blocks": [{"kind": "chapter_title", "text": "प्रथमोऽध्यायः", "number": 1}] + _v(1) + _v(2) + [
        {"kind": "section_heading", "text": "रसमहिमा"},
        {"kind": "mula", "text": "हतो हन्ति जराव्याधिं मूर्छितो व्याधिघातकः । बद्धः[[1]] खेचरतां धत्ते कोऽन्यः सूतात्कृपाकरः", "number": 3},
        {"kind": "reference", "text": "रसरत्नाकरसेन्द्रसारसंग्रहः ॥१४ (र० रा० प० २ र० सा० प० १) (र० रत्ना०)"},
        {"kind": "tika", "text": "अर्थ–मरा हुआ पारद[[2]] बुढ़ापे के दुःखों को नाश करता है", "number": 3},
        {"kind": "section_heading", "text": "अथ पारदपूजा"},
        {"kind": "mula", "text": "पूजा एकः । द्वितीयः ॥", "number": 4},
        {"kind": "reference", "text": "(र० रा० सु० र० सा० ...)"},
        {"kind": "footnote", "text": "दत्ते च खे गति बद्धः ।", "number": 1},
        {"kind": "footnote", "text": "२-श्चित्रम्", "number": None}]},
    {"_page": 2, "blocks": [          # model left the raised number as a plain digit; notes of this page arrive in one block
        {"kind": "mula", "text": "अन्यः श्लोकः । खेचरः १ धत्ते ॥", "number": 5},
        {"kind": "footnote", "text": "१-पाठान्तरम् २-अन्यत्र नास्ति", "number": None}]},
]
with tempfile.TemporaryDirectory() as d:
    d = Path(d); (d / "pages").mkdir()
    for p in pg_notes:
        (d / "pages" / f"p{p['_page']:04d}.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    ch = m.assemble(d / "pages", d / "chapters", d / "report.txt", quiet=True)
    vs = {v["number"]: v for v in ch[0]["verses"]}
    assert "⟦" not in json.dumps(ch, ensure_ascii=False) and "[[" not in json.dumps(ch, ensure_ascii=False)
    n3 = vs[3]["notes"]
    assert [(x["target"], x["mark"], x["text"]) for x in n3] == [("mula", 1, "दत्ते च खे गति बद्धः ।"), ("tika", 2, "श्चित्रम्")], n3
    assert vs[3]["mula"][:n3[0]["offset"]].endswith("बद्धः") and vs[3]["tika"][:n3[1]["offset"]].endswith("पारद")
    assert vs[3]["refs"] == ["रसरत्नाकरसेन्द्रसारसंग्रहः ॥१४ (र० रा० प० २ र० सा० प० १) (र० रत्ना०)"]
    assert vs[4]["refs"] == ["(र० रा० सु० र० सा० ...)"]
    assert [(x["mark"], x["text"]) for x in vs[5]["notes"]] == [(1, "पाठान्तरम्")] and vs[5]["mula"] == "अन्यः श्लोकः । खेचरः धत्ते ॥".replace("खेचरः धत्ते", "खेचरः धत्ते")
    assert "footnote-missing" not in vs[3]["flags"]
    # sections: verses 1-2 have no heading, 3 starts "रसमहिमा", 4-5 belong to "अथ पारदपूजा"
    assert [(s["title"], s["idx"]) for s in ch[0]["sections"]] == [("", [0, 1]), ("रसमहिमा", [2]), ("अथ पारदपूजा", [3, 4])]
    doc = m.to_sanity(ch[0], "t")
    dv = {v["verseNumber"]: v for v in doc["verses"]}
    f = dv[3]["footnotes"][0]
    assert f["target"] == "mula" and dv[3]["mula"][:f["offset"]].endswith("बद्धः") and f["anchor"].endswith("बद्धः")   # offset is valid in the stored (line-broken) text
    assert dv[3]["footnotes"][1]["target"] == "tika" and dv[3]["sourceRefs"]
    assert dv[3]["heading"] == "रसमहिमा" and "heading" not in dv[1]
    assert [(s["title"], s["verseStart"], s["verseEnd"], len(s["shlokaIds"])) for s in doc["sections"]] == [("", 1, 2, 2), ("रसमहिमा", 3, 3, 1), ("अथ पारदपूजा", 4, 5, 2)]
    # a mark whose note is missing is dropped and flagged, not shown empty
    bad = [{"_page": 1, "blocks": [{"kind": "chapter_title", "text": "प्रथमोऽध्यायः", "number": 1}, {"kind": "mula", "text": "एकः[[7]] द्वितीयः ॥", "number": 1}]}]
    (d / "pages" / "p0001.json").write_text(json.dumps(bad[0], ensure_ascii=False), encoding="utf-8"); (d / "pages" / "p0002.json").unlink()
    ch = m.assemble(d / "pages", d / "chapters2", d / "r2.txt", quiet=True)
    assert "footnote-missing" in ch[0]["verses"][0]["flags"] and not ch[0]["verses"][0].get("notes") and ch[0]["verses"][0]["mula"] == "एकः द्वितीयः ॥"
print("notes test ok")

# ---- a footnote whose mark was never found is reported, not silently dropped ----
lostp = {"_page": 1, "blocks": [{"kind": "chapter_title", "text": "प्रथमोऽध्यायः", "number": 1},
                                {"kind": "mula", "text": "एकः द्वितीयः ॥", "number": 1},
                                {"kind": "footnote", "text": "१-टिप्पणी", "number": 1}]}
with tempfile.TemporaryDirectory() as d:
    d = Path(d); (d / "pages").mkdir(); (d / "pages" / "p0001.json").write_text(json.dumps(lostp, ensure_ascii=False), encoding="utf-8")
    m.assemble(d / "pages", d / "chapters", d / "report.txt", quiet=True)
    rep = (d / "report.txt").read_text(encoding="utf-8")
    assert "footnotes not attached: 1 on 1 page(s)" in rep and "p1: footnote(s) 1" in rep, rep
print("lost-footnote report ok")

# Hindi commentary labelled "mula" by the page layout (top of a column) must land in tika, not become a verse
m.load_book("rasendrachintamani"); m.BOOK["translationLanguage"] = "Hindi"
assert m.looks_like_commentary("अर्थ-जो मूर्च्छित हुआ पारद मनुष्यों के समस्त रोगों को दूर करता है") and not m.looks_like_commentary("नमः शिवाय । शान्ताय सर्वसिद्धिप्रदाय च ॥")
assert not m.looks_like_commentary("मूर्च्छितो हरते रोगान् बद्धः खेचरतां व्रजेत् ।") and not m.looks_like_commentary("तृतीयः श्लोकः")
pg = [{"_page": 1, "blocks": [
    {"kind": "chapter_title", "text": "प्रथमोऽध्यायः", "number": 1},
    {"kind": "mula", "text": "मूर्च्छितो हरते रोगान् बद्धः खेचरतां व्रजेत् ॥", "number": 3},
    {"kind": "mula", "text": "अर्थ-जो मूर्च्छित हुआ पारद मनुष्यों के समस्त रोगों को दूर करता है और बँधा हुआ आकाश में उड़ना देता है", "number": 3}]}]
with tempfile.TemporaryDirectory() as d:
    d = Path(d); (d / "pages").mkdir(); (d / "pages" / "p0001.json").write_text(json.dumps(pg[0], ensure_ascii=False), encoding="utf-8")
    ch = m.assemble(d / "pages", d / "chapters", d / "report.txt", quiet=True)
    v = ch[0]["verses"]
    assert len(v) == 1 and v[0]["tika"].startswith("अर्थ-जो मूर्च्छित") and "missing-tika" not in v[0]["flags"], v
print("hindi-in-mula test ok")
