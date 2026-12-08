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

import argparse
import concurrent.futures as cf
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
WRITE_HEADINGS = False   # True once {name:'heading', type:'string'} exists on the verse object in chapter.ts


def load_book(name: str):
    global BOOK, WRITE_HEADINGS
    f = Path(name) if name.endswith(".json") else Path(__file__).parent / "books" / f"{name}.json"
    if not f.is_file() and not name.endswith(".json"):
        f = _generated_dir() / f"{name}.json"
    if not f.is_file():
        sys.exit(f"Book config not found: {f}")
    BOOK = json.loads(f.read_text(encoding="utf-8"))
    WRITE_HEADINGS = bool(BOOK.pop("writeHeadings", False))


DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
CHAPTER_WORDS = {"प्रथम": 1, "द्वितीय": 2, "तृतीय": 3, "चतुर्थ": 4, "पञ्चम": 5, "पंचम": 5, "षष्ठ": 6,
                 "सप्तम": 7, "अष्टम": 8, "नवम": 9, "दशम": 10, "एकादश": 11, "द्वादश": 12}

# --------------------------------------------------------------------------------------------
# 1. split
# --------------------------------------------------------------------------------------------

def split_pdf(pdf: Path, pages_dir: Path) -> list[Path]:
    """Write each page's scan image as-is. Pages without exactly one picture are drawn with PyMuPDF; last resort: a one-page PDF."""
    from pypdf import PdfReader, PdfWriter
    pages_dir.mkdir(parents=True, exist_ok=True)
    reader = PdfReader(str(pdf))
    out = []
    for i, page in enumerate(reader.pages, start=1):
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
- "other": anything else (book title, front matter, tables of contents, decorations, publisher notes).

