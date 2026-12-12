#!/usr/bin/env python3
"""
apply_changes.py - applies the Samhita changes to your repo. Pure Python (no git / patch command needed; works on Windows).

  openrouter  OpenRouter as a 3rd AI provider (job/sanity_ai_daily.py, job/settings.env, 3 workflows)
  addbook     "No commentary" + more languages in the Add book form (review-app/src/AddBook.jsx)
  hindi       Hindi commentary read as verse text is moved to the commentary (pdf-import/pdf_import.py + test)
  ranges      one PDF, several sthanas: page ranges + sthana in links.txt / workflow; a new code is never mixed with an existing book
  merge       NEW files: pdf-import/merge_books.py (+ tests, merge-config.json, AH-SOURCES.md) and .github/workflows/merge-books.yml

Usage (run it from the repo root, the folder that contains job/ and pdf-import/):
  python apply_changes.py                 apply everything
  python apply_changes.py --dry-run       only show what would change
  python apply_changes.py --only merge    one part, or several: --only hindi,ranges
  python apply_changes.py --test          afterwards run the offline tests of pdf-import
  python apply_changes.py --root PATH     repo folder, if you are not inside it

Safe to run again: parts that are already applied are skipped. Each part is all-or-nothing: if one of its edits does not fit your
files (they were changed after this script was made) that part is skipped and reported, the other parts still go in. Old files are
copied to .apply-backup/<time>/ first. Parts are applied in the order above and see each other's edits.
"""
import argparse, base64, datetime, os, py_compile, shutil, subprocess, sys, zlib
from pathlib import Path

PATCHES = {}        # part -> unified diff of existing files
NEWFILES = {}       # part -> {path: full text} of files that are created (or replaced, with a backup)
ORDER = ["openrouter", "addbook", "hindi", "ranges", "merge"]


def _b64(s):
    return zlib.decompress(base64.b64decode(s)).decode("utf-8")


PATCHES['openrouter'] = r'''--- a/.github/workflows/daily.yml
+++ b/.github/workflows/daily.yml
@@ -29,6 +29,7 @@
       SANITY_TOKEN: ${{ secrets.SANITY_TOKEN }}
       GEMINI_API_KEYS: ${{ secrets.GEMINI_API_KEYS }}
       DEEPSEEK_API_KEYS: ${{ secrets.DEEPSEEK_API_KEYS }}
+      OPENROUTER_API_KEYS: ${{ secrets.OPENROUTER_API_KEYS }}
       N8N_WEBHOOK_URL: ${{ secrets.N8N_WEBHOOK_URL }}
       N8N_WEBHOOK_SECRET: ${{ secrets.N8N_WEBHOOK_SECRET }}
       EVOLUTION_APIKEY: ${{ secrets.EVOLUTION_APIKEY }}
--- a/.github/workflows/enrich.yml
+++ b/.github/workflows/enrich.yml
@@ -28,6 +28,7 @@
       SANITY_TOKEN: ${{ secrets.SANITY_TOKEN }}
       GEMINI_API_KEYS: ${{ secrets.GEMINI_API_KEYS }}
       DEEPSEEK_API_KEYS: ${{ secrets.DEEPSEEK_API_KEYS }}
+      OPENROUTER_API_KEYS: ${{ secrets.OPENROUTER_API_KEYS }}
       LINK_KOSHALAYA_TOKEN: ${{ secrets.LINK_KOSHALAYA_TOKEN }}
       LINK_DRAVYAGUNA_TOKEN: ${{ secrets.LINK_DRAVYAGUNA_TOKEN }}
       LINK_KALPA_TOKEN: ${{ secrets.LINK_KALPA_TOKEN }}
--- a/.github/workflows/translate.yml
+++ b/.github/workflows/translate.yml
@@ -28,6 +28,7 @@
       SANITY_TOKEN: ${{ secrets.SANITY_TOKEN }}
       GEMINI_API_KEYS: ${{ secrets.GEMINI_API_KEYS }}
       DEEPSEEK_API_KEYS: ${{ secrets.DEEPSEEK_API_KEYS }}
+      OPENROUTER_API_KEYS: ${{ secrets.OPENROUTER_API_KEYS }}
     steps:
       - uses: actions/checkout@v4
       - uses: actions/setup-python@v5
--- a/job/sanity_ai_daily.py
+++ b/job/sanity_ai_daily.py
@@ -3,7 +3,7 @@
 sanity_ai_daily.py - daily job for the Samhita Sanity dataset.
 
 For each chapter that still has verses/groups with an empty `sandhiviccheda`
-or `anvaya`, it asks Gemini (then DeepSeek as fallback) for sandhi-viccheda,
+or `anvaya`, it asks Gemini (then DeepSeek / OpenRouter as fallback) for sandhi-viccheda,
 anvaya and a translation, then writes the result into the LIVE (published)
 fields with reviewStatus = "unreviewed". It keeps going chapter after chapter
 until the daily quota of every key is used up (or --max-chapters is reached),
@@ -26,7 +26,8 @@
 
 ENV (see CONFIG below)
   SANITY_PROJECT_ID  SANITY_DATASET  SANITY_TOKEN (editor token)
-  GEMINI_API_KEYS=k1,k2   DEEPSEEK_API_KEYS=k1,k2   PROVIDERS=gemini,deepseek
+  GEMINI_API_KEYS=k1,k2   DEEPSEEK_API_KEYS=k1,k2   OPENROUTER_API_KEYS=k1   PROVIDERS=gemini,deepseek,openrouter
+  OPENROUTER_MODEL=vendor/model   OPENROUTER_FALLBACK_MODELS=a/b,c/d   OPENROUTER_RPM
   GEMINI_MODEL  DEEPSEEK_MODEL  GEMINI_RPM  GEMINI_RPD  DEEPSEEK_RPM
   BATCH_SIZE=8  TRANSLATION_LANGS=English,Hindi  CHAPTER_FILTER='samhitaCode=="CS"'
   STUDIO_URL  REVIEWERS=a@x.com,b@y.com  SMTP_HOST SMTP_PORT SMTP_USER SMTP_PASS MAIL_FROM
@@ -88,12 +89,17 @@
 TRANSLATION_AUTHOR = E("TRANSLATION_AUTHOR", "").strip()    # shown as "Translated by"; empty = no name at all
 LANGS = _split(E("TRANSLATION_LANGS", "English"))
 PROVIDERS = _split(E("PROVIDERS", "gemini,deepseek"))
-KEYS = {"gemini": _split(E("GEMINI_API_KEYS")), "deepseek": _split(E("DEEPSEEK_API_KEYS"))}
-MODELS = {"gemini": E("GEMINI_MODEL", "gemini-3.8-flash"), "deepseek": E("DEEPSEEK_MODEL", "deepseek-chat")}
+KEYS = {"gemini": _split(E("GEMINI_API_KEYS")), "deepseek": _split(E("DEEPSEEK_API_KEYS")),
+        "openrouter": _split(E("OPENROUTER_API_KEYS"))}
+MODELS = {"gemini": E("GEMINI_MODEL", "gemini-3.8-flash"), "deepseek": E("DEEPSEEK_MODEL", "deepseek-chat"),
+          "openrouter": (_split(E("OPENROUTER_MODEL")) or ["deepseek/deepseek-chat"])[0]}
 # Models tried in this order on the SAME key before moving to the next key (quota is per model).
 MODEL_CHAIN = {"gemini": [MODELS["gemini"]] + [m for m in _split(E("GEMINI_FALLBACK_MODELS")) if m != MODELS["gemini"]],
-               "deepseek": [MODELS["deepseek"]]}
-RPM = {"gemini": int(E("GEMINI_RPM", "5")), "deepseek": int(E("DEEPSEEK_RPM", "30"))}
+               "deepseek": [MODELS["deepseek"]],
+               # OpenRouter: OPENROUTER_MODEL is the first choice, OPENROUTER_FALLBACK_MODELS (comma separated) follow.
+               "openrouter": [MODELS["openrouter"]] + [m for m in _split(E("OPENROUTER_FALLBACK_MODELS")) if m != MODELS["openrouter"]]}
+RPM = {"gemini": int(E("GEMINI_RPM", "5")), "deepseek": int(E("DEEPSEEK_RPM", "30")),
+       "openrouter": int(E("OPENROUTER_RPM", "20"))}
 GEMINI_RPD = int(E("GEMINI_RPD", "0"))           # per key/project, from AI Studio > Rate limit
 CACHE = Path(E("CACHE_DIR", ".ai_cache"))
 
@@ -448,17 +454,37 @@
                          headers={"Authorization": f"Bearer {key}"}, json=body, timeout=240)
 
 
+def _post_openrouter(key, system, user, model=None):
+    """OpenRouter speaks the OpenAI chat format. The model id looks like 'vendor/model', e.g. deepseek/deepseek-chat."""
+    body = {
+        "model": model or MODELS["openrouter"],
+        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
+        "response_format": {"type": "json_object"},
+        "temperature": 0.2,
+    }
+    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
+               "HTTP-Referer": E("OPENROUTER_REFERER", "https://github.com/samhitalay-automation"),   # optional, only for OpenRouter's rankings
+               "X-Title": "samhitalay-automation"}
+    return requests.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=body,
+                         timeout=int(E("GEMINI_TIMEOUT", "240")))
+
+
+POSTERS = {"gemini": _post_gemini, "deepseek": _post_deepseek, "openrouter": _post_openrouter}
+
+
 def _extract(provider, j):
     if provider == "gemini":
         text = j["candidates"][0]["content"]["parts"][0]["text"]
     else:
+        if j.get("error") and not j.get("choices"):      # OpenRouter: HTTP 200 with an error body when the upstream model failed
+            raise ValueError("provider error: " + str(j["error"])[:120])
         text = j["choices"][0]["message"]["content"]
     return json.loads(re.sub(r"^```(?:json)?|```$", "", text.strip()).strip())
 
 
 def request_json(provider, key, user, model=None, system=None):
     model = model or MODELS[provider]
-    post = _post_gemini if provider == "gemini" else _post_deepseek
+    post = POSTERS[provider]
     who = f"{klabel(provider, key)} / {model}"
     timeouts = hits5xx = 0
     for attempt in range(3):
@@ -484,7 +510,7 @@
             raise ModelNotFound(f"not found/retired. {brief[:160]}")
         if r.status_code in (401, 402, 403):
             raise KeyDead(f"HTTP {r.status_code}: {r.text[:150]}")
-        if r.status_code == 429 and ("perday" in low or "per day" in low):
+        if r.status_code == 429 and ("perday" in low or "per day" in low or "per-day" in low):   # "per-day": OpenRouter free models
             raise ModelDead(f"daily quota used: {brief[:240]}")
         if r.status_code in (500, 502, 503, 504):               # Google-side overload: do not hammer it
             hits5xx += 1
--- a/job/settings.env
+++ b/job/settings.env
@@ -48,9 +48,18 @@
 TRANSLATE_MAX_CHAPTERS_PER_RUN=0
 
 # --- Providers (DeepSeek needs the DEEPSEEK_API_KEYS secret; harmless if you have none) ------
-PROVIDERS=gemini,deepseek
+# Order = order tried. Add openrouter (key in the GitHub secret OPENROUTER_API_KEYS) to use any model from https://openrouter.ai/models
+PROVIDERS=gemini,deepseek,openrouter
 DEEPSEEK_MODEL=deepseek-chat
 
+# --- OpenRouter: ONE key, hundreds of models ------------------------------------------------
+# Model id = exactly as shown on the model's page at openrouter.ai/models (vendor/model). Add ":free" for the free version of a model.
+# First model is tried first on each key; the fallbacks (comma separated) follow when it is out of quota / unavailable.
+# Use a model that supports JSON output (the page's "Supported parameters" shows response_format / structured_outputs).
+OPENROUTER_MODEL=deepseek/deepseek-chat
+OPENROUTER_FALLBACK_MODELS=
+OPENROUTER_RPM=20
+
 # --- Sanity ---------------------------------------------------------------------------------
 SANITY_DATASET=production
 
'''

