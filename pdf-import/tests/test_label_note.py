"""Offline test: the label note is added for Hindi / Sanskrit commentary books only.   python tests/test_label_note.py"""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["CACHE_DIR"] = tempfile.mkdtemp()
import pdf_import as m

def book(**kw):
    m.BOOK.clear(); m.BOOK.update(m.make_book("Some Commentary", "https://example.org/x.pdf", kw.pop("language", "Hindi"), "AH")); m.BOOK.update(kw)

book(mode="commentary"); assert "वक्तव्य" in m.label_note(), "Hindi commentary books get the note"
book(mode="commentary", language="Sanskrit"); assert "इत्यादि" in m.label_note(), "Sanskrit commentary books get the note"
book(); assert m.label_note() == "", "a book that is not a commentary does not"
book(mode="commentary", language="No commentary"); assert m.label_note() == ""
book(mode="commentary", language="Gujarati"); assert m.label_note() == "", "other languages: no note"
print("label note test ok")
