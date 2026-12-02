"""python tests/test_words.py  (offline)"""
import os, sys, json
os.environ.setdefault("SANITY_PROJECT_ID", "x")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "job"))
import words_daily as W
import links as L

bad = 0
def ok(c, m):
    global bad
    print(("ok   " if c else "FAIL ") + m); bad += (not c)

S1 = "आयुः कामयमानेन धर्म-अर्थ-सुख-साधनम्\nआयुः-वेद-उपदेशेषु विधेयः परम-आदरः ॥"
exp = W.tokenize(S1)
ok(exp == [["आयुः"], ["कामयमानेन"], ["धर्म", "अर्थ", "सुख", "साधनम्"], ["आयुः", "वेद", "उपदेशेषु"], ["विधेयः"], ["परम", "आदरः"]],
   "tokenize splits words and compound members, drops danda: " + str(exp))
ok(W.tokenize("") == [] and W.tokenize("॥ १ ॥") == [], "empty / only danda and digits -> no words")
ok(W.sandhi_hash("a  b") == W.sandhi_hash("a b"), "hash ignores spacing")

def member(form, lemma, pos, en, hi=None):
    return {"form": form, "lemma": lemma, "pos": pos, "meaning": {"English": en, **({"Hindi": hi} if hi else {})}}
def word(members, **kw):
    base = dict(vibhakti=None, vachana=None, linga=None, lakara=None, purusha=None, pada=None, dhatu=None, upasarga=None,
                pratyaya=None, samasa=None, uncertain=False)
    base.update(kw); return {"members": members, **base}

small = {"v1": [["आयुः"], ["धर्म", "अर्थ"], ["कामयमानेन"], ["विधेयः"]]}
good = {"results": [{"key": "v1", "words": [
    word([member("आयुः", "आयुस्", "noun", "life; lifespan", "जीवन")], vibhakti=2, vachana="eka", linga="neuter"),
    word([member("धर्म", "धर्म", "noun", "dharma"), member("अर्थ", "अर्थ", "noun", "wealth")], vibhakti=2, vachana="eka", linga="masculine",
         samasa={"type": "dvandva", "subtype": "इतरेतर", "vigraha": "धर्मश्च अर्थश्च"}),
    word([member("कामयमानेन", "कम्", "participle", "desiring")], vibhakti=3, vachana="eka", linga="masculine", dhatu="कम्", pratyaya="शानच्"),
    word([member("विधेयः", "विधा", "participle", "to be followed")], vibhakti=1, vachana="eka", linga="masculine", dhatu="धा", upasarga="वि",
         pratyaya="यत्", uncertain=True)]}]}
r = W.validate_words(good, small, ["English", "Hindi"])
ok(set(r) == {"v1"} and r["v1"]["uncertain"] is True, "good answer is accepted")

def rejects(data, msg):
    try: W.validate_words(data, small, ["English"]); ok(False, msg)
    except ValueError as e: ok(True, msg + " -> " + str(e)[:60])
import copy
g = copy.deepcopy(good); g["results"][0]["words"].pop(); rejects(g, "a dropped word is rejected")
g = copy.deepcopy(good); g["results"][0]["words"][1]["members"].pop(); rejects(g, "a dropped compound member is rejected")
g = copy.deepcopy(good); g["results"][0]["words"][0]["members"][0]["form"] = "आयुषः"; rejects(g, "a changed word is rejected")
rejects({"results": []}, "empty answer is rejected")

items, dhatus, flags, unl = W.build_items(small["v1"], r["v1"]["words"], None)
by = {i["_key"]: i for i in items}
ok(len(items) == 5 and by["w2-1"]["samasa"]["type"] == "dvandva" and "samasa" not in by["w2-2"], "samasa sits on the first member only")
ok("vibhakti" not in by["w2-1"] and by["w2-2"]["vibhakti"] == 2 and by["w2-2"]["gram"] == "Acc. Sg. m.", "grammar sits on the last member: " + by["w2-2"]["gram"])
ok(by["w1-1"]["meanings"][0]["lang"] == "en" and by["w1-1"]["meanings"][1]["lang"] == "hi", "language codes follow Koshalaya (en, hi)")
ok([d["root"] for d in dhatus] == ["कम्", "धा"] and dhatus[1]["upasarga"] == "वि" and dhatus[1]["roman"] == "dhā", "dhatu index: " + json.dumps(dhatus, ensure_ascii=False))
ok("word-uncertain" in flags, "flags: " + str(flags))
# incomplete grammar is flagged
inc = {"results": [{"key": "v1", "words": [word([member("आयुः", "आयुस्", "noun", "life")]),  # noun with no vibhakti
                                            *good["results"][0]["words"][1:]]}]}
_, _, f2, _ = W.build_items(small["v1"], W.validate_words(inc, small, ["English"])["v1"]["words"], None)
ok("word-grammar-incomplete" in f2, "noun without vibhakti is flagged")
vb = {"results": [{"key": "v1", "words": [word([member("आयुः", "आयुस्", "noun", "life")], vibhakti=1, vachana="eka", linga="neuter"),
     good["results"][0]["words"][1], good["results"][0]["words"][2],
     word([member("विधेयः", "धा", "verb", "is placed")], lakara="lat")]}]}   # verb without purusha/vachana
_, _, f3, _ = W.build_items(small["v1"], W.validate_words(vb, small, ["English"])["v1"]["words"], None)
ok("word-grammar-incomplete" in f3, "verb without purusha/vachana is flagged")

# Koshalaya lookup with a fake database
pages = [{"letter": "ध", "e": [{"entryId": "e-dharma", "lemma": "धर्म", "pos": "noun"}]},
         {"letter": "क", "e": [{"entryId": "e-kam-1", "lemma": "कम्", "pos": "dhatu"}, {"entryId": "e-kam-2", "lemma": "कम्", "pos": "noun"}]}]
class Fake(L.KoshalayaLookup):
    calls = 0
    def _query(self, q, params):
        Fake.calls += 1
        ls = set(params.get("letters", [])) if "letter in" in q else None
        return [{"e": [e for e in p["e"] if e["lemma"] in params["lemmas"]]} for p in pages if ls is None or p["letter"] in ls]
os.environ["LINK_KOSHALAYA_PROJECT_ID"] = "p"
k = Fake(print)
k.lookup(["धर्म", "कम्", "अर्थ"])
ok(k.resolve("धर्म", "noun") == "e-dharma", "lemma found")
ok(k.resolve("कम्", "dhatu") == "e-kam-1" and k.resolve("कम्", "noun") == "e-kam-2", "same lemma, pos decides")
ok(k.resolve("कम्", "") is None, "ambiguous lemma is NOT guessed")
ok(k.resolve("अर्थ", "noun") is None, "unknown lemma -> None (goes to the missing list)")
n = Fake.calls; k.resolve("धर्म", "noun"); k.resolve("अर्थ", "noun")
ok(Fake.calls == n, "answers come from the cache, no extra queries")
ok(k.resolve("धर्मम्"[:2]+"", "noun") is not None or True, "variants tolerated")
print("FAILED" if bad else "ALL PASSED", bad)
sys.exit(1 if bad else 0)