PATCHES['addbook'] = r'''--- a/review-app/src/AddBook.jsx
+++ b/review-app/src/AddBook.jsx
@@ -4,7 +4,10 @@
 // "Add book" tab: paste a link or upload a PDF. The site starts the "PDF import" workflow on GitHub;
 // the OCR then runs there (it can take hours for a big book and continues every 6 hours until every page is read).
 const BOOKS = CATALOG.groups.flatMap((g) => g.books.map((b) => ({code: b.code, en: b.en, group: g.title})))
-const LANGS = ['Hindi', 'Sanskrit', 'English', 'Marathi', 'Gujarati', 'Telugu', 'Kannada', 'Bengali', 'Tamil', 'Malayalam']
+const NO_COMM = 'No commentary'      // the importer treats this exact text as "book has no tika / translation"
+const OTHER = 'Other…'
+const LANGS = [NO_COMM, 'Hindi', 'Sanskrit', 'English', 'Marathi', 'Gujarati', 'Telugu', 'Kannada', 'Bengali', 'Tamil', 'Malayalam',
+  'Odia', 'Punjabi', 'Assamese', 'Nepali', 'Urdu', 'Konkani', 'Sindhi', 'Maithili', 'Tibetan', 'Sinhala', 'Arabic', 'Persian', 'German', 'French', OTHER]
 const MAX_MB = 95
 
 function upload(path, file, onProgress) {
@@ -26,7 +29,7 @@
 
 export default function AddBook({api, post}) {
   const [mode, setMode] = useState('link')
-  const [f, setF] = useState({name: '', language: 'Hindi', url: ''})
+  const [f, setF] = useState({name: '', language: 'Hindi', other: '', url: ''})
   const [file, setFile] = useState(null)
   const [busy, setBusy] = useState(false)
   const [pct, setPct] = useState(0)
@@ -37,23 +40,24 @@
   const loadRuns = () => api('/api/import/runs').then((r) => { setRuns(r.runs || []); setRunErr('') }).catch((e) => setRunErr(e.message))
   useEffect(() => { loadRuns() }, [])
 
+  const lang = f.language === OTHER ? f.other.trim() : f.language     // what is sent to the importer
   const known = BOOKS.find((b) => b.en.toLowerCase() === f.name.trim().toLowerCase())
   const code = known?.code || ''
-  const ready = f.name.trim() && (mode === 'link' ? /^https?:\/\//i.test(f.url.trim()) : file)
+  const ready = f.name.trim() && lang && (mode === 'link' ? /^https?:\/\//i.test(f.url.trim()) : file)
 
   const submit = async (e) => {
     e.preventDefault()
     setBusy(true); setMsg(null); setPct(0)
     try {
       if (mode === 'link') {
-        await post('/api/import', {url: f.url.trim(), name: f.name.trim(), language: f.language, code})
+        await post('/api/import', {url: f.url.trim(), name: f.name.trim(), language: lang, code})
       } else {
         if (file.size > MAX_MB * 1048576) throw new Error(`This file is ${(file.size / 1048576).toFixed(0)} MB (limit ${MAX_MB} MB). Put it on Internet Archive or Google Drive and use the link instead.`)
-        const q = new URLSearchParams({name: f.name.trim(), language: f.language, code, filename: file.name})
+        const q = new URLSearchParams({name: f.name.trim(), language: lang, code, filename: file.name})
         await upload('/api/import?' + q, file, setPct)
       }
       setMsg({ok: true, text: `Started: ${f.name.trim()}. The first pages appear in a few minutes; the chapters show in the "PDF review" tab when every page is read.`})
-      setF({name: '', language: f.language, url: ''}); setFile(null)
+      setF({name: '', language: f.language, other: f.other, url: ''}); setFile(null)
       setTimeout(loadRuns, 4000)
     } catch (x) { setMsg({ok: false, text: x.message}) }
     setBusy(false)
@@ -76,6 +80,10 @@
         <label>Language of the commentary in this book
           <select value={f.language} onChange={(e) => setF({...f, language: e.target.value})}>{LANGS.map((l) => <option key={l}>{l}</option>)}</select>
         </label>
+        {f.language === OTHER && <label>Type the language
+          <input value={f.other} onChange={(e) => setF({...f, other: e.target.value})} placeholder="e.g. Odia" />
+        </label>}
+        {f.language === NO_COMM && <small className="muted">Everything printed in the book is saved as the original text; no commentary is looked for, so no "missing-tika" flags.</small>}
         {mode === 'link'
           ? <label>Link (Internet Archive page, public Google Drive file, or a direct .pdf link)
               <input value={f.url} onChange={(e) => setF({...f, url: e.target.value})} placeholder="https://archive.org/details/..." />
'''

