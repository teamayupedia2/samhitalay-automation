#!/usr/bin/env python3
"""
apply_changes_3.py - third update for the Samhita repo. Pure Python (no git / patch command needed; works on Windows).
Run it from the repo root (the folder that contains job/, pdf-import/ and review-app/).
It contains everything apply_changes_2.py had and skips what is already applied: run THIS one, with or without the earlier one.

  ranges    one PDF, several sthanas: Run-workflow boxes sthana / first_page / last_page, links.txt extras (sthana= pages=), and a
            NEW code is never mixed into an existing book because the names look alike
            -> pdf-import/pdf_import.py, .github/workflows/pdf-import.yml, pdf-import/tests/test_ranges.py
  match     attach-commentary mode: verses whose numbers were not read are placed by their ORDER in the chapter
            -> pdf-import/pdf_import.py, pdf-import/tests/test_attach_order.py
  merge     merge_books.py: the same order rules -> pdf-import/merge_books.py
  jobinfo   the importer reports "placed by order" to the My imports card -> pdf-import/pdf_import.py
  config    merge-config.json: master code AH (the code you freed), staged sources AH_HINDI ... -> pdf-import/merge-config.json
  review    REVIEW APP: Add book gets "read only one sthana / a page range", a Book code box and the sthana auto-advance;
            My imports shows sthana, pages and "placed by order" and gets "Check the matches again"; the import API passes the new inputs
            -> review-app/src/AddBook.jsx, review-app/src/MyImports.jsx, review-app/functions/api/import/[[path]].js
  docs      pdf-import/AH-SOURCES.md: the sequence of books for the new Ashtanga Hridayam

  python apply_changes_3.py --dry-run       show what would change, write nothing
  python apply_changes_3.py                 apply everything
  python apply_changes_3.py --only review   one part, or several: --only ranges,match
  python apply_changes_3.py --test          afterwards run every pdf-import/tests/test_*.py
  python apply_changes_3.py --root PATH     repo folder, if you are not inside it

Each part is all-or-nothing: if one of its edits does not fit your files, that part is skipped and reported, the others still go in.
Safe to run again (finished parts are skipped). Old files are copied to .apply-backup/<time>/ (added to .gitignore).
"""
import argparse, base64, datetime, os, py_compile, shutil, subprocess, sys, zlib
from pathlib import Path

PATCHES = {}        # part -> unified diff of existing files
NEWFILES = {}       # part -> {path: full text} of files that are created (or replaced, with a backup)
ORDER = ["ranges", "match", "merge", "jobinfo", "config", "review", "docs"]


def _b64(s):
    return zlib.decompress(base64.b64decode(s)).decode("utf-8")