Rules:
- Do NOT include the running header (the book name and chapter number repeated at the top of each page) or the page number.
- Copy Devanagari exactly as printed. Do not modernise, correct, or complete spellings. Keep । and ॥.
- Join the printed lines of a block into continuous text. Where a word is split across lines with a hyphen, join it \
without the hyphen. If the LAST word of the page is cut with a hyphen, keep the trailing "-".
- Verse numbers: a mula or tika block ends with "॥ N ॥" (Devanagari digits). Remove that final "॥ N ॥" from "text" \
and put N as an integer in "number". If a block does not end with a number (it continues on the next page), "number" is null.
- A new mula block starts wherever large type starts again after small type. Never merge mula and tika.
- "box": where the block sits on the page as [ymin, xmin, ymax, xmax], each 0-1000 (fractions of page height / width x 1000).
- "startsMidBlock": true if the first block on the page continues a sentence from the previous page.
- "printedPageNumber": the page number printed at the top (as an integer), or null.
- If a word is unreadable, write it as best you can and add it to "uncertain".
"""


def _schema():
    from typing import Literal, Optional
    from pydantic import BaseModel

    class Block(BaseModel):
        kind: Literal["chapter_title", "section_heading", "mula", "tika", "colophon", "other"]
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
    from google.genai import types
    mime = {".jpg": "image/jpeg", ".png": "image/png", ".pdf": "application/pdf"}[src.suffix]
    raw = src.read_bytes()
    if src.suffix != ".pdf" and (clean or os.environ.get("PDF_CLEAN", "off").lower() == "on"):
        raw, mime = clean_image(raw), "image/jpeg"
    part = types.Part.from_bytes(data=raw, mime_type=mime)
    cfg = types.GenerateContentConfig(temperature=0, response_mime_type="application/json", response_schema=_schema())
    prompt = PROMPT.replace("__BOOK__", BOOK["samhita"]) + (("\n\n" + extra) if extra else "")
    try:
        resp = pool.generate(model, [part, prompt], cfg, retries=retries)
        data = json.loads(resp.text)
    except Exception as e:
        return f"{src.name}: FAILED ({str(e)[:200]})"
    data["_page"] = int(src.stem[1:])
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


def run_ocr(pages_dir: Path, model: str, workers: int, first: int, last: int | None, redo: bool, rpm: int,
            max_pages: int = 0, pool: KeyPool | None = None) -> int:
    """Returns the number of pages that failed in this run."""
    pool = pool or make_pool(rpm)
    model = resolve_model(pool, model)
    srcs = sorted(p for p in pages_dir.iterdir() if p.suffix in (".jpg", ".png", ".pdf") and p.stem.startswith("p"))
    todo = []
    for s in srcs:
        n = int(s.stem[1:])
        if n < first or (last and n > last):
            continue
        dst = s.with_suffix(".json")
        if dst.exists() and not redo:
            continue
        todo.append((s, dst))
    if max_pages:
        todo = todo[:max_pages]
    print(f"ocr: models per key, in order: {pool.chain(model)}", flush=True)
    live_keys = len([j for j in range(len(pool.keys)) if j not in pool.dead])
    workers = max(workers, min(live_keys, int(os.environ.get("PDF_OCR_MAX_WORKERS", "24"))))   # at least one request in flight per usable key
    print(f"ocr: {len(todo)} pages with {model}, {live_keys} usable key(s) of {len(pool.keys)}, {rpm} req/min/key, {workers} parallel", flush=True)
    failed = 0
    with cf.ThreadPoolExecutor(workers) as ex:
        for msg in ex.map(lambda t: ocr_page(pool, model, *t), todo):
            print("  ", msg, flush=True)
            failed += "FAILED" in msg
    if failed:
        print(f"ocr: {failed} page(s) failed; run the same command again, finished pages are kept")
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


def _normalise_block(b: dict) -> dict:
    """Safety net in case the model left '॥ १४ ॥' inside the text."""
    b = dict(b)
    text = (b.get("text") or "").strip()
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
    for w, n in CHAPTER_WORDS.items():
        if w in text:
            return n
    return None


def _format_mula(text: str) -> str:
    # one line per pada pair: break after every ॥ (keeps । inside the line)
    return re.sub(r"॥\s*", "॥\n", text).strip()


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

    def next_free(n: int) -> int:
        while any(c["chapter"] == n and c["verses"] for c in chapters):
            n += 1
        return n

    def flush_unnumbered(where: str):
        nonlocal mula_buf, tika_buf, mula_pages, mula_boxes
        if ch is not None and mula_buf.strip():
            # prose passages (recipes, explanations) have no closing number: they are not an error
            flag = "prose" if "॥" not in mula_buf else "no-verse-number"
            ch["verses"].append({"number": None, "mula": mula_buf.strip(), "tika": tika_buf.strip(),
                                 "heading": heading, "pages": mula_pages, "boxes": mula_boxes, "flags": [flag]})
            issues.append(f"Adhyaya {ch['chapter']}: mula without ॥ N ॥ before {where} (pdf p{mula_pages})")
        mula_buf, tika_buf, mula_pages, mula_boxes = "", "", [], []

    for pj in pages:
        page = json.loads(pj.read_text(encoding="utf-8"))
        pno = page.get("_page", int(pj.stem[1:]))
        for raw in page.get("blocks", []):
            b = _normalise_block(raw)
            kind, text, num = b["kind"], b["text"], b.get("number")
            if kind == "chapter_title":
                n = _chapter_number(text, num)
                note = None
                if n is None and auto_number:
                    auto_n += 1; n = auto_n
                if n is None and ch is not None and ch["verses"]:
                    # heading seen but the number was not read: it is the next adhyaya after the current one
                    n = next_free(ch["chapter"] + 1); note = "number-guessed"
                    issues.append(f"p{pno}: chapter title without number, numbered {n} (check): {text}")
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
                heading = text.strip(" ।") or None
            elif kind == "mula":
                if num == 1 and max([v["number"] for v in ch["verses"] if v["number"] is not None], default=0) >= 8:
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
                if num is not None:
                    ch["verses"].append({"number": int(num), "mula": mula_buf.strip(), "tika": "",
                                         "heading": heading, "pages": mula_pages, "boxes": mula_boxes, "flags": []})
                    mula_buf, mula_pages, mula_boxes, heading = "", [], [], None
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
                flush_unnumbered("colophon")
                ch.setdefault("colophons", []).append(text)
        # page boundary: nothing to do; buffers carry over so split verses join up

    flush_unnumbered("end of book")
    if tika_buf.strip() and ch:
        issues.append(f"Adhyaya {ch['chapter']}: trailing tika without number: {tika_buf[:60]}...")

    empty = sorted(c["chapter"] for c in chapters if not c["verses"])
    if empty:
        issues.append(f"left out, no verses found (usually table-of-contents entries): chapters {', '.join(map(str, empty))}")
    chapters[:] = sorted((c for c in chapters if c["verses"]), key=lambda c: c["chapter"])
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
                for f in meter.check_mula(v["mula"]):
                    if f not in v["flags"]:
                        v["flags"].append(f)
                        issues.append(f"Adhyaya {c['chapter']}: verse {v['number']}: {f} (pdf p{v['pages']})")
            n = v["number"]
            if n is None:
                continue
            if n != prev + 1:
                kind = "duplicate/backwards" if n <= prev else "gap"
                v["flags"].append(f"sequence-{kind}")
                issues.append(f"Adhyaya {c['chapter']}: verse {n} after {prev} ({kind}, pdf p{v['pages']})")
            prev = max(prev, n)
            if not v["tika"]:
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
        item = {
            "_key": _key(chn, vid, i),
            "_type": "verse",
            "shlokaId": BOOK["shlokaId"].format(ch=chn, v=vid),
            "citation": BOOK["citation"].format(ch=chn, v=vid),
            "isGrouped": False,
            "mula": _format_mula(v["mula"]),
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
        pgs = [int(x) for x in (v.get("pages") or [])]
        used_pages.update(pgs)
        item["pdfMeta"] = {"page": pgs[0] if pgs else None, "pages": pgs, "tikaKey": tika_key,
                           "flags": list(v.get("flags") or []), "reviewStatus": "unreviewed",
                           "boxes": [{"_key": f"b{j}", **b} for j, b in enumerate(v.get("boxes") or [])],
                           "ocrMula": item["mula"], "ocrTika": v.get("tika") or ""}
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



# --------------------------------------------------------------------------------------------
# Books from a LINK (Internet Archive, Google Drive, any direct PDF URL). No JSON to write:
# a book is just "Name | link" in links.txt, or the url + name boxes of the workflow.
# --------------------------------------------------------------------------------------------

def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "book"


def make_book(name: str, url: str, language: str = "Hindi", code: str = "") -> dict:
    """Book settings from just a name: matched against your Studio structure (catalog.json) when possible,
    so chapters land in the right place in the Studio and get the right Sanskrit name."""
    cat = catalog.match(name, code)
    words = re.findall(r"[A-Za-z]+", name) or ["BOOK"]
    initials = "".join(w[0] for w in words).upper() if len(words) > 1 else words[0][:3].upper()
    code = (cat["code"] if cat else (code.strip().upper() or "".join(words).upper()))
    book = {"url": url, "samhita": (cat["en"] if cat else name), "samhitaSanskrit": cat["sa"] if cat else "", "samhitaCode": code,
            "source": url, "translationLanguage": language, "translationAuthor": "",
            "docId": "chapter-" + code + "-{ch:02d}", "shlokaId": initials + ".{ch}.{v}",
            "citation": initials + " {ch}.{v}", "chapterTitle": "Adhyaya {ch}", "writeHeadings": False,
            "inCatalog": bool(cat)}
    if cat and not cat.get("flat"):
        book["sthana"] = 1        # the Studio lists this book by sthana; imported chapters go to the first one
    return book


def _generated_dir() -> Path:
    d = Path(os.environ.get("CACHE_DIR", ".pdf_cache")) / "_books"
    d.mkdir(parents=True, exist_ok=True)
    return d


def add_book(name: str, url: str, language: str = "Hindi", code: str = "") -> str:
    slug = slugify(name)
    f = _generated_dir() / f"{slug}.json"
    book = make_book(name, url, language, code)
    f.write_text(json.dumps(book, ensure_ascii=False, indent=2), encoding="utf-8")
    where = f"Studio code {book['samhitaCode']}" + ("" if book["inCatalog"] else " (NOT in structure.ts: it will show under 'Unlisted books')")
    print(f"added book '{name}' ({slug}) <- {url}; {where}")
    return slug


def read_links(path: Path = Path("links.txt")):
    """links.txt lines:  Book name | https://...  [| STUDIO_CODE]   ('#' starts a comment). A bare link works too."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [x.strip() for x in line.split("|")]
        if len(parts) == 1 and parts[0].startswith("http"):
            url = parts[0]; name = slugify(url.rstrip("/").split("/")[-1]).replace("-", " ").title(); code = ""
        elif len(parts) >= 2:
            name, url, code = parts[0], parts[1], (parts[2] if len(parts) > 2 else "")
        else:
            continue
        if url.startswith("http"):
            add_book(name, url, code=code)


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
                    (pages_dir / f"p{pg:04d}.json").unlink(missing_ok=True)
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


