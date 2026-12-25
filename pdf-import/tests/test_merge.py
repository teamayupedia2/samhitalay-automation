"""Offline tests for merge_books.py (a fake Sanity in memory):   python tests/test_merge.py"""
import copy, csv, json, re, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import merge_books as mb

MULA = [
    "रागादिरोगान् सततानुषक्तान् अशेषकायप्रसृतानशेषान् । औत्सुक्यमोहारतिदाञ्जघान योऽपूर्ववैद्याय नमोऽस्तु तस्मै ॥१॥",
    "आयुः कामयमानेन धर्मार्थसुखसाधनम् । आयुर्वेदोपदेशेषु विधेयः परमादरः ॥२॥",
    "ब्रह्मा स्मृत्वायुषो वेदं प्रजापतिमजिग्रहत् । सोऽश्विनौ तौ सहस्राक्षं सोऽत्रिपुत्रादिकान्मुनीन् ॥३॥",
    "तेऽग्निवेशादिकांस्ते तु पृथक् तन्त्राणि तेनिरे । तेभ्योऽतिविप्रकीर्णेभ्यः प्रायः सारतरोच्चयः ॥४॥",
    "क्रियतेऽल्पग्रन्थेन तन्त्रस्यास्य महार्थता । संक्षेपेणैव पद्येन गद्येन च विशेषतः ॥५॥",
]


def verse(key, no, mula, tika=None, tikakey=None):
    v = {"_key": key, "verseNumber": no, "mula": mula}
    if tika:
        v["translations"] = [{"_key": tikakey, "language": "Hindi", "author": "Original commentary", "text": tika}]
        v["pdfMeta"] = {"tikaKey": tikakey}
    return v


MASTER = {"_id": "drafts.chapter-AHS-S1-01", "_rev": "r1", "samhitaCode": "AHS", "sthana": 1, "chapter": 1,
          "verses": [verse(f"m{i}", i + 1, t) for i, t in enumerate(MULA)]}
MASTER["verses"][1]["teekas"] = [{"_key": "arun", "name": "Sarvangasundara", "author": "Arunadatta", "text": "original teeka"}]

# the Hindi book: same verses, different spelling / OCR slips, no sthana (flat import); verse 3 is badly read; one extra verse; v4 unnumbered
HINDI = {"_id": "drafts.chapter-AHS_HINDI-01", "samhitaCode": "AHS_HINDI", "sthana": None, "chapter": 1, "verses": [
    verse("h0", 1, MULA[0].replace("ऽ", ""), "अर्थ-जिसने रागादि रोगों को नष्ट किया। वक्तव्य—राग का अर्थ इच्छा है।", "h0hi"),
    verse("h2", 3, "ब्रह्मा स्मृत्वायुषो वेदं प्रजापति", "अर्थ-ब्रह्मा ने स्मरण किया", "h2hi"),
    verse("h3", None, MULA[3].replace("तेभ्योऽतिविप्रकीर्णेभ्यः", "तेभ्योऽतिविप्रकीर्णेभ्य"), "अर्थ-वे अग्निवेश आदि", "h3hi"),
    verse("h4", 5, MULA[4], "अर्थ-अल्प ग्रन्थ से", "h4hi"),
    verse("h9", 99, "कष्टं नैतत्किमपि कृत्वा पुनः पठ्यते किल कथं न जानेऽहम्", "अर्थ-अतिरिक्त", "h9hi"),
]}
TATTVA = {"_id": "chapter-AHS_TATTVA-01", "samhitaCode": "AHS_TATTVA", "sthana": 6, "chapter": 1,
          "verses": [verse("t0", 1, MULA[0], "टीका एक", "t0s"), verse("t1", 2, MULA[1], "टीका दो", "t1s")]}
CFG = {"master": "AHS", "minAuto": 0.75, "minWeak": 0.45, "sources": [
    {"code": "AHS_HINDI", "role": "translation", "language": "Hindi", "label": "Hindi Book", "author": "X", "splitVaktavya": True, "sthanaMap": {"null": 1}},
    {"code": "AHS_TATTVA", "role": "teeka", "label": "Tattvabodha", "author": "Shivadasa", "sthanaMap": {"6": 1}}]}


def pget(doc, path):
    """verses[_key=="K"].field[_key=="X"]? -> (verse dict, field, item key)"""
    m = re.fullmatch(r'verses\[_key=="([^"]+)"\]\.(\w+)(?:\[(?:_key=="([^"]+)"|-1)\])?', path)
    return next(v for v in doc["verses"] if v["_key"] == m.group(1)), m.group(2), m.group(3)