PATCHES['ranges'] = r'''--- a/pdf-import/pdf_import.py
+++ b/pdf-import/pdf_import.py
@@ -91,13 +91,16 @@
 # 1. split
 # --------------------------------------------------------------------------------------------
 
-def split_pdf(pdf: Path, pages_dir: Path) -> list[Path]:
-    """Write each page's scan image as-is. Pages without exactly one picture are drawn with PyMuPDF; last resort: a one-page PDF."""
+def split_pdf(pdf: Path, pages_dir: Path, first: int = 1, last: int | None = None) -> list[Path]:
+    """Write each page's scan image as-is (only pages first..last when a range is given: one volume holding several sthanas can be
+    imported as several books, each with its own range; page files keep the page numbers of the whole PDF). Pages without exactly one picture are drawn with PyMuPDF; last resort: a one-page PDF."""
     from pypdf import PdfReader, PdfWriter
     pages_dir.mkdir(parents=True, exist_ok=True)
     reader = PdfReader(str(pdf))
     out = []
     for i, page in enumerate(reader.pages, start=1):
+        if i < (first or 1) or (last and i > last):
+            continue
         stem = pages_dir / f"p{i:04d}"
         existing = [p for p in (stem.with_suffix(".jpg"), stem.with_suffix(".png"), stem.with_suffix(".pdf")) if p.exists()]
         if existing:
@@ -1293,6 +1296,11 @@
     return hashlib.sha1(unicodedata.normalize("NFC", s.strip()).encode("utf-8")).hexdigest()[:8]
 
 
+def _int_or_none(v) -> int | None:
+    v = str(v or "").strip()
+    return int(v) if v.isdigit() else None
+
+
 def slugify(s: str) -> str:
     """ID of a book. The review site (functions/api/import) must use the same rule."""
     base = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "book"
@@ -1349,10 +1357,13 @@
     return n
 
 
-def make_book(name: str, url: str, language: str = "Hindi", code: str = "") -> dict:
+def make_book(name: str, url: str, language: str = "Hindi", code: str = "", sthana: int | None = None,
+              first_page: int | None = None, last_page: int | None = None) -> dict:
     """Book settings from just a name: matched against your Studio structure (catalog.json) when possible,
     so chapters land in the right place in the Studio and get the right Sanskrit name."""
     cat = catalog.match(name, code)
+    if code and cat and cat["code"].upper() != code.strip().upper():
+        cat = None            # an explicit code that is not in the catalog = a NEW book: the name must never pick another (e.g. AH) for it
     words = re.findall(r"[A-Za-z]+", name) or ["BOOK"]
     initials = "".join(w[0] for w in words).upper() if len(words) > 1 else words[0][:3].upper()
     if not cat and not code.strip() and _non_latin(name):     # otherwise two such books would overwrite each other's chapters
@@ -1364,8 +1375,16 @@
             "docId": "chapter-" + code + "-{ch:02d}", "shlokaId": initials + ".{ch}.{v}",
             "citation": initials + " {ch}.{v}", "chapterTitle": "Adhyaya {ch}", "writeHeadings": False,
             "inCatalog": bool(cat)}
-    if cat and not cat.get("flat"):
+    if sthana:                    # explicit sthana: ids carry it, so adhyaya 1 of two sthanas never overwrite each other
+        sthana = int(sthana); ini = book["samhitaCode"]
+        book.update(sthana=sthana, docId=f"chapter-{ini}-S{sthana}-" + "{ch:02d}",
+                    shlokaId=f"{ini}.{sthana}." + "{ch}.{v}", citation=f"{ini} {sthana}." + "{ch}.{v}")
+    elif cat and not cat.get("flat"):
         book["sthana"] = 1        # the Studio lists this book by sthana; imported chapters go to the first one
+    if first_page:
+        book["firstPage"] = int(first_page)
+    if last_page:
+        book["lastPage"] = int(last_page)
     return book
 
 
@@ -1375,10 +1394,11 @@
     return d
 
 
-def add_book(name: str, url: str, language: str = "Hindi", code: str = "", mode: str = "", author: str = "", first_sthana: str = "") -> str:
+def add_book(name: str, url: str, language: str = "Hindi", code: str = "", mode: str = "", author: str = "", first_sthana: str = "",
+             sthana: int | None = None, first_page: int | None = None, last_page: int | None = None) -> str:
     slug = slugify(name)
     f = _generated_dir() / f"{slug}.json"
-    book = make_book(name, url, language, code)
+    book = make_book(name, url, language, code, sthana, first_page, last_page)
     if mode == "commentary":
         if not code.strip():
             sys.exit("commentary mode needs --code: the code of the book that already exists in Sanity (e.g. AH)")
@@ -1392,12 +1412,14 @@
             _switch_source(slug, old_url, url)
     f.write_text(json.dumps(book, ensure_ascii=False, indent=2), encoding="utf-8")
     where = f"Studio code {book['samhitaCode']}" + ("" if book["inCatalog"] else " (NOT in structure.ts: it will show under 'Unlisted books')")
-    print(f"added book '{name}' ({slug}) <- {url}; {where}")
+    rng = f"; pages {book.get('firstPage', 1)}-{book.get('lastPage', 'end')}" if (first_page or last_page) else ""
+    print(f"added book '{name}' ({slug}) <- {url}; {where}" + (f"; sthana {book['sthana']}" if sthana else "") + rng)
     return slug
 
 
 def read_links(path: Path = Path("links.txt")):
-    """links.txt lines:  Book name | https://...  [| STUDIO_CODE]   ('#' starts a comment). A bare link works too."""
+    """links.txt lines:  Book name | https://...  [| STUDIO_CODE] [| lang=Sanskrit] [| sthana=2] [| pages=147-300]
+    [| mode=commentary] [| author=Name] [| firststhana=1]   ('#' starts a comment). A bare link works too."""
     if not path.is_file():
         return
     for line in path.read_text(encoding="utf-8").splitlines():
@@ -1406,13 +1428,24 @@
             continue
         parts = [x.strip() for x in line.split("|")]
         if len(parts) == 1 and parts[0].startswith("http"):
-            url = parts[0]; name = slugify(url.rstrip("/").split("/")[-1]).replace("-", " ").title(); code = ""
+            url = parts[0]; name = slugify(url.rstrip("/").split("/")[-1]).replace("-", " ").title(); rest = []
         elif len(parts) >= 2:
-            name, url, code = parts[0], parts[1], (parts[2] if len(parts) > 2 else "")
+            name, url, rest = parts[0], parts[1], parts[2:]
         else:
             continue
+        code, extra = "", {}
+        for x in rest:
+            if "=" in x:
+                k, _, v = x.partition("="); extra[k.strip().lower()] = v.strip()
+            elif x and not code:
+                code = x
+        first = last = None
+        if extra.get("pages"):
+            a, _, b = extra["pages"].replace(" ", "").partition("-")
+            first, last = _int_or_none(a), _int_or_none(b)
         if url.startswith("http"):
-            add_book(name, url, code=code)
+            add_book(name, url, extra.get("lang") or extra.get("language") or "Hindi", code, extra.get("mode", ""), extra.get("author", ""),
+                     extra.get("firststhana", ""), _int_or_none(extra.get("sthana")), first, last)
 
 
 def resolve_url(url: str) -> str:
@@ -1913,7 +1946,7 @@
         print(f"[{name}] {pdf}")
         if not BOOK.get("inCatalog", True):
             print(f"[{name}] note: {BOOK['samhitaCode']} is not in structure.ts; add it there so the Studio and site list it")
-        split_pdf(pdf, pages_dir)
+        split_pdf(pdf, pages_dir, int(BOOK.get("firstPage") or 1), int(BOOK["lastPage"]) if BOOK.get("lastPage") else None)
         reuse_pages(name, pages_dir)
         pull_manual_pages(pages_dir)
         report_job(name, "reading", pagesRead=_counts(name)[0], pagesTotal=_counts(name)[1], message="")
@@ -2018,6 +2051,9 @@
     ap.add_argument("--mode", default="", help="add: 'commentary' = attach to the chapters of the book --code that already exist")
     ap.add_argument("--first-sthana", default="", help="add (commentary): sthana this PDF starts in, 1-6, used only if its titles do not show it")
     ap.add_argument("--author", default="", help="add / unmerge: name of the commentary (shown as its author)")
+    ap.add_argument("--sthana", type=_int_or_none, default=None, help="add: sthana number (1..6) when the PDF holds one sthana of a larger book")
+    ap.add_argument("--first-page", type=_int_or_none, default=None, help="add: first PDF page of this book (a range inside a bigger PDF)")
+    ap.add_argument("--last-page", type=_int_or_none, default=None, help="add: last PDF page of this book")
     ap.add_argument("--formats", default="json,md,epub", help="export: json, md, epub")
     ap.add_argument("--a", default="", help="compare: first edition, sanity:CODE or dir:PATH or a book name")
     ap.add_argument("--b", default="", help="compare: second edition")
@@ -2037,7 +2073,7 @@
     if a.step == "add":
         if not (a.url and a.name):
             sys.exit("add needs --url and --name")
-        add_book(a.name, a.url, a.language, a.code, a.mode, a.author, a.first_sthana); return
+        add_book(a.name, a.url, a.language, a.code, a.mode, a.author, a.first_sthana, a.sthana, a.first_page, a.last_page); return
     if a.step == "unmerge":
         if not (a.code and a.author):
             sys.exit("unmerge needs --code and --author")
--- a/.github/workflows/pdf-import.yml
+++ b/.github/workflows/pdf-import.yml
@@ -41,6 +41,15 @@
       first_sthana:
         description: "Commentary mode: number of the sthana this PDF starts in (1-6), only used if the printed titles do not show it"
         default: ""
+      sthana:
+        description: "Only when the PDF holds ONE sthana of a bigger book: its number (1 Sutra, 2 Sharira, 3 Nidana, 4 Chikitsa, 5 Kalpa, 6 Uttara). Optional"
+        default: ""
+      first_page:
+        description: "Only a part of the PDF: first page (the number archive.org shows as N/total). Optional"
+        default: ""
+      last_page:
+        description: "Only a part of the PDF: last page. Optional"
+        default: ""
       attach:
         description: "Commentary mode: really write to Sanity (otherwise only a dry run is made)"
         type: boolean
@@ -95,7 +104,7 @@
       - run: pip install -r requirements.txt
 
       - name: Offline tests
-        run: python tests/test_assemble.py && python tests/test_auto.py && python tests/test_commentary.py && python tests/test_slug.py && python tests/test_rename.py
+        run: python tests/test_assemble.py && python tests/test_auto.py && python tests/test_commentary.py && python tests/test_slug.py && python tests/test_rename.py && python tests/test_ranges.py && python tests/test_attach_order.py
 
       - uses: actions/cache/restore@v4
         with:
@@ -113,7 +122,10 @@
           BOOK_MODE: ${{ inputs.mode }}
           BOOK_AUTHOR: ${{ inputs.author }}
           BOOK_FIRST_STHANA: ${{ inputs.first_sthana }}
-        run: python pdf_import.py add --name "$BOOK_NAME" --url "$BOOK_URL" --language "$BOOK_LANG" --code "$BOOK_CODE" --mode "$BOOK_MODE" --author "$BOOK_AUTHOR" --first-sthana "$BOOK_FIRST_STHANA"
+          BOOK_STHANA: ${{ inputs.sthana }}
+          BOOK_FIRST_PAGE: ${{ inputs.first_page }}
+          BOOK_LAST_PAGE: ${{ inputs.last_page }}
+        run: python pdf_import.py add --name "$BOOK_NAME" --url "$BOOK_URL" --language "$BOOK_LANG" --code "$BOOK_CODE" --mode "$BOOK_MODE" --author "$BOOK_AUTHOR" --first-sthana "$BOOK_FIRST_STHANA" --sthana "$BOOK_STHANA" --first-page "$BOOK_FIRST_PAGE" --last-page "$BOOK_LAST_PAGE"
 
       - name: Status before
         run: python pdf_import.py status
'''

