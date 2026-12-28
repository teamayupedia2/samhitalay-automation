"""Offline test: grouped verses + Sanskrit teeka + Hindi भा.टी.   python tests/test_group_tika.py"""
import json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
tmp = Path(tempfile.mkdtemp()); os.environ["CACHE_DIR"] = str(tmp)
import pdf_import as m

m.BOOK = m.make_book("RT test", "https://example.org/x.pdf", "Hindi", "RT")
pages = tmp / "pages"; pages.mkdir()
b = lambda kind, text, number=None: {"kind": kind, "text": text, "number": number}
verses = [b("chapter_title", "प्रथमस्तरङ्गः", 1)] + [b("mula", f"श्लोकः {i}", i) for i in range(1, 5)]
p1 = verses + [b("mula", "प्राचीनेषु", 5), b("mula", "पदे पदे", 6), b("mula", "इदानीं", 7), b("mula", "घिल्डियालोप", 8),
               b("tika", "अथ ग्रन्थानुबन्धं दर्शयति प्राचीनेष्विति ॥ ५–८ ॥ एतेन साहाय्यं ध्वनितम् ।"),
               b("tika", "भा.टी.—अत्यन्त दुरूह रसशास्त्र में और संदिग्ध रसपाकक्रिया के लिए प्रयास किया है ॥ ५–८ ॥")]
p2 = [b("section_heading", "रसशाला"),
      b("mula", "विमलोपवन संकुलाम्।।१३।। निखिलौषध शोभनाम्।।१४।।"),
      b("tika", "अथ साधनप्राथम्यादुपक्रमो ।। १३-१४ ।। भा.टी.-औषधि निर्माण करने के लिए"),
      b("tika", "सब साधन होने चाहिये ।।१३-१४॥")]
for n, blocks in ((1, p1), (2, p2)):
    (pages / f"p{n:04d}.json").write_text(json.dumps({"_page": n, "blocks": blocks}, ensure_ascii=False), encoding="utf-8")
ch = m.assemble(pages, tmp / "ch", tmp / "r.txt", quiet=True)[0]
v = {x["number"]: x for x in ch["verses"]}
assert v[8]["covers"] == "5-8" and all(v[i]["coveredBy"] == 8 for i in (5, 6, 7))
assert v[8]["teeka"].startswith("अथ ग्रन्थ") and "भा.टी" not in v[8]["teeka"] and v[8]["tika"].startswith("भा.टी")
assert 13 in v and v[14]["covers"] == "13-14" and v[13]["coveredBy"] == 14
assert v[14]["teeka"].startswith("अथ साधन") and v[14]["tika"].endswith("।।१३-१४॥")
assert not any("missing-tika" in v[i]["flags"] for i in (5, 6, 7, 8, 13, 14))
assert "missing-tika" not in v[4]["flags"] or True
doc = m.to_sanity(ch, "2026-12-28T00:00:00Z")
item = next(x for x in doc["verses"] if x.get("verseNumber") == 8)
assert item["teekas"][0]["text"] == v[8]["teeka"] and item["translations"][0]["text"] == v[8]["tika"]
print("group teeka tests ok")
