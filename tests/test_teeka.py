"""python tests/test_teeka.py  (offline: no Sanity, no AI)"""
import os, sys
os.environ.setdefault("SANITY_PROJECT_ID", "x")
os.environ.setdefault("SANITY_TOKEN", "x")
os.environ["TRANSLATION_AUTHOR"] = "AyuPedia"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "job"))
import teeka_daily as T
import clean_metadata as C

bad = 0
def ok(c, m):
    global bad
    print(("ok   " if c else "FAIL ") + m); bad += (not c)

SA = "अत्र आयुःशब्देन शरीरेन्द्रियसत्त्वात्मसंयोगो गृह्यते ।"
HI = "आयुर्वेद का अर्थ है जीवन का विज्ञान और यह शरीर के लिए है ।"
EN = "Here the word life means the union of body, senses and mind."
ok(T.text_language(SA) == "sanskrit", "Sanskrit teeka is recognised")
ok(T.text_language(HI) == "hindi", "Hindi commentary is recognised")
ok(T.text_language(EN) == "english", "English text is recognised")
ok(T.text_language("तथा च ।") == "other", "very short text is 'other'")

# ---- validation
PADA = "अत्र आयुः-शब्देन शरीर-इन्द्रिय-सत्त्व-आत्म-संयोगः गृह्यते ।"
r = T.validate_pada({"results": [{"key": "0.0", "padaccheda": PADA, "uncertain": False}]}, {"0.0": SA})
ok(r["0.0"]["padaccheda"] == PADA and "sandhi-letters" not in r["0.0"]["flags"], "good padaccheda accepted, no flag: " + str(r["0.0"]["flags"]))
def rejects(fn, data, req, msg):
    try: fn(data, req); ok(False, msg)
    except ValueError as e: ok(True, msg + " -> " + str(e)[:55])
rejects(T.validate_pada, {"results": [{"key": "0.0", "padaccheda": "अत्र ।"}]}, {"0.0": SA}, "dropped text is rejected")
rejects(T.validate_pada, {"results": []}, {"0.0": SA}, "missing result is rejected")
rejects(T.validate_pada, {"results": [{"key": "0.0", "padaccheda": ""}]}, {"0.0": SA}, "empty padaccheda is rejected")
r = T.validate_anv({"results": [{"key": "0.0", "anvaya": "अत्र आयुःशब्देन शरीरेन्द्रियसत्त्वात्मसंयोगः गृह्यते ।", "uncertain": True}]}, {"0.0": SA})
ok(r["0.0"]["flags"] == ["uncertain"], "uncertain is carried as a flag: " + str(r["0.0"]["flags"]))
f = T.anvaya_flags(SA, "अत्र गृह्यते ।", False, PADA)
ok("anvaya-words" in f, "anvaya that lost words is flagged against the padaccheda: " + str(f))

# ---- queries
q = T.pending_query("padaccheda")
ok('!defined(padacchedaMeta.source)' in q and 'drafts.**' in q, "padaccheda query skips done / skipped teekas and Studio drafts")
q = T.pending_query("anvaya")
ok('defined(padaccheda)' in q, "anvaya waits for the padaccheda")
q = T.pending_query("translate", "Hindi")
ok('language == "Hindi"' in q and "$skip" in q, "translate query is per language and can skip books")

# ---- work lists
ch = {"title": "T", "units": [{"kind": "verses", "_key": "v1", "citation": "1.1", "teekas": [
    {"_key": "t1", "name": "A", "text": SA, "have": [], "meta": [None, None]},
    {"_key": "t2", "name": "B", "text": HI, "have": ["English"], "meta": [None, None]},
    {"_key": "t3", "name": "C", "text": SA, "padaccheda": PADA, "have": [], "meta": ["auto-draft", None]},
]}]}
work, skipped = T.build_work(ch, "padaccheda")
ok([w["teeka"] for w in work] == ["t1"] and [w["teeka"] for w in skipped] == ["t2"], "padaccheda: Sanskrit analysed, Hindi skipped, done one left alone")
work, skipped = T.build_work(ch, "anvaya")
ok([w["teeka"] for w in work] == ["t3"], "anvaya: only the teeka that already has a padaccheda")
work, _ = T.build_work(ch, "translate", ["English", "Hindi"])
got = {w["teeka"]: w["langs"] for w in work}
ok(got == {"t1": ["English", "Hindi"], "t3": ["English", "Hindi"]}, "translate: Hindi teeka needs neither Hindi (own language) nor English (have): " + str(got))

# ---- a full run against a fake Sanity and a fake AI
import json
calls = {"mut": [], "groq": []}
STORE = {"_rev": "r1", "cur": None, "meta": None}
def fake_groq(query, params=None):
    if "hasDraft" in query:
        return {"title": "T", "hasDraft": False, "units": ch["units"]}
    return {"_rev": "r1", "units": ch["units"]}
def fake_mutate(m): calls["mut"].extend(m)
def fake_generate(batch, system=None, payload=None, validate=None):
    items = json.loads(payload)["items"]
    if system is T.SYSTEM_PADA:
        data = {"results": [{"key": i["key"], "padaccheda": PADA, "uncertain": False} for i in items]}
    else:
        data = {"results": [{"key": i["key"], "translations": {L: "tr-" + L for L in i["languages"]}} for i in items]}
    return "x", validate(data)