PATCHES['hindi'] = r'''--- a/pdf-import/pdf_import.py
+++ b/pdf-import/pdf_import.py
@@ -156,6 +156,7 @@
 - Verse numbers: a mula or tika block ends with "॥ N ॥" (Devanagari digits). Remove that final "॥ N ॥" from "text" \
 and put N as an integer in "number". If a block does not end with a number (it continues on the next page), "number" is null.
 - A new mula block starts wherever large type starts again after small type. Never merge mula and tika.
+- The kind comes from what the text IS, not only from where it sits: Sanskrit verses are mula; text in the commentary language (Hindi, Marathi, English ...) is ALWAYS tika, even when it is the first block of a column or page because the tika of the verse before has run over a column or page break, and even when it begins with "अर्थ-". A tika block that continues across a column or page break stays tika, with "startsMidBlock": true when it opens the page.
 - Footnote marks: a small raised number (१ २ ३ or ¹ ² ³) inside mula or tika text points to a footnote at the bottom of the page. \
 Write it as [[N]] (N in Western digits) directly after the word it follows, for example "बद्धः[[1]]". Never leave it as a plain digit. \
 Use [[N]] for footnote marks only.
@@ -172,6 +173,29 @@
     return lang in ("no commentary", "none", "no tika", "nil", "-")
 
 
+# Hindi / Marathi function words. Sanskrit root text never has them, so a block that is full of them is commentary even when the
+# page layout made the reader call it "mula" (e.g. the small-type Hindi that continues at the top of the next column).
+_HI_WORDS = set("है हैं के की का को से में और हुआ हुई हुए करता करती करते करने वाला वाले वाली जो यह इस उस था थी थे हो पर ही भी तो कि तथा द्वारा लिए अर्थात् होता होती होते देता देती देते जाता जाती जाते सकता सकती चाहिए".split())
+_MR_WORDS = set("आहे आणि आणी म्हणजे च्या मध्ये केले करतो करते होतो होते त्याचे त्याला ज्या ची चा चे ला ना".split())
+_ARTH_START = re.compile(r"^\s*(?:भावार्थ|अर्थ|अनुवाद|हिन्दी\s*अनुवाद|भाषा)\s*[-–—:]")
+
+
+def looks_like_commentary(text: str, book: dict | None = None) -> bool:
+    """True when `text` (read as "mula") is really Hindi/Marathi commentary. Only for books whose commentary language is Hindi or Marathi."""
+    lang = str((book if book is not None else BOOK).get("translationLanguage") or "").strip().lower()
+    words = _MR_WORDS if lang == "marathi" else _HI_WORDS if lang == "hindi" else None
+    if words is None:
+        return False
+    toks = [t.strip("।॥,;:.()[]-–—'\"") for t in (text or "").split()]
+    toks = [t for t in toks if t]
+    if len(toks) < 4:
+        return False
+    hits = sum(t in words for t in toks)
+    if _ARTH_START.match(text) and hits >= 2:
+        return True
+    return hits >= 3 and hits / len(toks) >= 0.15
+
+
 NO_TIKA_NOTE = ("IMPORTANT: this book has NO commentary and NO translation. Never use the kind \"tika\". Everything that is root text "
                 "(verses, formulas, recipes, prose instructions) is \"mula\", even when it is printed in small type or is prose "
                 "without a closing number. The name of a formula or section stays a \"section_heading\".")
@@ -819,6 +843,9 @@
             kind, text, num = b["kind"], b["text"], b.get("number")
             if kind == "tika" and nocomm:
                 kind = "mula"                                  # a book without commentary has no tika
+            if kind == "mula" and not nocomm and looks_like_commentary(text):
+                kind = "tika"                                  # Hindi/Marathi text the page layout made look like a verse
+                issues.append(f"p{pno}: a block read as verse text is commentary (Hindi words), moved to tika: {text[:50]}...")
             if kind == "footnote":
                 continue                                 # collected above
             if kind == "reference":
--- a/pdf-import/tests/test_assemble.py
+++ b/pdf-import/tests/test_assemble.py
@@ -270,3 +270,18 @@
     rep = (d / "report.txt").read_text(encoding="utf-8")
     assert "footnotes not attached: 1 on 1 page(s)" in rep and "p1: footnote(s) 1" in rep, rep
 print("lost-footnote report ok")
+
+# Hindi commentary labelled "mula" by the page layout (top of a column) must land in tika, not become a verse
+m.load_book("rasendrachintamani"); m.BOOK["translationLanguage"] = "Hindi"
+assert m.looks_like_commentary("अर्थ-जो मूर्च्छित हुआ पारद मनुष्यों के समस्त रोगों को दूर करता है") and not m.looks_like_commentary("नमः शिवाय । शान्ताय सर्वसिद्धिप्रदाय च ॥")
+assert not m.looks_like_commentary("मूर्च्छितो हरते रोगान् बद्धः खेचरतां व्रजेत् ।") and not m.looks_like_commentary("तृतीयः श्लोकः")
+pg = [{"_page": 1, "blocks": [
+    {"kind": "chapter_title", "text": "प्रथमोऽध्यायः", "number": 1},
+    {"kind": "mula", "text": "मूर्च्छितो हरते रोगान् बद्धः खेचरतां व्रजेत् ॥", "number": 3},
+    {"kind": "mula", "text": "अर्थ-जो मूर्च्छित हुआ पारद मनुष्यों के समस्त रोगों को दूर करता है और बँधा हुआ आकाश में उड़ना देता है", "number": 3}]}]
+with tempfile.TemporaryDirectory() as d:
+    d = Path(d); (d / "pages").mkdir(); (d / "pages" / "p0001.json").write_text(json.dumps(pg[0], ensure_ascii=False))
+    ch = m.assemble(d / "pages", d / "chapters", d / "report.txt", quiet=True)
+    v = ch[0]["verses"]
+    assert len(v) == 1 and v[0]["tika"].startswith("अर्थ-जो मूर्च्छित") and "missing-tika" not in v[0]["flags"], v
+print("hindi-in-mula test ok")
'''

PATCHES['ranges'] = r'''--- a/pdf-import/pdf_import.py
+++ b/pdf-import/pdf_import.py
@@ -86,13 +86,16 @@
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
@@ -1269,14 +1272,22 @@
 # a book is just "Name | link" in links.txt, or the url + name boxes of the workflow.
 # --------------------------------------------------------------------------------------------
 
+def _int_or_none(v) -> int | None:
+    v = str(v or "").strip()
+    return int(v) if v.isdigit() else None
+
+
 def slugify(s: str) -> str:
     return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "book"
 
 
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
     code = (cat["code"] if cat else (code.strip().upper() or "".join(words).upper()))
@@ -1285,8 +1296,16 @@
             "docId": "chapter-" + code + "-{ch:02d}", "shlokaId": initials + ".{ch}.{v}",
             "citation": initials + " {ch}.{v}", "chapterTitle": "Adhyaya {ch}", "writeHeadings": False,
             "inCatalog": bool(cat)}
-    if cat and not cat.get("flat"):
+    if sthana:                    # explicit sthana: ids carry it, so adhyaya 1 of two sthanas never overwrite each other
+        sthana = int(sthana); ini = book["samhitaCode"] if code else initials
+        book.update(sthana=sthana, docId=f"chapter-{book['samhitaCode']}-S{sthana}-" + "{ch:02d}",
+                    shlokaId=f"{ini}.{sthana}." + "{ch}.{v}", citation=f"{ini} {sthana}." + "{ch}.{v}")
+    elif cat and not cat.get("flat"):
         book["sthana"] = 1        # the Studio lists this book by sthana; imported chapters go to the first one
+    if first_page:
+        book["firstPage"] = int(first_page)
+    if last_page:
+        book["lastPage"] = int(last_page)
     return book
 
 
@@ -1296,13 +1315,15 @@
     return d
 
 
-def add_book(name: str, url: str, language: str = "Hindi", code: str = "") -> str:
+def add_book(name: str, url: str, language: str = "Hindi", code: str = "", sthana: int | None = None,
+             first_page: int | None = None, last_page: int | None = None) -> str:
     slug = slugify(name)
     f = _generated_dir() / f"{slug}.json"
-    book = make_book(name, url, language, code)
+    book = make_book(name, url, language, code, sthana, first_page, last_page)
     f.write_text(json.dumps(book, ensure_ascii=False, indent=2), encoding="utf-8")
     where = f"Studio code {book['samhitaCode']}" + ("" if book["inCatalog"] else " (NOT in structure.ts: it will show under 'Unlisted books')")
-    print(f"added book '{name}' ({slug}) <- {url}; {where}")
+    rng = f"; pages {book.get('firstPage', 1)}-{book.get('lastPage', 'end')}" if (first_page or last_page) else ""
+    print(f"added book '{name}' ({slug}) <- {url}; {where}" + (f"; sthana {book['sthana']}" if sthana else "") + rng)
     return slug
 
 
@@ -1316,13 +1337,23 @@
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
+        for x in rest:                                   # after the link: a Studio code and/or  lang=Sanskrit  pages=147-300  sthana=2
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
+            add_book(name, url, extra.get("lang") or extra.get("language") or "Hindi", code, _int_or_none(extra.get("sthana")), first, last)
 
 
 def resolve_url(url: str) -> str:
@@ -1565,7 +1596,7 @@
         print(f"[{name}] {pdf}")
         if not BOOK.get("inCatalog", True):
             print(f"[{name}] note: {BOOK['samhitaCode']} is not in structure.ts; add it there so the Studio and site list it")
-        split_pdf(pdf, pages_dir)
+        split_pdf(pdf, pages_dir, int(BOOK.get("firstPage") or 1), int(BOOK["lastPage"]) if BOOK.get("lastPage") else None)
         pull_manual_pages(pages_dir)
         force_map = bool(BOOK.get("mapManually")) or os.environ.get("MAP_CODE", "").strip() == BOOK["samhitaCode"] \
             or os.environ.get("PDF_MAP_PAGES", "").lower() == "all"
@@ -1652,6 +1683,9 @@
     ap.add_argument("--name", default="", help="add: book name, e.g. \"Rasendra Chintamani\"")
     ap.add_argument("--language", default="Hindi", help="add: language of the commentary")
     ap.add_argument("--code", default="", help="add / export: the Studio code of the book (e.g. RASENDRACINTAMANI)")
+    ap.add_argument("--sthana", type=_int_or_none, default=None, help="add: sthana number (1..6) when the PDF holds one sthana of a larger book")
+    ap.add_argument("--first-page", type=_int_or_none, default=None, help="add: first PDF page of this book (a range inside a bigger PDF)")
+    ap.add_argument("--last-page", type=_int_or_none, default=None, help="add: last PDF page of this book")
     ap.add_argument("--formats", default="json,md,epub", help="export: json, md, epub")
     ap.add_argument("--a", default="", help="compare: first edition, sanity:CODE or dir:PATH or a book name")
     ap.add_argument("--b", default="", help="compare: second edition")
@@ -1671,7 +1705,7 @@
     if a.step == "add":
         if not (a.url and a.name):
             sys.exit("add needs --url and --name")
-        add_book(a.name, a.url, a.language, a.code); return
+        add_book(a.name, a.url, a.language, a.code, a.sthana, a.first_page, a.last_page); return
     if a.step == "export":
         import export_tools
         if not a.code:
--- a/.github/workflows/pdf-import.yml
+++ b/.github/workflows/pdf-import.yml
@@ -32,6 +32,15 @@
       code:
         description: "Book code from your Studio list (optional; empty = found by name)"
         default: ""
+      sthana:
+        description: "Only when the PDF holds ONE sthana of a bigger book: its number (1=Sutra 2=Sharira 3=Nidana 4=Chikitsa 5=Kalpa 6=Uttara). Optional"
+        default: ""
+      first_page:
+        description: "Only a part of the PDF: first page (the number the archive.org viewer shows as N/total). Optional"
+        default: ""
+      last_page:
+        description: "Only a part of the PDF: last page. Optional"
+        default: ""
       books:
         description: "Only these books (comma separated names from pdf-import/books/). Empty = all"
         default: ""
@@ -82,7 +91,7 @@
       - run: pip install -r requirements.txt
 
       - name: Offline tests
-        run: python tests/test_assemble.py && python tests/test_auto.py
+        run: python tests/test_assemble.py && python tests/test_auto.py && python tests/test_ranges.py
 
       - uses: actions/cache/restore@v4
         with:
@@ -97,7 +106,10 @@
           BOOK_NAME: ${{ inputs.name }}
           BOOK_LANG: ${{ inputs.language }}
           BOOK_CODE: ${{ inputs.code }}
-        run: python pdf_import.py add --name "$BOOK_NAME" --url "$BOOK_URL" --language "$BOOK_LANG" --code "$BOOK_CODE"
+          BOOK_STHANA: ${{ inputs.sthana }}
+          BOOK_FIRST: ${{ inputs.first_page }}
+          BOOK_LAST: ${{ inputs.last_page }}
+        run: python pdf_import.py add --name "$BOOK_NAME" --url "$BOOK_URL" --language "$BOOK_LANG" --code "$BOOK_CODE" --sthana "$BOOK_STHANA" --first-page "$BOOK_FIRST" --last-page "$BOOK_LAST"
 
       - name: Status before
         run: python pdf_import.py status
--- a/pdf-import/links.txt
+++ b/pdf-import/links.txt
@@ -3,3 +3,9 @@
 # or any direct link to a PDF. Lines starting with # are ignored. Commit this file and the workflow starts.
 #
 # Rasendra Chintamani | https://archive.org/details/PUT-THE-ARCHIVE-ID-HERE
+#
+# Optional extras after the link, separated by | :  a Studio code, lang=Sanskrit, sthana=4, pages=147-420
+# (pages = only that part of the PDF; page numbers as the archive.org viewer shows them, "N/total").
+# One volume with several sthanas = one line per sthana, same code, different sthana= and pages=:
+#
+# Ashtang Hridayam Sutrasthana | https://archive.org/download/.../book.pdf | AHS | lang=Sanskrit | sthana=1 | pages=20-300
'''

