"""Offline test: a commentary PDF is attached to existing chapters of two sthanas without touching the stored verses."""
import copy, json, os, re, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pdf_import as m

V = {  # printed verses (the commentary book prints the original verse, then its own commentary)
    (1, 1, 1): "रागादिरोगान् सततानुषक्तानशेषकायप्रसृतानशेषान्",
    (1, 1, 2): "औत्सुक्यमोहारतिदाञ्जघान योऽपूर्ववैद्याय नमोस्तु तस्मै",
    (1, 2, 1): "प्रातरुत्थाय सततं स्वस्थो रक्षार्थमायुषः यत्कुर्यात्तदिहोच्यते",
    (2, 1, 1): "गर्भस्य कुक्षौ सम्भवति पुंसो जन्मादिकालात्प्राग्वदन्ति मुनयः",
    (2, 1, 2): "शुक्रशोणितसंयोगात्प्रवृत्तिर्गर्भसम्भवे कारणं स्मृतम्",
}
TIKA = {k: f"हृदयबोधिका व्याख्या {k}" for k in V}


def blk(kind, text, number=None):
    d = {"kind": kind, "text": text}
    if number is not None: d["number"] = number
    return d


def pages():
    toc = [blk("chapter_title", "प्रथमोऽध्यायः", 1), blk("chapter_title", "द्वितीयोऽध्यायः", 2), blk("chapter_title", "प्रथमोऽध्यायः", 1)]  # table of contents: no verses
    s1 = [blk("chapter_title", "आयुष्कामीयाध्यायः प्रथमः", 1),
          blk("mula", V[(1, 1, 1)], 1), blk("tika", TIKA[(1, 1, 1)]), blk("mula", V[(1, 1, 2)], 2), blk("tika", TIKA[(1, 1, 2)]),
          blk("colophon", "प्रथमे सूत्रस्थाने आयुष्कामीयो नाम प्रथमोऽध्यायः")]
    s2 = [blk("chapter_title", "दिनचर्याध्यायः द्वितीयः", 2), blk("mula", V[(1, 2, 1)], 1), blk("tika", TIKA[(1, 2, 1)]),
          blk("colophon", "सूत्रस्थाने दिनचर्या नाम द्वितीयोऽध्यायः")]
    s3 = [blk("chapter_title", "गर्भावक्रान्तिशारीराध्यायः प्रथमः", 1),                     # numbers restart: a new sthana
          blk("mula", V[(2, 1, 1)], 1), blk("tika", TIKA[(2, 1, 1)]),
          blk("mula", V[(2, 1, 2)], 2), blk("tika", TIKA[(2, 1, 2)]),
          blk("colophon", "द्वितीये शारीरस्थाने गर्भावक्रान्तिर्नाम प्रथमोऽध्यायः")]
    return [toc, s1, s2, s3]


def doc(st, ch, verses):
    return {"_id": f"chapter-AH-{st}-{ch}", "_type": "chapter", "_rev": "r1", "samhitaCode": "AH", "sthana": st, "chapter": ch,
            "verses": [{"_key": f"k{st}{ch}{n}", "shlokaId": f"AH-{st}-{ch}-{n}", "verseNumber": n, "mula": t,
                        "translations": [{"_key": "old", "_type": "translation", "language": "Hindi", "author": "Arunadatta", "text": "अरुणदत्त"}] if n == 1 else []}
                       for n, t in verses]}


class Fake:
    jobs = []
    docs = {}; writes = 0
    def __init__(self): pass
    def get(self, i): return copy.deepcopy(Fake.docs.get(i))
    def query(self, q, p=None):
        p = p or {}
        return [d["_id"] for d in Fake.docs.values() if d.get("sthana") == p.get("s") and d.get("chapter") == p.get("n") and not d["_id"].startswith("drafts.")]
    def mutate(self, muts):
        Fake.writes += 1
        for mu in muts:
            pt = mu["patch"]; d = Fake.docs[pt["id"]]
            def find(path):
                mm = re.match(r'verses\[_key=="(.+?)"\]\.translations(?:\[_key=="(.+?)"\]\.text)?$', path)
                return next(v for v in d["verses"] if v["_key"] == mm.group(1)), mm.group(2)
            for path, val in (pt.get("set") or {}).items():
                v, k = find(path); next(t for t in v["translations"] if t["_key"] == k)["text"] = val
            for path in (pt.get("setIfMissing") or {}):
                find(path)[0].setdefault("translations", [])
            if "insert" in pt:
                v, _ = find(pt["insert"]["after"].replace("[-1]", "")); v["translations"] += pt["insert"]["items"]


tmp = Path(tempfile.mkdtemp())
pdir = tmp / "pages"; pdir.mkdir()
for i, bl in enumerate(pages(), start=1):
    (pdir / f"p{i}.json").write_text(json.dumps({"_page": i, "blocks": bl}, ensure_ascii=False), encoding="utf-8")

