#!/usr/bin/env python3
"""
PDF (scanned or digital)  ->  Gemini OCR  ->  Sanity `chapter` documents (one per adhyaya).
Standalone project. Chapters arrive in Sanity with `mula` + tika filled and nothing else, so any later
enrichment job (sandhi, anvaya, translations) can pick them up.

Steps (each resumable, cached under --out, default .pdf_cache/<book>):
  split     every PDF page -> its original scan image
  ocr       every page image -> Gemini (strict JSON schema) -> pages/p0019.json
  assemble  page JSONs -> chapters (verses stitched across page breaks) + report.txt (gaps, duplicates, missing tika)
  push      chapters -> Sanity. Dry run unless --commit. Chapters that are already reviewed are never overwritten.

  python pdf_import.py auto                            # every book in books/ whose PDF is in pdfs/ (the scheduled mode)
  python pdf_import.py all  --book rasendrachintamani   # manual: split + ocr + assemble
  python pdf_import.py push --book rasendrachintamani --commit
  python pdf_import.py add --name "Rasendra Chintamani" --url https://archive.org/details/xxxx
  python pdf_import.py status

A new book = a new JSON file in books/ (copy rasendrachintamani.json) + its PDF in pdfs/. No code change needed.
Env: GEMINI_API_KEYS (comma separated, rotated) , SANITY_PROJECT_ID, SANITY_DATASET, SANITY_TOKEN.
Settings (settings.env): PDF_OCR_MODEL, PDF_OCR_RPM, PDF_OCR_WORKERS.
"""
from __future__ import annotations

import sanity_guard  # noqa: F401  GUARD201: request tag and limit
import argparse
import concurrent.futures as cf
import contextlib
import unicodedata
import datetime as dt
import hashlib
import io
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog
import group_tika
import meter
import notify


def _load_settings_file():
    f = Path(os.environ.get("SETTINGS_FILE") or Path(__file__).with_name("settings.env"))
    if not f.is_file():
        return
    for line in f.read_text("utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip("\"'")
        if k and not os.environ.get(k):
            os.environ[k] = v


_load_settings_file()

# --------------------------------------------------------------------------------------------
# Book config: books/<name>.json (see rasendrachintamani.json). Loaded in main().
# --------------------------------------------------------------------------------------------
BOOK: dict = {}
WRITE_HEADINGS = True    # the small heading above a verse is saved on the verse (field `heading`) and as chapter `sections`
NOTES_VERSION = 2        # page JSON written by a prompt that also reads footnotes and references (older pages are read again)
LAST = {"read": 0}       # pages read by the last run_ocr call (new + read again)


def load_book(name: str):
    global BOOK, WRITE_HEADINGS
    f = Path(name) if name.endswith(".json") else Path(__file__).parent / "books" / f"{name}.json"
    if not f.is_file() and not name.endswith(".json"):
        f = _generated_dir() / f"{name}.json"
    if not f.is_file():
        sys.exit(f"Book config not found: {f}")
    BOOK = json.loads(f.read_text(encoding="utf-8"))
    BOOK.pop("writeHeadings", None)         # old per-book switch: headings and sections are always saved now (public page groups by them)
    WRITE_HEADINGS = True


DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
CHAPTER_WORDS = {"प्रथम": 1, "द्वितीय": 2, "तृतीय": 3, "चतुर्थ": 4, "पञ्चम": 5, "पंचम": 5, "षष्ठ": 6,
                 "सप्तम": 7, "अष्टम": 8, "नवम": 9, "दशम": 10, "एकादश": 11, "द्वादश": 12,
                 "त्रयोदश": 13, "चतुर्दश": 14, "पञ्चदश": 15, "पंचदश": 15, "षोडश": 16, "सप्तदश": 17, "अष्टादश": 18,
                 "एकोनविंश": 19, "नवदश": 19, "विंश": 20, "एकविंश": 21, "द्वाविंश": 22, "त्रयोविंश": 23, "चतुर्विंश": 24,
                 "पञ्चविंश": 25, "पंचविंश": 25, "षड्विंश": 26, "सप्तविंश": 27, "अष्टाविंश": 28, "एकोनत्रिंश": 29, "त्रिंश": 30,
                 "एकत्रिंश": 31, "द्वात्रिंश": 32, "त्रयस्त्रिंश": 33, "चतुस्त्रिंश": 34, "पञ्चत्रिंश": 35, "पंचत्रिंश": 35,
                 "षट्त्रिंश": 36, "सप्तत्रिंश": 37, "अष्टत्रिंश": 38, "एकोनचत्वारिंश": 39, "चत्वारिंश": 40}

# --------------------------------------------------------------------------------------------
# 1. split
# --------------------------------------------------------------------------------------------

def split_pdf(pdf: Path, pages_dir: Path, first: int = 1, last: int | None = None) -> list[Path]:
    """Write each page's scan image as-is (only pages first..last when a range is given: one volume holding several sthanas can be
    imported as several books, each with its own range; page files keep the page numbers of the whole PDF). Pages without exactly one picture are drawn with PyMuPDF; last resort: a one-page PDF."""
    from pypdf import PdfReader, PdfWriter
    pages_dir.mkdir(parents=True, exist_ok=True)
    reader = PdfReader(str(pdf))
    out = []
    for i, page in enumerate(reader.pages, start=1):
        if i < (first or 1) or (last and i > last):
            continue
        stem = pages_dir / f"p{i:04d}"
        existing = [p for p in (stem.with_suffix(".jpg"), stem.with_suffix(".png"), stem.with_suffix(".pdf")) if p.exists()]
        if existing:
            out.append(existing[0]); continue
        target = None
        try:
            imgs = list(page.images)
            if len(imgs) == 1:
                img = imgs[0]
                ext = ".jpg" if img.name.lower().endswith((".jpg", ".jpeg")) else ".png"
                target = stem.with_suffix(ext)
                if ext == ".jpg":
                    target.write_bytes(img.data)
                else:
                    buf = io.BytesIO(); img.image.save(buf, "PNG"); target.write_bytes(buf.getvalue())
        except Exception:
            target = None
        if target is None:                       # digital PDF (or several pictures on the page): draw the page as a picture
            try:
                import fitz                       # PyMuPDF
                doc = fitz.open(str(pdf))
                pix = doc[i - 1].get_pixmap(dpi=int(os.environ.get("PDF_RENDER_DPI", "200")))
                target = stem.with_suffix(".jpg"); pix.save(str(target), jpg_quality=88)
            except Exception:
                target = None
        if target is None:
            target = stem.with_suffix(".pdf")
            w = PdfWriter(); w.add_page(page)
            with open(target, "wb") as f:
                w.write(f)
        out.append(target)
    print(f"split: {len(out)} pages -> {pages_dir}")
    return out

# --------------------------------------------------------------------------------------------
# 2. ocr (Gemini)
# --------------------------------------------------------------------------------------------

PROMPT = """You are transcribing one scanned page of a Sanskrit Ayurveda text (__BOOK__) \
with a commentary / translation (ṭīkā). Return every text block on the page in reading order.

Block kinds:
- "chapter_title": an adhyaya heading such as "प्रथमोऽध्यायः" or "नवमोऽध्यायः". Put the chapter number (1, 2, ...) in "number".
- "section_heading": a small centred heading above a verse, e.g. "अथ मंगलम्", "ग्रंथप्रशंसा", "त्रिपुरभैरवरसः", "मतान्तरम्".
- "mula": Sanskrit root text, printed in LARGE type.
- "tika": the commentary/translation, printed in SMALL type below the mula.
- "colophon": a closing line starting with "इति" that ends a chapter (e.g. "इति ... नामाष्टमोऽध्यायः ॥ ८ ॥"). \
Split it into its own block even when it is printed inside a mula block. Put the chapter number in "number".
- "footnote": a note printed at the BOTTOM of the page under a short rule line, for example "१-दत्ते च खे गति बद्धः । २-श्चित्रम्". \
Give ONE block per note: "text" = the note WITHOUT its leading number and dash, "number" = that note's number as an integer.
- "reference": a citation of parallel sources printed right after a verse, for example "रसरत्नाकरसेन्द्रसारसंग्रहः ॥१४ (र० रा० प० २ र० सा० प० १) (र० रत्ना०)" \
or a bare line in brackets such as "(र० रा० सु० र० सा० ...)". Make it its OWN block even when it is printed on the same line as the end of a verse. \
It is never part of a mula or tika block.
- "other": anything else (book title, front matter, tables of contents, decorations, publisher notes).

Rules:
- Do NOT include the running header (the book name and chapter number repeated at the top of each page) or the page number. A short line at the very top of the page such as \"अध्यायः १ ] उत्तरस्थानम्\" next to a page number is a running header: never return it, and never return it as a chapter_title. A chapter_title is only the big heading that BEGINS a chapter (for example \"प्रथमोऽध्यायः\") with the verses of that chapter right below it.
- Copy the text exactly as printed, in the script it is printed in. Many editions print the Sanskrit in Kannada, Telugu, Malayalam or another script instead of Devanagari: then copy it in THAT script. Never mix scripts inside one block and do not transliterate yourself (the program converts the script to Devanagari afterwards). Do not modernise, correct, or complete spellings. Keep । and ॥. Verse numbers may be in the digits of the printed script.
- Join the printed lines of a block into continuous text. Where a word is split across lines with a hyphen, join it \
without the hyphen. If the LAST word of the page is cut with a hyphen, keep the trailing "-".
- Verse numbers: a mula or tika block ends with "॥ N ॥" (Devanagari digits). Remove that final "॥ N ॥" from "text" \
and put N as an integer in "number". If a block does not end with a number (it continues on the next page), "number" is null.
- Every verse is its OWN mula block, also when two verses are printed together. A commentary that explains several verses ends \
with a range such as "॥ ५–८ ॥": KEEP that range inside "text" and leave "number" null.
- A new mula block starts wherever large type starts again after small type. Never merge mula and tika.
- The kind comes from what the text IS, not only from where it sits: Sanskrit verses are mula; text in the commentary language (Hindi, Marathi, English ...) is ALWAYS tika, even when it is the first block of a column or page because the tika of the verse before has run over a column or page break, and even when it begins with "अर्थ-". A tika block that continues across a column or page break stays tika, with "startsMidBlock": true when it opens the page.
- Footnote marks: a small raised number (१ २ ३ or ¹ ² ³) inside mula or tika text points to a footnote at the bottom of the page. \
Write it as [[N]] (N in Western digits) directly after the word it follows, for example "बद्धः[[1]]". Never leave it as a plain digit. \
Use [[N]] for footnote marks only.
- "box": where the block sits on the page as [ymin, xmin, ymax, xmax], each 0-1000 (fractions of page height / width x 1000).
- "startsMidBlock": true if the first block on the page continues a sentence from the previous page.
- "printedPageNumber": the page number printed at the top (as an integer), or null.
- If a word is unreadable, write it as best you can and add it to "uncertain".
"""


def no_commentary(book: dict | None = None) -> bool:
    """True for books printed WITHOUT a commentary / translation (language chosen as 'No commentary')."""
    lang = str((book if book is not None else BOOK).get("translationLanguage") or "").strip().lower()
    return lang in ("no commentary", "none", "no tika", "nil", "-")


# Hindi / Marathi function words. Sanskrit root text never has them, so a block that is full of them is commentary even when the
# page layout made the reader call it "mula" (e.g. the small-type Hindi that continues at the top of the next column).
_HI_WORDS = set("है हैं के की का को से में और हुआ हुई हुए करता करती करते करने वाला वाले वाली जो यह इस उस था थी थे हो पर ही भी तो कि तथा द्वारा लिए अर्थात् होता होती होते देता देती देते जाता जाती जाते सकता सकती चाहिए".split())
_MR_WORDS = set("आहे आणि आणी म्हणजे च्या मध्ये केले करतो करते होतो होते त्याचे त्याला ज्या ची चा चे ला ना".split())
_ARTH_START = re.compile(r"^\s*(?:भावार्थ|अर्थ|अनुवाद|हिन्दी\s*अनुवाद|भाषा)\s*[-–—:]")


def looks_like_commentary(text: str, book: dict | None = None) -> bool:
    """True when `text` (read as "mula") is really Hindi/Marathi commentary. Only for books whose commentary language is Hindi or Marathi."""
    lang = str((book if book is not None else BOOK).get("translationLanguage") or "").strip().lower()
    words = _MR_WORDS if lang == "marathi" else _HI_WORDS if lang == "hindi" else None
    if words is None:
        return False
    toks = [t.strip("।॥,;:.()[]-–—'\"") for t in (text or "").split()]
    toks = [t for t in toks if t]
    if len(toks) < 4:
        return False
    hits = sum(t in words for t in toks)
    if _ARTH_START.match(text) and hits >= 2:
        return True
    return hits >= 3 and hits / len(toks) >= 0.15


NO_TIKA_NOTE = ("IMPORTANT: this book has NO commentary and NO translation. Never use the kind \"tika\". Everything that is root text "
                "(verses, formulas, recipes, prose instructions) is \"mula\", even when it is printed in small type or is prose "
                "without a closing number. The name of a formula or section stays a \"section_heading\".")


LABEL_NOTES = {
    "hindi": ("IMPORTANT: after a verse this book prints its Hindi translation and an explanation introduced by a label word such as "
              "\"वक्तव्य\", \"व्याख्या\" or \"अर्थ\". These label words are NOT section headings and NOT mula: keep each label as the "
              "FIRST word of its tika text (for example \"वक्तव्य- ...\") and keep the translation and the explanation of one verse "
              "together as tika. Never turn Hindi text into mula or section_heading."),
    "sanskrit": ("IMPORTANT: after a verse (or a group of verses) this book prints a Sanskrit commentary in smaller type, often starting "
                 "with the words of the verse and \"इत्यादि\". It is tika even when it has no verse number. If two commentaries follow "
                 "one another, keep their names (for example \"शशिलेखा\") inside the tika text."),
}


def label_note() -> str:
    """Extra OCR instruction for COMMENTARY books (mode commentary) in Hindi or Sanskrit; empty for every other book."""
    if BOOK.get("mode") != "commentary" or no_commentary():
        return ""
    return LABEL_NOTES.get(str(BOOK.get("translationLanguage") or "").strip().lower(), "")


def _schema():
    from typing import Literal, Optional
    from pydantic import BaseModel

    class Block(BaseModel):
        kind: Literal["chapter_title", "section_heading", "mula", "tika", "colophon", "footnote", "reference", "other"]
        text: str
        number: Optional[int] = None
        box: Optional[list[int]] = None

    class Page(BaseModel):
        printedPageNumber: Optional[int] = None
        startsMidBlock: bool = False
        blocks: list[Block]
        uncertain: list[str] = []

    return Page