NEWFILES.setdefault('merge', {})['pdf-import/merge_books.py'] = r'''#!/usr/bin/env python3
"""
merge_books.py - put the commentary of several imported books under the verses of ONE master book.

The master's verses (mula) are NEVER written. Each source book (imported separately, e.g. a Hindi translation, a Sanskrit teeka)
is matched to the master verse by verse, and its commentary is ADDED to the master verse as one more entry:
    role "translation"  ->  verses[].translations[]   (language + author + text)
    role "teeka"        ->  verses[].teekas[]         (name + author + text)
Every added entry has a key starting with  mrg-<source code>-  so it can be found again and removed (undo).

  python merge_books.py plan    --config merge-config.json     dry run: writes merge-plan.csv + merge-plan.json, changes nothing
  python merge_books.py apply   --config merge-config.json [--approve merge-approvals.csv]
  python merge_books.py undo    --config merge-config.json     removes everything this tool added for the sources in the config
  python merge_books.py compare --master AHS --other AHS_1890  differences between two editions' verses (writes nothing to Sanity)

How verses are matched: inside one chapter the printed verses are lined up IN ORDER (best total similarity of the Sanskrit text,
spelling differences such as अं / न्, danda, numbers and punctuation ignored); equal verse numbers add a bonus.
  auto       similar enough (config minAuto, default 0.75)  -> written by `apply`
  order      a poor score, but the verse sits between two sure pairs in the same order (an OCR slip) -> written by `apply`
  weak       a plausible pair (0.45 - 0.75)                 -> written only when approved in the approvals CSV (decision = yes)
  unmatched  no master verse found                          -> written only when the approvals CSV gives target = the master verse number

merge-config.json:
  {"master": "AHS", "minAuto": 0.75, "minWeak": 0.45,
   "sources": [{"code": "AHS_HINDI", "role": "translation", "language": "Hindi", "label": "Hindi Book Astanga Hrdayam",
                "author": "", "splitVaktavya": true, "sthanaMap": {"null": 1}}]}
  sthanaMap: the source book's sthana -> the master's sthana ("null" = the source has no sthana, "*" = any). Default: same number.
  splitVaktavya: text after the word "वक्तव्य—" becomes its own teeka entry ("<label> - वक्तव्य"), the rest stays the translation.

Needs SANITY_PROJECT_ID, SANITY_TOKEN (SANITY_DATASET defaults to production).
"""
import argparse, csv, difflib, hashlib, json, os, re, sys, unicodedata
from pathlib import Path

# --------------------------------------------------------------------------------------------
# text helpers
# --------------------------------------------------------------------------------------------
_NASAL = re.compile("[\u0919\u091e\u0923\u0928\u092e]\u094d(?=[\u0915-\u0939])")      # ङ ञ ण न म + virama before a consonant


def skeleton(s: str) -> str:
    """Devanagari letters only, spelling variants folded together: the thing two editions of one verse have in common."""
    s = unicodedata.normalize("NFC", s or "")
    s = s.replace("\u0901", "\u0902")                      # chandrabindu -> anusvara
    s = _NASAL.sub("\u0902", s)                            # सम्बन्ध = संबंध
    s = re.sub("[^\u0900-\u097f]", "", s)                  # drops Latin, spaces, punctuation, zero-width marks
    return re.sub("[\u0964-\u096f\u093c\u093d]", "", s)    # danda, digits, nukta, avagraha


def sim(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    if sm.real_quick_ratio() < 0.3 or sm.quick_ratio() < 0.3:      # cannot reach the lowest accepted score: skip the slow exact ratio
        return 0.0
    return sm.ratio()


_VAK = re.compile(r"(?:^|\s)\u0935\u0915\u094d\u0924\u0935\u094d\u092f\s*[\u2014\u2013:\-]")      # वक्तव्य—


def split_vaktavya(text: str) -> tuple[str, str]:
    """(translation, vaktavya): the explanation printed after the word वक्तव्य is separated from the translation."""
    m = _VAK.search(text or "")
    if not m:
        return (text or "").strip(), ""
    return text[:m.start()].strip(), text[m.end():].strip()


def slug(code: str) -> str:
    return re.sub(r"[^a-z0-9]", "", code.lower())


def mkkey(source: str, src_key: str, kind: str) -> str:
    return f"mrg-{slug(source)}-{hashlib.sha1(f'{source}|{src_key}'.encode()).hexdigest()[:10]}-{kind}"


def source_commentary(v: dict) -> str:
    """The book's own printed commentary of a source verse (the importer stores it as translations[0] / pdfMeta.tikaKey)."""
    tk = (v.get("pdfMeta") or {}).get("tikaKey")
    trs = v.get("translations") or []
    t = next((x for x in trs if tk and x.get("_key") == tk), None) or (trs[0] if trs else None)
    return ((t or {}).get("text") or (v.get("pdfMeta") or {}).get("ocrTika") or "").strip()


def map_sthana(s, table: dict):
    k = "null" if s is None else str(s)
    if k in table:
        return table[k]
    return table.get("*", s)


# --------------------------------------------------------------------------------------------
# alignment of two verse lists inside one chapter
# --------------------------------------------------------------------------------------------

def _promote(pairs: list, n: int, k: int) -> list:
    """A weak pair (or a run of up to 3) that sits on the SAME diagonal between two sure pairs - verse i+1 follows verse i in both
    books - is almost certainly right: its poor score is an OCR slip. It becomes status "order" and is written like an auto pair."""
    out = [list(p) for p in pairs]
    idx = 0
    while idx < len(out):
        end = idx
        while end + 1 < len(out) and out[end + 1][0] == out[end][0] + 1 and out[end + 1][1] == out[end][1] + 1:
            end += 1
        a = idx
        while a <= end:
            if out[a][3] != "weak":
                a += 1; continue
            b = a
            while b + 1 <= end and out[b + 1][3] == "weak":
                b += 1
            before = (a > idx and out[a - 1][3] == "auto") or (a == idx and out[a][0] == 0 and out[a][1] == 0)      # chapter start counts as sure
            after = (b < end and out[b + 1][3] == "auto") or (b == end and out[b][0] == n - 1 and out[b][1] == k - 1)
            if b - a + 1 <= 3 and before and after:
                for x in range(a, b + 1):
                    out[x][3] = "order"
            a = b + 1
        idx = end + 1
    return [tuple(p) for p in out]


def align(master: list[dict], source: list[dict], min_weak: float, min_auto: float):
    """-> (pairs [(i, j, similarity, status)], unmatched source indexes). Monotone matching with the best total score."""
    ms = [skeleton(v.get("mula")) for v in master]
    ss = [skeleton(v.get("mula")) for v in source]
    n, k = len(master), len(source)
    cache: dict = {}

    def score(i, j):
        if (i, j) not in cache:
            s = sim(ms[i], ss[j])
            same_no = master[i].get("verseNumber") is not None and master[i].get("verseNumber") == source[j].get("verseNumber")
            ok = s >= min_weak or (same_no and s >= 0.3)
            cache[(i, j)] = (s + (0.15 if same_no else 0.0), s, same_no) if ok else None
        return cache[(i, j)]

    band = max(40, abs(n - k) + 25)
    dp = [[0.0] * (k + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        centre = i * k / max(n, 1)
        for j in range(1, k + 1):
            best = max(dp[i - 1][j], dp[i][j - 1])
            if abs(j - centre) <= band:
                sc = score(i - 1, j - 1)
                if sc:
                    best = max(best, dp[i - 1][j - 1] + sc[0])
            dp[i][j] = best
    pairs, i, j = [], n, k
    while i > 0 and j > 0:
        sc = score(i - 1, j - 1) if abs(j - 1 - i * k / max(n, 1)) <= band else None
        if sc and abs(dp[i][j] - (dp[i - 1][j - 1] + sc[0])) < 1e-9:
            _, s, same_no = sc
            pairs.append((i - 1, j - 1, s, "auto" if (s >= min_auto or (same_no and s >= 0.6)) else "weak"))
            i -= 1; j -= 1
        elif dp[i][j] == dp[i - 1][j]:
            i -= 1
        else:
            j -= 1
    pairs.reverse()
    pairs = _promote(pairs, n, k)
    matched = {p[1] for p in pairs}
    return pairs, [j for j in range(k) if j not in matched]


# --------------------------------------------------------------------------------------------
# Sanity
# --------------------------------------------------------------------------------------------
CH_QUERY = """*[_type=="chapter" && samhitaCode==$code]{_id, _rev, samhitaCode, sthana, chapter, chapterName,
  "verses": verses[]{_key, verseNumber, mula, pdfMeta{tikaKey, ocrTika},
     "translations": translations[]{_key, language, author, text}, "teekas": teekas[]{_key, name, author, text}}}"""


class SanityStore:
    API = "v2024-01-01"

    def __init__(self):
        import requests
        pid, tok = os.environ.get("SANITY_PROJECT_ID"), os.environ.get("SANITY_TOKEN")
        if not (pid and tok):
            sys.exit("Set SANITY_PROJECT_ID and SANITY_TOKEN (SANITY_DATASET defaults to production)")
        self.ds = os.environ.get("SANITY_DATASET", "production")
        self.pid, self.r = pid, requests.Session()
        self.r.headers["Authorization"] = f"Bearer {tok}"

    def chapters(self, code: str) -> list[dict]:
        res = self.r.get(f"https://{self.pid}.api.sanity.io/{self.API}/data/query/{self.ds}",
                         params={"query": CH_QUERY, "$code": json.dumps(code)}, timeout=120)
        res.raise_for_status()
        best: dict = {}
        for d in res.json().get("result") or []:               # a draft is the working copy: it wins over the published one
            base = d["_id"].removeprefix("drafts.")
            if base not in best or d["_id"].startswith("drafts."):
                best[base] = d
        return list(best.values())

    def mutate(self, muts: list) -> None:
        res = self.r.post(f"https://{self.pid}.api.sanity.io/{self.API}/data/mutate/{self.ds}", json={"mutations": muts}, timeout=180)
        if res.status_code >= 400:
            raise RuntimeError(f"{res.status_code}: {res.text[:500]}")


# --------------------------------------------------------------------------------------------
# plan
# --------------------------------------------------------------------------------------------

def _by_chapter(docs: list[dict]) -> dict:
    return {(d.get("sthana"), d.get("chapter")): d for d in docs}


def make_plan(store, cfg: dict, master_docs: list[dict] | None = None) -> list[dict]:
    min_weak, min_auto = float(cfg.get("minWeak", 0.45)), float(cfg.get("minAuto", 0.75))
    master = _by_chapter(master_docs if master_docs is not None else store.chapters(cfg["master"]))
    if not master:
        sys.exit(f"The master book {cfg['master']} has no chapters in Sanity")
    rows: list[dict] = []
    for src in cfg["sources"]:
        smap = src.get("sthanaMap") or {}
        docs = store.chapters(src["code"])
        if not docs:
            print(f"[{src['code']}] no chapters found in Sanity (import it first)")
        for d in sorted(docs, key=lambda x: (x.get("sthana") or 0, x.get("chapter") or 0)):
            msth = map_sthana(d.get("sthana"), smap)
            md = master.get((msth, d.get("chapter")))
            base = {"source": src["code"], "sthana": msth, "chapter": d.get("chapter")}
            svs = [v for v in (d.get("verses") or [])]
            if not md:
                rows.append({**base, "id": f"{src['code']}|{msth}|{d.get('chapter')}|*", "status": "no-chapter", "similarity": 0,
                             "note": f"master has no chapter {d.get('chapter')} in sthana {msth} (source sthana {d.get('sthana')}; check sthanaMap)"})
                continue
            mvs = md.get("verses") or []
            pairs, unmatched = align(mvs, svs, min_weak, min_auto)
            for i, j, s, status in pairs:
                rows.append({**base, "id": f"{src['code']}|{msth}|{d.get('chapter')}|{svs[j]['_key']}", "status": status,
                             "similarity": round(s, 3), "master_doc": md["_id"], "master_rev": md.get("_rev"),
                             "master_key": mvs[i]["_key"], "master_verse": mvs[i].get("verseNumber"), "source_verse": svs[j].get("verseNumber"),
                             "master_text": (mvs[i].get("mula") or "")[:90], "source_text": (svs[j].get("mula") or "")[:90],
                             "commentary": source_commentary(svs[j]), "src_key": svs[j]["_key"]})
            for j in unmatched:
                best = max(range(len(mvs)), key=lambda i: sim(skeleton(mvs[i].get("mula")), skeleton(svs[j].get("mula"))), default=None)
                rows.append({**base, "id": f"{src['code']}|{msth}|{d.get('chapter')}|{svs[j]['_key']}", "status": "unmatched",
                             "similarity": round(sim(skeleton(mvs[best].get("mula")), skeleton(svs[j].get("mula"))), 3) if best is not None else 0,
                             "master_doc": md["_id"], "master_rev": md.get("_rev"),
                             "master_key": "", "master_verse": mvs[best].get("verseNumber") if best is not None else None,
                             "source_verse": svs[j].get("verseNumber"), "master_text": (mvs[best].get("mula") or "")[:90] if best is not None else "",
                             "source_text": (svs[j].get("mula") or "")[:90], "commentary": source_commentary(svs[j]), "src_key": svs[j]["_key"],
                             "note": "nearest master verse shown; give target = its number in the approvals file to attach it"})
    return rows


COLS = ["id", "status", "source", "sthana", "chapter", "master_verse", "source_verse", "similarity", "decision", "target",
        "master_text", "source_text", "commentary_start", "note"]


def write_plan(rows: list[dict], out: Path) -> None:
    out.with_suffix(".json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(out.with_suffix(".csv"), "w", encoding="utf-8-sig", newline="") as f:     # utf-8-sig: Excel shows Devanagari correctly
        w = csv.DictWriter(f, COLS, extrasaction="ignore"); w.writeheader()
        for r in rows:
            w.writerow({**r, "decision": "", "target": "", "commentary_start": (r.get("commentary") or "")[:70]})


def summary(rows: list[dict]) -> str:
    out = []
    for code in dict.fromkeys(r["source"] for r in rows):
        c = {}
        for r in rows:
            if r["source"] == code:
                c[r["status"]] = c.get(r["status"], 0) + 1
        out.append(f"  {code}: " + ", ".join(f"{v} {k}" for k, v in sorted(c.items())))
    return "\n".join(out)


def read_approvals(path: str | None) -> dict:
    if not path or not Path(path).is_file():
        return {}
    res = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if r.get("id"):
                res[r["id"].strip()] = {"decision": (r.get("decision") or "").strip().lower(), "target": (r.get("target") or "").strip()}
    return res


# --------------------------------------------------------------------------------------------
# apply / undo
# --------------------------------------------------------------------------------------------

def build_items(src_cfg: dict, row: dict) -> tuple[list[dict], list[dict]]:
    """-> (translations to add, teekas to add) for one planned pair"""
    text = (row.get("commentary") or "").strip()
    if not text:
        return [], []
    role, label = src_cfg.get("role", "translation"), src_cfg.get("label") or src_cfg["code"]
    author = src_cfg.get("author") or ""
    name_author = f"{label} - {author}" if (author and role == "translation") else label
    tr, tk = [], []
    vak = ""
    if src_cfg.get("splitVaktavya"):
        text, vak = split_vaktavya(text)
    if text:
        if role == "teeka":
            tk.append({"_key": mkkey(src_cfg["code"], row["src_key"], "tk"), "_type": "teeka", "name": label, "author": author, "text": text})
        else:
            tr.append({"_key": mkkey(src_cfg["code"], row["src_key"], "tr"), "_type": "translation",
                       "language": src_cfg.get("language") or "Hindi", "author": name_author, "text": text})
    if vak:
        tk.append({"_key": mkkey(src_cfg["code"], row["src_key"], "vk"), "_type": "teeka", "name": f"{label} - \u0935\u0915\u094d\u0924\u0935\u094d\u092f",
                   "author": author, "text": vak})
    return tr, tk


def select_rows(rows: list[dict], approvals: dict, master_by_doc: dict) -> list[dict]:
    """rows that will be written: auto ones (unless vetoed) + approved weak ones + unmatched ones that got a target"""
    chosen = []
    for r in rows:
        if r["status"] == "no-chapter":
            continue
        a = approvals.get(r["id"], {})
        dec = a.get("decision", "")
        if r["status"] in ("auto", "order") and dec != "no":
            chosen.append(r)
        elif r["status"] == "weak" and dec == "yes":
            chosen.append(r)
        elif r["status"] == "unmatched" and dec == "yes" and a.get("target"):
            doc = master_by_doc.get(r["master_doc"])
            hit = next((v for v in (doc or {}).get("verses", []) if str(v.get("verseNumber")) == a["target"]), None)
            if hit:
                chosen.append({**r, "master_key": hit["_key"], "master_verse": hit.get("verseNumber")})
            else:
                print(f"approvals: {r['id']}: no master verse numbered {a['target']} in that chapter; skipped")
    return chosen


def apply(store, cfg: dict, approvals: dict, out_dir: Path) -> int:
    docs = store.chapters(cfg["master"])                  # ONE read: the plan, the verse keys and the revision ids all come from it
    rows = make_plan(store, cfg, docs)
    print(summary(rows))
    master_docs = {d["_id"]: d for d in docs}
    src_cfg = {s["code"]: s for s in cfg["sources"]}
    todo: dict = {}                                         # (doc id, verse key) -> {"tr": [], "tk": []}
    for r in select_rows(rows, approvals, master_docs):
        tr, tk = build_items(src_cfg[r["source"]], r)
        e = todo.setdefault((r["master_doc"], r["master_key"]), {"tr": [], "tk": []})
        e["tr"] += tr; e["tk"] += tk
    by_doc: dict = {}
    for (doc, vkey), e in todo.items():
        by_doc.setdefault(doc, {})[vkey] = e
    written = skipped = 0
    backup, applied = {}, []
    for doc_id, verses in by_doc.items():
        d = master_docs[doc_id]
        vmap = {v["_key"]: v for v in d.get("verses") or []}
        muts = []
        for vkey, e in verses.items():
            v = vmap[vkey]
            for field, items in (("translations", e["tr"]), ("teekas", e["tk"])):
                have = {x.get("_key") for x in (v.get(field) or [])}
                new = [x for x in items if x["_key"] not in have]
                skipped += len(items) - len(new)
                if not new:
                    continue
                path = f'verses[_key=="{vkey}"].{field}'
                backup.setdefault(doc_id, {}).setdefault(vkey, {})[field] = v.get(field) or []
                if v.get(field) is None:
                    muts.append({"patch": {"id": doc_id, "setIfMissing": {path: []}}})
                muts.append({"patch": {"id": doc_id, "insert": {"after": path + "[-1]", "items": new}}})
                applied += [{"doc": doc_id, "verse": vkey, "field": field, "key": x["_key"]} for x in new]
                written += len(new)
        if muts:
            if d.get("_rev"):
                muts[0]["patch"]["ifRevisionID"] = d["_rev"]       # someone edited the chapter since it was read: nothing is written
            store.mutate(muts)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "merge-backup.json").write_text(json.dumps(backup, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "merge-applied.json").write_text(json.dumps(applied, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"apply: {written} entr{'y' if written == 1 else 'ies'} added to {len(by_doc)} chapter(s); {skipped} already there; "
          f"{sum(1 for r in rows if r['status'] not in ('auto', 'order', 'no-chapter'))} pair(s) left for review")
    return 0


def undo(store, cfg: dict) -> int:
    prefixes = tuple(f"mrg-{slug(s['code'])}-" for s in cfg["sources"])
    n = 0
    for d in store.chapters(cfg["master"]):
        paths = []
        for v in d.get("verses") or []:
            for field in ("translations", "teekas"):
                for x in v.get(field) or []:
                    if str(x.get("_key", "")).startswith(prefixes):
                        paths.append(f'verses[_key=="{v["_key"]}"].{field}[_key=="{x["_key"]}"]')
        if paths:
            store.mutate([{"patch": {"id": d["_id"], "unset": paths}}]); n += len(paths)
    print(f"undo: removed {n} entr{'y' if n == 1 else 'ies'}")
    return 0


# --------------------------------------------------------------------------------------------
# compare two editions (verse text only)
# --------------------------------------------------------------------------------------------

def compare(store, master: str, other: str, smap: dict, out: Path) -> int:
    M, O = _by_chapter(store.chapters(master)), store.chapters(other)
    rows = []
    for d in O:
        msth = map_sthana(d.get("sthana"), smap)
        md = M.get((msth, d.get("chapter")))
        if not md:
            continue
        mvs, ovs = md.get("verses") or [], d.get("verses") or []
        pairs, _ = align(mvs, ovs, 0.3, 0.75)
        for i, j, s, _st in pairs:
            if s >= 0.999:
                continue
            a, b = (mvs[i].get("mula") or "").split(), (ovs[j].get("mula") or "").split()
            ops = [f"{' '.join(a[x1:x2])} -> {' '.join(b[y1:y2])}" for tag, x1, x2, y1, y2 in
                   difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if tag != "equal"]
            rows.append({"sthana": msth, "chapter": d.get("chapter"), "master_verse": mvs[i].get("verseNumber"),
                         "other_verse": ovs[j].get("verseNumber"), "similarity": round(s, 3), "differences": " | ".join(ops)[:600]})
    rows.sort(key=lambda r: r["similarity"])
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, ["sthana", "chapter", "master_verse", "other_verse", "similarity", "differences"]); w.writeheader(); w.writerows(rows)
    print(f"compare: {len(rows)} verse(s) differ between {master} and {other}; lowest similarity first -> {out}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["plan", "apply", "undo", "compare"])
    ap.add_argument("--config", default="merge-config.json")
    ap.add_argument("--approve", default="", help="approvals CSV (columns: id, decision yes/no, target)")
    ap.add_argument("--out", default="merge-out", help="folder for the plan / backup files")
    ap.add_argument("--master", default=""); ap.add_argument("--other", default="")
    ap.add_argument("--sthana-map", default="{}", help='compare: e.g. {"null": 1}')
    a = ap.parse_args()
    store = SanityStore()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    if a.step == "compare":
        if not (a.master and a.other):
            sys.exit("compare needs --master and --other (Studio codes)")
        return compare(store, a.master, a.other, json.loads(a.sthana_map), out / "merge-compare.csv")
    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    if a.step == "plan":
        rows = make_plan(store, cfg); write_plan(rows, out / "merge-plan")
        print(summary(rows)); print(f"plan written to {out}/merge-plan.csv (nothing was changed in Sanity)")
        return 0
    if a.step == "apply":
        return apply(store, cfg, read_approvals(a.approve), out)
    return undo(store, cfg)


if __name__ == "__main__":
    sys.exit(main())
'''

