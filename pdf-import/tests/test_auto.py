"""Offline end-to-end run of `auto` (fake Gemini, fake Sanity): python tests/test_auto.py"""
import json, os, sys, tempfile, types
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); os.chdir(ROOT)
tmp = Path(tempfile.mkdtemp()); os.environ.update(PDF_REREAD_NOTES="off", PDF_PILOT_CHAPTERS="0", CACHE_DIR=str(tmp / "cache"), GEMINI_API_KEYS="k1,k2", AUTO_PUSH="draft",
                                                 SANITY_PROJECT_ID="p", SANITY_TOKEN="t", GITHUB_STEP_SUMMARY=str(tmp / "summary.md"))
import pdf_import as m, granth_info as gi, notify
from pypdf import PdfWriter
from PIL import Image

sent = []
notify.send = lambda text: sent.append(text) or True
w = PdfWriter(); [w.add_blank_page(300, 400) for _ in range(2)]
(ROOT / "pdfs").mkdir(exist_ok=True); pdf = ROOT / "pdfs" / "testbook.pdf"; w.write(open(pdf, "wb"))
try:
    m.add_book("Testbook", "https://example.org/testbook.pdf")
    pages_dir = tmp / "cache" / "testbook" / "pages"
    pages_dir.mkdir(parents=True)
    for i in (1, 2): Image.new("RGB", (300, 400), "white").save(pages_dir / f"p{i:04d}.jpg")   # stands in for the scans
    m.load_book("testbook"); m.split_pdf(pdf, pages_dir)
    pg = {"blocks": [{"kind": "chapter_title", "text": "प्रथमोऽध्यायः", "number": 1},
                     {"kind": "mula", "text": "धर्मक्षेत्रे कुरुक्षेत्रे समवेता युयुत्सवः । मामकाः पाण्डवाश्चैव किमकुर्वत सञ्जय ॥", "number": 1},
                     {"kind": "tika", "text": "टीका", "number": 1}]}
    for i in (1, 2):
        (pages_dir / f"p{i:04d}.json").write_text(json.dumps({**pg, "_page": i} if i == 1 else {"blocks": [], "_page": 2}, ensure_ascii=False), encoding="utf-8")

    class Fake(m.Sanity):
        docs, uploads = {}, []
        def __init__(self): pass
        def get(self, i): return Fake.docs.get(i)
        def replace(self, d): Fake.docs[d["_id"]] = d
        def upload_image(self, data, name): Fake.uploads.append(name); return "image-aa-1x1-jpg"
        def query(self, q, p=None): return []
    m.Sanity = Fake
    gi.read_front_matter = lambda *a, **k: {"titleEn": "Testbook", "authors": ["A"], "publicationYear": 1924, "contents": [{"number": 1, "title": "x"}]}
    args = types.SimpleNamespace(books="", model="m", workers=1, rpm=600)
    assert m.auto(args) == 0
    ids = sorted(Fake.docs); print(ids)
    assert "drafts.chapter-TESTBOOK-01" in ids and "granth-TESTBOOK" in ids      # chapters as DRAFT, book info live
    info = Fake.docs["granth-TESTBOOK"]
    assert info["stats"]["chapters"] == 1 and info["cover"]["asset"]["_ref"] == "image-aa-1x1-jpg" and info["reviewStatus"] == "unreviewed"
    assert "testbook" in (tmp / "summary.md").read_text() and "Gemini requests this run" in (tmp / "summary.md").read_text()
    assert any("all 2 pages read" in s for s in sent) and any("sent to Sanity" in s for s in sent)
    assert (tmp / "cache" / "testbook" / "granth-info.md").exists()
    n = len(sent); assert m.auto(args) == 0 and len(sent) == n                        # second run: nothing new, no repeat messages
    print("auto end-to-end ok")
finally:
    pdf.unlink(missing_ok=True)