class KeyPool:
    """Rotates GEMINI_API_KEYS and keeps each key under its requests-per-minute limit.

    Model rotation per key (quota is per model, per key): every request goes to the next key; on that key the
    first model of the chain that still works is used. When a model's DAILY quota is used up on a key, that
    key moves on to the next model of the chain (the other keys keep using the first one). A model that does not
    exist (404) is dropped for everyone; an overloaded model (503 / timeout) rests for a minute for everyone.
    """

    FOREVER = float("inf")

    def __init__(self, keys: list[str], rpm: int, fallbacks: list[str] | None = None):
        import threading
        self.keys, self.gap = keys, 60.0 / max(1, rpm)
        self.next_ok = [0.0] * len(keys)
        self.dead: set[int] = set()
        self.used = [0] * len(keys)
        self.lock = threading.Lock()
        self.i = 0
        self.fallbacks = list(fallbacks or [])
        self.key_model_dead: dict[tuple[int, str], float] = {}   # (key no., model) -> usable again at (inf = rest of run)
        self.model_cool: dict[str, float] = {}                    # model -> usable again at (inf = does not exist)
        self.stats: dict[tuple[int, str], list[int]] = {}         # (key no., model) -> [ok, failed]
        self.cooldown = int(os.environ.get("OVERLOAD_COOLDOWN_SECONDS", "60"))
        self.key_avail: dict[int, set] = {}      # key no. -> model names that key can use (filled by probe())
        self.key_report: list[str] = []         # one line per key, for the log and the run summary
        self._clients: dict[int, object] = {}   # one long-lived client per key (a temporary Client closes itself when garbage-collected)

    def client(self, j: int):
        from google import genai
        with self.lock:
            if j not in self._clients:
                self._clients[j] = genai.Client(api_key=self.keys[j])
            return self._clients[j]

    # -- checking every key once, at the start --------------------------------------------
    _AUTH_WORDS = ("401", "403", "UNAUTHENTICATED", "PERMISSION_DENIED", "API key not valid", "API_KEY_INVALID", "service account")

    def probe(self):
        """Lists the models of EVERY key (no limit on the number of keys; listing does not use generation quota).
        Invalid keys are left out for the whole run; each valid key remembers which models it can really use."""
        def one(j):
            try:
                names = {m.name.split("/", 1)[-1] for m in self.client(j).models.list()
                         if "generateContent" in (getattr(m, "supported_actions", None) or ["generateContent"])}
                return j, names, ""
            except Exception as e:
                return j, None, " ".join(str(e).split())[:150]
        with cf.ThreadPoolExecutor(min(16, max(1, len(self.keys)))) as ex:
            res = list(ex.map(one, range(len(self.keys))))
        good = 0
        print(f"keys: {len(self.keys)} loaded", flush=True)
        for j, names, err in res:
            if names is not None:
                self.key_avail[j] = names; good += 1
                line = f"key {j + 1}: valid, {len(names)} models listed"
            elif any(w.lower() in err.lower() for w in self._AUTH_WORDS):
                self.bury(j)
                line = f"key {j + 1}: INVALID, not used ({err})"
            else:
                line = f"key {j + 1}: could not be checked ({err}); will be tried anyway"
                good += 1
            self.key_report.append(line); print("  " + line, flush=True)
        print(f"keys: {good} usable, {len(self.keys) - good} invalid", flush=True)

    def apply_availability(self, models: list[str]):
        """Per key: a model the key cannot use is skipped on THAT key only; the other keys still use it."""
        for j, avail in sorted(self.key_avail.items()):
            if j in self.dead:
                continue
            missing = [m for m in models if m not in avail]
            for m in missing:
                self.key_model_dead[(j, m)] = self.FOREVER
            if missing:
                line = f"key {j + 1}: cannot use {', '.join(missing)} (skipped on this key only)"
                self.key_report.append(line); print("  " + line, flush=True)

    # -- chain handling ------------------------------------------------------------------
    def chain(self, primary: str) -> list[str]:
        return [primary] + [m for m in self.fallbacks if m != primary]

    def _model_for(self, j: int, chain: list[str], now: float) -> str | None:
        for m in chain:
            if self.key_model_dead.get((j, m), 0) > now or self.model_cool.get(m, 0) > now:
                continue
            return m
        return None

    def take(self, primary: str | None = None) -> tuple[int, str] | tuple[int, str, str]:
        """No argument: (key no., key) as before. With the primary model: (key no., key, model to use on that key)."""
        chain = self.chain(primary) if primary else None
        while True:
            with self.lock:
                live = [j for j in range(len(self.keys)) if j not in self.dead]
                if not live:
                    raise RuntimeError("all Gemini keys are exhausted or invalid")
                now = time.time()
                usable = live if chain is None else [j for j in live if self._model_for(j, chain, now)]
                if not usable:
                    # nothing usable right now: wait out a temporary cool-down, otherwise give up
                    waits = [t for t in list(self.model_cool.values()) + list(self.key_model_dead.values()) if now < t < self.FOREVER]
                    if chain is not None and waits and any(
                            self.key_model_dead.get((j, m), 0) < self.FOREVER and self.model_cool.get(m, 0) < self.FOREVER
                            for j in live for m in chain):
                        wait = min(waits) - now
                    else:
                        raise RuntimeError("every key has used up the daily quota of every model "
                                           f"({', '.join(chain or [])}) - run again after the quota resets")
                else:
                    wait = None
                    for _ in range(len(self.keys)):
                        j = self.i % len(self.keys); self.i += 1
                        if j not in usable:
                            continue
                        if self.next_ok[j] <= now:
                            self.next_ok[j] = now + self.gap
                            self.used[j] += 1
                            return (j, self.keys[j]) if chain is None else (j, self.keys[j], self._model_for(j, chain, now))
                    wait = min(self.next_ok[j] for j in usable) - now
            time.sleep(max(0.2, wait))

    # -- reporting back what happened ---------------------------------------------------------
    def bury(self, j: int):
        with self.lock:
            self.dead.add(j)

    def done(self, j: int, model: str, ok: bool):
        with self.lock:
            self.stats.setdefault((j, model), [0, 0])[0 if ok else 1] += 1

    def model_dead_on_key(self, j: int, model: str, why: str):
        with self.lock:
            fresh = (j, model) not in self.key_model_dead
            self.key_model_dead[(j, model)] = self.FOREVER
        if fresh:
            print(f"  -- key {j + 1}/{len(self.keys)} / {model} skipped: {why}", flush=True)

    def model_gone(self, model: str, why: str):
        with self.lock:
            fresh = self.model_cool.get(model) != self.FOREVER
            self.model_cool[model] = self.FOREVER
        if fresh:
            print(f"  -- {model} dropped for all keys: {why}", flush=True)

    def model_rest_on_key(self, j: int, model: str, why: str):
        with self.lock:
            until = time.time() + self.cooldown
            fresh = self.key_model_dead.get((j, model), 0) < time.time()
            if self.key_model_dead.get((j, model)) != self.FOREVER:
                self.key_model_dead[(j, model)] = until
        if fresh:
            print(f"  -- key {j + 1}/{len(self.keys)} / {model} resting {self.cooldown}s: {why}", flush=True)

    def model_rest(self, model: str, why: str):
        with self.lock:
            fresh = self.model_cool.get(model, 0) < time.time()
            if self.model_cool.get(model) != self.FOREVER:
                self.model_cool[model] = time.time() + self.cooldown
        if fresh:
            print(f"  -- {model} resting {self.cooldown}s: {why}", flush=True)

    def summary_lines(self) -> list[str]:
        return [f"key {j + 1}  {m:<28} ok {ok:>4}  failed {bad:>4}" for (j, m), (ok, bad) in sorted(self.stats.items())]

    # -- the one call everybody uses ------------------------------------------------------
    def generate(self, primary: str, contents, cfg, retries: int = 6, label: str = ""):
        """generate_content with key rotation + model rotation per key. Raises RuntimeError when nothing can work."""
        delay = 5.0
        last = ""
        for attempt in range(1, retries + 1):
            j, key, model = self.take(primary)
            try:
                resp = self.client(j).models.generate_content(model=model, contents=contents, config=cfg)
                if not (getattr(resp, "text", None) or "").strip():
                    # empty answer (safety / recitation block, cut off at max tokens ...): not a page-level dead end,
                    # another model usually reads the same page fine
                    try:
                        why = str(resp.candidates[0].finish_reason)
                    except Exception:
                        why = str(getattr(resp, "prompt_feedback", None) or "no candidates")
                    self.done(j, model, False)
                    last = f"empty answer from {model} ({why[:80]})"
                    print(f"  -- {label or 'page'}: {last}; trying another model", flush=True)
                    self.key_model_dead[(j, model)] = time.time() + 600      # skip this key/model for 10 min, not for ever
                    continue
                self.done(j, model, True)
                return resp
            except Exception as e:
                self.done(j, model, False)
                msg = " ".join(str(e).split()); low = msg.lower(); last = msg[:200]
                code = getattr(e, "code", None)
                if "api key not valid" in low or "permission_denied" in low or code in (401, 403):
                    self.bury(j)
                    continue                                          # another key, no waiting
                if code == 404 or ("not_found" in low and "models/" in low):
                    self.key_model_dead[(j, model)] = self.FOREVER
                    print(f"  -- key {j + 1}/{len(self.keys)} / {model} not found on this key; skipped on this key only", flush=True)
                    continue                                          # next model, no waiting
                if (code == 429 or "resource_exhausted" in low) and ("perday" in low or "per day" in low):
                    self.model_dead_on_key(j, model, "daily quota used")
                    continue                                          # same key, next model
                if code in (500, 502, 503, 504) or "unavailable" in low or "overloaded" in low or "timed out" in low or "timeout" in low:
                    self.model_rest_on_key(j, model, "overloaded / timing out")
                    continue
                # per-minute limit or anything else: wait, then try again
                if attempt == retries:
                    break
                time.sleep(delay); delay = min(delay * 2, 120)
        raise RuntimeError(last or "no answer")


def clean_image(data: bytes) -> bytes:
    """Grey, stretch contrast, straighten up to +-3 degrees. Used for the second read of flagged pages
    (and for every page when PDF_CLEAN=on)."""
    from PIL import Image, ImageOps
    im = ImageOps.autocontrast(Image.open(io.BytesIO(data)).convert("L"), cutoff=1)
    try:
        import numpy as np
        small = im.copy(); small.thumbnail((700, 700))
        ink = ((np.array(small) < 128) * 255).astype("uint8")
        best, top = 0.0, -1.0
        for ang in np.arange(-3, 3.01, 0.5):
            prof = np.array(Image.fromarray(ink).rotate(float(ang), fillcolor=0)).sum(axis=1) / 255.0
            score = float(((prof[1:] - prof[:-1]) ** 2).sum())
            if score > top:
                top, best = score, float(ang)
        if abs(best) >= 0.5:
            im = im.rotate(best, expand=True, fillcolor=255, resample=Image.BICUBIC)
    except ImportError:
        pass
    buf = io.BytesIO(); im.convert("RGB").save(buf, "JPEG", quality=90)
    return buf.getvalue()


def ocr_page(pool: KeyPool, model: str, src: Path, dst: Path, retries: int = 6, extra: str = "", clean: bool = False) -> str:
    if dst.exists():
        try:
            if json.loads(dst.read_text(encoding="utf-8")).get("_manual"):
                return f"{src.name}: kept (mapped by hand)"
        except Exception:
            pass
    from google.genai import types
    mime = {".jpg": "image/jpeg", ".png": "image/png", ".pdf": "application/pdf"}[src.suffix]
    raw = src.read_bytes()
    if src.suffix != ".pdf" and (clean or os.environ.get("PDF_CLEAN", "off").lower() == "on"):
        raw, mime = clean_image(raw), "image/jpeg"
    part = types.Part.from_bytes(data=raw, mime_type=mime)
    cfg = types.GenerateContentConfig(temperature=0, response_mime_type="application/json", response_schema=_schema())
    prompt = PROMPT.replace("__BOOK__", BOOK["samhita"]) + (("\n\n" + NO_TIKA_NOTE) if no_commentary() else "") + (("\n\n" + label_note()) if label_note() else "") + (("\n\n" + extra) if extra else "")
    try:
        resp = pool.generate(model, [part, prompt], cfg, retries=retries)
        data = json.loads(resp.text)
    except Exception as e:
        return f"{src.name}: FAILED ({str(e)[:200]})"
    data["_page"] = int(src.stem[1:])
    data["_v"] = NOTES_VERSION
    data["_sha1"] = hashlib.sha1(src.read_bytes()).hexdigest()
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(dst)
    return f"{src.name}: {len(data.get('blocks', []))} blocks"


_RESOLVED: dict[str, str] = {}


def resolve_model(pool: KeyPool, wanted: str) -> str:
    if pool is None:
        return wanted
    if wanted not in _RESOLVED:
        _RESOLVED[wanted] = _resolve_model(pool, wanted)
    return _RESOLVED[wanted]


def _resolve_model(pool: KeyPool, wanted: str) -> str:
    """Ask the API which models exist for these keys. Keep `wanted` if it is there; otherwise try
    PDF_OCR_FALLBACK_MODELS, then the newest 'pro', then the newest 'flash'. Aborts with the real list if nothing fits."""
    try:
        if pool.key_avail:      # every valid key was checked in probe(): a model counts if ANY key has it
            avail = sorted(set().union(*[a for j, a in pool.key_avail.items() if j not in pool.dead]))
            if not avail:
                raise RuntimeError("no valid key")
        else:
            from google import genai
            client = genai.Client(api_key=pool.keys[0])
            avail = [m.name.split("/", 1)[-1] for m in client.models.list()
                     if "generateContent" in (getattr(m, "supported_actions", None) or ["generateContent"])]
    except Exception as e:  # listing failed (network/quota): carry on with the configured name
        print(f"ocr: could not list models ({str(e)[:120]}); using {wanted}", flush=True)
        return wanted
    gone = [m for m in pool.fallbacks if m not in avail]
    if gone:
        print(f"ocr: fallback model(s) not available on ANY key, ignored: {', '.join(gone)}", flush=True)
        pool.fallbacks = [m for m in pool.fallbacks if m in avail]
    if wanted in avail:
        pool.apply_availability(pool.chain(wanted))
        return wanted
    fallbacks = list(pool.fallbacks)
    for m in fallbacks:
        if m in avail:
            print(f"ocr: model '{wanted}' is not available; using fallback '{m}' first", flush=True)
            pool.apply_availability(pool.chain(m))
            return m
    text = [m for m in avail if m.startswith("gemini-") and not any(x in m for x in ("image", "tts", "embed", "live", "audio", "robotics", "lite", "nano"))]
    for kind in ("pro", "flash"):
        c = sorted((m for m in text if kind in m and "preview" not in m), key=_ver) or sorted((m for m in text if kind in m), key=_ver)
        if c:
            print(f"ocr: model '{wanted}' is not available; auto-picked '{c[-1]}'. Set PDF_OCR_MODEL={c[-1]} to make this permanent.", flush=True)
            pool.apply_availability(pool.chain(c[-1]))
            return c[-1]
    sys.exit(f"ocr: model '{wanted}' not available and no usable Gemini model found. Available: {', '.join(sorted(avail))}")


def make_pool(rpm: int) -> KeyPool:
    keys = [k.strip() for k in (os.environ.get("GEMINI_API_KEYS") or os.environ.get("GEMINI_API_KEY")
                                or os.environ.get("GOOGLE_API_KEY") or "").split(",") if k.strip()]
    if not keys:
        sys.exit("Set GEMINI_API_KEYS")
    fb = [m.strip() for m in os.environ.get("PDF_OCR_FALLBACK_MODELS", "").split(",") if m.strip()]
    pool = KeyPool(keys, rpm, fb)
    pool.probe()
    return pool


def _page_version(f: Path) -> int:
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        return NOTES_VERSION if d.get("_manual") else int(d.get("_v", 1))      # pages mapped by hand are never read again
    except Exception:
        return 1


def run_ocr(pages_dir: Path, model: str, workers: int, first: int, last: int | None, redo: bool, rpm: int,
            max_pages: int = 0, pool: KeyPool | None = None) -> int:
    """Returns the number of pages that failed in this run."""
    pool = pool or make_pool(rpm)
    model = resolve_model(pool, model)
    reread = os.environ.get("PDF_REREAD_NOTES", "on").lower() != "off"
    old: list = []
    srcs = sorted(p for p in pages_dir.iterdir() if p.suffix in (".jpg", ".png", ".pdf") and p.stem.startswith("p"))
    todo = []
    for s in srcs:
        n = int(s.stem[1:])
        if n < first or (last and n > last):
            continue
        dst = s.with_suffix(".json")
        if dst.exists() and not redo:
            if reread and _page_version(dst) < NOTES_VERSION:
                old.append((s, dst))
            continue
        todo.append((s, dst))
    if old:
        print(f"ocr: {len(old)} page(s) were read before footnotes/references were supported; they are read again after the new pages "
              f"(PDF_REREAD_NOTES=off stops this)", flush=True)
    todo += old                      # pages never read come first
    if max_pages:
        todo = todo[:max_pages]
    print(f"ocr: models per key, in order: {pool.chain(model)}", flush=True)
    live_keys = len([j for j in range(len(pool.keys)) if j not in pool.dead])
    workers = max(workers, min(live_keys, int(os.environ.get("PDF_OCR_MAX_WORKERS", "24"))))   # at least one request in flight per usable key
    print(f"ocr: {len(todo)} pages with {model}, {live_keys} usable key(s) of {len(pool.keys)}, {rpm} req/min/key, {workers} parallel", flush=True)
    failed = failed_old = 0
    old_names = {t[0].name for t in old}
    with cf.ThreadPoolExecutor(workers) as ex:
        for t, msg in zip(todo, ex.map(lambda t: ocr_page(pool, model, *t), todo)):
            print("  ", msg, flush=True)
            if "FAILED" in msg:
                if t[0].name in old_names:
                    failed_old += 1          # the old read is kept; reading it again is optional, so this is not a problem
                else:
                    failed += 1
    LAST["read"] = len(todo) - failed - failed_old
    if failed:
        print(f"ocr: {failed} page(s) failed; run the same command again, finished pages are kept")
    if failed_old:
        print(f"ocr: {failed_old} page(s) could not be read again for footnotes; their old read is kept and the next run tries again")
    return failed

# --------------------------------------------------------------------------------------------
# 3. assemble
# --------------------------------------------------------------------------------------------

def _join(a: str, b: str) -> str:
    a, b = a.rstrip(), b.strip()
    if not a:
        return b
    if a.endswith("-"):
        return a[:-1] + b
    return a + " " + b


_TRAILING_NUM = re.compile(r"\s*॥\s*([0-9०-९]+)\s*॥\s*$")


# --- script: Sanskrit text is always kept in Devanagari -----------------------------------------------------------------
# Many editions print the Sanskrit in Kannada, Telugu, Malayalam, Gujarati, Bengali or Odia letters. These scripts have
# the same letter layout as Devanagari, one Unicode block each, so the conversion is exact letter by letter (vowel signs,
# virama, anusvara, visarga and digits included). Tamil is left alone (it has no letters for the aspirated/voiced sounds).
_INDIC_BASES = (0x0980, 0x0A00, 0x0A80, 0x0B00, 0x0C00, 0x0C80, 0x0D00)       # Bengali Gurmukhi Gujarati Odia Telugu Kannada Malayalam
_DEVA_LANGS = {"sanskrit", "hindi", "marathi", "nepali", "konkani", "maithili", "prakrit", "pali"}


def to_devanagari(text: str) -> str:
    out = []
    for ch in text or "":
        cp = ord(ch)
        base = cp & ~0x7F
        if base in _INDIC_BASES:
            mapped = chr(0x0900 + (cp - base))
            out.append(mapped if unicodedata.category(mapped) != "Cn" else ch)
        else:
            out.append(ch)
    return "".join(out)


def devanagari_for(kind: str, text: str) -> str:
    """Sanskrit kinds always; the commentary only when it is in a Devanagari language (else it keeps its own script)."""
    if kind in ("tika", "footnote", "reference") and str(BOOK.get("translationLanguage") or "").strip().lower() not in _DEVA_LANGS:
        return text                                      # footnotes are written in the commentary's language
    return to_devanagari(text)


_COMM_SCRIPTS = {"kannada": (0x0C80, 0x0CFF), "telugu": (0x0C00, 0x0C7F), "malayalam": (0x0D00, 0x0D7F), "gujarati": (0x0A80, 0x0AFF),
                "bengali": (0x0980, 0x09FF), "odia": (0x0B00, 0x0B7F), "oriya": (0x0B00, 0x0B7F), "punjabi": (0x0A00, 0x0A7F),
                "tamil": (0x0B80, 0x0BFF)}


def _script_share(text: str, rng: tuple) -> tuple:
    """(share of the letters that lie in the Unicode range, number of letters)"""
    letters = [c for c in (text or "") if c.isalpha()]
    if not letters:
        return 0.0, 0
    return sum(1 for c in letters if rng[0] <= ord(c) <= rng[1]) / len(letters), len(letters)


def _prepare_script_rule(pages, nocomm: bool) -> int:
    """A book whose verses are Devanagari but whose commentary is in another script: a long block written only in that script is
    commentary, whatever label the OCR gave it. Sets BOOK["_splitScript"] for _normalise_block. Returns how many blocks it will re-label."""
    BOOK.pop("_splitScript", None)
    rng = _COMM_SCRIPTS.get(str(BOOK.get("translationLanguage") or "").strip().lower())
    if not rng or nocomm:
        return 0
    deva = other = 0
    blocks = []
    for pj in pages:
        blocks += json.loads(pj.read_text(encoding="utf-8")).get("blocks", [])
    for raw in blocks:
        t = raw.get("text") or ""
        if raw.get("kind") != "mula" or ("॥" not in t and "।" not in t):
            continue                                       # verses end with । or ॥; commentary paragraphs normally do not
        d, n = _script_share(t, (0x0900, 0x097F))
        c, _ = _script_share(t, rng)
        if n >= 10:
            deva += d >= 0.6
            other += c >= 0.6
    if deva < 5 or deva < 3 * other:
        return 0
    BOOK["_splitScript"] = rng
    return sum(1 for raw in blocks if raw.get("kind") in ("mula", "other")
               and (lambda s: s[0] >= 0.8 and s[1] >= (20 if raw.get("kind") == "mula" else 40))(_script_share(raw.get("text") or "", rng)))