def auto(args) -> int:
    mode = os.environ.get("AUTO_PUSH", "draft").lower()
    cap = int(os.environ.get("PDF_MAX_PAGES_PER_RUN", "0"))
    remaining = cap or 10 ** 9                       # pages of OCR this run may still read, shared by all books
    only = [b for b in args.books.split(",") if b] or _books()
    review = os.environ.get("REVIEW_URL", "")
    pool, problems, rows, gained = None, 0, [], 0
    for name in only:
        load_book(name)
        pdf = pdf_for(name)
        if not pdf:
            print(f"[{name}] no PDF in pdfs/ and no link; skipped"); continue
        out = _cache(name); pages_dir, chapters_dir = out / "pages", out / "chapters"
        row = {"book": name}; rows.append(row)
        print(f"[{name}] {pdf}")
        if not BOOK.get("inCatalog", True):
            print(f"[{name}] note: {BOOK['samhitaCode']} is not in structure.ts; add it there so the Studio and site list it")
        split_pdf(pdf, pages_dir)
        pool = pool or make_pool(args.rpm)
        redo = process_redo(out, pages_dir)
        before = _counts(name)[0]
        problems += run_ocr(pages_dir, args.model, args.workers, 1, None, False, args.rpm, remaining if cap else 0, pool)
        done, total = _counts(name)
        remaining -= max(0, done - before); gained += max(0, done - before)
        row.update(done=done, total=total)
        print(f"[{name}] OCR {done}/{total} pages")
        if done < total:
            print(f"[{name}] not finished; the next run continues"); continue
        if os.environ.get("PDF_RETRY", "on").lower() != "off":
            tried, kept = retry_flagged(pages_dir, out, pool, args.model, int(os.environ.get("PDF_RETRY_MAX_PAGES", "40")))
            row["retry"] = f"{tried} ({kept})"
        chapters = assemble(pages_dir, chapters_dir, out / "report.txt")
        if not chapters:
            print(f"[{name}] no chapters could be built from the OCR text (no chapter headings recognised); see report.txt. Other books continue.")
            row.update(flagged=0, pushed="no chapters"); problems += 1
            continue
        row["flagged"] = sum(c["flagged"] for c in chapters)
        flag_note = f"{len(chapters)} chapters, {sum(c['verseCount'] for c in chapters)} verses, {row['flagged']} flagged"
        if not (out / "notified_ocr").exists():
            notify.send(f"📖 {BOOK['samhita']}: all {total} pages read. {flag_note}." + (f" Review: {review}" if review else ""))
            (out / "notified_ocr").write_text("1")
        try:
            row["info"] = _info_step(name, pdf, pages_dir, out, chapters, pool, args.model, mode)
        except Exception as e:
            row["info"] = f"failed: {str(e)[:80]}"; print(f"[{name}] book info failed: {e}")
        marker, digest = out / "pushed.sha1", _digest(chapters_dir)
        if mode == "off":
            print(f"[{name}] AUTO_PUSH=off: chapters are in {chapters_dir}, nothing sent to Sanity"); row["pushed"] = "off"
        else:
            if redo:
                push(chapters_dir, True, True, False, redo)       # replace the rejected copies, live
                (out / "redo_pending.json").write_text("{}")
            if marker.exists() and marker.read_text().strip() == f"{mode}:{digest}":
                print(f"[{name}] already pushed ({mode}), nothing changed"); row["pushed"] = "up to date"
            else:
                try:
                    push(chapters_dir, True, False, mode == "draft", None)
                except SystemExit as e:                       # one book's push problem must not stop the other books
                    print(f"[{name}] push failed: {e}"); row["pushed"] = "failed"; problems += 1
                else:
                    marker.write_text(f"{mode}:{digest}"); row["pushed"] = mode
                    notify.send(f"✅ {BOOK['samhita']}: {len(chapters)} chapters sent to Sanity ({mode})." + (f" Review: {review}" if review else ""))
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
    ap.add_argument("step", choices=["split", "ocr", "assemble", "push", "all", "auto", "status", "add", "retry", "info", "export", "compare"])
    ap.add_argument("--book", help="name of books/<name>.json")
    ap.add_argument("--books", default="", help="auto: only these books, comma separated")
    ap.add_argument("--pdf", type=Path)
    ap.add_argument("--url", default="", help="add: link to the book (archive.org, Google Drive, direct PDF)")
    ap.add_argument("--name", default="", help="add: book name, e.g. \"Rasendra Chintamani\"")
    ap.add_argument("--language", default="Hindi", help="add: language of the commentary")
    ap.add_argument("--code", default="", help="add / export: the Studio code of the book (e.g. RASENDRACINTAMANI)")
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
        add_book(a.name, a.url, a.language, a.code); return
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