m.BOOK = {"samhita": "Ashtanga Hridaya", "samhitaCode": "AH", "mode": "commentary", "translationAuthor": "Hridayabodhika (Shridasa Pandita)",
          "translationLanguage": "Sanskrit", "docId": "chapter-AH-{ch:02d}", "shlokaId": "AH.{ch}.{v}", "citation": "AH {ch}.{v}",
          "chapterTitle": "Adhyaya {ch}", "source": "x", "url": "x"}
m.WRITE_HEADINGS = True
m.Sanity = Fake
m.report_job = lambda name, status, **kw: Fake.jobs.append((status, kw))

# 1. split: the table of contents must not start a part; the restart at the Shariraasthana must
parts = m.split_by_sthana(pdir, tmp / "seg")
assert [p["sthana"] for p in parts] == [1, 2], [(p["sthana"], p["how"]) for p in parts]
assert all(p["how"] == "from the printed titles" for p in parts)

# 2. stored chapters (note: verse 2 of 1.1 is stored with a small OCR difference; AH 1.2 verse differs in the book's edition)
orig = {}
for d in (doc(1, 1, [(1, V[(1, 1, 1)]), (2, V[(1, 1, 2)].replace("तस्मै", "तस्मे"))]),
          doc(1, 2, [(1, "पूर्णतया भिन्नः पाठः अन्यस्मिन् संस्करणे दृश्यते न किञ्चित्")]),
          doc(2, 1, [(1, V[(2, 1, 1)]), (2, V[(2, 1, 2)])])):
    Fake.docs[d["_id"]] = d; orig[d["_id"]] = copy.deepcopy(d)

row = {}
os.environ.pop("COMMENTARY_COMMIT", None)
assert m.commentary_step("hb", pdir, tmp / "out", 5, 5, row) == 0
assert Fake.writes == 0 and Fake.docs == orig, "dry run must not write"
st, info = Fake.jobs[-1]
assert st == "ready" and info["matched"] == 4 and info["skippedCount"] == 1, (st, info)
assert len(info["unmatched"]) == 1 and info["unmatched"][0].startswith("sthana 1 ch 2.1"), info["unmatched"]

os.environ["COMMENTARY_COMMIT"] = "1"
assert m.commentary_step("hb", pdir, tmp / "out", 5, 5, row) == 0
assert Fake.jobs[-1][0] == "attached"
author = m.BOOK["translationAuthor"]
for did, d in Fake.docs.items():
    for v, v0 in zip(d["verses"], orig[did]["verses"]):
        assert v["mula"] == v0["mula"] and v["shlokaId"] == v0["shlokaId"] and v["verseNumber"] == v0["verseNumber"]   # originals untouched
        assert [t for t in v["translations"] if t["author"] != author] == v0["translations"]                           # Arunadatta etc. untouched
added = {(d["sthana"], d["chapter"], v["verseNumber"]): [t for t in v["translations"] if t["author"] == author] for d in Fake.docs.values() for v in d["verses"]}
assert len(added[(1, 1, 1)]) == 1 and added[(1, 1, 1)][0]["text"] == TIKA[(1, 1, 1)] and added[(1, 1, 1)][0]["language"] == "Sanskrit"
assert len(added[(1, 1, 2)]) == 1 and len(added[(2, 1, 1)]) == 1 and len(added[(2, 1, 2)]) == 1   # sthana 2 chapter 1 is NOT mixed up with sthana 1 chapter 1
assert added[(2, 1, 1)][0]["text"] == TIKA[(2, 1, 1)]
assert added[(1, 2, 1)] == []                                                                       # the mismatching verse got nothing

w = Fake.writes
assert m.commentary_step("hb", pdir, tmp / "out", 5, 5, row) == 0                                  # second run changes nothing
assert Fake.writes == w and Fake.jobs[-1][1]["alreadyAttached"] == 4

# 3. a draft open in the Studio gets the commentary too, so publishing it does not lose it
Fake.docs["drafts.chapter-AH-2-1"] = {**copy.deepcopy(orig["chapter-AH-2-1"]), "_id": "drafts.chapter-AH-2-1"}
assert m.commentary_step("hb", pdir, tmp / "out", 5, 5, row) == 0
assert any(t["author"] == author for v in Fake.docs["drafts.chapter-AH-2-1"]["verses"] for t in v["translations"])

# 4. chapter words beyond twelve
assert m._chapter_number("त्रयोदशोऽध्यायः", None) == 13 and m._chapter_number("एकविंशोऽध्यायः", None) == 21 \
    and m._chapter_number("एकादशमध्यायम्", None) == 11 and m._chapter_number("चत्वारिंशोऽध्यायः", None) == 40
print("commentary test ok")