def _normalise_block(b: dict) -> dict:
    """Safety net in case the model left '॥ १४ ॥' inside the text."""
    b = dict(b)
    rng_ = BOOK.get("_splitScript")
    if rng_ and b.get("kind") in ("mula", "other"):          # commentary in its own script, whatever label the OCR gave it
        share_, n_ = _script_share((b.get("text") or "").strip(), rng_)
        if share_ >= 0.8 and n_ >= (20 if b.get("kind") == "mula" else 40):
            b["kind"] = "tika"
    text = devanagari_for(b.get("kind"), (b.get("text") or "").strip())      # script first, so "॥ ೧೪ ॥" is found too
    m = _TRAILING_NUM.search(text)
    if m:
        text = text[: m.start()].rstrip()
        if b.get("number") is None:
            b["number"] = int(m.group(1).translate(DEVANAGARI_DIGITS))
    b["text"] = text
    return b


def _chapter_number(text: str, given) -> int | None:
    if given:
        return int(given)
    for w, n in sorted(CHAPTER_WORDS.items(), key=lambda kv: -len(kv[0])):      # longest word first: एकादश before दश, एकविंश before विंश
        if w in text:
            return n
    return None


# --- running headers: the line at the top of every page ("अध्यायः १ ] उत्तरस्थानम्   ५५१") is NOT a chapter title ---
_RUN_HDR_START = re.compile(r"^\s*अध्याय[ः:]?\s*[0-9०-९]+")


def _is_running_header(text: str, n, ch) -> bool:
    """True when a "chapter_title" block is really the page's running header: it looks like one and it does not announce
    the next adhyaya (current + 1) or the first adhyaya of a new sthana (1). Only inside a chapter that already has verses."""
    if ch is None or not ch.get("verses"):
        return False
    t = (text or "").strip()
    looks = bool(_RUN_HDR_START.match(t)) or "]" in t or "[" in t or any(
        w in t for ws in _sthana_words().values() for w in ws)
    if not looks:
        return False
    return n is None or n == ch["chapter"] or n not in (ch["chapter"] + 1, 1)


# --- footnotes: the OCR step writes marks as [[N]] after the word they follow; the notes themselves are separate blocks ---
_MARK = re.compile(r"\[\[\s*([0-9०-९]+)\s*\]\]")
_SUPRUN = re.compile(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]+")
_SUPMAP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_TOK = re.compile("\u27e6(\\d+)\\.(\\d+)\u27e7")          # internal token: page.number
_NOTE_HEAD = re.compile(r"^\s*([0-9०-९]{1,2})\s*[-–—.):]\s*")
_LONE = re.compile(r"(?<=\S)\s+([0-9०-९]{1,2})(?=\s|$)")


def _marks_in(text: str) -> set[int]:
    got = {int(m.group(1).translate(DEVANAGARI_DIGITS)) for m in _MARK.finditer(text)}
    return got | {int(m.group(0).translate(_SUPMAP)) for m in _SUPRUN.finditer(text)}


def _tokenize_marks(text: str, pno: int, notes: dict, marked: set, used: set, fallback: bool) -> str:
    """[[N]] (or a raised digit) -> internal token that survives joining of blocks. fallback: the model left the raised number
    as a lone digit between words; it is accepted only when this page has a note with that number and no [[N]] mark for it."""
    text = _MARK.sub(lambda m: f"\u27e6{pno}.{int(m.group(1).translate(DEVANAGARI_DIGITS))}\u27e7", text)
    text = _SUPRUN.sub(lambda m: f"\u27e6{pno}.{int(m.group(0).translate(_SUPMAP))}\u27e7", text)
    if fallback and notes:
        def lone(m):
            n = int(m.group(1).translate(DEVANAGARI_DIGITS))
            if n in notes and n not in marked and n not in used:
                used.add(n); return f"\u27e6{pno}.{n}\u27e7"
            return m.group(0)
        text = _LONE.sub(lone, text)
    return text


def _strip_marks(text: str) -> tuple[str, list]:
    """text with tokens -> (clean text, [(offset in clean text, pdf page, note number)])"""
    clean, marks, last = "", [], 0
    for m in _TOK.finditer(text):
        clean += text[last:m.start()]
        marks.append((len(clean), int(m.group(1)), int(m.group(2))))
        last = m.end()
    return clean + text[last:], marks


def _split_notes(text: str, given) -> list[tuple[int, str]]:
    """One footnote block -> [(number, text)]. A block that holds several notes ("१-... २-...") is split."""
    t = (text or "").strip()
    heads = [m for m in re.finditer(r"(?:^|\s)([0-9०-९]{1,2})\s*[-–—]\s*", t)]
    seq = [int(h.group(1).translate(DEVANAGARI_DIGITS)) for h in heads]
    if len(heads) >= 2 and seq == list(range(seq[0], seq[0] + len(seq))):
        out = []
        for k, h in enumerate(heads):
            end = heads[k + 1].start() if k + 1 < len(heads) else len(t)
            out.append((seq[k], t[h.end():end].strip()))
        return out
    m = _NOTE_HEAD.match(t)
    if m:
        n = int(m.group(1).translate(DEVANAGARI_DIGITS))
        if given is None or int(given) == n:
            return [(n, t[m.end():].strip())]
    return [(int(given), t)] if given is not None else []


def _format_mula(text: str) -> str:
    # one line per pada pair: break after every ॥ (keeps । inside the line)
    return re.sub(r"॥\s*", "॥\n", text).strip()


def _format_mula_marks(text: str, offsets: list[int]) -> tuple[str, list[int]]:
    """_format_mula that also tells where each footnote mark ends up (the line breaks move the characters)."""
    if not offsets:
        return _format_mula(text), []
    t = text
    for off in sorted(offsets, reverse=True):            # from the end, so the earlier offsets stay valid
        off = max(0, min(len(t), off))
        t = t[:off] + "\ue000" + t[off:]
    clean, pos = "", []
    for ch_ in _format_mula(t):
        if ch_ == "\ue000":
            pos.append(len(clean))
        else:
            clean += ch_
    return clean, pos


def _finish_notes(chapters: list, fn_text: dict, issues: list):
    """Marks in the text -> clean text + footnotes {target, offset, anchor, mark, text}; small headings -> sections."""
    seen: set[tuple[int, int]] = set()
    for c in chapters:
        for v in c["verses"]:
            notes = []
            for field in ("mula", "tika", "teeka"):
                if field == "teeka" and not v.get(field):
                    continue
                clean, marks = _strip_marks(v.get(field) or "")
                v[field] = clean
                for off, pg, n in marks:
                    seen.add((pg, n))
                    t = fn_text.get((pg, n))
                    if not t:
                        if "footnote-missing" not in v["flags"]:
                            v["flags"].append("footnote-missing")
                        issues.append(f"Adhyaya {c['chapter']}: verse {v['number']}: footnote {n} of pdf p{pg} not found")
                        continue
                    notes.append({"target": field, "offset": off, "anchor": clean[max(0, off - 12):off], "mark": n, "text": t})
            if notes:
                v["notes"] = notes
        if any(v.get("heading") for v in c["verses"]):
            secs: list[dict] = []
            for i, v in enumerate(c["verses"]):
                if v.get("heading") or not secs:         # a section runs from its heading until the next heading
                    secs.append({"title": v.get("heading") or "", "idx": []})
                secs[-1]["idx"].append(i)
            c["sections"] = secs
    # notes read at the bottom of a page but never found as a mark in any verse: the model did not write [[N]] there
    lost: dict[int, list[int]] = {}
    for (pg, n) in sorted(set(fn_text) - seen):
        lost.setdefault(pg, []).append(n)
    for pg, ns in lost.items():
        issues.append(f"p{pg}: footnote(s) {', '.join(map(str, ns))} read but no mark for them found in the text, so they are not attached to a verse")
    if lost:
        issues.append(f"footnotes not attached: {sum(len(v) for v in lost.values())} on {len(lost)} page(s); mark them by hand in Map pages (write [[N]] after the word)")


def _running_headers(pages) -> tuple[dict[int, int], set[int]]:
    """(page -> chapter number printed at its top, numbers that repeat on 3+ pages = running headers)."""
    top: dict[int, int] = {}
    for pj in pages:
        page = json.loads(pj.read_text(encoding="utf-8"))
        for raw in page.get("blocks", []):
            if raw.get("kind") == "footnote":
                continue
            b = _normalise_block(raw)
            if b["kind"] == "chapter_title":
                n = _chapter_number(b["text"], b.get("number"))
                if n is not None:
                    top[page.get("_page", int(pj.stem[1:]))] = n
            break                                        # only the first block of the page
    seen = list(top.values())
    return top, {n for n in set(seen) if seen.count(n) >= 3}


def _first_verse_number(blocks):
    for raw in blocks:
        b = _normalise_block(raw)
        if b["kind"] == "mula" and b.get("number") is not None:
            return int(b["number"])
    return None