PATCHES['match'] = r'''--- a/pdf-import/pdf_import.py
+++ b/pdf-import/pdf_import.py
@@ -1628,13 +1628,84 @@
     return "cm" + hashlib.sha1(f"{code}|{author}|{shloka_id}".encode("utf-8")).hexdigest()[:12]
 
 
+def _align_order(printed: list[dict], stored: list[dict], lo_num: float, lo_free: float) -> dict[int, int]:
+    """printed verse index -> stored verse index, for books whose verse numbers were not read: inside one chapter the printed verses
+    are lined up IN ORDER with the stored ones (best total text similarity; equal verse numbers add a bonus). A pair is accepted when
+    it is sure (near-perfect text, or the same number with a fair text) or when it only has a weak text score but sits between two sure
+    pairs in the same order (a run of up to 6: an OCR slip, not a different verse). A chapter of 3+ verses that lines up 1:1 (same
+    number of verses, all in order, every text at least 50% alike) is accepted whole. Anything else stays unmatched."""
+    n, k = len(stored), len(printed)
+    if not n or not k:
+        return {}
+    cache: dict = {}
+
+    def score(i, j):
+        if (i, j) not in cache:
+            s = _sim(printed[j].get("mula") or "", stored[i].get("mula") or "")
+            same = printed[j].get("number") is not None and printed[j].get("number") == stored[i].get("verseNumber")
+            cache[(i, j)] = (s + (0.15 if same else 0.0), s, same) if (s >= 0.45 or (same and s >= 0.3)) else None
+        return cache[(i, j)]
+
+    band = max(40, abs(n - k) + 25)
+    dp = [[0.0] * (k + 1) for _ in range(n + 1)]
+    for i in range(1, n + 1):
+        centre = i * k / n
+        for j in range(1, k + 1):
+            best = max(dp[i - 1][j], dp[i][j - 1])
+            if abs(j - centre) <= band:
+                sc = score(i - 1, j - 1)
+                if sc:
+                    best = max(best, dp[i - 1][j - 1] + sc[0])
+            dp[i][j] = best
+    pairs: list = []
+    i, j = n, k
+    while i > 0 and j > 0:
+        sc = score(i - 1, j - 1) if abs(j - 1 - i * k / n) <= band else None
+        if sc and abs(dp[i][j] - (dp[i - 1][j - 1] + sc[0])) < 1e-9:
+            _, s, same = sc
+            pairs.append([i - 1, j - 1, s, "sure" if (s >= lo_free or (same and s >= lo_num)) else "weak"])
+            i -= 1; j -= 1
+        elif dp[i][j] == dp[i - 1][j]:
+            i -= 1
+        else:
+            j -= 1
+    pairs.reverse()
+    if n == k and n >= 3 and len(pairs) == n and all(q[0] == q[1] and q[2] >= 0.5 for q in pairs):
+        return {q[1]: q[0] for q in pairs}
+    a = 0
+    while a < len(pairs):                                # blocks of pairs that follow each other in BOTH books
+        e = a
+        while e + 1 < len(pairs) and pairs[e + 1][0] == pairs[e][0] + 1 and pairs[e + 1][1] == pairs[e][1] + 1:
+            e += 1
+        x = a
+        while x <= e:
+            if pairs[x][3] != "weak":
+                x += 1; continue
+            y = x
+            while y + 1 <= e and pairs[y + 1][3] == "weak":
+                y += 1
+            b_sure, a_sure = x > a and pairs[x - 1][3] == "sure", y < e and pairs[y + 1][3] == "sure"
+            b_edge, a_edge = x == a and pairs[x][0] == 0 and pairs[x][1] == 0, y == e and pairs[y][0] == n - 1 and pairs[y][1] == k - 1
+            # between two sure pairs, or between a sure pair and the chapter's own start / end: never between two edges (nothing sure)
+            if y - x + 1 <= 6 and (b_sure or b_edge) and (a_sure or a_edge) and (b_sure or a_sure):
+                for z in range(x, y + 1):
+                    pairs[z][3] = "order"
+            x = y + 1
+        a = e + 1
+    return {p[1]: p[0] for p in pairs if p[3] in ("sure", "order")}
+
+
 def plan_attach(doc: dict, ch: dict, code: str, author: str, lang: str) -> dict:
     """Which verses of Sanity chapter `doc` get which commentary text. Pure function: no writes."""
     lo_num, lo_free = float(BOOK.get("matchMin", 0.55)), max(0.85, float(BOOK.get("matchMin", 0.55)))
     verses = doc.get("verses") or []
     chosen: dict[str, str] = {}                          # verse _key -> commentary text
     skipped: list[str] = []; no_comm = 0
-    for v in ch["verses"]:
+    by_order: dict[int, int] = {}
+    if os.environ.get("PDF_MATCH_BY_ORDER", "on").lower() != "off" and BOOK.get("matchByOrder", True):
+        by_order = _align_order(ch["verses"], verses, lo_num, lo_free)       # for verses the number / near-perfect text cannot place
+    deferred: list[tuple] = []
+    for vi, v in enumerate(ch["verses"]):
         label = f"{ch['chapter']}.{v['number'] if v['number'] is not None else '(unnumbered)'}"
         if not (v.get("tika") or "").strip():
             no_comm += 1; continue
@@ -1650,9 +1721,19 @@
                 pick = ranked[0][0]
         if pick is None:
             best = max((sc for _, sc in cands), default=0)
-            skipped.append(f"{label}: the printed verse does not match the stored one (best match {best:.0%})")
+            msg = f"{label}: the printed verse does not match the stored one (best match {best:.0%})"
+            if vi in by_order:
+                deferred.append((v, by_order[vi], msg))
+            else:
+                skipped.append(msg)
             continue
         chosen[pick["_key"]] = (chosen[pick["_key"]] + "\n\n" + v["tika"]) if pick["_key"] in chosen else v["tika"]
+    ordered = 0
+    for v, mi, msg in deferred:                          # placed by order: only on a verse nothing else was attached to
+        if verses[mi]["_key"] in chosen:
+            skipped.append(msg)
+        else:
+            chosen[verses[mi]["_key"]] = v["tika"]; ordered += 1
     ops, same_already = [], 0
     byk = {x["_key"]: x for x in verses}
     for vk, text in chosen.items():
@@ -1661,7 +1742,7 @@
         if have and have.get("text") == text:
             same_already += 1; continue
         ops.append({"verseKey": vk, "key": key, "text": text, "exists": bool(have), "hasList": bool(x.get("translations"))})
-    return {"ops": ops, "matched": len(chosen), "already": same_already, "skipped": skipped, "noCommentary": no_comm}
+    return {"ops": ops, "matched": len(chosen), "already": same_already, "skipped": skipped, "noCommentary": no_comm, "byOrder": ordered}
 
 
 def _mutations(doc_id: str, rev: str | None, ops: list[dict], author: str, lang: str) -> list[dict]:
@@ -1711,7 +1792,7 @@
                         matched += pl["matched"]; already += pl["already"]; nocomm += pl["noCommentary"]; towrite += len(pl["ops"])
                         skipped += [f"sthana {st} ch {x}" for x in pl["skipped"]]
                     lines.append(f"{tag}{'' if is_pub else ' (draft)'}: {pl['matched']} matched, {len(pl['ops'])} to write, {pl['already']} already there, "
-                                 f"{len(pl['skipped'])} skipped")
+                                 f"{len(pl['skipped'])} skipped" + (f", {pl['byOrder']} of the matches by order" if pl.get("byOrder") else ""))
                     lines += [f"    skipped {x}" for x in pl["skipped"]] if is_pub else []
                     if commit and pl["ops"]:
                         (out / "backups").mkdir(parents=True, exist_ok=True)
'''

PATCHES['merge'] = r'''--- a/pdf-import/merge_books.py
+++ b/pdf-import/merge_books.py
@@ -95,9 +95,15 @@
 # --------------------------------------------------------------------------------------------
 
 def _promote(pairs: list, n: int, k: int) -> list:
-    """A weak pair (or a run of up to 3) that sits on the SAME diagonal between two sure pairs - verse i+1 follows verse i in both
-    books - is almost certainly right: its poor score is an OCR slip. It becomes status "order" and is written like an auto pair."""
+    """A weak pair (or a run of up to 6) that sits on the SAME diagonal between two sure pairs - verse i+1 follows verse i in both
+    books - is almost certainly right: its poor score is an OCR slip. It becomes status "order" and is written like an auto pair.
+    A chapter of 3+ verses that lines up 1:1 (same number of verses, all in order, every text at least 50% alike) is accepted whole."""
     out = [list(p) for p in pairs]
+    if n == k and n >= 3 and len(out) == n and all(q[0] == q[1] and q[2] >= 0.5 for q in out):
+        for q in out:
+            if q[3] == "weak":
+                q[3] = "order"
+        return [tuple(q) for q in out]
     idx = 0
     while idx < len(out):
         end = idx
@@ -110,9 +116,10 @@
             b = a
             while b + 1 <= end and out[b + 1][3] == "weak":
                 b += 1
-            before = (a > idx and out[a - 1][3] == "auto") or (a == idx and out[a][0] == 0 and out[a][1] == 0)      # chapter start counts as sure
-            after = (b < end and out[b + 1][3] == "auto") or (b == end and out[b][0] == n - 1 and out[b][1] == k - 1)
-            if b - a + 1 <= 3 and before and after:
+            b_sure, a_sure = a > idx and out[a - 1][3] == "auto", b < end and out[b + 1][3] == "auto"
+            b_edge, a_edge = a == idx and out[a][0] == 0 and out[a][1] == 0, b == end and out[b][0] == n - 1 and out[b][1] == k - 1
+            # between two sure pairs, or between a sure pair and the chapter's own start / end: never between two edges (nothing sure)
+            if b - a + 1 <= 6 and (b_sure or b_edge) and (a_sure or a_edge) and (b_sure or a_sure):
                 for x in range(a, b + 1):
                     out[x][3] = "order"
             a = b + 1
'''

