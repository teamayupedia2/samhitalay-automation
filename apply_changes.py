#!/usr/bin/env python3
"""
apply_changes.py - applies the Samhitalay changes to your repo. Pure Python (no git / patch command needed; works on Windows).

  1. openrouter  OpenRouter as a 3rd AI provider (job/sanity_ai_daily.py, job/settings.env, 3 workflows)
  2. addbook     "No commentary" + more languages in the Add book form (review-app/src/AddBook.jsx)
  3. hindi       Hindi commentary mislabelled as verse text -> moved to tika (pdf-import/pdf_import.py + its test)

Usage (run it from the repo root, the folder that contains job/ and pdf-import/):
  python apply_changes.py                 apply everything
  python apply_changes.py --dry-run       only show what would change
  python apply_changes.py --only hindi    apply one (or: openrouter,addbook)
  python apply_changes.py --test          afterwards run the offline tests of pdf-import
  python apply_changes.py --root PATH     repo folder, if you are not inside it

Safe to run twice: parts that are already applied are skipped. Nothing is written unless EVERY edit can be applied
(all-or-nothing); the old files are copied to .apply-backup/<time>/ first.
"""
import argparse, datetime, os, py_compile, shutil, subprocess, sys
from pathlib import Path

PATCHES = {}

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


def plan_file(path, hunks):
    """-> (status, new_text_or_None, message). status: ok | done | missing | fail"""
    if not path.exists():
        return "missing", None, "file not found"
    raw = path.read_bytes().decode("utf-8")
    crlf = "\r\n" in raw
    text = raw.replace("\r\n", "\n")
    lines = text.split("\n")
    applied = skipped = 0
    for old, new, start in hunks:
        if find(lines, new, start - 1, loose=True) is not None and new != old:
            skipped += 1; continue                                    # this hunk is already in the file
        i = find(lines, old, start - 1)
        if i is None:
            i = find(lines, old, start - 1, loose=True)
        if i is None:
            return "fail", None, f"hunk at line {start} does not match (the file was changed after this version)"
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
    ap = argparse.ArgumentParser(description="Apply the Samhitalay changes")
    ap.add_argument("--root"); ap.add_argument("--only", default=""); ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--test", action="store_true", help="run pdf-import offline tests afterwards")
    a = ap.parse_args()
    root = find_root(a.root)
    names = [n.strip() for n in a.only.split(",") if n.strip()] or list(PATCHES)
    bad = [n for n in names if n not in PATCHES]
    if bad:
        sys.exit(f"Unknown part(s): {', '.join(bad)}. Choose from: {', '.join(PATCHES)}")
    print(f"Repo: {root}\n")

    jobs, problems = [], 0                                            # jobs: (path, new_text)
    for n in names:
        print(f"[{n}]")
        for rel, hunks in parse(PATCHES[n]).items():
            st, txt, msg = plan_file(root / rel, hunks)
            print(f"  {'+' if st == 'ok' else '=' if st == 'done' else '!'} {rel}: {msg}")
            if st == "ok":
                jobs.append((rel, txt))
            elif st != "done":
                problems += 1
    if problems:
        sys.exit("\nNothing was changed: fix the lines marked '!' first (usually the file was edited after this script was made).")
    if not jobs:
        print("\nNothing to do: everything is already applied."); return
    if a.dry_run:
        print(f"\nDry run: {len(jobs)} file(s) would change. Run again without --dry-run to apply."); return

    bk = root / ".apply-backup" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    for rel, txt in jobs:
        src = root / rel
        (bk / rel).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(src, bk / rel)
        with open(src, "w", encoding="utf-8", newline="") as f:
            f.write(txt)
    print(f"\nChanged {len(jobs)} file(s). Old versions are in {bk.relative_to(root)}/")
    ok = True
    for rel, _ in jobs:                                               # syntax check of every changed .py file
        if rel.endswith(".py"):
            try:
                py_compile.compile(str(root / rel), doraise=True); print(f"  syntax ok: {rel}")
            except py_compile.PyCompileError as e:
                ok = False; print(f"  SYNTAX ERROR in {rel}: {e}")
    if a.test:
        for t in ("test_assemble.py", "test_auto.py", "test_intake.py"):
            tp = root / "pdf-import" / "tests" / t
            if tp.exists():
                r = subprocess.run([sys.executable, str(tp)], cwd=root / "pdf-import", capture_output=True, text=True)
                print(f"  {'tests ok' if r.returncode == 0 else 'TEST FAILED'}: {t}")
                if r.returncode:
                    ok = False; print((r.stdout + r.stderr)[-1500:])
    print("\nNext: review with `git diff`, commit and push." if ok else "\nSomething failed: restore from the backup folder above.")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