def assemble(pages_dir: Path, chapters_dir: Path, report_path: Path, quiet: bool = False) -> list[dict]:
    pages = sorted(pages_dir.glob("p*.json"), key=lambda p: int(p.stem[1:]))
    if not pages:
        sys.exit(f"No page JSON in {pages_dir}; run ocr first")
    chapters: list[dict] = []
    ch = None
    mula_buf, mula_pages, mula_boxes, tika_buf, heading = "", [], [], "", None
    issues: list[str] = []
    # Books without numbered adhyayas (formularies: prakarana / kalpana headings): when NOT ONE chapter title carries a
    # number, the titles are numbered 1, 2, 3 ... in reading order and the real title stays as the chapter name.
    # Force it with PDF_AUTO_NUMBER=1 or "autoNumber": true in the book file.
    auto_number = os.environ.get("PDF_AUTO_NUMBER") == "1" or bool(BOOK.get("autoNumber"))
    if not auto_number:
        titles = numbered = 0
        for pj in pages:
            for raw in json.loads(pj.read_text(encoding="utf-8")).get("blocks", []):
                b = _normalise_block(raw)
                if b["kind"] == "chapter_title":
                    titles += 1
                    numbered += _chapter_number(b["text"], b.get("number")) is not None
        if titles and not numbered:
            auto_number = True
            print(f"assemble: none of the {titles} chapter titles has a number; numbering them 1..{titles} in reading order", flush=True)
    auto_n = 0
    header_at, running = _running_headers(pages)
    nocomm = no_commentary()
    follows = bool(BOOK.get("tikaFollowsVerse")) or BOOK.get("mode") == "commentary"
    n_re = _prepare_script_rule(pages, nocomm)
    if n_re:
        issues.append(f"{n_re} block(s) written in the commentary script were read as verse text by the OCR; they are treated as commentary")
    if not follows and not nocomm:
        # Some books print the commentary right after its verse WITHOUT a closing number (e.g. a Kannada tika after each verse).
        # When almost all commentary blocks of the book have no number, each one belongs to the verse printed just before it.
        t_all = t_free = 0
        for pj_ in pages:
            for raw_ in json.loads(pj_.read_text(encoding="utf-8")).get("blocks", []):
                b_ = _normalise_block(raw_)
                if b_["kind"] == "tika":
                    t_all += 1
                    t_free += 1 if (b_.get("number") is None and not raw_.get("startsMidBlock")) else 0
        if t_all >= 5 and t_free / t_all >= 0.8:
            follows = True
            issues.append(f"commentary blocks have no verse numbers ({t_free} of {t_all}): each is attached to the verse printed before it")

    def next_free(n: int) -> int:
        while any(c["chapter"] == n and c["verses"] for c in chapters):
            n += 1
        return n

    def flush_unnumbered(where: str):
        nonlocal mula_buf, tika_buf, mula_pages, mula_boxes, heading
        if ch is not None and mula_buf.strip():
            # prose passages (recipes, explanations) have no closing number: they are not an error
            flag = "prose" if "॥" not in mula_buf else "no-verse-number"
            ch["verses"].append({"number": None, "mula": mula_buf.strip(), "tika": tika_buf.strip(),
                                 "heading": heading, "pages": mula_pages, "boxes": mula_boxes, "flags": [flag]})
            issues.append(f"Adhyaya {ch['chapter']}: mula without ॥ N ॥ before {where} (pdf p{mula_pages})")
            heading = None                               # the heading belongs to the passage just stored, not to the next verse
        mula_buf, tika_buf, mula_pages, mula_boxes = "", "", [], []

    grouped = not nocomm and group_tika.is_grouped_book(
        b for pj_ in pages for b in json.loads(pj_.read_text(encoding="utf-8")).get("blocks", []))
    ranged = False
    if not grouped and not nocomm and str(BOOK.get("translationLanguage") or "").strip().lower() == "hindi":
        ranged = group_tika.is_range_book(
            [b for pj_ in pages for b in json.loads(pj_.read_text(encoding="utf-8")).get("blocks", [])])
        grouped = ranged
    group = {"done": False, "teeka": "", "hindi": "", "part": "", "ch": None, "from": 0}    # commentary of the verses not yet explained

    def close_group():
        """Give the collected commentary to every verse since the previous commentary; the last one carries the text."""
        c = group["ch"]
        if not (group["teeka"] or group["hindi"]):
            return
        members = c["verses"][group["from"]:]
        rng = group_tika.verse_range(group["teeka"], group["hindi"])
        if rng:
            inside = [v for v in members if v["number"] is not None and rng[0] <= v["number"] <= rng[1]]
            if [v["number"] for v in inside] != list(range(rng[0], rng[1] + 1)):
                issues.append(f"Adhyaya {c['chapter']}: commentary says verses {rng[0]}-{rng[1]}, found {[v['number'] for v in inside]} (check)")
            members = inside or members
            if ranged:                                   # the range may start before the previous commentary
                members = [v for v in c["verses"][-80:] if v["number"] is not None and rng[0] <= v["number"] <= rng[1]] or members
        if not members:
            issues.append(f"Adhyaya {c['chapter']}: commentary with no verse before it: {(group['teeka'] or group['hindi'])[:60]}")
        else:
            owner = members[-1]
            if ranged:                                   # commentary stored earlier on a verse of this range moves here
                for v in members[:-1]:
                    for key in ("teeka", "tika"):
                        if v.get(key):
                            owner[key] = _join(owner.get(key, ""), v[key])
                            v[key] = ""
            owner["tika"] = _join(owner["tika"], group["hindi"]) if group["hindi"] else owner["tika"]
            if group["teeka"]:
                owner["teeka"] = _join(owner.get("teeka", ""), group["teeka"]) if ranged else group["teeka"]
            nums = [v["number"] for v in members if v["number"] is not None]
            if len(members) > 1 and nums:
                owner["covers"] = f"{nums[0]}-{nums[-1]}"
                for v in members[:-1]:
                    v["coveredBy"] = owner["number"]
        group.update(done=False, teeka="", hindi="", part="", **{"from": len(c["verses"])})

    fn_text: dict[tuple[int, int], str] = {}
    for pj in pages:
        page = json.loads(pj.read_text(encoding="utf-8"))
        pno = page.get("_page", int(pj.stem[1:]))
        notes_here: dict[int, str] = {}                 # footnote number -> text, for this page (numbers restart on every page)
        marked: set[int] = set()
        for raw in page.get("blocks", []):
            if raw.get("kind") == "footnote":
                for n_, t_ in _split_notes(raw.get("text") or "", raw.get("number")):
                    if t_:
                        notes_here[n_] = t_; fn_text[(pno, n_)] = t_
            elif raw.get("kind") in ("mula", "tika"):
                marked |= _marks_in(raw.get("text") or "")
        used_fallback: set[int] = set()
        blocks = page.get("blocks", [])
        if grouped:
            blocks = [x for raw_ in blocks for x in group_tika.split_mula(raw_)]
        for raw in blocks:
            b = _normalise_block(raw)
            kind, text, num = b["kind"], b["text"], b.get("number")
            if kind == "tika" and nocomm:
                kind = "mula"                                  # a book without commentary has no tika
            if kind == "mula" and not nocomm and looks_like_commentary(text):
                kind = "tika"                                  # Hindi/Marathi text the page layout made look like a verse
                issues.append(f"p{pno}: a block read as verse text is commentary (Hindi words), moved to tika: {text[:50]}...")
            if kind == "footnote":
                continue                                 # collected above
            if kind == "reference":
                if ch is not None and ch["verses"] and text.strip():
                    ch["verses"][-1].setdefault("refs", []).append(text.strip())
                else:
                    issues.append(f"p{pno}: source reference with no verse before it: {text[:60]}")
                continue
            if kind in ("mula", "tika"):
                text = _tokenize_marks(text, pno, notes_here, marked, used_fallback, kind == "mula")
            if kind == "chapter_title":
                n = _chapter_number(text, num)
                if _is_running_header(text, n, ch):
                    continue                                   # page header repeated on every page, not a new chapter
                if ch is not None and n in running and header_at.get(pno) == n:
                    # a header seen on many pages: not a new chapter if that number exists already,
                    # or if the verses below it do not start again from the beginning
                    if any(c["chapter"] == n and c["verses"] for c in chapters) or (_first_verse_number(blocks) or 0) > 1:
                        continue
                if n is None and running and ch is not None and "ध्याय" not in text:
                    # "अथ ..." heading inside an adhyaya: a section heading, not a new chapter
                    close_group()
                    flush_unnumbered("section heading")
                    heading = text.strip(" ।") or None
                    continue
                note = None
                if n is None and auto_number:
                    auto_n += 1; n = auto_n
                if n is None and ch is not None and ch["verses"]:
                    # heading seen but the number was not read: it is the next adhyaya after the current one
                    n = next_free(ch["chapter"] + 1); note = "number-guessed"
                    issues.append(f"p{pno}: chapter title without number, numbered {n} (check): {text}")
                if n is None and ch is None:
                    # the FIRST heading of the book has no number although a later one has: do not throw its verses away as front matter
                    n = next_free(1); note = "number-guessed"
                    issues.append(f"p{pno}: first chapter title without number, numbered {n} (check): {text}")
                if n is None:
                    issues.append(f"p{pno}: chapter title without number: {text}"); continue
                if ch is not None and n == ch["chapter"] and (not ch["verses"] or text.strip(" ।") == ch["chapterName"]):
                    # the same heading again right after itself (running page header), or a longer heading line of an
                    # empty entry: the same chapter, not a new one. (A DIFFERENT heading with the same number after
                    # verses is a misread number and is renumbered below.)
                    if not ch["verses"]:
                        ch["chapterName"] = text.strip(" ।") or ch["chapterName"]; ch["startPage"] = pno
                    else:
                        issues.append(f"p{pno}: chapter title {n} repeated, kept in the same chapter")
                    continue
                close_group()
                flush_unnumbered("chapter title")
                # a table of contents lists "अध्याय १ ... अध्याय ६०" as headings with no verses: the real heading replaces that entry
                chapters[:] = [c for c in chapters if not (c["chapter"] == n and not c["verses"])]
                if any(c["chapter"] == n for c in chapters):
                    # a misread number would make two chapters share one file and the later one would overwrite the earlier
                    fixed = next_free((ch["chapter"] if ch else n) + 1)
                    issues.append(f"p{pno}: chapter title read as {n} but {n} already exists, numbered {fixed} (check): {text}")
                    n = fixed; note = "number-changed"
                    chapters[:] = [c for c in chapters if not (c["chapter"] == n and not c["verses"])]
                ch = {"chapter": n, "chapterName": text.strip(" ।"), "verses": [], "startPage": pno}
                if note:
                    ch["numberNote"] = note
                chapters.append(ch)
                heading = None
            elif ch is None:
                continue                                   # front matter before adhyaya 1
            elif kind == "section_heading":
                close_group()
                flush_unnumbered("section heading")            # an unnumbered passage before a new heading is complete
                heading = text.strip(" ।") or None
            elif kind == "mula":
                if not ranged or group["done"]:          # a commentary still running over the page is not cut here
                    close_group()
                ahead = [header_at[p] for p in range(pno + 1, pno + 4) if p in header_at]
                same_adhyaya = ch["chapter"] in running and ch["chapter"] in ahead and max(ahead) <= ch["chapter"]
                if not same_adhyaya and num == 1 and max([v["number"] for v in ch["verses"] if v["number"] is not None], default=0) >= 8:
                    # verse numbering starts again at 1 inside a long chapter: the next adhyaya's heading was not recognised
                    n = next_free(ch["chapter"] + 1)
                    chapters[:] = [c for c in chapters if not (c["chapter"] == n and not c["verses"])]
                    ch = {"chapter": n, "chapterName": f"Adhyaya {n}", "verses": [], "startPage": pno, "numberNote": "split-by-verse-numbers"}
                    chapters.append(ch); heading = None
                    issues.append(f"p{pno}: verse numbers restarted at 1, started chapter {n} here (heading not recognised; check)")
                if not mula_buf:
                    mula_pages = [pno]
                elif pno not in mula_pages:
                    mula_pages.append(pno)
                mula_buf = _join(mula_buf, text)
                bx = raw.get("box")
                if isinstance(bx, list) and len(bx) == 4 and all(isinstance(x, (int, float)) for x in bx):
                    mula_boxes.append({"page": pno, "box": [max(0, min(1000, int(x))) for x in bx]})
                if num is not None or raw.get("end"):          # "end": marked by hand as the last block of a unit
                    ch["verses"].append({"number": int(num) if num is not None else None, "mula": mula_buf.strip(), "tika": "",
                                         "heading": heading, "pages": mula_pages, "boxes": mula_boxes,
                                         "flags": [] if num is not None else ["prose"]})
                    mula_buf, mula_pages, mula_boxes, heading = "", [], [], None
            elif kind == "tika" and grouped:
                if mula_buf.strip():
                    flush_unnumbered("its commentary")
                if group["ch"] is not ch:
                    group.update(ch=ch, **{"from": 0})
                group["done"] = group["done"] or num is not None or bool(group_tika.MARK.search(text))
                for part, piece in group_tika.split_tika(text, group["part"]):
                    group[part] = _join(group[part], piece)
                    group["part"] = part
            elif kind == "tika" and num is None and follows:
                # a commentary printed right after its verse WITHOUT repeating the verse number (commentary mode)
                if mula_buf.strip():                       # an unnumbered passage (prose) is complete: this commentary explains it
                    tika_buf = _join(tika_buf, text); flush_unnumbered("its commentary")
                elif ch["verses"]:
                    last = ch["verses"][-1]
                    last["tika"] = _join(last["tika"], text) if last["tika"] else text.strip()
                else:
                    issues.append(f"p{pno}: commentary before any verse of adhyaya {ch['chapter']}: {text[:60]}")
            elif kind == "tika":
                tika_buf = _join(tika_buf, text)
                if num is not None:
                    target = next((v for v in reversed(ch["verses"]) if v["number"] == int(num)), None)
                    if target is None:
                        issues.append(f"Adhyaya {ch['chapter']}: tika ॥{num}॥ has no matching mula (pdf p{pno})")
                    elif target["tika"]:
                        target["tika"] = _join(target["tika"], tika_buf)
                    else:
                        target["tika"] = tika_buf.strip()
                    tika_buf = ""
            elif kind == "colophon":
                close_group()
                flush_unnumbered("colophon")
                ch.setdefault("colophons", []).append(text)
        # page boundary: nothing to do; buffers carry over so split verses join up

    close_group()
    flush_unnumbered("end of book")
    if tika_buf.strip() and ch:
        issues.append(f"Adhyaya {ch['chapter']}: trailing tika without number: {tika_buf[:60]}...")

    empty = sorted(c["chapter"] for c in chapters if not c["verses"])
    if empty:
        issues.append(f"left out, no verses found (usually table-of-contents entries): chapters {', '.join(map(str, empty))}")
    chapters[:] = sorted((c for c in chapters if c["verses"]), key=lambda c: c["chapter"])
    _finish_notes(chapters, fn_text, issues)
    if chapters:
        have = {c["chapter"] for c in chapters}
        absent = [i for i in range(1, max(have) + 1) if i not in have]
        if absent:
            issues.append(f"chapters not found in the book: {', '.join(map(str, absent))} (no heading and no verse restart gave a sign of them)")
    # quality checks per chapter
    chapters_dir.mkdir(parents=True, exist_ok=True)
    for old in chapters_dir.glob("chapter-*.json"):      # files of an earlier assemble must not be pushed again
        old.unlink()
    for c in chapters:
        nums = [v["number"] for v in c["verses"] if v["number"] is not None]
        prev = 0
        for v in c["verses"]:
            if "prose" not in v["flags"]:
                for f in meter.check_mula(v["mula"], numbered=v["number"] is not None):
                    if f not in v["flags"]:
                        v["flags"].append(f)
                        issues.append(f"Adhyaya {c['chapter']}: verse {v['number']}: {f} (pdf p{v['pages']})")
            n = v["number"]
            for pg in v["pages"]:                        # what the second read found on the verse's page(s)
                pj = pages_dir / f"p{int(pg):04d}.json"
                found = json.loads(pj.read_text(encoding="utf-8")).get("checks") or {} if pj.exists() else {}
                for old, new in found.get("fixes", []):
                    note = f"second-read: {old} → {new}"
                    if new in v["mula"] and note not in v["flags"]:
                        v["flags"].append(note)
                for first, last in found.get("ranges", []):
                    if n == last and first == prev + 1:
                        v["range"] = f"{first}-{last}"
            if n is None:
                continue
            if n != prev + 1 and not v.get("range"):
                kind = "duplicate/backwards" if n <= prev else "gap"
                v["flags"].append(f"sequence-{kind}")
                issues.append(f"Adhyaya {c['chapter']}: verse {n} after {prev} ({kind}, pdf p{v['pages']})")
            prev = max(prev, n)
            if not (v["tika"] or v.get("teeka") or v.get("coveredBy")) and not nocomm:
                v["flags"].append("missing-tika")
                issues.append(f"Adhyaya {c['chapter']}: verse {n} has no tika (pdf p{v['pages']})")
        c["verseCount"] = len(c["verses"])
        c["flagged"] = sum(1 for v in c["verses"] if [f for f in v["flags"] if f != "prose"])
        (chapters_dir / f"chapter-{c['chapter']:02d}.json").write_text(
            json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")

    lines = [f"Adhyaya {c['chapter']} ({c['chapterName']}): {c['verseCount']} verses, "
             f"{c['flagged']} flagged, starts pdf p{c['startPage']}" for c in chapters]
    seen = [c["chapter"] for c in chapters]
    if seen != list(range(1, len(seen) + 1)):
        lines.append(f"WARNING: chapter sequence is {seen}")
    report = "\n".join(lines + ["", f"{len(issues)} issues:"] + issues)
    report_path.write_text(report, encoding="utf-8")
    if not quiet:
        print(report if len(issues) < 40 else "\n".join(lines) + f"\n{len(issues)} issues, see {report_path}")
    return chapters

# --------------------------------------------------------------------------------------------
# 4. push (Sanity)
# --------------------------------------------------------------------------------------------

def _key(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:12]


def to_sanity(c: dict, now: str, page_refs: dict | None = None) -> dict:
    """page_refs: {pdf page number: Sanity image asset id} for the review page's PDF viewer (optional)."""
    chn = c["chapter"]
    verses = []
    page_refs = page_refs or {}
    used_pages: set[int] = set()
    for i, v in enumerate(c["verses"]):
        n = v["number"]
        vid = n if n is not None else f"x{i}"
        notes = sorted(v.get("notes") or [], key=lambda x: (x["target"] != "mula", x["offset"]))
        mula_txt, mpos = _format_mula_marks(v["mula"], [x["offset"] for x in notes if x["target"] == "mula"])
        item = {
            "_key": _key(chn, vid, i),
            "_type": "verse",
            "shlokaId": BOOK["shlokaId"].format(ch=chn, v=vid),
            "citation": BOOK["citation"].format(ch=chn, v=v.get("range") or vid),
            "isGrouped": False,
            "mula": mula_txt,
        }
        if n is not None:
            item["verseNumber"] = n
        if WRITE_HEADINGS and v.get("heading"):
            item["heading"] = v["heading"]
        tika_key = _key(chn, vid, i, "hi")
        if v.get("tika"):
            # The book's own printed commentary = ORIGINAL text. Deliberately NOT marked auto/AI, so the daily
            # enrichment job never treats it as a machine draft and the translation reviewer never deletes it.
            item["translations"] = [{
                "_key": tika_key,
                "_type": "translation",
                "language": BOOK["translationLanguage"],
                "author": BOOK["translationAuthor"] or "Original commentary",
                "text": v["tika"],
            }]
        if v.get("teeka"):
            item["teekas"] = [{"_key": _key(chn, vid, i, "tk"), "_type": "teeka", "name": BOOK.get("teekaName") or "Sanskrit teeka",
                               "author": BOOK.get("teekaAuthor") or "", "text": v["teeka"]}]
        fns, mi = [], 0
        for j, x in enumerate(notes):                    # footnotes: the mark sits after `offset` characters of mula or commentary
            if x["target"] == "mula":
                off, txt = mpos[mi], mula_txt; mi += 1
            else:
                off, txt = x["offset"], v.get(x["target"]) or ""
            fns.append({"_key": _key(chn, vid, i, f"fn{j}"), "_type": "verseFootnote", "target": x["target"], "offset": off,
                        "anchor": txt[max(0, off - 12):off], "mark": x["mark"], "text": x["text"]})
        if fns:
            item["footnotes"] = fns
        if v.get("refs"):
            item["sourceRefs"] = list(v["refs"])         # parallel-source citations printed after the verse
        pgs = [int(x) for x in (v.get("pages") or [])]
        used_pages.update(pgs)
        item["pdfMeta"] = {"page": pgs[0] if pgs else None, "pages": pgs, "tikaKey": tika_key,
                           "flags": list(v.get("flags") or []), "reviewStatus": "unreviewed",
                           "boxes": [{"_key": f"b{j}", **b} for j, b in enumerate(v.get("boxes") or [])],
                           "ocrMula": item["mula"], "ocrTika": v.get("tika") or ""}
        if v.get("covers"):
            item["pdfMeta"]["commentaryCovers"] = v["covers"]
        if v.get("coveredBy") is not None:
            item["pdfMeta"]["commentaryOn"] = v["coveredBy"]
        if v.get("heading"):
            item["pdfMeta"]["heading"] = v["heading"]       # small heading printed above the verse (shown in the review site)
        verses.append(item)
    return {
        "_id": BOOK["docId"].format(ch=chn),
        "_type": "chapter",
        "title": BOOK["chapterTitle"].format(ch=chn),
        "chapterName": c["chapterName"],
        "samhitaCode": BOOK["samhitaCode"],      # book name, language, source link: see the `granth-<CODE>` document
        "chapter": chn,
        **({"sthana": BOOK["sthana"]} if BOOK.get("sthana") else {}),
        "source": BOOK["source"],
        # NOT aiBatch: that belongs to the enrichment job and would be overwritten by it.
        "pdfImport": {"importedAt": now, "reviewStatus": "unreviewed", "verses": len(verses),
                      "flagged": c.get("flagged", 0),
                      "pages": [{"_key": f"p{n}", "page": n,
                                 "image": {"_type": "image", "asset": {"_type": "reference", "_ref": page_refs[n]}}}
                                for n in sorted(used_pages) if n in page_refs]},
        "verses": verses,
        **({"sections": [{"_key": f"s{k}", "_type": "verseSection", "title": sec["title"],
                          "verseStart": next((verses[i].get("verseNumber") for i in sec["idx"] if verses[i].get("verseNumber") is not None), None),
                          "verseEnd": next((verses[i].get("verseNumber") for i in reversed(sec["idx"]) if verses[i].get("verseNumber") is not None), None),
                          "shlokaIds": [verses[i]["shlokaId"] for i in sec["idx"]]} for k, sec in enumerate(c["sections"])]}
           if c.get("sections") else {}),
    }


class Sanity:
    API = "v2024-01-01"

    def __init__(self):
        import requests
        self.r = requests.Session()
        self.pid = os.environ.get("SANITY_PROJECT_ID")
        self.ds = os.environ.get("SANITY_DATASET", "production")
        tok = os.environ.get("SANITY_TOKEN")
        if not (self.pid and tok):
            sys.exit("Set SANITY_PROJECT_ID, SANITY_DATASET and SANITY_TOKEN")
        self.r.headers["Authorization"] = f"Bearer {tok}"
        self.base = f"https://{self.pid}.api.sanity.io/{self.API}/data"

    def get(self, doc_id: str) -> dict | None:
        res = self.r.get(f"{self.base}/doc/{self.ds}/{doc_id}", timeout=60)
        res.raise_for_status()
        docs = res.json().get("documents", [])
        return docs[0] if docs else None

    def query(self, groq: str, params: dict | None = None):
        res = self.r.get(f"https://{self.pid}.api.sanity.io/{self.API}/data/query/{self.ds}",
                         params={"query": groq, **{f"${k}": json.dumps(v) for k, v in (params or {}).items()}}, timeout=90)
        res.raise_for_status()
        return res.json().get("result")

    def upload_image(self, data: bytes, filename: str) -> str:
        res = self.r.post(f"https://{self.pid}.api.sanity.io/{self.API}/assets/images/{self.ds}",
                          params={"filename": filename}, data=data, headers={"Content-Type": "image/jpeg"}, timeout=180)
        if res.status_code >= 400:
            raise RuntimeError(f"image upload {res.status_code}: {res.text[:300]}")
        return res.json()["document"]["_id"]

    def mutate(self, muts: list):
        res = self.r.post(f"{self.base}/mutate/{self.ds}", json={"mutations": muts}, timeout=180)
        if res.status_code >= 400:
            raise RuntimeError(f"{res.status_code}: {res.text[:500]}")

    def replace(self, doc: dict):
        res = self.r.post(f"{self.base}/mutate/{self.ds}?returnIds=true",
                          json={"mutations": [{"createOrReplace": doc}]}, timeout=120)
        if res.status_code >= 400:
            raise RuntimeError(f"{res.status_code}: {res.text[:500]}")


def upload_pages(sanity: "Sanity", pages_dir: Path, wanted: set[int]) -> dict:
    """Downscale the page scans and upload them once, so the review page can show the PDF page next to the text.
    Settings: PDF_VIEWER=on|off, PDF_VIEWER_WIDTH (default 1500 px). Returns {page: asset id}."""
    if os.environ.get("PDF_VIEWER", "on").lower() == "off":
        return {}
    from PIL import Image
    width = int(os.environ.get("PDF_VIEWER_WIDTH", "1500"))
    mapf = pages_dir.parent / "page_assets.json"
    done = json.loads(mapf.read_text()) if mapf.exists() else {}
    todo = sorted(n for n in wanted if str(n) not in done)
    if todo:
        print(f"viewer: uploading {len(todo)} page image(s)", flush=True)
    for n in todo:
        src = next((s for s in (pages_dir / f"p{n:04d}.jpg", pages_dir / f"p{n:04d}.png") if s.exists()), None)
        if not src:
            print(f"viewer: page {n} has no image file (embedded as PDF), skipped"); continue
        im = Image.open(src).convert("RGB")
        if im.width > width:
            im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=72, optimize=True)
        done[str(n)] = sanity.upload_image(buf.getvalue(), f"page-{n:04d}.jpg")
        mapf.write_text(json.dumps(done))
    return {int(k): v for k, v in done.items() if int(k) in wanted}


# --------------------------------------------------------------------------------------------
# Page store for the "Map pages" tool of the review site.
#   publish_pages: every OCR page (picture + all text blocks) is copied to Sanity as a `pdfPage` document, once
#                  (createIfNotExists: a page you edited is never overwritten). So nothing that was read is lost,
#                  even when the GitHub cache is gone, and the review site can show it.
#   pull_manual_pages: pages you corrected by hand on the review site come back into the cache before the chapters are
#                  built; the AI never reads such a page again.
# --------------------------------------------------------------------------------------------
BLOCK_KINDS = ("chapter_title", "section_heading", "mula", "tika", "colophon", "footnote", "reference", "other")


def _page_blocks(raw_blocks: list, page: int, code: str) -> list[dict]:
    out = []
    for i, b in enumerate(raw_blocks or []):
        kind = b.get("kind") if b.get("kind") in BLOCK_KINDS else "other"
        item = {"_key": _key(code, page, i, "b"), "kind": kind, "text": devanagari_for(kind, str(b.get("text") or ""))}
        if b.get("number") is not None:
            try: item["number"] = int(b["number"])
            except (TypeError, ValueError): pass
        if b.get("end"):
            item["end"] = True
        bx = b.get("box")
        if isinstance(bx, list) and len(bx) == 4 and all(isinstance(x, (int, float)) for x in bx):
            item["box"] = [int(x) for x in bx]
        out.append(item)
    return out


