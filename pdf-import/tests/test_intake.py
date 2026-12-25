"""Offline tests for intake.py (no network): python tests/test_intake.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import intake

SRC = intake.load_sources()


def ok(cond, msg):
    assert cond, "FAIL " + msg
    print("ok  ", msg)


with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "book.pdf"
    f.write_bytes(b"%PDF-1.4")
    ok(intake.classify(str(f), SRC)["kind"] == "pdf-file", "local pdf")
    ok(intake.classify(str(Path(d) / "none.pdf"), SRC)["kind"] == "missing-file", "missing pdf")
    ok(intake.classify(str(Path(d) / "x.docx"), SRC)["kind"] == "missing-file", "not a pdf")

ok(intake.classify("https://archive.org/details/abc", SRC)["kind"] == "pdf-link", "archive.org")
ok(intake.classify("https://drive.google.com/file/d/ID/view", SRC)["kind"] == "pdf-link", "google drive")
ok(intake.classify("https://example.org/a/b.PDF?x=1", SRC)["kind"] == "pdf-link", "direct pdf")
c = intake.classify("https://www.ayureader.in/samhita/RRS", SRC)
ok(c["kind"] == "site" and c["domain"] == "ayureader.in", "registered site (www stripped)")
ok(intake.classify("https://niimh.nic.in/ebooks/ecaraka/", SRC)["kind"] == "site", "niimh")
ok(intake.classify("https://random.example/library", SRC)["kind"] == "page", "unknown page")

html = ('<a href="/files/a.pdf">A</a> <a href="b/c.pdf?dl=1">B</a> <a href="/files/a.pdf">dup</a><a href="x.html">no</a>')
ok(intake.pdf_links_in(html, "https://random.example/lib/") == ["https://random.example/files/a.pdf", "https://random.example/lib/b/c.pdf?dl=1"],
   "pdf links found, relative links resolved, no duplicates")

with tempfile.TemporaryDirectory() as d:
    lk = Path(d) / "links.txt"
    lk.write_text("# comment")
    ok(intake.add_to_links("Rasa", "https://x/y.pdf", lk) is True, "link added")
    ok(intake.add_to_links("Rasa", "https://x/y.pdf", lk) is False, "same link not added twice")
    ok(lk.read_text().splitlines()[-1] == "Rasa | https://x/y.pdf", "line format")

ok(intake._name_from("https://x/rasendra_chintamani.pdf", "") == "Rasendra Chintamani", "name from url")
print("ALL PASSED")