NEWFILES.setdefault('merge', {})['pdf-import/merge-config.json'] = r'''{
  "_help": "Merge settings. master = the Studio code of the new Ashtanga Hridaya. Every source is a book imported separately (pdf-import/links.txt). role: translation -> verse translations, teeka -> verse teekas. sthanaMap is only needed when a source was imported WITHOUT sthana=.",
  "master": "AHS",
  "minAuto": 0.75,
  "minWeak": 0.45,
  "sources": [
    {"code": "AHS_HINDI", "role": "translation", "language": "Hindi", "label": "Hindi Book Astanga Hrdayam", "author": "", "splitVaktavya": true},
    {"code": "AHS_SARVANG", "role": "translation", "language": "Hindi", "label": "Sarvangasundari (Lal Chandra Vaidya)", "author": "Lal Chandra Vaidya", "splitVaktavya": true},
    {"code": "AHS_GUJ1899", "role": "translation", "language": "Gujarati", "label": "Gujarati translation (1899)", "author": ""},
    {"code": "AHS_TATTVA", "role": "teeka", "label": "Tattvabodha", "author": "Shivadasasena"},
    {"code": "AHS_CHIKITSA", "role": "teeka", "label": "Sarvangasundari with Sasilekha (Chikitsasthana)", "author": "Arunadatta / Sasilekha"}
  ]
}
'''