PATCHES['jobinfo'] = r'''--- a/pdf-import/pdf_import.py
+++ b/pdf-import/pdf_import.py
@@ -1771,7 +1771,7 @@
         if not parts:
             report_job(name, "error", kind="commentary", message="No chapters were recognised in this PDF"); return 1
         lines = [f"Commentary '{author}' ({lang}) on {code}: {'WRITING' if commit else 'dry run, nothing written'}"]
-        matched = already = nocomm = towrite = 0; skipped: list[str] = []; wrote_docs = 0; missing_ch: list[str] = []
+        matched = already = nocomm = towrite = by_order = 0; skipped: list[str] = []; wrote_docs = 0; missing_ch: list[str] = []
         for part in parts:
             st = part["sthana"]
             lines.append(f"-- part from pdf p{part['firstPage']}: sthana {st} ({part['how']})")
@@ -1789,7 +1789,7 @@
                     pl = plan_attach(target, ch, code, author, lang)
                     is_pub = target is doc
                     if is_pub:
-                        matched += pl["matched"]; already += pl["already"]; nocomm += pl["noCommentary"]; towrite += len(pl["ops"])
+                        matched += pl["matched"]; already += pl["already"]; nocomm += pl["noCommentary"]; towrite += len(pl["ops"]); by_order += pl.get("byOrder", 0)
                         skipped += [f"sthana {st} ch {x}" for x in pl["skipped"]]
                     lines.append(f"{tag}{'' if is_pub else ' (draft)'}: {pl['matched']} matched, {len(pl['ops'])} to write, {pl['already']} already there, "
                                  f"{len(pl['skipped'])} skipped" + (f", {pl['byOrder']} of the matches by order" if pl.get("byOrder") else ""))
@@ -1803,7 +1803,7 @@
         row.update(matched=matched, skipped=len(skipped), pushed="attached" if commit else "dry run")
         info = dict(kind="commentary", commentaryAuthor=author, commentaryTarget=code, matched=matched, skippedCount=len(skipped),
                     alreadyAttached=already, unmatched=[x[:140] for x in skipped[:40]], missingChapters=missing_ch[:40],
-                    pagesRead=done, pagesTotal=total)
+                    byOrder=by_order, pagesRead=done, pagesTotal=total)
         if not commit and towrite == 0 and already > 0:      # a scheduled (dry) run after the commentary was attached: nothing left to do
             report_job(name, "attached", message=f"Commentary is attached to {already} verses; nothing new to add. Originals untouched.", **info)
         elif commit:
'''

PATCHES['config'] = r'''--- a/pdf-import/merge-config.json
+++ b/pdf-import/merge-config.json
@@ -1,13 +1,13 @@
 {
-  "_help": "Merge settings. master = the Studio code of the new Ashtanga Hridaya. Every source is a book imported separately (pdf-import/links.txt). role: translation -> verse translations, teeka -> verse teekas. sthanaMap is only needed when a source was imported WITHOUT sthana=.",
-  "master": "AHS",
+  "_help": "Merge settings. master = the Studio code of the new Ashtanga Hridaya (AH). Every source is a book imported separately (pdf-import/links.txt). role: translation -> verse translations, teeka -> verse teekas. sthanaMap is only needed when a source was imported WITHOUT sthana=.",
+  "master": "AH",
   "minAuto": 0.75,
   "minWeak": 0.45,
   "sources": [
-    {"code": "AHS_HINDI", "role": "translation", "language": "Hindi", "label": "Hindi Book Astanga Hrdayam", "author": "", "splitVaktavya": true},
-    {"code": "AHS_SARVANG", "role": "translation", "language": "Hindi", "label": "Sarvangasundari (Lal Chandra Vaidya)", "author": "Lal Chandra Vaidya", "splitVaktavya": true},
-    {"code": "AHS_GUJ1899", "role": "translation", "language": "Gujarati", "label": "Gujarati translation (1899)", "author": ""},
-    {"code": "AHS_TATTVA", "role": "teeka", "label": "Tattvabodha", "author": "Shivadasasena"},
-    {"code": "AHS_CHIKITSA", "role": "teeka", "label": "Sarvangasundari with Sasilekha (Chikitsasthana)", "author": "Arunadatta / Sasilekha"}
+    {"code": "AH_HINDI", "role": "translation", "language": "Hindi", "label": "Hindi Book Astanga Hrdayam", "author": "", "splitVaktavya": true},
+    {"code": "AH_SARVANG", "role": "translation", "language": "Hindi", "label": "Sarvangasundari (Lal Chandra Vaidya)", "author": "Lal Chandra Vaidya", "splitVaktavya": true},
+    {"code": "AH_GUJ1899", "role": "translation", "language": "Gujarati", "label": "Gujarati translation (1899)", "author": ""},
+    {"code": "AH_TATTVA", "role": "teeka", "label": "Tattvabodha", "author": "Shivadasasena"},
+    {"code": "AH_CHIKITSA", "role": "teeka", "label": "Sarvangasundari with Sasilekha (Chikitsasthana)", "author": "Arunadatta / Sasilekha"}
   ]
 }
'''

