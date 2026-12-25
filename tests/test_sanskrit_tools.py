"""Run:  python tests/test_sanskrit_tools.py   (no network, no dependencies)"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "job"))
from sanskrit_tools import analyze_prosody, transliterate, check_analysis, skeleton, unknown_words

V1 = "आयुः कामयमानेन धर्मार्थसुखसाधनम् ।\nआयुर्वेदोपदेशेषु विधेयः परमादरः ॥"
S1 = "आयुः कामयमानेन धर्म-अर्थ-सुख-साधनम्\nआयुः-वेद-उपदेशेषु विधेयः परम-आदरः ॥"
A1 = "धर्मार्थसुखसाधनम् आयुः कामयमानेन (पुरुषेण) आयुर्वेदोपदेशेषु परमादरः विधेयः।"
V2 = "आयुर्हिताहितं व्याधेर्निदानं शमनं तथा ।\nविद्यते यत्र विद्वद्भिः स आयुर्वेद उच्यते ॥"
S2 = "आयुः हित-अहितम् व्याधेः निदानम् शमनम् तथा\nविद्यते यत्र विद्वद्भिः सः आयुः-वेदः उच्यते ॥"
A2 = "यत्र आयुः हिताहितम् तथा व्याधेः निदानम् शमनम् विद्यते, सः विद्वद्भिः आयुर्वेदः उच्यते।"

def eq(a, b, msg):
    ok = a == b
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  got {a!r} expected {b!r}"))
    return ok

bad = 0
# --- prosody
p = analyze_prosody(V1)
bad += not eq((p["chandas"], p["note"], p["syllables"]), ("Anushtubh", "pathya", 32), "verse 1 is a pathya anushtubh")
p = analyze_prosody(V2)
bad += not eq((p["chandas"], p["syllables"]), ("Anushtubh", 32), "verse 2 is an anushtubh")
# Indravajra (Gita-style example, 11 syllables per pada): अथातो धर्मजिज्ञासा is prose; use a known Upajati/Indravajra line
IV = "स्थिरा सदा सज्जनसंगतिः स्यात् ।\n"  # not a real test line; just must not crash
analyze_prosody(IV)
# a constructed Indravajra verse: GGLGGLLGLGG x4  (त्रिशः "ताताजगा")
from sanskrit_tools import VRITTAS, GANA
def build(pattern):   # make Devanagari: G -> 'ता', L -> 'त'
    return "".join("ता" if c == "G" else "त" for c in pattern)
pat = dict(VRITTAS)["Indravajra"]
line = build(pat)
bad += not eq(analyze_prosody("\n".join([line] * 4))["chandas"], "Indravajra", "constructed Indravajra recognised")
pat = dict(VRITTAS)["Vasantatilaka"]
bad += not eq(analyze_prosody("\n".join([build(pat)] * 4))["chandas"], "Vasantatilaka", "constructed Vasantatilaka recognised")
bad += not eq(analyze_prosody("")  , None, "empty text")
bad += not eq(analyze_prosody("अथातो दीर्घञ्जीवितीयमध्यायं व्याख्यास्यामः")["chandas"], "", "prose gives no metre")

# --- transliteration
bad += not eq(transliterate("आयुर्वेद", "iast"), "āyurveda", "iast")
bad += not eq(transliterate("धर्मार्थसुखसाधनम् ।", "iast"), "dharmārthasukhasādhanam |", "iast with danda")
bad += not eq(transliterate("संस्कृतम् ऋषिः", "iast"), "saṃskṛtam ṛṣiḥ", "iast anusvara, ri")
bad += not eq(transliterate("आयुः शरीर", "hk"), "AyuH zarIra", "harvard-kyoto")
bad += not eq(transliterate("आयुर्वेद", "kannada"), "ಆಯುರ್ವೇದ", "kannada")
bad += not eq(transliterate("आयुर्वेद", "telugu"), "ఆయుర్వేద", "telugu")
bad += not eq(transliterate("आयुर्वेद", "gujarati"), "આયુર્વેદ", "gujarati")
bad += not eq(transliterate("आयुर्वेद", "bengali"), "আযুর্বেদ", "bengali")

# --- checks: the verified verses must give NO flags
bad += not eq(check_analysis(V1, S1, A1), [], "verified verse 1: no flags")
bad += not eq(check_analysis(V2, S2, A2), [], "verified verse 2: no flags")
# broken outputs must be caught
S1_drop = "आयुः कामयमानेन धर्म-अर्थ-सुख-साधनम्\nआयुः-वेद-उपदेशेषु ॥"           # second half lost
bad += not eq("sandhi-letters" in check_analysis(V1, S1_drop, A1), True, "dropped words in sandhi caught")
A1_drop = "आयुः कामयमानेन (पुरुषेण) विधेयः।"                                   # most words missing in anvaya
bad += not eq("anvaya-words" in check_analysis(V1, S1, A1_drop), True, "missing words in anvaya caught")
S_other = "अथ अतः दीर्घञ्जीवितीयम् अध्यायम् व्याख्यास्यामः इति ह स्माह भगवान् आत्रेयः"
bad += not eq("sandhi-letters" in check_analysis(V1, S_other, A1), True, "unrelated sandhi caught")

# --- lexicon
lex = {"आयुः", "आयु", "धर्म", "अर्थ", "सुख", "साधन", "वेद"}
print("unknown words in S1 against a toy lexicon:", unknown_words(S1, lex))
print("laghu-guru V1:", analyze_prosody(V1)["laghuGuru"])
print("FAILED" if bad else "ALL PASSED", bad)
sys.exit(1 if bad else 0)