class MemStore:
    def __init__(self, *docs):
        self.docs = {d["_id"]: copy.deepcopy(d) for d in docs}
        self.calls = []

    def chapters(self, code):
        return [copy.deepcopy(d) for d in self.docs.values() if d["samhitaCode"] == code]

    def mutate(self, muts):
        self.calls.append(muts)
        doc = None
        work = {}
        for mu in muts:
            p = mu["patch"]
            doc = work.setdefault(p["id"], copy.deepcopy(self.docs[p["id"]]))
            if p.get("ifRevisionID") and p["ifRevisionID"] != doc.get("_rev"):
                raise RuntimeError("409 revision mismatch")
            for path in (p.get("setIfMissing") or {}):
                v, f, _ = pget(doc, path); v.setdefault(f, [])
            if p.get("insert"):
                v, f, _ = pget(doc, p["insert"]["after"]); v[f] = v.get(f, []) + p["insert"]["items"]       # KeyError if never created
            for path in p.get("unset") or []:
                v, f, k = pget(doc, path); v[f] = [x for x in v[f] if x["_key"] != k]
        for i, d in work.items():
            d["_rev"] = d.get("_rev", "r") + "+"
            self.docs[i] = d


# ---- text helpers
assert mb.skeleton("सम्बन्ध ॥१॥") == mb.skeleton("संबंध") and mb.skeleton("कोऽपि") == mb.skeleton("कोपि")
assert mb.split_vaktavya("अर्थ-क। वक्तव्य—ख") == ("अर्थ-क।", "ख") and mb.split_vaktavya("केवल अर्थ") == ("केवल अर्थ", "")

# ---- align + plan
store = MemStore(MASTER, HINDI, TATTVA)
rows = mb.make_plan(store, CFG)
st = {(r["source"], r.get("src_key")): r["status"] for r in rows}
assert st[("AHS_HINDI", "h0")] == "auto" and st[("AHS_HINDI", "h4")] == "auto", st
assert st[("AHS_HINDI", "h3")] == "auto", st                        # unnumbered, one letter slipped: matched by order + text
assert st[("AHS_HINDI", "h2")] == "weak", st                          # half-read verse with no sure neighbour is NOT trusted automatically
assert st[("AHS_HINDI", "h9")] == "unmatched", st
assert all(r["status"] == "auto" for r in rows if r["source"] == "AHS_TATTVA")
nochap = mb.make_plan(MemStore(MASTER, {**TATTVA, "sthana": 9}), CFG)
assert any(r["status"] == "no-chapter" for r in nochap)

# ---- a half-read verse between two sure pairs on the same diagonal is promoted ("order"); at the same spot with a gap it stays weak
ml = [verse(f"m{i}", i + 1, MULA[i]) for i in range(5)]
sl = [verse(f"s{i}", i + 1, MULA[i]) for i in range(5)]
sl[2]["mula"] = "ब्रह्मा स्मृत्वायुषो वेदं प्रजापति"
pr = mb.align(ml, sl, 0.45, 0.75)[0]
assert [p[3] for p in pr] == ["auto", "auto", "order", "auto", "auto"], pr
pr2 = mb.align(ml, sl[:1] + sl[2:], 0.45, 0.75)[0]                       # verse 2 missing in the source: verse 3 follows a GAP
assert [p[3] for p in pr2][1] == "weak", pr2

# ---- apply: auto pairs only, master verses untouched
before = copy.deepcopy(store.docs["drafts.chapter-AHS-S1-01"])
out = Path(tempfile.mkdtemp())
mb.apply(store, CFG, {}, out)
after = store.docs["drafts.chapter-AHS-S1-01"]
assert [v["mula"] for v in after["verses"]] == [v["mula"] for v in before["verses"]]          # NEVER touched
assert before["verses"][1]["teekas"][0] == after["verses"][1]["teekas"][0]                    # existing Arunadatta teeka kept
v0 = after["verses"][0]
assert [t["language"] for t in v0["translations"]] == ["Hindi"] and v0["translations"][0]["text"].startswith("अर्थ-जिसने") and "वक्तव्य" not in v0["translations"][0]["text"]
assert [k["name"] for k in v0["teekas"]] == ["Tattvabodha", "Hindi Book - वक्तव्य"] or {k["name"] for k in v0["teekas"]} == {"Tattvabodha", "Hindi Book - वक्तव्य"}
assert all(x["_key"].startswith("mrg-") or x["_key"] == "arun" for v in after["verses"] for f in ("translations", "teekas") for x in v.get(f, []))   # only ours were added
assert not after["verses"][2].get("translations")                                              # the weak pair was not written without approval
assert not after["verses"][1].get("translations")                                              # verse 2 has no Hindi source verse: nothing invented
assert store.calls[0][0]["patch"].get("ifRevisionID") == "r1"
assert (out / "merge-backup.json").exists() and (out / "merge-applied.json").exists()
n_keys = sum(len(v.get("translations", [])) + len(v.get("teekas", [])) for v in after["verses"])
mb.apply(store, CFG, {}, out)                                                                  # second run: nothing new
again = store.docs["drafts.chapter-AHS-S1-01"]
assert sum(len(v.get("translations", [])) + len(v.get("teekas", [])) for v in again["verses"]) == n_keys