def publish_pages(name: str, pages_dir: Path) -> int:
    """Copies every read page that is not in Sanity yet. Returns how many were added."""
    if not (os.environ.get("SANITY_PROJECT_ID") and os.environ.get("SANITY_TOKEN")):
        return 0
    code = BOOK["samhitaCode"]
    sanity = Sanity()
    have = {int(x) for x in (sanity.query('*[_type=="pdfPage" && samhitaCode==$c].page', {"c": code}) or [])}
    files = [f for f in sorted(pages_dir.glob("p*.json")) if int(f.stem[1:]) not in have]
    if not files:
        return 0
    assets = upload_pages(sanity, pages_dir, {int(f.stem[1:]) for f in files})
    docs = []
    for f in files:
        n = int(f.stem[1:]); data = json.loads(f.read_text(encoding="utf-8"))
        blocks = _page_blocks(data.get("blocks"), n, code)
        doc = {"_id": f"pdfpage-{code}-{n:04d}", "_type": "pdfPage", "samhitaCode": code, "bookKey": name, "page": n,
               "blocks": blocks, "ocrBlocks": blocks, "manual": False, "manualRev": 0}
        if data.get("printedPageNumber") is not None:
            doc["printedPage"] = data["printedPageNumber"]
        if assets.get(n):
            doc["image"] = {"_type": "image", "asset": {"_type": "reference", "_ref": assets[n]}}
        docs.append({"createIfNotExists": doc})
    for i in range(0, len(docs), 40):
        sanity.mutate(docs[i:i + 40])
    print(f"[{name}] map tool: {len(docs)} page(s) sent to Sanity (review site > PDF review > Map pages)", flush=True)
    return len(docs)


def pull_manual_pages(pages_dir: Path) -> int:
    """Brings pages edited by hand on the review site back into the cache. Returns how many changed."""
    if not (os.environ.get("SANITY_PROJECT_ID") and os.environ.get("SANITY_TOKEN")):
        return 0
    try:
        docs = Sanity().query('*[_type=="pdfPage" && samhitaCode==$c && manual==true]{page, blocks, manualRev, printedPage}',
                              {"c": BOOK["samhitaCode"]}) or []
    except Exception as e:
        print(f"map tool: could not ask Sanity for hand-mapped pages ({str(e)[:100]})"); return 0
    changed = 0
    for d in docs:
        f = pages_dir / f"p{int(d['page']):04d}.json"
        cur = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        if cur.get("_manual") and cur.get("_manualRev") == d.get("manualRev"):
            continue
        data = {"_page": int(d["page"]), "_manual": True, "_manualRev": d.get("manualRev"), "_sha1": cur.get("_sha1", ""),
                "printedPageNumber": d.get("printedPage"), "startsMidBlock": False, "uncertain": [],
                "blocks": [{k: v for k, v in b.items() if k in ("kind", "text", "number", "end", "box")} for b in d.get("blocks") or []]}
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        changed += 1
    if changed:
        print(f"map tool: {changed} page(s) corrected by hand are used instead of the AI read", flush=True)
    return changed


def push(chapters_dir: Path, commit: bool, force: bool, draft: bool, only: set[int] | None):
    files = sorted(f for f in chapters_dir.glob("chapter-*.json") if not f.name.endswith(".sanity.json"))
    if not files:
        sys.exit("No chapter JSON; run assemble first")
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    sanity = Sanity() if commit else None
    for f in files:
        c = json.loads(f.read_text(encoding="utf-8"))
        if only and c["chapter"] not in only:
            continue
        refs = {}
        if commit:
            refs = upload_pages(sanity, chapters_dir.parent / "pages", {int(x) for v in c["verses"] for x in (v.get("pages") or [])})
        doc = to_sanity(c, now, refs)
        if draft:
            doc["_id"] = "drafts." + doc["_id"]
        preview = chapters_dir / f"{f.stem}.sanity.json"
        preview.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        if not commit:
            print(f"dry run: {doc['_id']} ({len(doc['verses'])} verses) -> {preview.name}")
            continue
        existing = sanity.get(doc["_id"])
        if existing and not force:
            status = (existing.get("pdfImport") or {}).get("reviewStatus")
            enriched = any((v.get("sandhiviccheda") or v.get("anvaya")) for v in existing.get("verses") or [])
            edited = any((v.get("pdfMeta") or {}).get("editedBy") for v in existing.get("verses") or [])
            if status != "unreviewed" or enriched or edited:
                why = ("already enriched (sandhi/anvaya present)" if enriched else
                       "a reviewer has edited it" if edited else f"review status: {status or 'not from a PDF import'}")
                print(f"SKIP {doc['_id']}: already exists ({why}). Use --force to overwrite.")
                continue
        if existing:                                   # keep a copy of what is being replaced
            bk = chapters_dir.parent / "backups"; bk.mkdir(exist_ok=True)
            (bk / f"{existing['_id'].replace('.', '_')}-{now.replace(':', '')}.json").write_text(json.dumps(existing, ensure_ascii=False), encoding="utf-8")
        sanity.replace(doc)
        print(f"{'replaced' if existing else 'created'} {doc['_id']} ({len(doc['verses'])} verses)")
        if not draft:                                  # a live push makes an older importer draft of this chapter stale (it would hide the new copy)
            old = sanity.get("drafts." + doc["_id"])
            if old and old.get("pdfImport") and not any((v.get("pdfMeta") or {}).get("editedBy") for v in old.get("verses") or []):
                sanity.mutate([{"delete": {"id": "drafts." + doc["_id"]}}])
                print(f"removed the older draft of {doc['_id']}")
    # chapters of this book that an older import wrote and the latest build no longer has (e.g. a duplicate "Adhyaya 25"): remove them,
    # but never anything a reviewer touched, and never after a partial import
    partial = only or BOOK.get("firstPage") or BOOK.get("lastPage") or BOOK.get("mode") == "commentary" or BOOK.get("sthanaFixed")
    if commit and not draft and not partial:
        try:                                           # best effort: a problem here must never fail the push itself
            built = {BOOK["docId"].format(ch=json.loads(f.read_text(encoding="utf-8"))["chapter"]) for f in files}
            olds = sanity.query('*[_type=="chapter" && samhitaCode==$c && defined(pdfImport) && pdfImport.reviewStatus=="unreviewed" && !(_id in path("drafts.**"))]'
                                '{_id, sthana, "edited": count(verses[defined(pdfMeta.editedBy)]), "enriched": count(verses[defined(sandhiviccheda) || defined(anvaya)])}',
                                {"c": BOOK["samhitaCode"]}) or []
            for old in olds:
                if old["_id"] in built or old.get("edited") or old.get("enriched") or (old.get("sthana") or None) != (BOOK.get("sthana") or None):
                    continue
                sanity.mutate([{"delete": {"id": old["_id"]}}, {"delete": {"id": "drafts." + old["_id"]}}])
                print(f"removed {old['_id']}: an older import chapter that is not in the latest build")
        except Exception as e:
            print(f"could not check for older chapters ({str(e)[:100]}); nothing was removed")



# --------------------------------------------------------------------------------------------
# Books from a LINK (Internet Archive, Google Drive, any direct PDF URL). No JSON to write:
# a book is just "Name | link" in links.txt, or the url + name boxes of the workflow.
# --------------------------------------------------------------------------------------------

def _non_latin(s: str) -> bool:
    """True when the name has letters outside plain English letters (Devanagari, Kannada ...)."""
    return any(ord(c) > 127 and unicodedata.category(c).startswith("L") for c in s)


def _name_hash(s: str) -> str:
    return hashlib.sha1(unicodedata.normalize("NFC", s.strip()).encode("utf-8")).hexdigest()[:8]


def _int_or_none(v) -> int | None:
    v = str(v or "").strip()
    return int(v) if v.isdigit() else None


def slugify(s: str) -> str:
    """ID of a book. The review site (functions/api/import) must use the same rule."""
    base = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "book"
    # a Devanagari etc. name has no English letters to tell it apart, so a short fingerprint of the name is added
    return f"{base}-{_name_hash(s)}" if _non_latin(s) else base


LEGACY_SHARED = "book"       # old ID that every non-English name got: several books were mixed in it, so it is never processed


def _source_dir(slug: str, url: str) -> Path:
    return _cache("_old") / f"{slug}-{hashlib.sha1(url.encode('utf-8')).hexdigest()[:8]}"


def _switch_source(slug: str, old_url: str, new_url: str):
    """The same book name now points to another PDF: put the old pages and download aside (nothing is deleted)."""
    import shutil
    live, pdf = _cache(slug), _cache("_downloads") / f"{slug}.pdf"
    aside = _source_dir(slug, old_url)
    if live.exists():
        shutil.rmtree(aside, ignore_errors=True)
        aside.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(live), str(aside))
    pdf.unlink(missing_ok=True)
    back = _source_dir(slug, new_url)
    if back.exists():
        shutil.move(str(back), str(live))