PATCHES['review'] = r'''--- a/review-app/src/AddBook.jsx
+++ b/review-app/src/AddBook.jsx
@@ -9,6 +9,8 @@
   'Odia', 'Punjabi', 'Assamese', 'Urdu', 'Nepali', 'Sinhala', 'Konkani', 'Maithili', 'Prakrit', 'Pali', 'Tibetan',
   'German', 'French', 'Russian', 'Japanese', 'Chinese']
 const MAX_MB = 95
+const STH_NAME = {1: 'Sutrasthana', 2: 'Sharirasthana', 3: 'Nidanasthana', 4: 'Chikitsasthana', 5: 'Kalpasiddhisthana', 6: 'Uttarasthana'}
+const pageNum = (v) => { const n = parseInt(String(v || '').replace(/\D/g, ''), 10); return n > 0 ? String(n) : '' }
 const STHANAS = [['', 'Find it from the printed titles'], ['1', '1: Sutrasthana'], ['2', '2: Sharirasthana'], ['3', '3: Nidanasthana'], ['4', '4: Chikitsasthana'], ['5', '5: Kalpasiddhisthana'], ['6', '6: Uttarasthana']]
 
 function upload(path, file, onProgress) {
@@ -60,6 +62,8 @@
   const [mode, setMode] = useState('link')
   const [f, setF] = useState({name: '', language: 'Hindi', url: ''})
   const [cm, setCm] = useState({on: false, target: '', author: '', first: ''})   // commentary on a book that already exists in Sanity
+  const [rg, setRg] = useState({on: false, sthana: '', from: '', to: ''})         // only one sthana / a page range of a bigger PDF
+  const [codeText, setCodeText] = useState('')                                      // own code for a NEW book (e.g. AH_HINDI)
   const [file, setFile] = useState(null)
   const [busy, setBusy] = useState(false)
   const [pct, setPct] = useState(0)
@@ -71,22 +75,33 @@
   useEffect(() => { loadRuns() }, [])
 
   const known = BOOKS.find((b) => b.en.toLowerCase() === f.name.trim().toLowerCase())
-  const code = cm.on ? cm.target : (known?.code || '')
-  const ready = f.name.trim() && f.language.trim() && (!cm.on || cm.target) && (mode === 'link' ? /^https?:\/\//i.test(f.url.trim()) : file)
+  const code = cm.on ? cm.target : (codeText.trim().toUpperCase().replace(/[^A-Z0-9_]/g, '') || known?.code || '')
+  const sthanaPart = rg.on && !cm.on ? rg.sthana : ''                    // an explicit sthana is for a new book; a commentary finds its sthanas itself
+  const pFrom = rg.on ? pageNum(rg.from) : '', pTo = rg.on ? pageNum(rg.to) : ''
+  const rangeBad = rg.on && ((pFrom && pTo && Number(pFrom) > Number(pTo)) || (!sthanaPart && !pFrom && !pTo))
+  const rangeFields = {...(sthanaPart ? {sthana: sthanaPart} : {}), ...(pFrom ? {firstPage: pFrom} : {}), ...(pTo ? {lastPage: pTo} : {})}
+  const sentName = sthanaPart ? `${f.name.trim()} - ${STH_NAME[sthanaPart]}` : f.name.trim()   // one name per sthana: names are the book ids
+  const ready = f.name.trim() && f.language.trim() && (!cm.on || cm.target) && !rangeBad && (mode === 'link' ? /^https?:\/\//i.test(f.url.trim()) : file)
 
   const submit = async (e) => {
     e.preventDefault()
     setBusy(true); setMsg(null); setPct(0)
     try {
       if (mode === 'link') {
-        await post('/api/import', {url: f.url.trim(), name: f.name.trim(), language: f.language.trim(), code, ...(cm.on ? {mode: 'commentary', author: cm.author.trim() || f.name.trim(), firstSthana: cm.first} : {})})
+        await post('/api/import', {url: f.url.trim(), name: sentName, language: f.language.trim(), code, ...rangeFields, ...(cm.on ? {mode: 'commentary', author: cm.author.trim() || f.name.trim(), firstSthana: cm.first} : {})})
       } else {
         if (file.size > MAX_MB * 1048576) throw new Error(`This file is ${(file.size / 1048576).toFixed(0)} MB (limit ${MAX_MB} MB). Put it on Internet Archive or Google Drive and use the link instead.`)
-        const q = new URLSearchParams({name: f.name.trim(), language: f.language.trim(), code, filename: file.name, ...(cm.on ? {mode: 'commentary', author: cm.author.trim() || f.name.trim(), firstSthana: cm.first} : {})})
+        const q = new URLSearchParams({name: sentName, language: f.language.trim(), code, filename: file.name, ...rangeFields, ...(cm.on ? {mode: 'commentary', author: cm.author.trim() || f.name.trim(), firstSthana: cm.first} : {})})
         await upload('/api/import?' + q, file, setPct)
       }
-      setMsg({ok: true, text: `Started: ${f.name.trim()}. The first pages appear in a few minutes; follow progress in the "My imports" tab. ${cm.on ? 'When every page is read, "My imports" shows what would be attached; nothing is written until you press "Attach to Sanity".' : 'The chapters show in "PDF review" when every page is read.'}`})
-      setF({name: '', language: f.language, url: ''}); setFile(null); setCm({on: false, target: '', author: '', first: ''})
+      setMsg({ok: true, text: `Started: ${sentName}. The first pages appear in a few minutes; follow progress in the "My imports" tab. ${cm.on ? 'When every page is read, "My imports" shows what would be attached; nothing is written until you press "Attach to Sanity".' : 'The chapters show in "PDF review" when every page is read.'}`})
+      if (rg.on && !cm.on) {                      // the same PDF, next sthana: keep the name, language and link, move on to the next sthana
+        setF({name: f.name, language: f.language, url: f.url})
+        setRg({on: true, sthana: rg.sthana && Number(rg.sthana) < 6 ? String(Number(rg.sthana) + 1) : '', from: '', to: ''})
+      } else {
+        setF({name: '', language: f.language, url: ''}); setRg({on: false, sthana: '', from: '', to: ''})
+      }
+      setFile(null); setCm({on: false, target: '', author: '', first: ''}); setCodeText('')
       setTimeout(loadRuns, 4000)
     } catch (x) { setMsg({ok: false, text: x.message}) }
     setBusy(false)
@@ -123,11 +138,38 @@
             <small className="muted">Big books are often split into parts. Add each part separately with its own link. Choose the sthana only if the first part of that PDF does not print it.</small>
           </div>
         )}
+        <label style={{display: 'flex', gap: 8, alignItems: 'center'}}>
+          <input type="checkbox" checked={rg.on} onChange={(e) => setRg({...rg, on: e.target.checked})} style={{width: 'auto'}} />
+          This PDF is a big volume: read only one part of it (one sthana, or a page range)
+        </label>
+        {rg.on && (
+          <div className="card" style={{background: '#faf6ee'}}>
+            <small className="muted">For a volume that holds several sthanas (the chapter numbers start again in each). Add the same PDF once per sthana, each time with its own page range. {cm.on ? 'A commentary finds its sthanas itself; the page range only limits which pages are read.' : 'Each sthana is saved as its own part of the book.'}</small>
+            {!cm.on && (
+              <label>Sthana in this part
+                <select value={rg.sthana} onChange={(e) => setRg({...rg, sthana: e.target.value})}>{STHANAS.map(([v, l]) => <option key={v} value={v}>{v ? l : 'Not one sthana (page range only)'}</option>)}</select>
+              </label>
+            )}
+            <div style={{display: 'flex', gap: 10}}>
+              <label style={{flex: 1}}>First page <input inputMode="numeric" value={rg.from} onChange={(e) => setRg({...rg, from: e.target.value})} placeholder="e.g. 147" /></label>
+              <label style={{flex: 1}}>Last page <input inputMode="numeric" value={rg.to} onChange={(e) => setRg({...rg, to: e.target.value})} placeholder="e.g. 420" /></label>
+            </div>
+            <small className="muted">Use the page number archive.org shows next to its slider, e.g. “Page (265/1037)” means page 265.</small>
+            {sthanaPart && !pFrom && !pTo && <small className="tag-no">No pages given: the WHOLE PDF will be read as {STH_NAME[sthanaPart]}. Only do this when the PDF holds just that sthana.</small>}
+            {rangeBad && <small className="tag-no">{pFrom && pTo && Number(pFrom) > Number(pTo) ? 'The first page is after the last page.' : 'Choose a sthana or give the pages.'}</small>}
+            {sthanaPart && f.name.trim() && <small className="muted">It will be saved as “{sentName}”.</small>}
+          </div>
+        )}
         <label>{cm.on ? 'Name of this commentary book' : 'Book name'}
           <input list="granth-names" value={f.name} onChange={(e) => setF({...f, name: e.target.value})} placeholder="e.g. Rasendra Chintamani" />
         </label>
         <datalist id="granth-names">{BOOKS.map((b) => <option key={b.code} value={b.en} />)}</datalist>
         <small className="muted">{cm.on ? '' : known ? `In your Studio list (${known.group}); code ${known.code}.` : f.name.trim() ? 'Not in your Studio list: a new code is made from the name. Add the book to structure.ts afterwards.' : ''}</small>
+        {!cm.on && (
+          <label>Book code <small className="muted">(optional: only to give a NEW book its own code, e.g. AH_HINDI; empty = the Studio list or made from the name)</small>
+            <input value={codeText} maxLength={40} onChange={(e) => setCodeText(e.target.value.toUpperCase().replace(/[^A-Z0-9_]/g, ''))} placeholder={known ? known.code : 'e.g. AH_HINDI'} />
+          </label>
+        )}
         <div>
           <div>Language of the commentary in this book</div>
           <LanguageBox value={f.language} options={cm.on ? LANGS : [NONE, ...LANGS]} onChange={(language) => setF((x) => ({...x, language}))} />
--- a/review-app/src/MyImports.jsx
+++ b/review-app/src/MyImports.jsx
@@ -40,7 +40,7 @@
   const complete = total > 0 && done >= total
   const pct = total ? Math.round((done / total) * 100) : null
   const stuck = ['queued', 'downloading'].includes(j.status) && Date.now() - new Date(j.updatedAt || j.requestedAt) > 15 * 60000
-  const canContinue = ['waiting', 'reading', 'error', 'needs-map', 'queued'].includes(j.status)
+  const canContinue = ['waiting', 'reading', 'error', 'needs-map', 'queued', 'ready'].includes(j.status)      // ready: run the dry run again
   const cmt = j.kind === 'commentary'
   return (
     <div className="card">
@@ -50,6 +50,7 @@
       </div>
       <small className="muted">
         {j.language || ''}{j.code ? ` · code ${j.code}` : ''}{cmt ? ` · commentary on ${j.commentaryTarget || j.code}` : j.inCatalog === false ? ' · not in your Studio list' : ''}
+        {j.sthana ? ` · ${j.sthana}. sthana` : ''}{j.firstPage || j.lastPage ? ` · PDF pages ${j.firstPage || 1}–${j.lastPage || 'end'}` : ''}
         {j.requestedBy ? ` · requested by ${j.requestedBy}` : ''}{j.requestedAt ? ` · ${ago(j.requestedAt)}` : ''}
       </small>
 
@@ -64,6 +65,7 @@
           <small>
             <b>{j.matched}</b> verses matched{j.alreadyAttached ? ` (${j.alreadyAttached} already had it)` : ''} · <b>{j.skippedCount || 0}</b> could not be matched
             {j.commentaryAuthor ? ` · shown as “${j.commentaryAuthor}”` : ''}
+            {j.byOrder ? ` · ${j.byOrder} of the matches were placed by their order in the chapter (the printed number or text alone was not enough): check a few in Studio` : ''}
           </small>
           {(j.unmatched?.length > 0 || j.missingChapters?.length > 0) && (
             <details><summary><small>Why some verses were skipped</small></summary>
@@ -94,7 +96,7 @@
         {j.sourceUrl && <a href={j.sourceUrl} target="_blank" rel="noreferrer"><button type="button" className="alt">📄 Open the PDF</button></a>}
         {j.lastRunUrl && <a href={j.lastRunUrl} target="_blank" rel="noreferrer"><button type="button" className="alt">Run log</button></a>}
         {cmt && j.status === 'ready' && j.matched > 0 && <button type="button" disabled={busy === j.slug} onClick={() => onAttach(j.slug)}>{busy === j.slug ? 'Starting…' : 'Attach to Sanity'}</button>}
-        {canContinue && <button type="button" className="alt" disabled={busy === j.slug} onClick={() => onContinue(j.slug)}>{busy === j.slug ? 'Starting…' : 'Run again / continue'}</button>}
+        {canContinue && <button type="button" className="alt" disabled={busy === j.slug} onClick={() => onContinue(j.slug)}>{busy === j.slug ? 'Starting…' : j.status === 'ready' ? 'Check the matches again' : 'Run again / continue'}</button>}
         {j.sourceKind === 'upload' && <small className="muted">uploaded file</small>}
       </p>
     </div>
--- a/review-app/functions/api/import/[[path]].js
+++ b/review-app/functions/api/import/[[path]].js
@@ -30,6 +30,7 @@
 }
 
 const clean = (s, max) => String(s || '').replace(/[\u0000-\u001f]/g, ' ').trim().slice(0, max)
+const num = (v, max) => { const n = parseInt(String(v || '').replace(/\D/g, ''), 10); return n > 0 && n <= max ? String(n) : '' }   // '' = not given
 
 
 // same rule as slugify() in pdf_import.py: a name with non-English letters gets a short fingerprint, so books never share an ID
@@ -58,15 +59,17 @@
 }
 
 // the request is recorded first, so it shows in "My imports" even before the GitHub run has started
-async function recordRequest(env, {name, language, code, url, kind, by, mode, author}) {
+async function recordRequest(env, {name, language, code, url, kind, by, mode, author, sthana, firstPage, lastPage}) {
   const slug = await slugify(name), id = `pdfImportJob-${slug}`, now = new Date().toISOString()
   await sanityMutate(env, [
     {createIfNotExists: {_id: id, _type: 'pdfImportJob', name, slug, requestedAt: now}},
     // a new request starts a clean card: numbers of an earlier run must not show up as if they were this one's
     {patch: {id, unset: ['pagesRead', 'pagesTotal', 'chapters', 'verses', 'flaggedVerses', 'matched', 'skippedCount', 'alreadyAttached',
-      'unmatched', 'missingChapters', 'pushedMode', 'lastRunUrl', 'inCatalog', 'kind', 'commentaryAuthor', 'commentaryTarget', 'code']}},
+      'unmatched', 'missingChapters', 'pushedMode', 'lastRunUrl', 'inCatalog', 'kind', 'commentaryAuthor', 'commentaryTarget', 'code',
+      'byOrder', 'sthana', 'firstPage', 'lastPage']}},
     {patch: {id, set: {status: 'queued', message: 'Waiting for the importer to start', book: name, language, sourceUrl: url, sourceKind: kind,
       requestedBy: by || '', requestedAt: now, updatedAt: now, ...(code ? {code} : {}),
+      ...(sthana ? {sthana: Number(sthana)} : {}), ...(firstPage ? {firstPage: Number(firstPage)} : {}), ...(lastPage ? {lastPage: Number(lastPage)} : {}),
       ...(mode === 'commentary' ? {kind: 'commentary', commentaryAuthor: author, commentaryTarget: code} : {})}}},
   ])
 }
@@ -74,7 +77,7 @@
 const JOBS_Q = `*[_type == "pdfImportJob" && _id != "pdfImportJob-book"] | order(requestedAt desc)[0...100]{
   _id, name, slug, book, code, language, sourceUrl, sourceKind, status, message, pagesRead, pagesTotal, chapters, verses, flaggedVerses,
   pushedMode, requestedAt, requestedBy, updatedAt, lastRunUrl, inCatalog,
-  kind, commentaryAuthor, commentaryTarget, matched, skippedCount, alreadyAttached, unmatched, missingChapters,
+  kind, commentaryAuthor, commentaryTarget, matched, skippedCount, alreadyAttached, unmatched, missingChapters, byOrder, sthana, firstPage, lastPage,
   "chLive": count(*[_type == "chapter" && defined(^.code) && samhitaCode == ^.code && defined(pdfImport) && !(_id in path("drafts.**"))]),
   "chDraft": count(*[_type == "chapter" && defined(^.code) && samhitaCode == ^.code && _id in path("drafts.**")]),
   "chUnreviewed": count(*[_type == "chapter" && defined(^.code) && samhitaCode == ^.code && pdfImport.reviewStatus == "unreviewed" && !(_id in path("drafts.**"))]),
@@ -126,13 +129,14 @@
 
   const ctype = (request.headers.get('content-type') || '').toLowerCase()
   try {
-    let bookUrl = '', name = '', language = '', code = '', mode = '', author = '', firstSthana = ''
+    let bookUrl = '', name = '', language = '', code = '', mode = '', author = '', firstSthana = '', sthana = '', firstPage = '', lastPage = ''
     if (ctype.startsWith('application/pdf')) {
       name = clean(url.searchParams.get('name'), 120)
       language = clean(url.searchParams.get('language'), 40) || 'Hindi'
       code = clean(url.searchParams.get('code'), 40).toUpperCase().replace(/[^A-Z0-9_]/g, '')
       mode = url.searchParams.get('mode') === 'commentary' ? 'commentary' : ''
       author = clean(url.searchParams.get('author'), 120); firstSthana = clean(url.searchParams.get('firstSthana'), 2).replace(/[^1-6]/g, '')
+      sthana = num(url.searchParams.get('sthana'), 6); firstPage = num(url.searchParams.get('firstPage'), 99999); lastPage = num(url.searchParams.get('lastPage'), 99999)
       if (!name) return json({error: 'Give the book a name first.'}, 400)
       const maxMb = Number(env.MAX_PDF_MB || 95)
       const len = Number(request.headers.get('content-length') || 0)
@@ -151,13 +155,17 @@
       code = clean(b.code, 40).toUpperCase().replace(/[^A-Z0-9_]/g, '')
       mode = b.mode === 'commentary' ? 'commentary' : ''
       author = clean(b.author, 120); firstSthana = clean(String(b.firstSthana || ''), 2).replace(/[^1-6]/g, '')
+      sthana = num(b.sthana, 6); firstPage = num(b.firstPage, 99999); lastPage = num(b.lastPage, 99999)
       if (!/^https?:\/\//i.test(bookUrl)) return json({error: 'The link must start with http:// or https://'}, 400)
       if (!name) return json({error: 'Give the book a name first.'}, 400)
     }
+    if (firstPage && lastPage && Number(firstPage) > Number(lastPage)) return json({error: 'The first page is after the last page.'}, 400)
     if (mode === 'commentary' && !code) return json({error: 'Choose the book that already exists in Sanity (the one this commentary belongs to).'}, 400)
     const kind = ctype.startsWith('application/pdf') ? 'upload' : 'link'
-    await dispatch(env, {url: bookUrl, name, language, code, ...(mode ? {mode, author: author || name, first_sthana: firstSthana} : {})})
-    await recordRequest(env, {name, language, code, url: bookUrl, kind, by: data.reviewer, mode, author: author || name}).catch(() => {})   // tracking never blocks the import
+    // the part-of-a-PDF inputs are sent only when given, so an older workflow file without them keeps working for normal imports
+    await dispatch(env, {url: bookUrl, name, language, code, ...(mode ? {mode, author: author || name, first_sthana: firstSthana} : {}),
+      ...(sthana ? {sthana} : {}), ...(firstPage ? {first_page: firstPage} : {}), ...(lastPage ? {last_page: lastPage} : {})})
+    await recordRequest(env, {name, language, code, url: bookUrl, kind, by: data.reviewer, mode, author: author || name, sthana, firstPage, lastPage}).catch(() => {})   // tracking never blocks the import
     return json({ok: true, started: name, by: data.reviewer || '', source: bookUrl})
   } catch (e) {
     return json({error: String(e.message || e)}, 500)
'''

