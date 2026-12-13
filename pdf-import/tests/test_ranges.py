"""Offline tests: one PDF, several sthanas (page ranges + explicit sthana).   python tests/test_ranges.py"""
import json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
tmp = tempfile.mkdtemp()
os.environ["CACHE_DIR"] = tmp
import pdf_import as m

# --- a book for one sthana of a bigger PDF
b = m.make_book("AHS Sharira", "https://example.org/x.pdf", "Sanskrit", "AHS", sthana=2, first_page=40, last_page=90)
assert b["sthana"] == 2 and b["firstPage"] == 40 and b["lastPage"] == 90 and b["samhitaCode"] == "AHS", b
assert b["docId"].format(ch=1) == "chapter-AHS-S2-01" and b["shlokaId"].format(ch=3, v=5) == "AHS.2.3.5" and b["citation"].format(ch=3, v=5) == "AHS 2.3.5"
other = m.make_book("AHS Sutra", "https://example.org/x.pdf", "Sanskrit", "AHS", sthana=1)
assert other["docId"].format(ch=1) != b["docId"].format(ch=1)           # adhyaya 1 of two sthanas never share an id
assert "firstPage" not in other and m.make_book("Plain", "https://e.org/p.pdf")["docId"].format(ch=2).endswith("-02")

# --- a NEW code never lands in an existing book just because the name looks alike
import catalog
assert any(b["code"] == "AH" for b in catalog.books())            # the existing book this test protects
nb = m.make_book("Ashtanga Hridaya", "https://example.org/x.pdf", "Sanskrit", "AHS", sthana=1)
assert nb["samhitaCode"] == "AHS" and nb["docId"].startswith("chapter-AHS-"), nb
assert m.make_book("Ashtanga Hridaya", "https://example.org/x.pdf", "Hindi", "AH")["samhitaCode"] == "AH"     # an existing code still works

# --- only the pages of the range are written (page files keep the numbers of the whole PDF)
from pypdf import PdfWriter
w = PdfWriter()
for _ in range(6):
    w.add_blank_page(width=200, height=300)
pdf = Path(tmp) / "six.pdf"
with open(pdf, "wb") as f:
    w.write(f)
d = Path(tmp) / "pages"
got = m.split_pdf(pdf, d, 2, 4)
assert sorted(p.stem for p in got) == ["p0002", "p0003", "p0004"], got
assert len(m.split_pdf(pdf, Path(tmp) / "all")) == 6                     # no range = every page, as before
assert len(m.split_pdf(pdf, Path(tmp) / "tail", 5, None)) == 2

# --- links.txt: extras after the link
links = Path(tmp) / "links.txt"
links.write_text("# c\nAHS Chikitsa | https://example.org/y.pdf | AHS | lang=Sanskrit | sthana=4 | pages=147-300\n"
                 "Old Style | https://example.org/z.pdf | CODEZ\nBare | https://example.org/q.pdf\n", encoding="utf-8")
m.read_links(links)
g = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (Path(tmp) / "_books").glob("*.json")}
c = g["ahs-chikitsa"]
assert (c["sthana"], c["firstPage"], c["lastPage"], c["translationLanguage"], c["samhitaCode"]) == (4, 147, 300, "Sanskrit", "AHS"), c
assert g["old-style"]["samhitaCode"] == "CODEZ" and "firstPage" not in g["old-style"] and "bare" in g
print("range/sthana tests ok")