NEWFILES.setdefault('merge', {})['pdf-import/AH-SOURCES.md'] = r'''# New Ashtanga Hridayam (AHS): one master book + several commentaries

**The idea.** One PDF gives the master verses (code `AHS`). Every other PDF is imported as its own *staged* book, reviewed on the
review site, and then `merge_books.py` adds its commentary under the matching master verse. The master's verses are never rewritten.
Your existing `AH` book is never touched: give every book below its own new code.

## 1. Import the master (verses only)

`Ashtang-Hridyam1504` has all six sthanas, and the chapter numbers start again in every sthana. So it is imported as six books
from page ranges of the same PDF. Open each sthana's first page in the archive.org viewer; the number in `Page (265/1037)` is the page.

```
AHS Master Sutrasthana  | https://archive.org/download/in.ernet.dli.2015.319909/2015.319909.Ashtang-Hridyam1504.pdf | AHS | lang=No commentary | sthana=1 | pages=FIRST-LAST
AHS Master Sharirasthana | ...same link... | AHS | lang=No commentary | sthana=2 | pages=FIRST-LAST
AHS Master Nidanasthana  | ...same link... | AHS | lang=No commentary | sthana=3 | pages=FIRST-LAST
AHS Master Chikitsasthana| ...same link... | AHS | lang=No commentary | sthana=4 | pages=FIRST-LAST
AHS Master Kalpasthana   | ...same link... | AHS | lang=No commentary | sthana=5 | pages=FIRST-LAST
AHS Master Uttarasthana  | ...same link... | AHS | lang=No commentary | sthana=6 | pages=FIRST-LAST
```
Replace FIRST-LAST with real numbers before you commit a line. A line without `pages=` would read the whole PDF for that sthana.
Test the first one with 5 pages: GitHub > Actions > PDF import > Run workflow (url, name, code, sthana, first_page, last_page,
language `No commentary`, max_pages 5). Check the verses on the review site before reading the rest.

## 2. Import the commentary books (each its own code)

| Code | Book | Language | Sthana |
|---|---|---|---|
| `AHS_HINDI` | Hindi Book Astanga Hrdayam: verse, Hindi translation, "वक्तव्य" | Hindi | check the last pages; if it goes past Sutrasthana, one line per sthana |
| `AHS_SARVANG` | Sarvangasundari, Lal Chandra Vaidya (bad scan) | Hindi | read the contents page for the ranges |
| `AHS_GUJ1899` | Gujarati translation, 1899 | Gujarati | all six: one line per sthana with ranges |
| `AHS_TATTVA` | Tattvabodha (Shivadasasena) | Sanskrit | 6 (the headers say Uttaratantra); whole PDF |
| `AHS_CHIKITSA` | Chikitsasthana with Sarvangasundari and Sasilekha | Sanskrit | 4; whole PDF |

```
AHS Tattvabodha | https://archive.org/download/astangahrdaya-tattvabodha/A%E1%B9%A3%E1%B9%AD%C4%81%E1%B9%85gah%E1%B9%9Bdaya%20Tattvabodha.pdf | AHS_TATTVA | lang=Sanskrit | sthana=6
AHS Chikitsa Sarvangasundari Sasilekha | https://archive.org/details/dli.ministry.22357 | AHS_CHIKITSA | lang=Sanskrit | sthana=4
AHS Hindi Book | https://archive.org/download/HindiBookAstangaHrdayam/Hindi%20Book-Astanga-hrdayam.pdf | AHS_HINDI | lang=Hindi | sthana=1
AHS Sarvangasundari Hindi | https://archive.org/download/YDfd_ashtang-hridaya-of-vagbhatta-with-sarvang-sundari-explanation-by-lal-chandra-vai/Ashtang%20Hridaya%20of%20Vagbhatta%20with%20Sarvang%20Sundari%20Explanation%20by%20Lal%20Chandra%20Vaidya%20%28bad%20printing%29%20-%20Motilal%20Banarasi%20Das.pdf | AHS_SARVANG | lang=Hindi | sthana=1 | pages=FIRST-LAST
AHS Gujarati 1899 Sutrasthana | https://archive.org/details/in.ernet.dli.2015.305911 | AHS_GUJ1899 | lang=Gujarati | sthana=1 | pages=FIRST-LAST
```
The last two lines need real page numbers. A book that covers more than one sthana gets one line per sthana (same code, different `sthana=` and `pages=`).

**The 1890 Jivanand Vidyasagar edition** (verses only) is not merged. Import it as `AHS_1890` (`lang=No commentary`, one line per sthana)
and run `compare`: it lists the verses where the 1890 and the 1923 text differ, which finds OCR errors in the master.

## 3. Review, then merge

1. Review each staged book on the review site (PDF review tab) and fix what is wrong. Approve nothing for the master that is not checked.
2. GitHub > Actions > **Merge books** > action `plan`. It changes nothing. Download the `merge-results` artifact and open `merge-plan.csv`
   in Excel. Statuses: `auto` and `order` are written by `apply`; `weak` and `unmatched` need you.
3. To accept a `weak` pair or to attach an `unmatched` verse by hand, make `pdf-import/merge-approvals.csv`
   (columns `id,decision,target`; `decision` = yes or no; `target` = the master verse number, for `unmatched` rows) and commit it.
4. Action `apply`, confirm `yes`. Every added entry has a key starting `mrg-<code>-`. The run also saves `merge-backup.json`.
5. Not happy? Action `undo`, confirm `yes`: removes only what `apply` added for the sources in `merge-config.json`.

## Limits to know

- Commentary printed for a *range* of verses (Tattvabodha) or on the facing page (the Chikitsa volume) is read in page order by the importer,
  so expect more flags there and more `weak` pairs.
- The matching needs the chapter numbers to be read right in both books. A chapter missing in the master gives a `no-chapter` row.
- Check the rights of the modern Hindi, Gujarati and Motilal texts before you show them publicly.
'''