NEWFILES.setdefault('ranges', {})['pdf-import/tests/test_ranges.py'] = r'''"""Offline tests: one PDF, several sthanas (page ranges + explicit sthana).   python tests/test_ranges.py"""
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
'''

NEWFILES.setdefault('match', {})['pdf-import/tests/test_attach_order.py'] = r'''"""Offline test: attaching commentary to verses whose numbers were not read (order matching).   python tests/test_attach_order.py"""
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
'''

NEWFILES.setdefault('docs', {})['pdf-import/AH-SOURCES.md'] = r'''# New Ashtanga Hridayam (code AH): one master book + several commentaries

The old Ashtanga Hridaya book was moved to another code, so `AH` is free for this one. The master gets its verses from ONE PDF ("No commentary");
every other PDF is attached to those verses as one more commentary. Nothing is ever written over the master's verses.

## 0. Check first (Studio > Vision)

```
count(*[_type == "chapter" && samhitaCode == "AH"])          // must be 0 (drafts count too)
*[_id in ["granth-AH", "drafts.granth-AH"]]                  // the old granth document must have moved with the rename
```
If the first number is not 0, some old chapters still carry `AH`: finish the rename (`rename_code.py`) before you import anything.
The old book's NEW code must be in your Studio list (`studio/schema/structure.ts`, `review-app/lib/granth-catalog.json`, `pdf-import/catalog.json`) or it shows under "Unlisted books".
The `AH` entry stays: it now belongs to this book.

## 1. The master: Add book tab, once per sthana (1, then 2 ... 6)

`Ashtang-Hridyam1504` holds all six sthanas and the chapter numbers start again in each, so it is added six times with a page range each.
Open the first page of every sthana in the archive.org viewer; the number in `Page (265/1037)` is the page number to type.

| Field | Value |
|---|---|
| Paste a link | `https://archive.org/download/in.ernet.dli.2015.319909/2015.319909.Ashtang-Hridyam1504.pdf` |
| Language of the commentary | `No commentary` |
| This PDF is a big volume (tick) | Sthana `1` ... `6`, first page, last page |
| Book name | `Ashtanga Hridaya` (the form says: in your Studio list, code AH, and adds the sthana to the saved name) |

The form keeps the link and the name and moves on to the next sthana by itself. Do Sutrasthana first, wait until "My imports" says
"Done: chapters ready", check the chapters in the **PDF review** tab, and only then add the next sthana (they share the daily Gemini quota).
Without pages the WHOLE PDF would be read as that sthana: the form warns you.

## 2. Attach the commentary books, in this order

Add book tab > "This PDF is a commentary on a book that is already in Sanity" > choose **Ashtanga Hridaya (AH)** > a name for the commentary > the link.
Wait for "Ready to attach" (a dry run: nothing is written), read the numbers, open a few matches in Studio, then press **Attach to Sanity**.
"Check the matches again" runs the dry run again (use it after the master got more chapters).

| # | Book | Language | "This PDF starts in" | Why in this place |
|---|---|---|---|---|
| 1 | Hridayabodhika (already read: press "Check the matches again" once the master chapters exist) | Sanskrit | as the titles show | no new OCR; shows what the new order matching does on real data |
| 2 | Hindi Book Astanga Hrdayam | Hindi | 1 | clean layout: verse, Hindi translation, "वक्तव्य" |
| 3 | Tattvabodha (Shivadasasena) | Sanskrit | 6 | Uttara sthana; comments on ranges of verses |
| 4 | Chikitsasthana with Sarvangasundari and Sasilekha | Sanskrit | 4 | commentary is on the facing page: more flags |
| 5 | Gujarati translation, 1899 | Gujarati | 1 | 1049 pages, all sthanas |
| 6 | Sarvangasundari, Lal Chandra Vaidya | Hindi | 1 | the "bad printing" scan, last |

Verses whose numbers were not read are placed by their ORDER in the chapter. "My imports" shows how many; check a few of those first.
Turn it off with `PDF_MATCH_BY_ORDER=off` in `pdf-import/settings.env`.

## 3. The 1890 edition (verses only) is only for checking

Add it like the master (No commentary, one entry per sthana) but give it its own **Book code** `AH_1890`, so it never mixes with `AH`.
Then Actions > **Merge books** > `compare` with master `AH` and other `AH_1890`: it lists the verses where the two editions differ (OCR errors in the master).

## 4. Optional: the merge tool (plan CSV, per-verse approval, teekas[])

Import each book as its own staged book (a **Book code** such as `AH_HINDI`, never `AH`), list it in `pdf-import/merge-config.json`
(master `AH`), then Actions > **Merge books**: `plan` (changes nothing), `apply` (type yes), `undo`. Its entries have keys starting `mrg-<code>-`.

## Limits to know

- Commentary printed for a range of verses (Tattvabodha) or on the facing page (the Chikitsa volume) is read in page order: expect more flags.
- Matching needs the chapter numbers read right in both books. A missing chapter is reported, never guessed.
- Check the rights of the modern Hindi, Gujarati and Motilal texts before showing them publicly.
'''