# ---- approvals: weak pair accepted, unmatched verse given a target, an auto pair vetoed
weak = next(r for r in rows if r["source"] == "AHS_HINDI" and r["src_key"] == "h2")
ap = {weak["id"]: {"decision": "yes", "target": "3"}, "AHS_HINDI|1|1|h9": {"decision": "yes", "target": "5"}, "AHS_HINDI|1|1|h4": {"decision": "no", "target": ""}}
s2 = MemStore(MASTER, HINDI, TATTVA)
mb.apply(s2, CFG, ap, out)
d2 = s2.docs["drafts.chapter-AHS-S1-01"]
assert any(x["text"].startswith("अर्थ-ब्रह्मा") for x in d2["verses"][2].get("translations", []))      # approved weak pair
assert any(x["text"] == "अर्थ-अतिरिक्त" for x in d2["verses"][4].get("translations", []))   # manual target 5
assert not any(x["text"] == "अर्थ-अल्प ग्रन्थ से" for x in d2["verses"][4].get("translations", []))   # vetoed

# ---- stale chapter (edited in Studio after it was read): nothing written, error raised
s3 = MemStore(MASTER, HINDI, TATTVA)
class Stale(MemStore):
    def chapters(self, code):
        res = super().chapters(code)
        if code == "AHS":
            self.docs["drafts.chapter-AHS-S1-01"]["_rev"] = "newer"
        return res
st3 = Stale(MASTER, HINDI, TATTVA)
try:
    mb.apply(st3, CFG, {}, out); raise SystemExit("stale revision was not rejected")
except RuntimeError:
    pass
assert all("translations" not in v for v in st3.docs["drafts.chapter-AHS-S1-01"]["verses"])

# ---- undo: back to the start
mb.undo(store, CFG)
u = store.docs["drafts.chapter-AHS-S1-01"]
for v0_, v1_ in zip(before["verses"], u["verses"]):
    assert (v0_.get("translations") or []) == (v1_.get("translations") or []) and (v0_.get("teekas") or []) == (v1_.get("teekas") or []), v1_

# ---- plan files + approvals CSV round trip
mb.write_plan(rows, out / "merge-plan")
with open(out / "merge-plan.csv", encoding="utf-8-sig", newline="") as f:
    got = list(csv.DictReader(f))
assert len(got) == len(rows) and "decision" in got[0]
(out / "ap.csv").write_text("id,decision,target\nAHS_HINDI|1|1|h4,no,\n", encoding="utf-8")
assert mb.read_approvals(str(out / "ap.csv")) == {"AHS_HINDI|1|1|h4": {"decision": "no", "target": ""}}

# ---- compare two editions
other = {"_id": "chapter-AHS_1890-01", "samhitaCode": "AHS_1890", "sthana": 1, "chapter": 1,
         "verses": [verse("o0", 1, MULA[0]), verse("o1", 2, MULA[1].replace("परमादरः", "परमादर")), verse("o2", 3, MULA[2])]}
cs = MemStore(MASTER, other)
mb.compare(cs, "AHS", "AHS_1890", {}, out / "cmp.csv")
with open(out / "cmp.csv", encoding="utf-8-sig", newline="") as f:
    cr = list(csv.DictReader(f))
assert len(cr) == 1 and cr[0]["master_verse"] == "2" and "परमादरः" in cr[0]["differences"], cr

# ---- SanityStore: a draft wins over the published copy of the same chapter
class R:
    def __init__(self, res): self.res = res
    def raise_for_status(self): pass
    def json(self): return {"result": self.res}
class Sess:
    def get(self, url, params=None, timeout=None):
        return R([{"_id": "chapter-X-01", "chapter": 1, "verses": []}, {"_id": "drafts.chapter-X-01", "chapter": 1, "verses": [1]}, {"_id": "chapter-X-02", "chapter": 2}])
ss = object.__new__(mb.SanityStore); ss.r, ss.pid, ss.ds = Sess(), "p", "production"
got = {d["_id"] for d in ss.chapters("X")}
assert got == {"drafts.chapter-X-01", "chapter-X-02"}, got
print("merge tests ok")