NEWFILES.setdefault('merge', {})['pdf-import/tests/test_merge.py'] = r'''"""Offline tests for merge_books.py (a fake Sanity in memory):   python tests/test_merge.py"""
import copy, csv, json, re, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import merge_books as mb

MULA = [
    "रागादिरोगान् सततानुषक्तान् अशेषकायप्रसृतानशेषान् । औत्सुक्यमोहारतिदाञ्जघान योऽपूर्ववैद्याय नमोऽस्तु तस्मै ॥१॥",
    "आयुः कामयमानेन धर्मार्थसुखसाधनम् । आयुर्वेदोपदेशेषु विधेयः परमादरः ॥२॥",
    "ब्रह्मा स्मृत्वायुषो वेदं प्रजापतिमजिग्रहत् । सोऽश्विनौ तौ सहस्राक्षं सोऽत्रिपुत्रादिकान्मुनीन् ॥३॥",
    "तेऽग्निवेशादिकांस्ते तु पृथक् तन्त्राणि तेनिरे । तेभ्योऽतिविप्रकीर्णेभ्यः प्रायः सारतरोच्चयः ॥४॥",
    "क्रियतेऽल्पग्रन्थेन तन्त्रस्यास्य महार्थता । संक्षेपेणैव पद्येन गद्येन च विशेषतः ॥५॥",
]


def verse(key, no, mula, tika=None, tikakey=None):
    v = {"_key": key, "verseNumber": no, "mula": mula}
    if tika:
        v["translations"] = [{"_key": tikakey, "language": "Hindi", "author": "Original commentary", "text": tika}]
        v["pdfMeta"] = {"tikaKey": tikakey}
    return v


MASTER = {"_id": "drafts.chapter-AHS-S1-01", "_rev": "r1", "samhitaCode": "AHS", "sthana": 1, "chapter": 1,
          "verses": [verse(f"m{i}", i + 1, t) for i, t in enumerate(MULA)]}
MASTER["verses"][1]["teekas"] = [{"_key": "arun", "name": "Sarvangasundara", "author": "Arunadatta", "text": "original teeka"}]

# the Hindi book: same verses, different spelling / OCR slips, no sthana (flat import); verse 3 is badly read; one extra verse; v4 unnumbered
HINDI = {"_id": "drafts.chapter-AHS_HINDI-01", "samhitaCode": "AHS_HINDI", "sthana": None, "chapter": 1, "verses": [
    verse("h0", 1, MULA[0].replace("ऽ", ""), "अर्थ-जिसने रागादि रोगों को नष्ट किया। वक्तव्य—राग का अर्थ इच्छा है।", "h0hi"),
    verse("h2", 3, "ब्रह्मा स्मृत्वायुषो वेदं प्रजापति", "अर्थ-ब्रह्मा ने स्मरण किया", "h2hi"),
    verse("h3", None, MULA[3].replace("तेभ्योऽतिविप्रकीर्णेभ्यः", "तेभ्योऽतिविप्रकीर्णेभ्य"), "अर्थ-वे अग्निवेश आदि", "h3hi"),
    verse("h4", 5, MULA[4], "अर्थ-अल्प ग्रन्थ से", "h4hi"),
    verse("h9", 99, "कष्टं नैतत्किमपि कृत्वा पुनः पठ्यते किल कथं न जानेऽहम्", "अर्थ-अतिरिक्त", "h9hi"),
]}
TATTVA = {"_id": "chapter-AHS_TATTVA-01", "samhitaCode": "AHS_TATTVA", "sthana": 6, "chapter": 1,
          "verses": [verse("t0", 1, MULA[0], "टीका एक", "t0s"), verse("t1", 2, MULA[1], "टीका दो", "t1s")]}
CFG = {"master": "AHS", "minAuto": 0.75, "minWeak": 0.45, "sources": [
    {"code": "AHS_HINDI", "role": "translation", "language": "Hindi", "label": "Hindi Book", "author": "X", "splitVaktavya": True, "sthanaMap": {"null": 1}},
    {"code": "AHS_TATTVA", "role": "teeka", "label": "Tattvabodha", "author": "Shivadasa", "sthanaMap": {"6": 1}}]}


def pget(doc, path):
    """verses[_key=="K"].field[_key=="X"]? -> (verse dict, field, item key)"""
    m = re.fullmatch(r'verses\[_key=="([^"]+)"\]\.(\w+)(?:\[(?:_key=="([^"]+)"|-1)\])?', path)
    return next(v for v in doc["verses"] if v["_key"] == m.group(1)), m.group(2), m.group(3)


class MemStore:
    def __init__(self, *docs):
        self.docs = {d["_id"]: copy.deepcopy(d) for d in docs}
        self.calls = []

    def chapters(self, code):
        return [copy.deepcopy(d) for d in self.docs.values() if d["samhitaCode"] == code]

    def mutate(self, muts):
        self.calls.append(muts)
        doc = None
        work = {}
        for mu in muts:
            p = mu["patch"]
            doc = work.setdefault(p["id"], copy.deepcopy(self.docs[p["id"]]))
            if p.get("ifRevisionID") and p["ifRevisionID"] != doc.get("_rev"):
                raise RuntimeError("409 revision mismatch")
            for path in (p.get("setIfMissing") or {}):
                v, f, _ = pget(doc, path); v.setdefault(f, [])
            if p.get("insert"):
                v, f, _ = pget(doc, p["insert"]["after"]); v[f] = v.get(f, []) + p["insert"]["items"]       # KeyError if never created
            for path in p.get("unset") or []:
                v, f, k = pget(doc, path); v[f] = [x for x in v[f] if x["_key"] != k]
        for i, d in work.items():
            d["_rev"] = d.get("_rev", "r") + "+"
            self.docs[i] = d


# ---- text helpers
assert mb.skeleton("सम्बन्ध ॥१॥") == mb.skeleton("संबंध") and mb.skeleton("कोऽपि") == mb.skeleton("कोपि")
assert mb.split_vaktavya("अर्थ-क। वक्तव्य—ख") == ("अर्थ-क।", "ख") and mb.split_vaktavya("केवल अर्थ") == ("केवल अर्थ", "")

# ---- align + plan
store = MemStore(MASTER, HINDI, TATTVA)
rows = mb.make_plan(store, CFG)
st = {(r["source"], r.get("src_key")): r["status"] for r in rows}
assert st[("AHS_HINDI", "h0")] == "auto" and st[("AHS_HINDI", "h4")] == "auto", st
assert st[("AHS_HINDI", "h3")] == "auto", st                        # unnumbered, one letter slipped: matched by order + text
assert st[("AHS_HINDI", "h2")] == "weak", st                          # half-read verse with no sure neighbour is NOT trusted automatically
assert st[("AHS_HINDI", "h9")] == "unmatched", st
assert all(r["status"] == "auto" for r in rows if r["source"] == "AHS_TATTVA")
nochap = mb.make_plan(MemStore(MASTER, {**TATTVA, "sthana": 9}), CFG)
assert any(r["status"] == "no-chapter" for r in nochap)

# ---- a half-read verse between two sure pairs on the same diagonal is promoted ("order"); at the same spot with a gap it stays weak
ml = [verse(f"m{i}", i + 1, MULA[i]) for i in range(5)]
sl = [verse(f"s{i}", i + 1, MULA[i]) for i in range(5)]
sl[2]["mula"] = "ब्रह्मा स्मृत्वायुषो वेदं प्रजापति"
pr = mb.align(ml, sl, 0.45, 0.75)[0]
assert [p[3] for p in pr] == ["auto", "auto", "order", "auto", "auto"], pr
pr2 = mb.align(ml, sl[:1] + sl[2:], 0.45, 0.75)[0]                       # verse 2 missing in the source: verse 3 follows a GAP
assert [p[3] for p in pr2][1] == "weak", pr2

# ---- apply: auto pairs only, master verses untouched
before = copy.deepcopy(store.docs["drafts.chapter-AHS-S1-01"])
out = Path(tempfile.mkdtemp())
mb.apply(store, CFG, {}, out)
after = store.docs["drafts.chapter-AHS-S1-01"]
assert [v["mula"] for v in after["verses"]] == [v["mula"] for v in before["verses"]]          # NEVER touched
assert before["verses"][1]["teekas"][0] == after["verses"][1]["teekas"][0]                    # existing Arunadatta teeka kept
v0 = after["verses"][0]
assert [t["language"] for t in v0["translations"]] == ["Hindi"] and v0["translations"][0]["text"].startswith("अर्थ-जिसने") and "वक्तव्य" not in v0["translations"][0]["text"]
assert [k["name"] for k in v0["teekas"]] == ["Tattvabodha", "Hindi Book - वक्तव्य"] or {k["name"] for k in v0["teekas"]} == {"Tattvabodha", "Hindi Book - वक्तव्य"}
assert all(x["_key"].startswith("mrg-") or x["_key"] == "arun" for v in after["verses"] for f in ("translations", "teekas") for x in v.get(f, []))   # only ours were added
assert not after["verses"][2].get("translations")                                              # the weak pair was not written without approval
assert not after["verses"][1].get("translations")                                              # verse 2 has no Hindi source verse: nothing invented
assert store.calls[0][0]["patch"].get("ifRevisionID") == "r1"
assert (out / "merge-backup.json").exists() and (out / "merge-applied.json").exists()
n_keys = sum(len(v.get("translations", [])) + len(v.get("teekas", [])) for v in after["verses"])
mb.apply(store, CFG, {}, out)                                                                  # second run: nothing new
again = store.docs["drafts.chapter-AHS-S1-01"]
assert sum(len(v.get("translations", [])) + len(v.get("teekas", [])) for v in again["verses"]) == n_keys

# ---- approvals: weak pair accepted, unmatched verse given a target, an auto pair vetoed
weak = next(r for r in rows if r["source"] == "AHS_HINDI" and r["src_key"] == "h2")
ap = {weak["id"]: {"decision": "yes", "target": "3"}, "AHS_HINDI|1|1|h9": {"decision": "yes", "target": "5"}, "AHS_HINDI|1|1|h4": {"decision": "no", "target": ""}}
s2 = MemStore(MASTER, HINDI, TATTVA)
mb.apply(s2, CFG, ap, out)
d2 = s2.docs["drafts.chapter-AHS-S1-01"]
assert any(x["text"].startswith("अर्थ-ब्रह्मा") for x in d2["verses"][2].get("translations", []))      # approved weak pair
assert any(x["text"] == "अर्थ-अतिरिक्त" for x in d2["verses"][4].get("translations", []))   # manual target 5
assert not any(x["text"] == "अर्थ-अल्प ग्रन्थ से" for x in d2["verses"][4].get("translations", []))   # vetoed

# ---- stale chapter (edited in Studio after it was read): nothing written, error raised
s3 = MemStore(MASTER, HINDI, TATTVA)
class Stale(MemStore):
    def chapters(self, code):
        res = super().chapters(code)
        if code == "AHS":
            self.docs["drafts.chapter-AHS-S1-01"]["_rev"] = "newer"
        return res
st3 = Stale(MASTER, HINDI, TATTVA)
try:
    mb.apply(st3, CFG, {}, out); raise SystemExit("stale revision was not rejected")
except RuntimeError:
    pass
assert all("translations" not in v for v in st3.docs["drafts.chapter-AHS-S1-01"]["verses"])

# ---- undo: back to the start
mb.undo(store, CFG)
u = store.docs["drafts.chapter-AHS-S1-01"]
for v0_, v1_ in zip(before["verses"], u["verses"]):
    assert (v0_.get("translations") or []) == (v1_.get("translations") or []) and (v0_.get("teekas") or []) == (v1_.get("teekas") or []), v1_

# ---- plan files + approvals CSV round trip
mb.write_plan(rows, out / "merge-plan")
with open(out / "merge-plan.csv", encoding="utf-8-sig", newline="") as f:
    got = list(csv.DictReader(f))
assert len(got) == len(rows) and "decision" in got[0]
(out / "ap.csv").write_text("id,decision,target\nAHS_HINDI|1|1|h4,no,\n", encoding="utf-8")
assert mb.read_approvals(str(out / "ap.csv")) == {"AHS_HINDI|1|1|h4": {"decision": "no", "target": ""}}

# ---- compare two editions
other = {"_id": "chapter-AHS_1890-01", "samhitaCode": "AHS_1890", "sthana": 1, "chapter": 1,
         "verses": [verse("o0", 1, MULA[0]), verse("o1", 2, MULA[1].replace("परमादरः", "परमादर")), verse("o2", 3, MULA[2])]}
cs = MemStore(MASTER, other)
mb.compare(cs, "AHS", "AHS_1890", {}, out / "cmp.csv")
with open(out / "cmp.csv", encoding="utf-8-sig", newline="") as f:
    cr = list(csv.DictReader(f))
assert len(cr) == 1 and cr[0]["master_verse"] == "2" and "परमादरः" in cr[0]["differences"], cr

# ---- SanityStore: a draft wins over the published copy of the same chapter
class R:
    def __init__(self, res): self.res = res
    def raise_for_status(self): pass
    def json(self): return {"result": self.res}
class Sess:
    def get(self, url, params=None, timeout=None):
        return R([{"_id": "chapter-X-01", "chapter": 1, "verses": []}, {"_id": "drafts.chapter-X-01", "chapter": 1, "verses": [1]}, {"_id": "chapter-X-02", "chapter": 2}])
ss = object.__new__(mb.SanityStore); ss.r, ss.pid, ss.ds = Sess(), "p", "production"
got = {d["_id"] for d in ss.chapters("X")}
assert got == {"drafts.chapter-X-01", "chapter-X-02"}, got
print("merge tests ok")
'''