def parse(diff):
    """unified diff text -> {path: [(old_lines, new_lines, start_line)]}"""
    files, cur, hunk = {}, None, None
    for line in diff.rstrip("\n").split("\n"):           # rstrip: the final newline is not a context line
        if line.startswith("+++ "):
            path = line[4:].split("\t")[0].strip()
            path = path[2:] if path.startswith("b/") else path
            cur = files.setdefault(path, [])
            hunk = None
        elif line.startswith("--- "):
            continue
        elif line.startswith("@@"):
            start = int(line.split()[1].split(",")[0].lstrip("-"))
            hunk = ([], [], start)
            cur.append(hunk)
        elif hunk is not None and line[:1] in (" ", "-", "+"):
            if line[0] in " -":
                hunk[0].append(line[1:])
            if line[0] in " +":
                hunk[1].append(line[1:])
        elif hunk is not None and line == "":          # an empty context line whose leading space was lost
            hunk[0].append(""); hunk[1].append("")
    return files


def find(lines, block, near, loose=False):
    """index of `block` in `lines`; if several, the one closest to line `near`"""
    if not block:
        return None
    norm = (lambda s: s.rstrip()) if loose else (lambda s: s)
    b = [norm(x) for x in block]
    hits = [i for i in range(len(lines) - len(b) + 1) if [norm(x) for x in lines[i:i + len(b)]] == b]
    return min(hits, key=lambda i: abs(i - near)) if hits else None