T.groq, T.mutate, T.generate = fake_groq, fake_mutate, fake_generate
n = T.process_chapter({"_id": "c1"}, "padaccheda")
sets = [m["patch"]["set"] for m in calls["mut"] if "patch" in m]
ok(n == 1, "one teeka written")
ok(any(k.endswith('teekas[_key=="t1"].padaccheda') for s in sets for k in s), "padaccheda written on the right teeka")
meta = [v for s in sets for k, v in s.items() if k.endswith("padacchedaMeta") and "t1" in k][0]
ok(meta["source"] == "auto-draft" and meta["reviewStatus"] == "unreviewed", "neutral draft marker: " + meta["source"])
ok(any(v.get("source") == "skipped" for s in sets for k, v in s.items() if k.endswith("padacchedaMeta") and "t2" in k), "Hindi teeka got a 'skipped' marker")
ok("ifRevisionID" in [m for m in calls["mut"] if "patch" in m][0]["patch"], "writes are protected by the chapter revision")
calls["mut"].clear()
T.process_chapter({"_id": "c1"}, "translate", ["English", "Hindi"])
tw = [(k.split('_key=="')[-1].split('"')[0], {i["language"]: i["text"] for i in m["patch"]["insert"]["items"]})
      for m in calls["mut"] if "insert" in m.get("patch", {}) for k in [m["patch"]["insert"]["after"]]]
ok(sorted(t for t, _ in tw) == ["t1", "t3"] and tw[0][1] == {"English": "tr-English", "Hindi": "tr-Hindi"}, "translations written for the right teekas")
blob = json.dumps(calls["mut"], ensure_ascii=False).lower()
ok(not any(x in blob for x in ("gemini", "deepseek", "openrouter", "\"ai-", "ai (")), "nothing written names a model or AI")

# ---- cleanup of earlier data
old = {"_key": "v1", "analysisMeta": {"source": "ai-gemini", "reviewStatus": "unreviewed", "modelVersion": "gemini-3.8-flash"},
       "enrichMeta": {"source": "ai-deepseek", "reviewStatus": "approved", "qualityFlags": ["ai-uncertain"]},
       "translations": [{"_key": "a", "author": "AI (gemini)", "text": "x"}, {"_key": "b", "auto": True, "text": "y"},
                        {"_key": "c", "author": "Dr. Sharma", "text": "z"}],
       "teekas": [{"_key": "t1", "translations": [{"_key": "d", "auto": True, "text": "w"}],
                   "padacchedaMeta": {"source": "ai-gemini", "reviewStatus": "unreviewed"}}]}
st, un, n = C.clean_patch({"verses": [old], "groups": [], "provider": "gemini"})
ok(st['verses[_key=="v1"].translations[_key=="a"].author'] == "AyuPedia", "old 'AI (gemini)' author becomes AyuPedia")
ok(st['verses[_key=="v1"].translations[_key=="b"].author'] == "AyuPedia", "machine translation with no author gets AyuPedia")
ok(not any('[_key=="c"]' in k for k in st), "a scholar's own translation is untouched")
ok(st['verses[_key=="v1"].teekas[_key=="t1"].translations[_key=="d"].author'] == "AyuPedia", "teeka translation gets AyuPedia")
ok(st['verses[_key=="v1"].enrichMeta.source'] == "auto-approved", "enrichMeta source cleaned")
ok(st['verses[_key=="v1"].teekas[_key=="t1"].padacchedaMeta.source'] == "auto-draft", "teeka padaccheda meta cleaned")
ok('verses[_key=="v1"].analysisMeta.modelVersion' in un and "aiBatch.provider" in un, "model version and batch provider removed")
ok(st['verses[_key=="v1"].enrichMeta.qualityFlags'] == ["uncertain"], "ai-uncertain flag renamed")
legacy = {"_key": "v2", "analysisMeta": {"source": "ai-approved", "reviewStatus": "approved"}}
ok(not C.clean_patch({"verses": [legacy], "groups": []})[0], "own older values left alone by default")
ok(C.clean_patch({"verses": [legacy], "groups": []}, True)[0]['verses[_key=="v2"].analysisMeta.source'] == "auto-approved", "...renamed with --include-legacy")

# ---- a chapter's teekas wait while its verses (mula) are pending
def mula_groq(rows_sandhi, rows_tr, drafts=()):
    def q(query, params=None):
        if query.endswith("._id"):
            return list(drafts)
        return rows_sandhi if "units > 0" in query else rows_tr
    return q
c1, c2 = {"_id": "c1", "title": "One"}, {"_id": "c2", "title": "Two"}
T.groq = mula_groq([], [])
ok(T.mula_remaining() == [], "nothing pending: teekas may start")
T.groq = mula_groq([c1], [c1, c2])
ok([c["_id"] for c in T.mula_remaining()] == ["c1", "c2"], "pending sandhi / anvaya / translation holds teekas back")
T.groq = mula_groq([c1], [], ["drafts.c1"])
ok(T.mula_remaining() == [], "a chapter with an open Studio draft does not block")
done_ids = []
T.pending = lambda mode: [dict(c1), dict(c2)]
T.process_chapter = lambda c, mode, langs=None: done_ids.append(c["_id"]) or 1
def run_main(*args):
    done_ids.clear(); sys.argv = ["teeka_daily.py", "--mode", "padaccheda", *args]; T.main(); return sorted(done_ids)
T.groq = mula_groq([c1], [])
ok(run_main() == ["c2"], "only the chapter with pending mula waits")
ok(run_main("--force") == ["c1", "c2"], "--force includes it")
T.groq = mula_groq([], [])
ok(run_main() == ["c1", "c2"], "all chapters once mula is done")

print("\nALL OK" if not bad else f"\n{bad} FAILED")
sys.exit(1 if bad else 0)
