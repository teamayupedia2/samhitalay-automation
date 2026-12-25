"""Offline test: attaching commentary to verses whose numbers were not read (order matching).   python tests/test_attach_order.py"""
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pdf_import as m

MULA = [
    "रागादिरोगान् सततानुषक्तान् अशेषकायप्रसृतानशेषान् । औत्सुक्यमोहारतिदाञ्जघान योऽपूर्ववैद्याय नमोऽस्तु तस्मै ॥१॥",
    "आयुः कामयमानेन धर्मार्थसुखसाधनम् । आयुर्वेदोपदेशेषु विधेयः परमादरः ॥२॥",
    "ब्रह्मा स्मृत्वायुषो वेदं प्रजापतिमजिग्रहत् । सोऽश्विनौ तौ सहस्राक्षं सोऽत्रिपुत्रादिकान्मुनीन् ॥३॥",
    "तेऽग्निवेशादिकांस्ते तु पृथक् तन्त्राणि तेनिरे । तेभ्योऽतिविप्रकीर्णेभ्यः प्रायः सारतरोच्चयः ॥४॥",
    "क्रियतेऽल्पग्रन्थेन तन्त्रस्यास्य महार्थता । संक्षेपेणैव पद्येन गद्येन च विशेषतः ॥५॥",
]
ALT = [                                         # another edition: different readings, the same verses (scores about 0.6 - 0.8)
    "रोगादिरागान् सततमभिषक्तान् सर्वकायसृतानशेषान् । उत्साहमोहारतिदान् जघान योऽपूर्वभिषजे नमः तस्मै",
    "दीर्घायुःकामयमानेन धर्मार्थसुखहेतवे । वैद्यशास्त्रोपदेशेषु कर्तव्यः परमादरः",
    "ब्रह्मा स्मरन्नायुषो वेदं प्रजानां पतिमग्रहीत् । सोऽश्विभ्यां तौ सहस्राक्षम् आत्रेयादीन् महर्षीन्",
    "तेऽग्निवेशादयस्ते तु पृथग् ग्रन्थान् प्रचक्रिरे । तेषां विकीर्णग्रन्थानां प्रायः सारसमुच्चयः",
]
EXTRA = "कष्टं नैतत्किमपि कृत्वा पुनः पठ्यते किल कथं न जानेऽहम् वृथा"
assert all(0.45 < m._sim(a, b) < 0.85 for a, b in zip(MULA, ALT)), [m._sim(a, b) for a, b in zip(MULA, ALT)]   # the test is only meaningful then

DOC = {"verses": [{"_key": f"k{i}", "verseNumber": i + 1, "mula": t, "shlokaId": f"AHS.1.{i + 1}"} for i, t in enumerate(MULA)]}


def pv(text, tika, number=None):
    return {"number": number, "mula": text, "tika": tika}


def run(printed):
    m.BOOK.clear()
    return m.plan_attach(DOC, {"chapter": 1, "verses": printed}, "AHS", "Hridayabodhika", "Sanskrit")


def keys(pl):
    return sorted(o["verseKey"] for o in pl["ops"])


unnumbered = [pv(t, f"टीका {i + 1}") for i, t in enumerate(ALT)] + [pv(MULA[4], "टीका 5")]

# 1. the problem: without order matching only the near-perfect verse is placed
os.environ["PDF_MATCH_BY_ORDER"] = "off"
old = run(unnumbered)
assert old["matched"] == 1 and len(old["skipped"]) == 4 and old["byOrder"] == 0, old

# 2. with it: the four weak verses sit in order before a sure one -> all five placed, each commentary on the right verse
os.environ["PDF_MATCH_BY_ORDER"] = "on"
new = run(unnumbered)
assert new["matched"] == 5 and new["byOrder"] == 4 and not new["skipped"], new
assert {o["verseKey"]: o["text"] for o in new["ops"]} == {f"k{i}": f"टीका {i + 1}" for i in range(5)}, new["ops"]

# 3. a chapter that lines up 1:1 needs no sure verse at all
whole = run([pv(t, f"टीका {i + 1}") for i, t in enumerate(ALT)][:4])
assert whole["matched"] == 0 and whole["byOrder"] == 0, whole      # 4 printed vs 5 stored: not 1:1 and no sure verse = nothing guessed
DOC4 = {"verses": DOC["verses"][:4]}
m.BOOK.clear()
w4 = m.plan_attach(DOC4, {"chapter": 1, "verses": [pv(t, f"टीका {i + 1}") for i, t in enumerate(ALT)]}, "AHS", "H", "Sanskrit")
assert w4["matched"] == 4 and w4["byOrder"] == 4, w4

# 4. a printed verse that belongs to no stored verse is NOT forced onto one, and nothing is shifted onto a wrong verse
extra = run(unnumbered[:2] + [pv(EXTRA, "टीका अतिरिक्त")] + unnumbered[2:])
assert "k2" not in keys(extra) or next(o for o in extra["ops"] if o["verseKey"] == "k2")["text"] == "टीका 3", extra
assert all(o["text"] != "टीका अतिरिक्त" for o in extra["ops"]), extra
assert next(o for o in extra["ops"] if o["verseKey"] == "k4")["text"] == "टीका 5"

# 5. numbers still work as before (and are not counted as 'by order')
numbered = run([pv(t, f"टीका {i + 1}", i + 1) for i, t in enumerate(ALT)] + [pv(MULA[4], "टीका 5", 5)])
assert numbered["matched"] == 5 and numbered["byOrder"] == 0, numbered

# 6. a book that is simply a different one: nothing attached
other = run([pv(EXTRA + str(i), f"x{i}") for i in range(5)])
assert other["matched"] == 0 and other["byOrder"] == 0, other
# 7. never guessed: a chapter of one or two verses with only weak scores has no sure verse to lean on (and a different edition of a
#    single-verse chapter must stay unattached)
one = m.plan_attach({"verses": DOC["verses"][:1]}, {"chapter": 1, "verses": [pv("पूर्णतया भिन्नः पाठः अन्यस्मिन् संस्करणे दृश्यते न किञ्चित्", "x", 1)]}, "AHS", "H", "Sanskrit")
assert one["matched"] == 0, one
two = m.plan_attach({"verses": DOC["verses"][:2]}, {"chapter": 1, "verses": [pv(t, f"टीका {i + 1}") for i, t in enumerate(ALT[:2])]}, "AHS", "H", "Sanskrit")
assert two["matched"] == 0 and two["byOrder"] == 0, two
three = m.plan_attach({"verses": DOC["verses"][:3]}, {"chapter": 1, "verses": [pv(t, f"टीका {i + 1}") for i, t in enumerate(ALT[:3])]}, "AHS", "H", "Sanskrit")
assert three["matched"] == 3 and three["byOrder"] == 3, three
print("attach-by-order tests ok")
