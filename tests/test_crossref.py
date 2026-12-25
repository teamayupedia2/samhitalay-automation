"""python tests/test_crossref.py  (offline)"""
import os, sys
os.environ.setdefault("SANITY_PROJECT_ID", "x")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "job"))
import crossref as X

V1 = "आयुः कामयमानेन धर्मार्थसुखसाधनम् ।\nआयुर्वेदोपदेशेषु विधेयः परमादरः ॥"
V1b = "आयुः कामयमानेन धर्मार्थसुखसाधनम् ।\nआयुर्वेदोपदेशेषु कार्यः परमादरः ॥"       # same verse, one word differs (other book)
V1half = "आयुः कामयमानेन धर्मार्थसुखसाधनम् ।\nवातपित्तकफाः देहे स्थिताः सततं सदा ॥"        # shares only the first half
V2 = "आयुर्हिताहितं व्याधेर्निदानं शमनं तथा ।\nविद्यते यत्र विद्वद्भिः स आयुर्वेद उच्यते ॥"  # unrelated

def U(i, ch, mula, tags=None):
    return {"uid": f"{ch}|verses|{i}", "chapterId": ch, "kind": "verses", "key": i, "citation": f"c{i}", "code": ch[:2], "title": ch,
            "mula": mula, "tags": tags or []}
T = lambda cat, term: {"category": cat, "term": term, "explicit": True}

units = [U("a", "CS1", V1), U("b", "AH1", V1b), U("c", "SS1", V1half), U("d", "CS2", V2),
         U("e", "CS3", "x", [T("roga", "ज्वर"), T("chikitsa", "लङ्घन"), T("dravya", "गुडूची")]),
         U("f", "AH4", "y", [T("roga", "ज्वरः"), T("chikitsa", "लङ्घनम्"), T("dravya", "पिप्पली")]),
         U("g", "SS5", "z", [T("roga", "कुष्ठ"), T("dravya", "खदिर")]),
         U("h", "SS6", "w", [T("roga", "कुष्ठ"), T("dravya", "खदिर")])]
# idf needs more tagged verses to be meaningful: add background
for k in range(30):
    units.append(U(f"bg{k}", f"BG{k}", "background text " + "क"*k, [T("roga", "प्रमेह"), T("dravya", "वचा")]))
refs = X.build_refs(units)
rel = lambda uid: {(r["unitKey"], r["relation"]) for r in refs[uid]}
bad = 0
def ok(c, m):
    global bad
    print(("ok   " if c else "FAIL ") + m); bad += (not c)
ok(("b", "parallel") in rel("CS1|verses|a"), "same verse in another book is a 'parallel'")
ok(("a", "parallel") in rel("AH1|verses|b"), "links are two-way")
ok(("c", "partial") in rel("CS1|verses|a") or ("c", "parallel") in rel("CS1|verses|a"), "half-shared verse is linked: " + str(rel("CS1|verses|a")))
ok(not any(k == "d" for k, _ in rel("CS1|verses|a")), "unrelated verse is not linked")
ok(("f", "related") in rel("CS3|verses|e"), "shared roga+chikitsa tags -> related: " + str(rel("CS3|verses|e")))
ok(("h", "related") in rel("SS5|verses|g"), "identical tag sets -> related")
ok(not any(k == "g" for k, _ in rel("CS3|verses|e")), "no shared tags -> not related")
print("FAILED" if bad else "ALL PASSED")
sys.exit(1 if bad else 0)