def reuse_pages(slug: str, pages_dir: Path) -> int:
    """A page picture that was already read before (under the old shared ID, or an earlier link) is not read again."""
    todo = [p for p in pages_dir.iterdir() if p.suffix in (".jpg", ".png", ".pdf") and not p.with_suffix(".json").exists()]
    if not todo:
        return 0
    known = {}
    for d in [_cache(LEGACY_SHARED), *_cache("_old").glob("*")]:
        for f in (d / "pages").glob("p*.json"):
            try:
                sha = json.loads(f.read_text(encoding="utf-8")).get("_sha1")
            except (OSError, ValueError):
                continue
            if sha:
                known[sha] = f
    n = 0
    for p in todo:
        f = known.get(hashlib.sha1(p.read_bytes()).hexdigest()) if known else None
        if f:
            data = json.loads(f.read_text(encoding="utf-8"))
            data["_page"] = int(p.stem[1:])
            p.with_suffix(".json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            n += 1
    if n:
        print(f"[{slug}] {n} page(s) were already read earlier; reused (no AI quota used)")
    return n


def make_book(name: str, url: str, language: str = "Hindi", code: str = "", sthana: int | None = None,
              first_page: int | None = None, last_page: int | None = None) -> dict:
    """Book settings from just a name: matched against your Studio structure (catalog.json) when possible,
    so chapters land in the right place in the Studio and get the right Sanskrit name."""
    cat = catalog.match(name, code)
    if code and cat and cat["code"].upper() != code.strip().upper():
        cat = None            # an explicit code that is not in the catalog = a NEW book: the name must never pick another (e.g. AH) for it
    words = re.findall(r"[A-Za-z]+", name) or ["BOOK"]
    initials = "".join(w[0] for w in words).upper() if len(words) > 1 else words[0][:3].upper()
    if not cat and not code.strip() and _non_latin(name):     # otherwise two such books would overwrite each other's chapters
        words = ["".join(words).upper() + _name_hash(name).upper()]
        initials = words[0]
    code = (cat["code"] if cat else (code.strip().upper() or "".join(words).upper()))
    book = {"url": url, "samhita": (cat["en"] if cat else name), "samhitaSanskrit": cat["sa"] if cat else "", "samhitaCode": code,
            "source": url, "translationLanguage": language, "translationAuthor": "",
            "docId": "chapter-" + code + "-{ch:02d}", "shlokaId": initials + ".{ch}.{v}",
            "citation": initials + " {ch}.{v}", "chapterTitle": "Adhyaya {ch}", "writeHeadings": False,
            "inCatalog": bool(cat)}
    if sthana:                    # explicit sthana: ids carry it, so adhyaya 1 of two sthanas never overwrite each other
        sthana = int(sthana); ini = book["samhitaCode"]
        book.update(sthana=sthana, sthanaFixed=True, docId=f"chapter-{ini}-S{sthana}-" + "{ch:02d}",
                    shlokaId=f"{ini}.{sthana}." + "{ch}.{v}", citation=f"{ini} {sthana}." + "{ch}.{v}")
    elif cat and not cat.get("flat"):
        book["sthana"] = 1        # the Studio lists this book by sthana; imported chapters go to the first one
    if first_page:
        book["firstPage"] = int(first_page)
    if last_page:
        book["lastPage"] = int(last_page)
    return book


def _generated_dir() -> Path:
    d = Path(os.environ.get("CACHE_DIR", ".pdf_cache")) / "_books"
    d.mkdir(parents=True, exist_ok=True)
    return d


def add_book(name: str, url: str, language: str = "Hindi", code: str = "", mode: str = "", author: str = "", first_sthana: str = "",
             sthana: int | None = None, first_page: int | None = None, last_page: int | None = None) -> str:
    slug = slugify(name)
    f = _generated_dir() / f"{slug}.json"
    book = make_book(name, url, language, code, sthana, first_page, last_page)
    if mode == "commentary":
        if not code.strip():
            sys.exit("commentary mode needs --code: the code of the book that already exists in Sanity (e.g. AH)")
        book.update(mode="commentary", samhita=name, samhitaCode=code.strip(), translationAuthor=author.strip() or name,
                    translationLanguage=language or "Sanskrit")
    if str(first_sthana).strip().isdigit():          # which sthana the PDF starts in, if its titles do not say (any import mode)
        book["firstSthana"] = int(first_sthana)
    if f.is_file():
        old_url = json.loads(f.read_text(encoding="utf-8")).get("url") or ""
        if old_url and url and old_url != url:
            _switch_source(slug, old_url, url)
    f.write_text(json.dumps(book, ensure_ascii=False, indent=2), encoding="utf-8")
    where = f"Studio code {book['samhitaCode']}" + ("" if book["inCatalog"] else " (NOT in structure.ts: it will show under 'Unlisted books')")
    rng = f"; pages {book.get('firstPage', 1)}-{book.get('lastPage', 'end')}" if (first_page or last_page) else ""
    print(f"added book '{name}' ({slug}) <- {url}; {where}" + (f"; sthana {book['sthana']}" if sthana else "") + rng)
    return slug


def read_links(path: Path = Path("links.txt")):
    """links.txt lines:  Book name | https://...  [| STUDIO_CODE] [| lang=Sanskrit] [| sthana=2] [| pages=147-300]
    [| mode=commentary] [| author=Name] [| firststhana=1]   ('#' starts a comment). A bare link works too."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [x.strip() for x in line.split("|")]
        if len(parts) == 1 and parts[0].startswith("http"):
            url = parts[0]; name = slugify(url.rstrip("/").split("/")[-1]).replace("-", " ").title(); rest = []
        elif len(parts) >= 2:
            name, url, rest = parts[0], parts[1], parts[2:]
        else:
            continue
        code, extra = "", {}
        for x in rest:
            if "=" in x:
                k, _, v = x.partition("="); extra[k.strip().lower()] = v.strip()
            elif x and not code:
                code = x
        first = last = None
        if extra.get("pages"):
            a, _, b = extra["pages"].replace(" ", "").partition("-")
            first, last = _int_or_none(a), _int_or_none(b)
        if url.startswith("http"):
            add_book(name, url, extra.get("lang") or extra.get("language") or "Hindi", code, extra.get("mode", ""), extra.get("author", ""),
                     extra.get("firststhana", ""), _int_or_none(extra.get("sthana")), first, last)


def resolve_url(url: str) -> str:
    """Turn a page link into a direct PDF link."""
    import requests
    m = re.search(r"archive\.org/(?:details|download)/([^/?#]+)", url)
    if m and not url.lower().split("?")[0].endswith(".pdf"):
        ident = m.group(1)
        meta = requests.get(f"https://archive.org/metadata/{ident}", timeout=60).json()
        pdfs = [f for f in meta.get("files", []) if f.get("name", "").lower().endswith(".pdf")]
        if not pdfs:
            sys.exit(f"archive.org item {ident} has no PDF file")
        # the original upload, not the derived text-only / "_text" version
        pdfs.sort(key=lambda f: (f.get("source") != "original", "_text" in f["name"], -int(f.get("size") or 0)))
        return f"https://archive.org/download/{ident}/{requests.utils.quote(pdfs[0]['name'])}"
    m = re.search(r"drive\.google\.com/file/d/([^/?#]+)", url) or re.search(r"drive\.google\.com/.*[?&]id=([^&]+)", url)
    if m:
        return f"https://drive.google.com/uc?export=download&id={m.group(1)}"
    return url


def fetch_pdf(url: str, dest: Path) -> Path:
    import requests
    if dest.is_file() and dest.stat().st_size > 1000:
        print(f"download: using cached {dest}"); return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    direct = resolve_url(url)
    print(f"download: {direct}", flush=True)
    sess = requests.Session()
    sess.headers["User-Agent"] = "Mozilla/5.0 samhita-pdf-automation"
    r = sess.get(direct, stream=True, timeout=120, allow_redirects=True)
    if "text/html" in r.headers.get("content-type", "") and "drive.google" in direct:   # large-file confirm page
        tok = re.search(r"confirm=([0-9A-Za-z_-]+)", r.text) or re.search(r'name="confirm" value="([^"]+)"', r.text)
        r = sess.get(direct + "&confirm=" + (tok.group(1) if tok else "t"), stream=True, timeout=120)
    r.raise_for_status()
    tmp = dest.with_suffix(".part")
    with open(tmp, "wb") as f:
        for chunk in r.iter_content(1 << 20):
            f.write(chunk)
    if tmp.read_bytes()[:5] != b"%PDF-":
        tmp.unlink(); sys.exit(f"{url} did not give a PDF (private or login page?). Use a public link.")
    tmp.replace(dest)
    print(f"download: {dest.stat().st_size / 1e6:.1f} MB")
    return dest


def pdf_for(name: str) -> Path | None:
    """The book's PDF: pdfs/ folder file, else download from its link."""
    local = Path(BOOK.get("pdf") or f"pdfs/{name}.pdf")
    if local.is_file():
        return local
    if BOOK.get("url"):
        return fetch_pdf(BOOK["url"], Path(os.environ.get("CACHE_DIR", ".pdf_cache")) / "_downloads" / f"{name}.pdf")
    return None

# --------------------------------------------------------------------------------------------
# Import tracker: one small `pdfImportJob-<book>` document per book in Sanity, so the review site ("My imports" tab)
# can show every requested PDF with its status, pages read and the link to open it. Best effort: it never stops a run.
# --------------------------------------------------------------------------------------------

def report_job(name: str, status: str, **fields):
    """status: queued | downloading | reading | waiting (quota) | assembling | pushed | needs-map | error"""
    if not (os.environ.get("SANITY_PROJECT_ID") and os.environ.get("SANITY_TOKEN")):
        return
    try:
        run_id, repo = os.environ.get("GITHUB_RUN_ID", ""), os.environ.get("GITHUB_REPOSITORY", "")
        doc_id = f"pdfImportJob-{slugify(name)}"
        now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        s = fields.pop("_sanity", None) or Sanity()
        sets = {"status": status, "updatedAt": now, "book": BOOK.get("samhita") or name, "code": BOOK.get("samhitaCode", ""),
                "sourceUrl": BOOK.get("url") or BOOK.get("source") or "", "language": BOOK.get("translationLanguage", ""),
                "inCatalog": bool(BOOK.get("inCatalog", True))}
        if run_id and repo:
            sets["lastRunUrl"] = f"https://github.com/{repo}/actions/runs/{run_id}"
        sets.update({k: v for k, v in fields.items() if v is not None})
        s.mutate([{"createIfNotExists": {"_id": doc_id, "_type": "pdfImportJob", "name": name, "slug": slugify(name), "requestedAt": now}},
                  {"patch": {"id": doc_id, "set": sets}}])
    except Exception as e:                                   # tracking must never break the import
        print(f"[{name}] import tracker not updated ({str(e)[:100]})")


# --------------------------------------------------------------------------------------------
# Commentary mode: a PDF that holds the ORIGINAL verses plus another author's commentary (e.g. Hridayabodhika on Ashtanga
# Hridaya) is attached to the chapters that ALREADY exist in Sanity. Nothing of the existing verses is rewritten: only one
# new `translation` entry (author = the commentary's name) is added per matching verse, or that same entry is refreshed
# on a re-run. A verse is matched by sthana + chapter + verse number AND by comparing the printed verse with the stored
# one, so an edition with different numbering is reported, never attached to the wrong verse.
# --------------------------------------------------------------------------------------------

DEFAULT_STHANA_WORDS = {1: ["सूत्रस्थान"], 2: ["शारीरस्थान", "शारीरस्थ"], 3: ["निदानस्थान"], 4: ["चिकित्सास्थान", "चिकित्स्यस्थान"],
                        5: ["कल्पसिद्धि", "कल्पस्थान"], 6: ["उत्तरस्थान", "उत्तरतन्त्र"]}


def _sthana_words() -> dict:
    custom = BOOK.get("sthanaWords")
    return {int(k): list(v) for k, v in custom.items()} if custom else DEFAULT_STHANA_WORDS


def split_by_sthana(pages_dir: Path, work: Path) -> list[dict]:
    """Cut the OCR pages into one part per sthana (chapter numbers restart at 1 in every sthana).
    A new part starts at a chapter title numbered 1 that follows a chapter with verses; a table of contents has no verses
    between its titles, so it never starts a part. Force the cut pages with "sthanaStartPages": {"2": 111, ...} in the book file."""
    import shutil
    pages = sorted(pages_dir.glob("p*.json"), key=lambda q: int(q.stem[1:]))
    data = [json.loads(q.read_text(encoding="utf-8")) for q in pages]
    forced = {int(pg): int(st) for st, pg in (BOOK.get("sthanaStartPages") or {}).items()}
    cuts: list[tuple[int, int]] = []                     # (index in data, block index) where a new part starts
    prev_n, seen_verse = None, False
    for pi, pg in enumerate(data):
        pno = pg.get("_page", int(pages[pi].stem[1:]))
        if pno in forced:
            cuts.append((pi, 0)); prev_n, seen_verse = None, False
        for bi, raw in enumerate(pg.get("blocks", [])):
            b = _normalise_block(raw)
            if b["kind"] in ("mula", "tika") and b["text"].strip():
                seen_verse = True
            elif b["kind"] == "chapter_title":
                n = _chapter_number(b["text"], b.get("number"))
                if n is None:
                    continue
                if prev_n is not None and n == prev_n and (_RUN_HDR_START.match(b["text"].strip()) or "]" in b["text"]):
                    continue                                  # running header, not a new chapter
                if not forced and n == 1 and prev_n is not None and prev_n >= 2 and seen_verse:
                    cuts.append((pi, bi))
                prev_n, seen_verse = n, False
    shutil.rmtree(work, ignore_errors=True)
    bounds = [(0, 0)] + [c for c in cuts if c != (0, 0)] + [(len(data), 0)]
    parts = []
    for k in range(len(bounds) - 1):
        (p0, b0), (p1, b1) = bounds[k], bounds[k + 1]
        d = work / f"part{k + 1}"; d.mkdir(parents=True, exist_ok=True)
        text, nchap = "", 0
        for pi in range(p0, min(p1 + 1, len(data))):
            blocks = data[pi].get("blocks", [])
            lo = b0 if pi == p0 else 0
            hi = b1 if pi == p1 else len(blocks)
            if pi == p1 and b1 == 0:
                continue                                  # the next part starts at the top of this page
            sel = [x for j, x in enumerate(blocks) if lo <= j < hi or (x.get("kind") == "footnote" and (pi == p0 or pi == p1))]
            if not sel:
                continue
            pg = dict(data[pi]); pg["blocks"] = sel
            pno = pg.get("_page", int(pages[pi].stem[1:]))
            (d / f"p{pno}.json").write_text(json.dumps(pg, ensure_ascii=False), encoding="utf-8")
            for x in sel:
                if x.get("kind") in ("colophon", "chapter_title", "section_heading"):
                    text += " " + (x.get("text") or "")
                    nchap += x.get("kind") == "chapter_title"
        if nchap or any(d.iterdir()):
            parts.append({"dir": d, "text": text, "firstPage": min((int(q.stem[1:]) for q in d.glob("p*.json")), default=0)})
    # which sthana is each part? the word printed in its titles / colophons; else the next one after the previous part
    words, order = _sthana_words(), [int(x) for x in (BOOK.get("sthanaOrder") or sorted(_sthana_words()))]
    prev = None
    for part in parts:
        score = {st: sum(part["text"].count(w) for w in ws) for st, ws in words.items()}
        best = max(score, key=score.get) if score and max(score.values()) else None
        if best is None or best in [x.get("sthana") for x in parts if x is not part and x.get("sthana")]:
            first = int(BOOK.get("firstSthana") or order[0])
            best = first if prev is None else (order[order.index(prev) + 1] if prev in order and order.index(prev) + 1 < len(order) else None)
            part["how"] = "by order"
        else:
            part["how"] = "from the printed titles"
        part["sthana"] = best; prev = best
    return [x for x in parts if x.get("sthana")]


def _dev(s: str) -> str:
    """Only the Devanagari letters / matras: spaces, danda, verse numbers, footnote marks and OCR noise are ignored."""
    return re.sub(r"[^\u0900-\u0963\u0970-\u097F]", "", s or "")


def _sim(a: str, b: str) -> float:
    import difflib
    a, b = _dev(a), _dev(b)
    if min(len(a), len(b)) < 8:
        return 0.0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sum(m.size for m in sm.get_matching_blocks()) / min(len(a), len(b))


def commentary_key(code: str, author: str, shloka_id: str) -> str:
    return "cm" + hashlib.sha1(f"{code}|{author}|{shloka_id}".encode("utf-8")).hexdigest()[:12]


def _align_order(printed: list[dict], stored: list[dict], lo_num: float, lo_free: float) -> dict[int, int]:
    """printed verse index -> stored verse index, for books whose verse numbers were not read: inside one chapter the printed verses
    are lined up IN ORDER with the stored ones (best total text similarity; equal verse numbers add a bonus). A pair is accepted when
    it is sure (near-perfect text, or the same number with a fair text) or when it only has a weak text score but sits between two sure
    pairs in the same order (a run of up to 6: an OCR slip, not a different verse). A chapter of 3+ verses that lines up 1:1 (same
    number of verses, all in order, every text at least 50% alike) is accepted whole. Anything else stays unmatched."""
    n, k = len(stored), len(printed)
    if not n or not k:
        return {}
    cache: dict = {}

    def score(i, j):
        if (i, j) not in cache:
            s = _sim(printed[j].get("mula") or "", stored[i].get("mula") or "")
            same = printed[j].get("number") is not None and printed[j].get("number") == stored[i].get("verseNumber")
            cache[(i, j)] = (s + (0.15 if same else 0.0), s, same) if (s >= 0.45 or (same and s >= 0.3)) else None
        return cache[(i, j)]

    band = max(40, abs(n - k) + 25)
    dp = [[0.0] * (k + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        centre = i * k / n
        for j in range(1, k + 1):
            best = max(dp[i - 1][j], dp[i][j - 1])
            if abs(j - centre) <= band:
                sc = score(i - 1, j - 1)
                if sc:
                    best = max(best, dp[i - 1][j - 1] + sc[0])
            dp[i][j] = best
    pairs: list = []
    i, j = n, k
    while i > 0 and j > 0:
        sc = score(i - 1, j - 1) if abs(j - 1 - i * k / n) <= band else None
        if sc and abs(dp[i][j] - (dp[i - 1][j - 1] + sc[0])) < 1e-9:
            _, s, same = sc
            pairs.append([i - 1, j - 1, s, "sure" if (s >= lo_free or (same and s >= lo_num)) else "weak"])
            i -= 1; j -= 1
        elif dp[i][j] == dp[i - 1][j]:
            i -= 1
        else:
            j -= 1
    pairs.reverse()
    if n == k and n >= 3 and len(pairs) == n and all(q[0] == q[1] and q[2] >= 0.5 for q in pairs):
        return {q[1]: q[0] for q in pairs}
    a = 0
    while a < len(pairs):                                # blocks of pairs that follow each other in BOTH books
        e = a
        while e + 1 < len(pairs) and pairs[e + 1][0] == pairs[e][0] + 1 and pairs[e + 1][1] == pairs[e][1] + 1:
            e += 1
        x = a
        while x <= e:
            if pairs[x][3] != "weak":
                x += 1; continue
            y = x
            while y + 1 <= e and pairs[y + 1][3] == "weak":
                y += 1
            b_sure, a_sure = x > a and pairs[x - 1][3] == "sure", y < e and pairs[y + 1][3] == "sure"
            b_edge, a_edge = x == a and pairs[x][0] == 0 and pairs[x][1] == 0, y == e and pairs[y][0] == n - 1 and pairs[y][1] == k - 1
            # between two sure pairs, or between a sure pair and the chapter's own start / end: never between two edges (nothing sure)
            if y - x + 1 <= 6 and (b_sure or b_edge) and (a_sure or a_edge) and (b_sure or a_sure):
                for z in range(x, y + 1):
                    pairs[z][3] = "order"
            x = y + 1
        a = e + 1
    return {p[1]: p[0] for p in pairs if p[3] in ("sure", "order")}


def plan_attach(doc: dict, ch: dict, code: str, author: str, lang: str) -> dict:
    """Which verses of Sanity chapter `doc` get which commentary text. Pure function: no writes."""
    lo_num, lo_free = float(BOOK.get("matchMin", 0.55)), max(0.85, float(BOOK.get("matchMin", 0.55)))
    verses = doc.get("verses") or []
    chosen: dict[str, str] = {}                          # verse _key -> commentary text
    skipped: list[str] = []; no_comm = 0
    by_order: dict[int, int] = {}
    if os.environ.get("PDF_MATCH_BY_ORDER", "on").lower() != "off" and BOOK.get("matchByOrder", True):
        by_order = _align_order(ch["verses"], verses, lo_num, lo_free)       # for verses the number / near-perfect text cannot place
    deferred: list[tuple] = []
    for vi, v in enumerate(ch["verses"]):
        label = f"{ch['chapter']}.{v['number'] if v['number'] is not None else '(unnumbered)'}"
        if not (v.get("tika") or "").strip():
            no_comm += 1; continue
        cands = [(x, _sim(v["mula"], x.get("mula") or "")) for x in verses]
        pick = None
        if v["number"] is not None:
            same = [(x, sc) for x, sc in cands if x.get("verseNumber") == v["number"]]
            if len(same) == 1 and same[0][1] >= lo_num:
                pick = same[0][0]
        if pick is None:
            ranked = sorted(cands, key=lambda t: -t[1])
            if ranked and ranked[0][1] >= lo_free and (len(ranked) == 1 or ranked[0][1] - ranked[1][1] >= 0.1):
                pick = ranked[0][0]
        if pick is None:
            best = max((sc for _, sc in cands), default=0)
            msg = f"{label}: the printed verse does not match the stored one (best match {best:.0%})"
            if vi in by_order:
                deferred.append((v, by_order[vi], msg))
            else:
                skipped.append(msg)
            continue
        chosen[pick["_key"]] = (chosen[pick["_key"]] + "\n\n" + v["tika"]) if pick["_key"] in chosen else v["tika"]
    ordered = 0
    for v, mi, msg in deferred:                          # placed by order: only on a verse nothing else was attached to
        if verses[mi]["_key"] in chosen:
            skipped.append(msg)
        else:
            chosen[verses[mi]["_key"]] = v["tika"]; ordered += 1
    ops, same_already = [], 0
    byk = {x["_key"]: x for x in verses}
    for vk, text in chosen.items():
        x = byk[vk]; key = commentary_key(code, author, x.get("shlokaId") or vk)
        have = next((t for t in (x.get("translations") or []) if t.get("_key") == key), None)
        if have and have.get("text") == text:
            same_already += 1; continue
        ops.append({"verseKey": vk, "key": key, "text": text, "exists": bool(have), "hasList": bool(x.get("translations"))})
    return {"ops": ops, "matched": len(chosen), "already": same_already, "skipped": skipped, "noCommentary": no_comm, "byOrder": ordered}


def _mutations(doc_id: str, rev: str | None, ops: list[dict], author: str, lang: str) -> list[dict]:
    muts = []
    for i, o in enumerate(ops):
        base = f'verses[_key=="{o["verseKey"]}"].translations'
        patch: dict = {"id": doc_id}
        if i == 0 and rev:
            patch["ifRevisionID"] = rev
        if o["exists"]:
            patch["set"] = {f'{base}[_key=="{o["key"]}"].text': o["text"]}
        else:
            patch["setIfMissing"] = {base: []}
            patch["insert"] = {"after": f"{base}[-1]", "items": [
                {"_key": o["key"], "_type": "translation", "language": lang, "author": author, "text": o["text"]}]}
        muts.append({"patch": patch})
    return muts


def commentary_step(name: str, pages_dir: Path, out: Path, done: int, total: int, row: dict) -> int:
    commit = os.environ.get("COMMENTARY_COMMIT", "") == "1"
    code = BOOK["samhitaCode"]; author = BOOK.get("translationAuthor") or "Commentary"; lang = BOOK.get("translationLanguage") or "Sanskrit"
    try:
        sn = Sanity()
        parts = split_by_sthana(pages_dir, out / "segments")
        if not parts:
            report_job(name, "error", kind="commentary", message="No chapters were recognised in this PDF"); return 1
        lines = [f"Commentary '{author}' ({lang}) on {code}: {'WRITING' if commit else 'dry run, nothing written'}"]
        matched = already = nocomm = towrite = by_order = 0; skipped: list[str] = []; wrote_docs = 0; missing_ch: list[str] = []
        for part in parts:
            st = part["sthana"]
            lines.append(f"-- part from pdf p{part['firstPage']}: sthana {st} ({part['how']})")
            for ch in assemble(part["dir"], part["dir"] / "chapters", part["dir"] / "report.txt", quiet=True):
                tag = f"sthana {st} chapter {ch['chapter']}"
                rows_ = sn.query('*[_type=="chapter" && samhitaCode==$c && sthana==$s && chapter==$n && !(_id in path("drafts.**"))]._id',
                                 {"c": code, "s": st, "n": ch["chapter"]}) or []
                doc_id = rows_[0] if rows_ else f"chapter-{code}-{st}-{ch['chapter']}"
                doc = sn.get(doc_id)
                if not doc:
                    missing_ch.append(tag); lines.append(f"{tag}: no such chapter in Sanity ({doc_id}); skipped"); continue
                for target in (doc, sn.get("drafts." + doc_id)):          # an open draft must carry the commentary too
                    if not target:
                        continue
                    pl = plan_attach(target, ch, code, author, lang)
                    is_pub = target is doc
                    if is_pub:
                        matched += pl["matched"]; already += pl["already"]; nocomm += pl["noCommentary"]; towrite += len(pl["ops"]); by_order += pl.get("byOrder", 0)
                        skipped += [f"sthana {st} ch {x}" for x in pl["skipped"]]
                    lines.append(f"{tag}{'' if is_pub else ' (draft)'}: {pl['matched']} matched, {len(pl['ops'])} to write, {pl['already']} already there, "
                                 f"{len(pl['skipped'])} skipped" + (f", {pl['byOrder']} of the matches by order" if pl.get("byOrder") else ""))
                    lines += [f"    skipped {x}" for x in pl["skipped"]] if is_pub else []
                    if commit and pl["ops"]:
                        (out / "backups").mkdir(parents=True, exist_ok=True)
                        (out / "backups" / f"{target['_id'].replace('.', '_')}.json").write_text(json.dumps(target, ensure_ascii=False), encoding="utf-8")
                        sn.mutate(_mutations(target["_id"], target.get("_rev"), pl["ops"], author, lang)); wrote_docs += 1
        (out / "commentary-report.txt").write_text("\n".join(lines), encoding="utf-8")
        print("\n".join(lines[:60]))
        row.update(matched=matched, skipped=len(skipped), pushed="attached" if commit else "dry run")
        info = dict(kind="commentary", commentaryAuthor=author, commentaryTarget=code, matched=matched, skippedCount=len(skipped),
                    alreadyAttached=already, unmatched=[x[:140] for x in skipped[:40]], missingChapters=missing_ch[:40],
                    byOrder=by_order, pagesRead=done, pagesTotal=total)
        if not commit and towrite == 0 and already > 0:      # a scheduled (dry) run after the commentary was attached: nothing left to do
            report_job(name, "attached", message=f"Commentary is attached to {already} verses; nothing new to add. Originals untouched.", **info)
        elif commit:
            report_job(name, "attached", message=f"Commentary attached to {matched} verses in {wrote_docs} chapter document(s); originals untouched.", **info)
        else:
            report_job(name, "ready", message=f"Dry run: {matched} verses can get this commentary, {len(skipped)} cannot be matched. Nothing was written yet.", **info)
        return 0
    except SystemExit as e:
        report_job(name, "error", kind="commentary", message=str(e)[:200]); return 1
    except Exception as e:
        report_job(name, "error", kind="commentary", message=f"Commentary step failed: {str(e)[:180]}"); return 1


def unmerge(code: str, author: str):
    """Remove every commentary entry of `author` from the chapters of `code` (published and drafts). Verses stay as they are."""
    sn = Sanity()
    docs = sn.query('*[_type=="chapter" && samhitaCode==$c && count(verses[].translations[author==$a]) > 0]'
                    '{_id, verses[]{_key, "ks": translations[author==$a]._key}}', {"c": code, "a": author}) or []
    muts = [{"patch": {"id": d["_id"], "unset": [f'verses[_key=="{v["_key"]}"].translations[_key=="{k}"]'
                                                for v in d["verses"] for k in (v.get("ks") or [])]}} for d in docs]
    muts = [m for m in muts if m["patch"]["unset"]]
    for i in range(0, len(muts), 20):
        sn.mutate(muts[i:i + 20])
    print(f"removed '{author}' from {len(muts)} chapter document(s) of {code}")


# --------------------------------------------------------------------------------------------
# auto: the scheduled mode. For every book in books/ whose PDF exists: OCR what is missing (capped per run);
# once EVERY page is done: assemble, then push according to AUTO_PUSH (off | draft | live).
# --------------------------------------------------------------------------------------------

def _books() -> list[str]:
    names = {f.stem for f in (Path(__file__).parent / "books").glob("*.json")}
    names |= {f.stem for f in _generated_dir().glob("*.json")}
    return sorted(names)


def _cache(name: str) -> Path:
    return Path(os.environ.get("CACHE_DIR", ".pdf_cache")) / name


def _counts(name: str) -> tuple[int, int]:
    pages = _cache(name) / "pages"
    if not pages.is_dir():
        return 0, 0
    imgs = [p for p in pages.glob("p*") if p.suffix in (".jpg", ".png", ".pdf")]
    return len(list(pages.glob("p*.json"))), len(imgs)


def _digest(chapters_dir: Path) -> str:
    h = hashlib.sha1()
    for f in sorted(chapters_dir.glob("chapter-*.json")):
        if not f.name.endswith(".sanity.json"):
            h.update(f.read_bytes())
    return h.hexdigest()


def _flag_total(chs: list[dict]) -> int:
    return sum(len([f for f in v["flags"] if f != "prose"]) for c in chs for v in c["verses"])


def retry_flagged(pages_dir: Path, out: Path, pool: KeyPool, model: str, limit: int) -> tuple[int, int]:
    model = resolve_model(pool, model)
    """Second read of pages whose verses were flagged: cleaned image + a hint about the problem. The new read is kept
    only when the whole book ends up with fewer flags. Each page is tried once. Returns (tried, kept)."""
    marker = out / "retried.json"
    done = set(json.loads(marker.read_text())) if marker.exists() else set()
    fails_f = out / "retry_fails.json"          # page -> how many times its second read FAILED (no answer at all)
    fails = {int(k): v for k, v in json.loads(fails_f.read_text()).items()} if fails_f.exists() else {}
    tmp = out / "retry_tmp"; tmp.mkdir(exist_ok=True)
    chs = assemble(pages_dir, tmp / "ch", tmp / "r.txt", quiet=True)
    wanted: dict[int, set] = {}
    for c in chs:
        for v in c["verses"]:
            fl = [f for f in v["flags"] if f != "prose"]
            for pg in v["pages"] if fl else []:
                wanted.setdefault(int(pg), set()).update(fl)
    pages = [pg for pg in sorted(wanted) if pg not in done][:limit]
    kept = 0
    for pg in pages:
        src = next((s for s in (pages_dir / f"p{pg:04d}.jpg", pages_dir / f"p{pg:04d}.png", pages_dir / f"p{pg:04d}.pdf") if s.exists()), None)
        dst, new = pages_dir / f"p{pg:04d}.json", tmp / f"p{pg:04d}.json"
        if dst.exists() and json.loads(dst.read_text(encoding="utf-8")).get("_manual"):
            done.add(pg); marker.write_text(json.dumps(sorted(done))); continue      # mapped by hand: never re-read
        if not src or not dst.exists():
            done.add(pg); marker.write_text(json.dumps(sorted(done)))
            continue
        new.unlink(missing_ok=True)
        hint = ("NOTE: an earlier read of this page showed these problems: " + ", ".join(sorted(wanted[pg])) +
                ". Look at every verse again letter by letter. Check that no verse, line or word is skipped, that each verse "
                "ends with its number, and that conjuncts and vowel signs are exactly as printed.")
        msg = ocr_page(pool, model, src, new, extra=hint, clean=True)
        if not new.exists():
            # No answer. A page lost because the daily quota ran out must NOT be marked as tried: it is read again
            # in the next run. A page that fails twice for another reason is given up.
            if "daily quota" in msg:
                print(f"retry: quota used up, stopping; page {pg} and the rest wait for the next run"); break
            fails[pg] = fails.get(pg, 0) + 1
            fails_f.write_text(json.dumps(fails))
            if fails[pg] >= 2:
                done.add(pg); marker.write_text(json.dumps(sorted(done)))
            continue
        done.add(pg); marker.write_text(json.dumps(sorted(done)))
        before, old = _flag_total(chs), dst.read_text(encoding="utf-8")
        dst.write_text(new.read_text(encoding="utf-8"), encoding="utf-8")
        after_chs = assemble(pages_dir, tmp / "ch", tmp / "r.txt", quiet=True)
        if _flag_total(after_chs) < before:
            chs, kept = after_chs, kept + 1
        else:
            dst.write_text(old, encoding="utf-8")
    print(f"retry: {len(pages)} flagged page(s) read again, {kept} improved")
    return len(pages), kept


REDO_Q = ('*[_type == "chapter" && samhitaCode == $code && pdfImport.redo == true && !(_id in path("drafts.**"))]'
          '{chapter, "pages": array::unique(verses[].pdfMeta.pages[])}')


def process_redo(out: Path, pages_dir: Path) -> set[int]:
    """Chapters a reviewer rejected ("Bad OCR") are read again and pushed over the rejected copy."""
    state = out / "redo_pending.json"
    pending = json.loads(state.read_text()) if state.exists() else {}
    if os.environ.get("SANITY_PROJECT_ID") and os.environ.get("SANITY_TOKEN"):
        try:
            for r in Sanity().query(REDO_Q, {"code": BOOK["samhitaCode"]}) or []:
                ch = str(r["chapter"])
                if ch in pending:
                    continue
                pending[ch] = [int(x) for x in r.get("pages") or []]
                for pg in pending[ch]:
                    pj = pages_dir / f"p{pg:04d}.json"
                    if pj.exists() and json.loads(pj.read_text(encoding="utf-8")).get("_manual"):
                        continue                                  # mapped by hand: keep
                    pj.unlink(missing_ok=True)
                rj = out / "retried.json"
                if rj.exists():
                    rj.write_text(json.dumps(sorted(set(json.loads(rj.read_text())) - set(pending[ch]))))
                print(f"redo: adhyaya {ch} was rejected; re-reading pages {pending[ch]}")
        except Exception as e:
            print(f"redo: could not ask Sanity ({e})")
    state.write_text(json.dumps(pending))
    return {int(k) for k in pending}


def _info_step(name: str, pdf: Path, pages_dir: Path, out: Path, chapters: list[dict], pool: KeyPool, model: str, mode: str) -> str:
    import granth_info as gi
    model = resolve_model(pool, model)
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    cf, af = out / "front.json", out / "archive.json"
    archive = json.loads(af.read_text()) if af.exists() else gi.archive_record(BOOK.get("url", ""))
    af.write_text(json.dumps(archive, ensure_ascii=False))
    if cf.exists():
        front = json.loads(cf.read_text())
    else:
        front = gi.read_front_matter(pool, model, pages_dir)
        if front:
            cf.write_text(json.dumps(front, ensure_ascii=False))
    from pypdf import PdfReader
    pages = len(PdfReader(str(pdf)).pages)
    sanity = Sanity() if mode != "off" else None
    cover_ref = None
    if sanity:
        from PIL import Image
        src = next((s for s in (pages_dir / "p0001.jpg", pages_dir / "p0001.png") if s.exists()), None)
        if src:
            im = Image.open(src).convert("RGB"); im.thumbnail((900, 1300))
            buf = io.BytesIO(); im.save(buf, "JPEG", quality=80)
            cover_ref = sanity.upload_image(buf.getvalue(), f"cover-{BOOK['samhitaCode']}.jpg")
    doc = gi.build(BOOK, chapters, front, archive, catalog.match(BOOK["samhita"], BOOK["samhitaCode"]), pages, cover_ref, now)
    (out / "granth-info.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "granth-info.md").write_text(gi.card(doc), encoding="utf-8")
    res = gi.save(sanity, doc) if sanity else "written to the artifacts only (AUTO_PUSH=off)"
    print(f"[{name}] book info: {res}")
    return res


def write_summary(rows: list[dict], pool: KeyPool | None):
    lines = ["## PDF import status", "", "| Book | Pages read | Flagged verses | Re-read (improved) | Chapters pushed | Book info |", "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['book']} | {r.get('done', 0)}/{r.get('total', '?')} | {r.get('flagged', '-')} | {r.get('retry', '-')} | {r.get('pushed', '-')} | {r.get('info', '-')} |")
    if pool:
        if pool.key_report:
            lines += ["", f"Keys loaded: **{len(pool.keys)}**"] + [f"- {l}" for l in pool.key_report]
        lines += ["", f"Gemini requests this run: **{sum(pool.used)}** ({', '.join(f'key {i + 1}: {u}' for i, u in enumerate(pool.used))})"]
        if pool.stats:
            lines += ["", "Per key / model (ok, failed):", ""] + [f"- {l}" for l in pool.summary_lines()]
    text = "\n".join(lines)
    print("\n" + text)
    Path(os.environ.get("CACHE_DIR", ".pdf_cache")).mkdir(parents=True, exist_ok=True)
    (Path(os.environ.get("CACHE_DIR", ".pdf_cache")) / "status.md").write_text(text, encoding="utf-8")
    gh = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            f.write(text + "\n")


# --------------------------------------------------------------------------------------------
# One PDF that holds the whole book, or several sthanas: the sthanas are found by themselves (the same cut as the commentary mode)
# and every sthana is saved as its own set of chapters (ids chapter-<CODE>-S<n>-<ch>). Switch off: PDF_AUTO_STHANA=off.
# A book that was added with an explicit sthana / page range ("sthanaFixed") is never cut again.
# --------------------------------------------------------------------------------------------
def _sthana_book_ids(code: str, st: int) -> dict:
    return dict(sthana=st, docId=f"chapter-{code}-S{st}-" + "{ch:02d}", shlokaId=f"{code}.{st}." + "{ch}.{v}", citation=f"{code} {st}." + "{ch}.{v}")


@contextlib.contextmanager
def _sthana_book(st: int):
    """BOOK describes ONE sthana while its chapters are built or pushed."""
    keys = ("sthana", "docId", "shlokaId", "citation")
    saved = {k: BOOK.get(k) for k in keys}
    BOOK.update(_sthana_book_ids(BOOK["samhitaCode"], st))
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                BOOK.pop(k, None)
            else:
                BOOK[k] = v


def _sthana_parts(pages_dir: Path, out: Path) -> list[dict] | None:
    """The sthana parts of a normal import, or None when the book is imported as before (flat book, commentary mode, pinned sthana,
    or one part with no printed sign of which sthana it is)."""
    if BOOK.get("mode") == "commentary" or BOOK.get("sthanaFixed") or not BOOK.get("sthana"):
        return None
    if os.environ.get("PDF_AUTO_STHANA", "on").lower() == "off":
        return None
    try:
        parts = split_by_sthana(pages_dir, out / "segments")
    except Exception as e:
        print(f"sthana split failed ({str(e)[:100]}); the book is imported as one sthana")
        return None
    if not parts or (len(parts) == 1 and parts[0].get("how") != "from the printed titles" and not BOOK.get("firstSthana")):
        return None
    return parts


def _assemble_sthanas(parts: list[dict], out: Path) -> list[tuple]:
    """-> [(sthana, chapters_dir, chapters, part)] for the parts in which chapters were found"""
    built = []
    for p in parts:
        st = p["sthana"]
        with _sthana_book(st):
            chs = assemble(p["dir"], out / f"chapters_s{st}", p["dir"] / "report.txt", quiet=True)
        if chs:
            built.append((st, out / f"chapters_s{st}", chs, p))
    return built


def _multi_sthana_push(name: str, pdf: Path, pages_dir: Path, out: Path, built: list[tuple], done: int, total: int, row: dict,
                       pool, model: str, mode: str, review: str, redo) -> int:
    problems = 0
    allch = [c for _, _, chs, _ in built for c in chs]
    desc = ", ".join(f"sthana {st}: {len(chs)} chapters from pdf p{p['firstPage']} ({p.get('how', '')})" for st, _, chs, p in built)
    print(f"[{name}] {len(built)} sthana(s) found: {desc}")
    row["flagged"] = sum(c["flagged"] for c in allch)
    report_job(name, "assembling", pagesRead=done, pagesTotal=total, chapters=len(allch), verses=sum(c["verseCount"] for c in allch),
               flaggedVerses=row["flagged"], message=f"Sthanas found: {desc}")
    flag_note = f"{len(allch)} chapters in {len(built)} sthana(s), {sum(c['verseCount'] for c in allch)} verses, {row['flagged']} flagged"
    if not (out / "notified_ocr").exists():
        notify.send(f"📖 {BOOK['samhita']}: all {total} pages read. {flag_note}." + (f" Review: {review}" if review else ""))
        (out / "notified_ocr").write_text("1")
    try:
        row["info"] = "skipped (pilot)" if _pilot_n() else _info_step(name, pdf, pages_dir, out, allch, pool, model, mode)
    except Exception as e:
        row["info"] = f"failed: {str(e)[:80]}"; print(f"[{name}] book info failed: {e}")
    marker = out / "pushed.sha1"
    digest = hashlib.sha1("".join(f"{st}:{_digest(cdir)}" for st, cdir, _, _ in built).encode()).hexdigest()
    if _pilot_n():
        digest = f"pilot{_pilot_n()}-" + digest
    if mode == "off":
        print(f"[{name}] AUTO_PUSH=off: chapters are in {out}/chapters_s*, nothing sent to Sanity"); row["pushed"] = "off"
        return problems
    if redo:
        print(f"[{name}] note: re-importing rejected chapters is not done for a book with several sthanas yet; the request stays pending")
    if marker.exists() and marker.read_text().strip() == f"{mode}:{digest}":
        print(f"[{name}] already pushed ({mode}), nothing changed"); row["pushed"] = "up to date"
        report_job(name, "pushed", pagesRead=done, pagesTotal=total, chapters=len(allch), pushedMode=mode, message=_pilot_msg(_pilot_n()) + f"Sthanas: {desc}")
        return problems
    try:
        for st, cdir, chs_, _ in built:
            with _sthana_book(st):
                push(cdir, True, False, mode == "draft", _pilot_only(chs_))
    except SystemExit as e:
        print(f"[{name}] push failed: {e}"); row["pushed"] = "failed"; problems += 1
        report_job(name, "error", message=f"Push to Sanity failed: {str(e)[:150]}")
    else:
        marker.write_text(f"{mode}:{digest}"); row["pushed"] = mode
        report_job(name, "pushed", pagesRead=done, pagesTotal=total, chapters=len(allch), pushedMode=mode, message=_pilot_msg(_pilot_n()) + f"Sthanas: {desc}")
        notify.send(f"✅ {BOOK['samhita']}: {len(allch)} chapters in {len(built)} sthana(s) built; {('PILOT: only the first ' + str(_pilot_n()) + ' chapters of each sthana') if _pilot_n() else 'all'} sent to Sanity ({mode})." + (f" Review: {review}" if review else ""))
    return problems


_PILOT_APPROVED = False      # set for each book: True = send the whole book


def _load_pilot_approval(name: str) -> None:
    """A book is sent whole when it was approved on the web page, or was already sent whole before."""
    global _PILOT_APPROVED
    _PILOT_APPROVED = False
    if not _pilot_n():
        return
    marker = _cache(name) / "pushed.sha1"
    sent = marker.read_text().strip() if marker.exists() else ""
    if sent and ":pilot" not in sent:
        _PILOT_APPROVED = True
        return
    if not (os.environ.get("SANITY_PROJECT_ID") and os.environ.get("SANITY_TOKEN")):
        return
    try:
        job = Sanity().get(f"pdfImportJob-{slugify(name)}") or {}
    except (Exception, SystemExit) as e:
        print(f"[{name}] could not read the pilot approval ({str(e)[:100]}); pilot stays on")
        return
    whole_before = bool(job.get("pushedMode")) and not job.get("pilot") and not str(job.get("message") or "").startswith("PILOT")
    _PILOT_APPROVED = bool(job.get("pilotApproved")) or whole_before


def _pilot_n() -> int:
    """PDF_PILOT_CHAPTERS=2: a new book sends only the first 2 chapters (of each sthana) until it is approved. 0 = no pilot."""
    if _PILOT_APPROVED:
        return 0
    v = os.environ.get("PDF_PILOT_CHAPTERS", "0").strip()
    return int(v) if v.isdigit() else 0


def _pilot_only(chapters: list[dict]) -> set[int] | None:
    n = _pilot_n()
    if not n:
        return None
    return set(sorted(c["chapter"] for c in chapters)[:n]) or None


def _pilot_msg(n: int) -> str:
    return (f"PILOT: only the first {n} chapter(s) were sent. Check them, then press "
            f"\"Approve pilot & build whole book\" in My imports. ") if n else ""


# --------------------------------------------------------------------------------------------
# OCR backup: the GitHub cache is deleted after 7 days without use, so every book's page reads are also kept in Sanity
# as one downloadable zip (file asset) + one `pdfOcrBackup` document. restore_ocr() refills an empty cache from it.
# Switch off: PDF_OCR_BACKUP=off
# --------------------------------------------------------------------------------------------
def _ocr_ready() -> bool:
    return (os.environ.get("PDF_OCR_BACKUP", "on").lower() != "off"
            and bool(os.environ.get("SANITY_PROJECT_ID") and os.environ.get("SANITY_TOKEN")))


def _ocr_doc_id(name: str) -> str:
    return "ocr-backup-" + re.sub(r"[^A-Za-z0-9_-]", "-", name)


def backup_ocr(name: str, pages_dir: Path) -> None:
    if not _ocr_ready():
        return
    try:
        import zipfile
        out = pages_dir.parent
        files = sorted(pages_dir.glob("p*.json"), key=lambda p: int(p.stem[1:]))
        if not files:
            return
        extra = [out / f for f in ("front.json", "archive.json") if (out / f).exists()]
        h = hashlib.sha1()
        for f in files + extra:
            h.update(f.name.encode()); h.update(f.read_bytes())
        digest = h.hexdigest()
        sanity = Sanity()
        doc_id = _ocr_doc_id(name)
        old = sanity.get(doc_id)
        if old and old.get("digest") == digest:
            return                                              # nothing changed since the last backup
        if old and int(old.get("pages") or 0) > len(files):
            print(f"[{name}] OCR backup NOT replaced: the backup holds {old.get('pages')} pages, this cache only {len(files)}")
            return
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for f in files:
                z.write(f, f"pages/{f.name}")
            for f in extra:
                z.write(f, f.name)
        now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        slug = re.sub(r"[^A-Za-z0-9_-]", "-", name)
        res = sanity.r.post(f"https://{sanity.pid}.api.sanity.io/{sanity.API}/assets/files/{sanity.ds}",
                            params={"filename": f"ocr-{slug}-{now.strftime('%Y%m%d-%H%M')}.zip"}, data=buf.getvalue(),
                            headers={"Content-Type": "application/zip"}, timeout=600)
        if res.status_code >= 400:
            raise RuntimeError(f"file upload {res.status_code}: {res.text[:200]}")
        asset = res.json()["document"]
        sanity.replace({"_id": doc_id, "_type": "pdfOcrBackup", "book": name, "samhitaCode": BOOK.get("samhitaCode"),
                        "pages": len(files), "digest": digest, "updatedAt": now.isoformat().replace("+00:00", "Z"),
                        "fileUrl": asset.get("url"), "sizeKB": round(len(buf.getvalue()) / 1024),
                        "file": {"_type": "file", "asset": {"_type": "reference", "_ref": asset["_id"]}}})
        try:                                                    # best effort: the previous zip is no longer needed
            oldref = ((old or {}).get("file") or {}).get("asset", {}).get("_ref")
            if oldref and oldref != asset["_id"]:
                sanity.mutate([{"delete": {"id": oldref}}])
        except Exception:
            pass
        print(f"[{name}] OCR backup: {len(files)} pages, {round(len(buf.getvalue()) / 1024)} KB -> {asset.get('url')}")
    except (Exception, SystemExit) as e:
        print(f"[{name}] OCR backup skipped ({str(e)[:120]})")


def restore_ocr(name: str, pages_dir: Path) -> int:
    """Refill an empty / partial cache from the Sanity backup. Never overwrites a page that is already in the cache."""
    if not _ocr_ready():
        return 0
    try:
        import zipfile
        have = {p.name for p in pages_dir.glob("p*.json")}
        sanity = Sanity()
        doc = sanity.get(_ocr_doc_id(name))
        if not doc or not doc.get("fileUrl") or len(have) >= int(doc.get("pages") or 0):
            return 0
        res = sanity.r.get(doc["fileUrl"], timeout=600)
        res.raise_for_status()
        n = 0
        with zipfile.ZipFile(io.BytesIO(res.content)) as z:
            for info in z.namelist():
                base = Path(info).name                          # never trust paths inside the zip
                if info.startswith("pages/") and base.startswith("p") and base.endswith(".json"):
                    target = pages_dir / base
                elif info in ("front.json", "archive.json"):
                    target = pages_dir.parent / base
                else:
                    continue
                if not target.exists():
                    target.write_bytes(z.read(info)); n += target.parent == pages_dir
        print(f"[{name}] OCR cache was incomplete: {n} page read(s) restored from the Sanity backup (no AI quota used)")
        return n
    except (Exception, SystemExit) as e:
        print(f"[{name}] OCR restore skipped ({str(e)[:120]})")
        return 0


def auto(args) -> int:
    mode = os.environ.get("AUTO_PUSH", "draft").lower()
    cap = int(os.environ.get("PDF_MAX_PAGES_PER_RUN", "0"))
    remaining = cap or 10 ** 9                       # pages of OCR this run may still read, shared by all books
    only = [b for b in args.books.split(",") if b] or _books()
    review = os.environ.get("REVIEW_URL", "")
    pool, problems, rows, gained = None, 0, [], 0
    for name in only:
        if name == LEGACY_SHARED:
            print("[book] skipped: this old ID mixed several books. Add each of them again.")
            continue
        load_book(name)
        _load_pilot_approval(name)
        report_job(name, "downloading", pilot=_pilot_n())
        try:
            pdf = pdf_for(name)
        except (SystemExit, Exception) as e:                # a bad link must not stop the other books
            why = str(e)[:200] or "download failed"
            print(f"[{name}] could not get the PDF: {why}"); problems += 1
            report_job(name, "error", message=f"Could not download the PDF: {why}"); continue
        if not pdf:
            print(f"[{name}] no PDF in pdfs/ and no link; skipped")
            report_job(name, "error", message="No PDF file and no link for this book"); continue
        out = _cache(name); pages_dir, chapters_dir = out / "pages", out / "chapters"
        row = {"book": name}; rows.append(row)
        print(f"[{name}] {pdf}")
        if not BOOK.get("inCatalog", True):
            print(f"[{name}] note: {BOOK['samhitaCode']} is not in structure.ts; add it there so the Studio and site list it")
        split_pdf(pdf, pages_dir, int(BOOK.get("firstPage") or 1), int(BOOK["lastPage"]) if BOOK.get("lastPage") else None)
        restore_ocr(name, pages_dir)
        reuse_pages(name, pages_dir)
        pull_manual_pages(pages_dir)
        report_job(name, "reading", pagesRead=_counts(name)[0], pagesTotal=_counts(name)[1], message="")
        force_map = bool(BOOK.get("mapManually")) or os.environ.get("MAP_CODE", "").strip() == BOOK["samhitaCode"] \
            or os.environ.get("PDF_MAP_PAGES", "").lower() == "all"
        pool = pool or make_pool(args.rpm)
        redo = process_redo(out, pages_dir)
        before = _counts(name)[0]
        LAST["read"] = 0
        problems += run_ocr(pages_dir, args.model, args.workers, 1, None, False, args.rpm, remaining if cap else 0, pool)
        done, total = _counts(name)
        n_read = max(done - before, LAST["read"])
        remaining -= max(0, n_read); gained += max(0, n_read)
        row.update(done=done, total=total)
        print(f"[{name}] OCR {done}/{total} pages")
        backup_ocr(name, pages_dir)
        if force_map:
            try: publish_pages(name, pages_dir)
            except Exception as e: print(f"[{name}] map tool: pages not sent ({str(e)[:120]})")
        if done < total:
            print(f"[{name}] not finished; the next run continues")
            report_job(name, "waiting" if problems else "reading", pagesRead=done, pagesTotal=total,
                       message="Continues in the next run (every 6 hours or when you press Start)" ); continue
        report_job(name, "assembling", pagesRead=done, pagesTotal=total, message="")
        if os.environ.get("PDF_RETRY", "on").lower() != "off":
            tried, kept = retry_flagged(pages_dir, out, pool, args.model, int(os.environ.get("PDF_RETRY_MAX_PAGES", "40")))
            row["retry"] = f"{tried} ({kept})"
            backup_ocr(name, pages_dir)
        if os.environ.get("PDF_SECOND_READ", "on").lower() != "off":
            try:
                import second_read
                second_read.run(pages_dir, pool, resolve_model(pool, args.model))
                backup_ocr(name, pages_dir)
            except Exception as e:
                print(f"[{name}] second read skipped ({str(e)[:120]})")
        if BOOK.get("mode") == "commentary":                 # attach to chapters that already exist; see commentary_step
            problems += commentary_step(name, pages_dir, out, done, total, row)
            continue
        sthana_parts = _sthana_parts(pages_dir, out)
        built = _assemble_sthanas(sthana_parts, out) if sthana_parts else []
        if built:                                              # a PDF with several sthanas (or one whose sthana is printed in the titles)
            problems += _multi_sthana_push(name, pdf, pages_dir, out, built, done, total, row, pool, args.model, mode, review, redo)
            continue
        chapters = assemble(pages_dir, chapters_dir, out / "report.txt")
        if not chapters:
            print(f"[{name}] no chapters could be built from the OCR text (no chapter headings recognised); see report.txt. Other books continue.")
            try:
                sent = publish_pages(name, pages_dir)
                print(f"[{name}] everything that was read is kept. Open the review site > PDF review > Map pages to mark chapters and verses by hand; the next run builds the chapters from your marks.")
                if sent:
                    notify.send(f"🧭 {BOOK['samhita']}: no chapters were found automatically. Mark them by hand: {review or 'review site'} > PDF review > Map pages.")
            except Exception as e:
                print(f"[{name}] map tool: pages not sent ({str(e)[:120]})")
            row.update(flagged=0, pushed="no chapters (map by hand)"); problems += 1
            report_job(name, "needs-map", pagesRead=done, pagesTotal=total, chapters=0,
                       message="All pages read, but no chapter headings were found. Use PDF review > Map pages.")
            continue
        row["flagged"] = sum(c["flagged"] for c in chapters)
        report_job(name, "assembling", pagesRead=done, pagesTotal=total, chapters=len(chapters),
                   verses=sum(c["verseCount"] for c in chapters), flaggedVerses=row["flagged"])
        flag_note = f"{len(chapters)} chapters, {sum(c['verseCount'] for c in chapters)} verses, {row['flagged']} flagged"
        if not (out / "notified_ocr").exists():
            notify.send(f"📖 {BOOK['samhita']}: all {total} pages read. {flag_note}." + (f" Review: {review}" if review else ""))
            (out / "notified_ocr").write_text("1")
        if _pilot_n():
            row["info"] = "skipped (pilot)"
        elif BOOK.get("sthanaFixed"):                     # one sthana / page range of a bigger book: its counts must not replace the whole book's info
            row["info"] = "skipped (one part of a bigger book)"
        else:
            try:
                row["info"] = _info_step(name, pdf, pages_dir, out, chapters, pool, args.model, mode)
            except Exception as e:
                row["info"] = f"failed: {str(e)[:80]}"; print(f"[{name}] book info failed: {e}")
        marker, digest = out / "pushed.sha1", _digest(chapters_dir)
        only_ch = _pilot_only(chapters)
        if only_ch:
            digest = f"pilot{_pilot_n()}-" + digest
        if mode == "off":
            print(f"[{name}] AUTO_PUSH=off: chapters are in {chapters_dir}, nothing sent to Sanity"); row["pushed"] = "off"
        else:
            if redo:
                push(chapters_dir, True, True, False, redo)       # replace the rejected copies, live
                (out / "redo_pending.json").write_text("{}")
            if marker.exists() and marker.read_text().strip() == f"{mode}:{digest}":
                print(f"[{name}] already pushed ({mode}), nothing changed"); row["pushed"] = "up to date"
                report_job(name, "pushed", pagesRead=done, pagesTotal=total, chapters=len(chapters), pushedMode=mode, message=_pilot_msg(_pilot_n()))
            else:
                try:
                    push(chapters_dir, True, False, mode == "draft", only_ch)
                except SystemExit as e:                       # one book's push problem must not stop the other books
                    print(f"[{name}] push failed: {e}"); row["pushed"] = "failed"; problems += 1
                    report_job(name, "error", message=f"Push to Sanity failed: {str(e)[:150]}")
                else:
                    marker.write_text(f"{mode}:{digest}"); row["pushed"] = mode
                    report_job(name, "pushed", pagesRead=done, pagesTotal=total, chapters=len(chapters), pushedMode=mode, message=_pilot_msg(_pilot_n()))
                    notify.send(f"✅ {BOOK['samhita']}: {len(chapters)} chapters built, {('PILOT: only chapters ' + str(sorted(only_ch)) + ' sent') if only_ch else 'all sent'} to Sanity ({mode})." + (f" Review: {review}" if review else ""))
    if problems:
        notify.send(f"⚠️ PDF import: {problems} page(s) could not be read this run (quota or errors). The next run retries them.")
    write_summary(rows, pool)
    if problems and gained:
        print(f"ocr: {problems} page(s) failed but {gained} were read; not marking the run red (the next run retries them)")
        return 0
    return problems


def status():
    for name in _books():
        load_book(name)
        done, total = _counts(name)
        src = "pdfs/ folder" if Path(BOOK.get("pdf") or f"pdfs/{name}.pdf").is_file() else (BOOK.get("url") or "MISSING (no PDF, no link)")
        print(f"{name}: source {src}, OCR {done}/{total or '?'} pages")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["split", "ocr", "assemble", "push", "all", "auto", "status", "add", "retry", "info", "export", "compare", "unmerge"])
    ap.add_argument("--book", help="name of books/<name>.json")
    ap.add_argument("--books", default="", help="auto: only these books, comma separated")
    ap.add_argument("--pdf", type=Path)
    ap.add_argument("--url", default="", help="add: link to the book (archive.org, Google Drive, direct PDF)")
    ap.add_argument("--name", default="", help="add: book name, e.g. \"Rasendra Chintamani\"")
    ap.add_argument("--language", default="Hindi", help="add: language of the commentary")
    ap.add_argument("--code", default="", help="add / export: the Studio code of the book (e.g. RASENDRACINTAMANI)")
    ap.add_argument("--mode", default="", help="add: 'commentary' = attach to the chapters of the book --code that already exist")
    ap.add_argument("--first-sthana", default="", help="add (commentary): sthana this PDF starts in, 1-6, used only if its titles do not show it")
    ap.add_argument("--author", default="", help="add / unmerge: name of the commentary (shown as its author)")
    ap.add_argument("--sthana", type=_int_or_none, default=None, help="add: sthana number (1..6) when the PDF holds one sthana of a larger book")
    ap.add_argument("--first-page", type=_int_or_none, default=None, help="add: first PDF page of this book (a range inside a bigger PDF)")
    ap.add_argument("--last-page", type=_int_or_none, default=None, help="add: last PDF page of this book")
    ap.add_argument("--formats", default="json,md,epub", help="export: json, md, epub")
    ap.add_argument("--a", default="", help="compare: first edition, sanity:CODE or dir:PATH or a book name")
    ap.add_argument("--b", default="", help="compare: second edition")
    ap.add_argument("--out", type=Path, default=None, help="cache folder (default .pdf_cache/<book>)")
    ap.add_argument("--model", default=os.environ.get("PDF_OCR_MODEL") or os.environ.get("GEMINI_MODEL", "gemini-3.1-pro-preview"))
    ap.add_argument("--workers", type=int, default=int(os.environ.get("PDF_OCR_WORKERS", "4")))
    ap.add_argument("--rpm", type=int, default=int(os.environ.get("PDF_OCR_RPM", "5")), help="requests per minute per key")
    ap.add_argument("--first", type=int, default=1, help="first PDF page to OCR")
    ap.add_argument("--last", type=int, default=None, help="last PDF page to OCR")
    ap.add_argument("--redo", action="store_true", help="re-OCR pages that already have JSON")
    ap.add_argument("--commit", action="store_true", help="actually write to Sanity")
    ap.add_argument("--force", action="store_true", help="overwrite chapters even if already reviewed")
    ap.add_argument("--draft", action="store_true", help="write as drafts.<id> (unpublished in Studio)")
    ap.add_argument("--chapters", default="", help="push only these adhyayas, e.g. 1,2,9")
    a = ap.parse_args()

    if a.step == "add":
        if not (a.url and a.name):
            sys.exit("add needs --url and --name")
        add_book(a.name, a.url, a.language, a.code, a.mode, a.author, a.first_sthana, a.sthana, a.first_page, a.last_page); return
    if a.step == "unmerge":
        if not (a.code and a.author):
            sys.exit("unmerge needs --code and --author")
        unmerge(a.code, a.author); return
    if a.step == "export":
        import export_tools
        if not a.code:
            sys.exit("export needs --code, e.g. --code RASENDRACINTAMANI")
        export_tools.export_book(Sanity(), a.code, [x.strip() for x in a.formats.split(",") if x.strip()], a.out or Path("export")); return
    if a.step == "compare":
        import export_tools
        spec = lambda s: s if ":" in s else f"dir:{_cache(s) / 'chapters'}"
        if not (a.a and a.b):
            sys.exit("compare needs --a and --b, e.g. --a my-book --b sanity:RASENDRACINTAMANI")
        export_tools.compare(spec(a.a), spec(a.b), a.out or Path("compare"), Sanity() if "sanity:" in a.a + a.b else None); return
    if a.step == "auto":
        read_links()
        sys.exit(1 if auto(a) else 0)
    if a.step == "status":
        read_links()
        return status()
    if not a.book:
        sys.exit("--book is required")
    load_book(a.book)
    a.out = a.out or _cache(a.book.replace("/", "_").removesuffix(".json"))
    pages_dir, chapters_dir = a.out / "pages", a.out / "chapters"
    if a.step in ("split", "all"):
        a.pdf = a.pdf or pdf_for(a.book.removesuffix(".json"))
        if not a.pdf:
            sys.exit("no PDF: give --pdf, put it in pdfs/, or add the book with a link")
        split_pdf(a.pdf, pages_dir)
    if a.step in ("ocr", "all"):
        run_ocr(pages_dir, a.model, a.workers, a.first, a.last, a.redo, a.rpm)
    if a.step in ("assemble", "all"):
        assemble(pages_dir, chapters_dir, a.out / "report.txt")
    if a.step == "retry":
        retry_flagged(pages_dir, a.out, make_pool(a.rpm), a.model, int(os.environ.get("PDF_RETRY_MAX_PAGES", "40")))
        assemble(pages_dir, chapters_dir, a.out / "report.txt")
    if a.step == "info":
        chs = assemble(pages_dir, chapters_dir, a.out / "report.txt", quiet=True)
        pdf = a.pdf or pdf_for(a.book.removesuffix(".json"))
        _info_step(a.book, pdf, pages_dir, a.out, chs, make_pool(a.rpm), a.model, "live" if a.commit else "off")
    if a.step == "push":
        only = {int(x) for x in a.chapters.split(",") if x.strip()} or None
        push(chapters_dir, a.commit, a.force, a.draft, only)


if __name__ == "__main__":
    main()