def plan_file(raw, hunks):
    """raw text of the file -> (status, new_text_or_None, message). status: ok | done | fail"""
    crlf = "\r\n" in raw
    lines = raw.replace("\r\n", "\n").split("\n")
    applied = skipped = 0
    for old, new, start in hunks:
        if new != old and find(lines, new, start - 1, loose=True) is not None:
            skipped += 1; continue                                    # this hunk is already in the file
        i = find(lines, old, start - 1)
        if i is None:
            i = find(lines, old, start - 1, loose=True)
        if i is None:
            return "fail", None, f"edit at line {start} does not match (the file was changed after this version)"
        lines[i:i + len(old)] = new
        applied += 1
    if not applied:
        return "done", None, "already applied"
    out = "\n".join(lines)
    return "ok", out.replace("\n", "\r\n") if crlf else out, f"{applied} edit(s)" + (f", {skipped} already there" if skipped else "")


def find_root(arg):
    cands = [Path(arg)] if arg else [Path.cwd(), Path(__file__).resolve().parent]
    for c in list(cands):
        cands += [d for d in c.iterdir() if d.is_dir()] if c.is_dir() else []
    for c in cands:
        if (c / "job").is_dir() and (c / "pdf-import").is_dir():
            return c
    sys.exit("Repo not found: run this from the folder that contains job/ and pdf-import/, or pass --root PATH")


def main():
    ap = argparse.ArgumentParser(description="Apply the Samhita changes")
    ap.add_argument("--root"); ap.add_argument("--only", default=""); ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--test", action="store_true", help="run the pdf-import offline tests afterwards")
    a = ap.parse_args()
    root = find_root(a.root)
    want = [n.strip() for n in a.only.split(",") if n.strip()]
    bad = [n for n in want if n not in ORDER]
    if bad:
        sys.exit(f"Unknown part(s): {', '.join(bad)}. Choose from: {', '.join(ORDER)}")
    names = [n for n in ORDER if not want or n in want]
    print(f"Repo: {root}\n")

    pending = {}                          # rel path -> new text: what the earlier parts will write (later parts build on it)
    failed = []
    for n in names:
        print(f"[{n}]")
        mine, ok = {}, True
        for rel, hunks in parse(PATCHES.get(n, "")).items():
            p = root / rel
            if rel in pending:
                raw = pending[rel]
            elif p.exists():
                raw = p.read_bytes().decode("utf-8")
            else:
                print(f"  ! {rel}: file not found"); ok = False; continue
            st, txt, msg = plan_file(raw, hunks)
            print(f"  {'+' if st == 'ok' else '=' if st == 'done' else '!'} {rel}: {msg}")
            if st == "ok":
                mine[rel] = txt
            elif st == "fail":
                ok = False
        for rel, content in NEWFILES.get(n, {}).items():
            p = root / rel
            if rel in pending:
                same = pending[rel] == content
            else:
                same = p.exists() and p.read_bytes().decode("utf-8").replace("\r\n", "\n") == content.replace("\r\n", "\n")
            print(f"  {'=' if same else '+'} {rel}: " + ("already there" if same else ("new file" if not p.exists() else "replaced (old copy is backed up)")))
            if not same:
                mine[rel] = content
        if ok:
            pending.update(mine)
        else:
            failed.append(n); print(f"  -> part '{n}' skipped: fix the lines marked '!' (nothing of it was changed)")
    if not pending:
        print("\nNothing to do." if not failed else "\nNothing could be applied."); sys.exit(1 if failed else 0)
    if a.dry_run:
        print(f"\nDry run: {len(pending)} file(s) would change. Run again without --dry-run to apply."); sys.exit(1 if failed else 0)

    bk = root / ".apply-backup" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    for rel, txt in pending.items():
        dst = root / rel
        if dst.exists():
            (bk / rel).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(dst, bk / rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        with open(dst, "w", encoding="utf-8", newline="") as f:
            f.write(txt)
    print(f"\nChanged {len(pending)} file(s)." + (f" Old versions are in {bk.relative_to(root)}/" if bk.exists() else ""))
    gi = root / ".gitignore"
    try:
        cur = gi.read_text(encoding="utf-8") if gi.exists() else ""
        if ".apply-backup" not in cur:
            with open(gi, "a", encoding="utf-8", newline="") as f:
                f.write(("" if cur.endswith("\n") or not cur else "\n") + ".apply-backup/\n")
            print("  .gitignore: added .apply-backup/")
    except OSError:
        pass
    ok = not failed
    for rel in pending:                                               # syntax check of every changed .py file
        if rel.endswith(".py"):
            try:
                py_compile.compile(str(root / rel), doraise=True); print(f"  syntax ok: {rel}")
            except py_compile.PyCompileError as e:
                ok = False; print(f"  SYNTAX ERROR in {rel}: {e}")
    if a.test:
        for tp in sorted((root / "pdf-import" / "tests").glob("test_*.py")):        # every offline test of the repo, yours too
            r = subprocess.run([sys.executable, str(tp)], cwd=root / "pdf-import", capture_output=True, text=True)
            print(f"  {'tests ok' if r.returncode == 0 else 'TEST FAILED'}: {tp.name}")
            if r.returncode:
                ok = False; print((r.stdout + r.stderr)[-1500:])
    if failed:
        print(f"\nParts that were NOT applied: {', '.join(failed)} (see the '!' lines above).")
    if ok:
        eng = sorted(r for r in pending if not r.startswith("review-app/"))
        app = sorted(r for r in pending if r.startswith("review-app/"))
        print("\nNEXT (the order matters, see the chat):")
        print("  1. test by hand:   cd pdf-import  and run each  python tests/test_<name>.py  (commentary, attach_order, ranges, merge ...)")
        print("                     review-app: npm run build   (it must finish without errors)")
        print("  2. review:         git diff")
        if eng:
            print("  3. PUSH 1 (importer + workflow + tests together):")
            print("       git add " + " ".join(eng))
            print('       git commit -m "pdf-import: page ranges per sthana, attach by order"')
            print("       git push        then Actions > PDF import > Run workflow with only status_only ticked: Offline tests must be green")
        if app:
            print("  4. PUSH 2 (review app; it sends the new workflow inputs, so push 1 must be on GitHub first):")
            print("       git add " + " ".join(app))
            print('       git commit -m "review-app: sthana / page range in Add book, by-order info in My imports"')
            print("       git push        then wait for the Cloudflare Pages deploy and reload the site (Ctrl+F5)")
    else:
        print("\nSomething failed: see above; old files are in the backup folder.")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
