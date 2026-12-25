"""Book IDs: names without English letters must not share an ID or a page cache. Offline."""
import json, os, sys, tempfile, hashlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["CACHE_DIR"] = tempfile.mkdtemp()
import pdf_import as pi

a, b = "अङ्ग विद्या", "हृदयबोधिकाख्यया व्याख्या"
assert pi.slugify("Parad Samhita") == "parad-samhita"                 # English names keep their old ID
assert pi.slugify(a) != pi.slugify(b) and pi.slugify(a).startswith("book-")
assert pi.make_book(a, "u")["samhitaCode"] != pi.make_book(b, "u")["samhitaCode"]
assert pi.make_book(a, "u", code="AH")["samhitaCode"] == "AH"

# a page read under the old shared ID is reused only when the page picture is identical
old = pi._cache("book") / "pages"; old.mkdir(parents=True)
(old / "p0001.json").write_text(json.dumps({"_sha1": hashlib.sha1(b"same").hexdigest(), "blocks": []}))
new = pi._cache(pi.slugify(b)) / "pages"; new.mkdir(parents=True)
(new / "p0001.jpg").write_bytes(b"same"); (new / "p0002.jpg").write_bytes(b"different")
assert pi.reuse_pages(pi.slugify(b), new) == 1
assert (new / "p0001.json").exists() and not (new / "p0002.json").exists()

# the same name with another link starts clean, and the first link gets its pages back
s = pi.add_book("Some Book", "https://x/1.pdf")
(pi._cache(s) / "pages").mkdir(parents=True)
pi.add_book("Some Book", "https://x/2.pdf"); assert not pi._cache(s).exists()
pi.add_book("Some Book", "https://x/1.pdf"); assert (pi._cache(s) / "pages").exists()
print("test_slug OK")