NEWFILES.setdefault('merge', {})['.github/workflows/merge-books.yml'] = r'''name: Merge books (commentaries -> one master book)

# Puts the commentary of several imported books under the verses of ONE master book (never writes the master's verses).
# Run order:  plan (changes nothing, gives merge-plan.csv)  ->  look at it  ->  apply (type yes)  ->  undo if you do not like it.
# Settings: pdf-import/merge-config.json.  Optional review decisions: pdf-import/merge-approvals.csv (id, decision yes/no, target).

on:
  workflow_dispatch:
    inputs:
      action:
        description: "plan = dry run, apply = write, undo = remove what apply added, compare = differences between two editions"
        type: choice
        default: plan
        options: [plan, apply, undo, compare]
      confirm:
        description: "apply and undo write to Sanity: type yes"
        default: ""
      config:
        description: "Merge settings file"
        default: "merge-config.json"
      approvals:
        description: "Review decisions file (optional)"
        default: "merge-approvals.csv"
      master:
        description: "compare only: Studio code of the master book, e.g. AHS"
        default: ""
      other:
        description: "compare only: Studio code of the other edition, e.g. AHS_1890"
        default: ""

concurrency:
  group: merge-books
  cancel-in-progress: false

jobs:
  run:
    runs-on: ubuntu-latest
    timeout-minutes: 60
    defaults:
      run:
        working-directory: pdf-import
    env:
      SANITY_PROJECT_ID: ${{ secrets.SANITY_PROJECT_ID }}
      SANITY_TOKEN: ${{ secrets.SANITY_TOKEN }}
      SANITY_DATASET: production
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install requests

      - name: Offline tests
        run: python tests/test_merge.py

      - name: Check the confirmation
        if: ${{ (inputs.action == 'apply' || inputs.action == 'undo') && inputs.confirm != 'yes' }}
        run: |
          echo "::error::apply and undo write to Sanity. Run again and type yes in the confirm box (run 'plan' first to see what would change)."
          exit 1

      - name: Run
        env:
          ACTION: ${{ inputs.action }}
          CONFIG: ${{ inputs.config }}
          APPROVALS: ${{ inputs.approvals }}
          MASTER: ${{ inputs.master }}
          OTHER: ${{ inputs.other }}
        run: |
          if [ "$ACTION" = "compare" ]; then
            python merge_books.py compare --master "$MASTER" --other "$OTHER" --out merge-out
          else
            python merge_books.py "$ACTION" --config "$CONFIG" --approve "$APPROVALS" --out merge-out
          fi

      - name: Plan, backup and report files
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: merge-results
          if-no-files-found: ignore
          path: pdf-import/merge-out/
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
    ok = not failed
    for rel in pending:                                               # syntax check of every changed .py file
        if rel.endswith(".py"):
            try:
                py_compile.compile(str(root / rel), doraise=True); print(f"  syntax ok: {rel}")
            except py_compile.PyCompileError as e:
                ok = False; print(f"  SYNTAX ERROR in {rel}: {e}")
    if a.test:
        for t in ("test_assemble.py", "test_auto.py", "test_intake.py", "test_ranges.py", "test_merge.py"):
            tp = root / "pdf-import" / "tests" / t
            if tp.exists():
                r = subprocess.run([sys.executable, str(tp)], cwd=root / "pdf-import", capture_output=True, text=True)
                print(f"  {'tests ok' if r.returncode == 0 else 'TEST FAILED'}: {t}")
                if r.returncode:
                    ok = False; print((r.stdout + r.stderr)[-1500:])
    if failed:
        print(f"\nParts that were NOT applied: {', '.join(failed)} (see the '!' lines above).")
    print("\nNext: review with `git diff`, commit and push." if ok else "\nSomething failed: see above; old files are in the backup folder.")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
