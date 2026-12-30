"""Teeka workflow (commentaries): padaccheda, anvaya and English / Hindi translation. Separate from the verse job.

    python job/teeka_daily.py --mode padaccheda    word split of every Sanskrit teeka (sandhi undone, compounds with hyphens)
    python job/teeka_daily.py --mode anvaya        prose order of every Sanskrit teeka that already has a padaccheda
    python job/teeka_daily.py --mode translate     English / Hindi translation of every teeka (TEEKA_LANGS in settings.env)
    python job/teeka_daily.py --mode all           the three above, in this order

Verses (mula) come first, chapter by chapter: a chapter that still needs sandhi-viccheda, anvaya or a verse translation
is left for later; the teekas of every other chapter are done now, so this job can run beside the verse jobs.
To include all chapters: --force, or TEEKA_WAIT_FOR_MULA=0.

Where it writes (inside each verse / group, on each teeka):
    teekas[].padaccheda  + padacchedaMeta     teekas[].anvaya  + anvayaMeta     teekas[].translations[]
Everything is a draft: source "auto-draft", reviewStatus "unreviewed", translations credited to TRANSLATION_AUTHOR
(AyuPedia). No tool or model name is stored. Safe to stop and restart: only what is still missing is done, and a teeka
that is not Sanskrit (Hindi / Marathi / English commentary) gets a "skipped" marker instead of a made-up analysis.
"""
import sanity_guard  # noqa: F401  GUARD201: request tag and limit
import argparse
import json
import re
import sys
import time
import uuid
from datetime import datetime, timezone

import sanity_ai_daily as core
import sanskrit_tools as st
import translate_daily as tr
from sanity_ai_daily import (E, EXTRA_FILTER, KEYS, MODEL_CHAIN, PROVIDERS, Exhausted, FatalConfig, generate, granth_rank,
                             groq, log, mutate, print_stats, _split)

BATCH_ITEMS = int(E("TEEKA_BATCH_ITEMS", "4"))        # passages per request
BATCH_CHARS = int(E("TEEKA_BATCH_CHARS", "4000"))     # Sanskrit characters per request
CHUNK = int(E("TEEKA_CHUNK_CHARS", "1500"))           # longer teekas are cut at sentence ends and joined again
MAX_CHAPTERS = int(E("TEEKA_MAX_CHAPTERS_PER_RUN", "0"))
ANVAYA_AFTER_PADACCHEDA = E("TEEKA_ANVAYA_AFTER_PADACCHEDA", "1") != "0"
TRANSLATE_LANGS = _split(E("TEEKA_LANGS")) or core.LANGS
WAIT_FOR_MULA = E("TEEKA_WAIT_FOR_MULA", "1") != "0"   # on by default

# ------------------------------------------------------------------ prompts
SYSTEM_PADA = """You are an expert in Sanskrit grammar and in the classical commentaries (teekas) on the Ayurvedic Samhitas.
Input JSON: {"items": [{"key": "...", "text": "<Sanskrit commentary, Devanagari>"}]}
For EVERY item return "padaccheda": the same text with every word separated by single spaces and sandhi undone.
 - Restore the underlying letters: visarga (सः not स), final म् for anusvara where it stood for म्, avagraha (अ), consonant and vowel sandhi.
 - Compound members are joined by a hyphen (धर्म-अर्थ-सुख-साधनम्). Do not split a word that is not a compound.
 - Keep line breaks, danda marks (।, ॥), numerals, verse numbers, citations and anything in brackets EXACTLY as they are.
 - If the commentary quotes a verse, split that too. Never translate, explain, correct, shorten or add words.
 - "uncertain": true when you are unsure of a split, a compound or the reading; otherwise false.
Return ONLY JSON: {"results": [{"key": "...", "padaccheda": "...", "uncertain": false}]}

Example (verified):
text: आयुर्हिताहितं व्याधेर्निदानं शमनं तथा ।
padaccheda: आयुः हित-अहितम् व्याधेः निदानम् शमनम् तथा ।
text: अत्र आयुःशब्देन शरीरेन्द्रियसत्त्वात्मसंयोगो गृह्यते ।
padaccheda: अत्र आयुः-शब्देन शरीर-इन्द्रिय-सत्त्व-आत्म-संयोगः गृह्यते ।"""

SYSTEM_ANV = """You are an expert in Sanskrit grammar and in the classical commentaries (teekas) on the Ayurvedic Samhitas.
Input JSON: {"items": [{"key": "...", "text": "<Sanskrit commentary, Devanagari>"}]}
For EVERY item return "anvaya": the prose (natural) order of the sentences.
 - Work sentence by sentence and keep the sentences in the same order; end each with । exactly where the input ends it.
 - Rejoin compounds (no hyphens). Inside a sentence: a subordinate / relative clause (यत्र, यथा, यः, यदि) first, then the main clause;
   inside a clause: subject with its modifiers, then the other karakas, then the predicate, verb last.
 - A sentence that is already in natural prose order stays as it is. Do not shorten, summarise, translate or comment.
 - Words that are not in the text but are needed to complete the sense go in round brackets, e.g. (भवति), (पुरुषेण).
 - Keep numerals, verse numbers, citations and anything already in brackets as they are.
 - "uncertain": true when you are unsure of the construction or the reading; otherwise false.
Return ONLY JSON: {"results": [{"key": "...", "anvaya": "...", "uncertain": false}]}

Example (verified):
text: आयुर्हिताहितं व्याधेर्निदानं शमनं तथा ।विद्यते यत्र विद्वद्भिः स आयुर्वेद उच्यते ॥
anvaya: यत्र आयुः हिताहितम् तथा व्याधेः निदानम् शमनम् विद्यते, सः विद्वद्भिः आयुर्वेदः उच्यते।"""

# ------------------------------------------------------------------ what language is a teeka written in?
_HI = set("है हैं के की को से में और हुआ हुई हुए करता करती करते करने वाला वाले वाली जो यह इस उस था थी थे हो पर ही भी कि द्वारा लिए होता होती होते देता देती देते जाता जाती जाते सकता सकती चाहिए".split())
_MR = set("आहे आणि म्हणजे च्या मध्ये केले करतो करते होतो होते त्याचे त्याला ज्या".split())
_DEV = re.compile(r"[\u0900-\u0963]")


def text_language(text):
    """'english' | 'hindi' | 'marathi' | 'sanskrit' | 'other'. Hindi and Marathi are told apart from Sanskrit by function words
    that Sanskrit prose does not have; this is a heuristic, a wrong guess only means one passage is skipped or analysed."""
    t = text or ""
    dev, lat = len(_DEV.findall(t)), len(re.findall(r"[A-Za-z]", t))
    if lat > dev:
        return "english"
    if dev < 8:
        return "other"
    toks = [x.strip("।॥,;:.()[]-–—'\"") for x in t.split()]
    toks = [x for x in toks if x]
    for name, words in (("hindi", _HI), ("marathi", _MR)):
        hits = sum(x in words for x in toks)
        if hits >= 3 and hits / max(len(toks), 1) >= 0.12:
            return name
    return "sanskrit"


# ------------------------------------------------------------------ validation (one answer = several passages)
def _norm_len(s):
    return len(_DEV.findall(s or ""))


def _items(data, field, required):
    items = data.get("results") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("no results list")
    rows = {r.get("key"): r for r in items if isinstance(r, dict)}
    out = {}
    for key, src in required.items():
        r = rows.get(key)
        val = str((r or {}).get(field) or "").replace("\\n", "\n").strip()
        if not val:
            raise ValueError(f"empty {field} for {key}")
        ratio = _norm_len(val) / (_norm_len(src) or 1)
        lo, hi = (0.75, 1.6) if field == "padaccheda" else (0.5, 1.9)
        if not lo <= ratio <= hi:                       # text was dropped or invented wholesale
            raise ValueError(f"{field} for {key} has {ratio:.2f}x the letters of the original")
        out[key] = {field: val, "uncertain": bool((r or {}).get("uncertain"))}
    return out


def validate_pada(data, required):
    out = _items(data, "padaccheda", required)
    for k, r in out.items():
        r["flags"] = pada_flags(required[k], r["padaccheda"], r["uncertain"])
    return out


def validate_anv(data, required):
    out = _items(data, "anvaya", required)
    for k, r in out.items():
        r["flags"] = anvaya_flags(required[k], r["anvaya"], r["uncertain"])
    return out


def pada_flags(text, pada, uncertain=False):
    flags = []
    if re.search(r"[A-Za-z]", re.sub(r"\([^)]*\)|\[[^\]]*\]", "", pada)):
        flags.append("latin-chars")
    if pada.count("\n") < (text or "").strip().count("\n"):
        flags.append("line-count")
    if uncertain:
        flags.append("uncertain")
    r = st.sandhi_ratio(text, pada)
    if r is not None and r < st.SANDHI_MIN:
        flags.append("sandhi-letters")
    return flags


def anvaya_flags(text, anv, uncertain=False, pada=None):
    flags = []
    if re.search(r"[A-Za-z]", re.sub(r"\([^)]*\)|\[[^\]]*\]", "", anv)):
        flags.append("latin-chars")
    if uncertain:
        flags.append("uncertain")
    if pada:
        m = st.missing_fraction(pada, anv)
        if m is not None and m > st.ANVAYA_MAX_MISSING:
            flags.append("anvaya-words")
    return flags


# ------------------------------------------------------------------ queries
T = 'defined(text) && text != ""'


def _unit_has(cond):
    return f'count(teekas[{T} && {cond}]) > 0'


def _cond(mode):
    if mode == "padaccheda":
        return '(!defined(padaccheda) || padaccheda == "") && !defined(padacchedaMeta.source)'
    if mode == "anvaya":
        c = '(!defined(anvaya) || anvaya == "") && !defined(anvayaMeta.source)'
        return c + (' && defined(padaccheda) && padaccheda != ""' if ANVAYA_AFTER_PADACCHEDA else "")
    raise ValueError(mode)


def pending_query(mode, lang=None):
    if mode == "translate":
        cond = f'count(coalesce(translations, [])[language == "{lang}"]) == 0'
    else:
        cond = _cond(mode)
    has = _unit_has(cond)
    extra = f" && ({EXTRA_FILTER})" if EXTRA_FILTER else ""        # e.g. PDF imports only after a reviewer approved them
    skip = " && !(samhitaCode in $skip)" if mode == "translate" else ""
    return (f'*[_type == "chapter" && !(_id in path("drafts.**")){extra}{skip} && '
            f'(count(verses[{has}]) > 0 || count(groups[{has}]) > 0)] | order(samhitaCode asc, sthana asc, chapter asc)'
            f'{{_id, title, samhitaCode, sthana, chapter}}')


CHAPTER_Q = """*[_id == $id][0]{_id, title, "hasDraft": count(*[_id == "drafts." + ^._id]) > 0,
  "units": coalesce(verses[count(teekas) > 0]{"kind": "verses", _key, citation, "teekas": teekas[defined(text) && text != ""]
      {_key, name, text, padaccheda, anvaya, "have": translations[].language, "meta": [padacchedaMeta.source, anvayaMeta.source]}}, [])
    + coalesce(groups[count(teekas) > 0]{"kind": "groups", _key, citation, "teekas": teekas[defined(text) && text != ""]
      {_key, name, text, padaccheda, anvaya, "have": translations[].language, "meta": [padacchedaMeta.source, anvayaMeta.source]}}, [])}"""


def book_languages():
    """{samhitaCode: commentary language}: a book whose printed commentary is Hindi needs no Hindi translation of it."""
    try:
        rows = groq('*[_type == "granth" && defined(commentaryLanguage)]{code, commentaryLanguage}') or []
    except Exception:
        return {}
    return {r["code"]: str(r["commentaryLanguage"]).strip().lower() for r in rows if r.get("code")}


# ------------------------------------------------------------------ work lists
def build_work(ch, mode, langs=None):
    """One entry per teeka that still needs `mode`."""
    work, skipped = [], []
    for u in ch.get("units") or []:
        for t in u.get("teekas") or []:
            text = (t.get("text") or "").strip()
            if not text:
                continue
            lang = text_language(text)
            where = f"{u.get('citation') or u['_key']} / {t.get('name') or 'teeka'}"
            base = {"kind": u["kind"], "unit": u["_key"], "teeka": t["_key"], "name": where, "text": text, "lang": lang}
            if mode == "translate":
                have = {str(x).lower() for x in (t.get("have") or []) if x}
                own = {"hindi": "hindi", "marathi": "marathi", "english": "english"}.get(lang)
                missing = [L for L in langs if L.lower() not in have and L.lower() != own]
                if missing:
                    work.append({**base, "role": "commentary", "langs": missing, "chunks": tr.split_text(text, CHUNK)})
                continue
            field = mode
            if (t.get(field) or "").strip():
                continue
            if lang != "sanskrit":
                skipped.append(base)                      # not Sanskrit: mark it so it is not offered again
                continue
            if mode == "anvaya" and ANVAYA_AFTER_PADACCHEDA and not (t.get("padaccheda") or "").strip():
                continue
            if (t.get("meta") or [None, None])[0 if mode == "padaccheda" else 1]:      # already analysed or marked "skipped"
                continue
            work.append({**base, "padaccheda": t.get("padaccheda") or "", "chunks": tr.split_text(text, CHUNK)})
    return work, skipped


def batches(work):
    cur, size = [], 0
    for wi, w in enumerate(work):
        for ci, text in enumerate(w["chunks"]):
            if cur and (len(cur) >= BATCH_ITEMS or size + len(text) > BATCH_CHARS):
                yield cur
                cur, size = [], 0
            cur.append((f"{wi}.{ci}", text))
            size += len(text)
    if cur:
        yield cur


# ------------------------------------------------------------------ writing
def _path(w):
    return f'{w["kind"]}[_key=="{w["unit"]}"].teekas[_key=="{w["teeka"]}"]'


def _meta(flags, source="auto-draft"):
    return {"source": source, "reviewStatus": "unreviewed", "importedAt": datetime.now(timezone.utc).isoformat(), "qualityFlags": flags}


STATE_Q = """*[_id == $id][0]{_rev,
  "units": coalesce(verses[count(teekas) > 0]{"kind": "verses", _key, "teekas": teekas[]{_key, padaccheda, anvaya,
      "pm": padacchedaMeta.source, "am": anvayaMeta.source, "have": translations[].language}}, [])
    + coalesce(groups[count(teekas) > 0]{"kind": "groups", _key, "teekas": teekas[]{_key, padaccheda, anvaya,
      "pm": padacchedaMeta.source, "am": anvayaMeta.source, "have": translations[].language}}, [])}"""


def write_batch(ch_id, field, rows):
    """rows = [(work, value, flags)], value None = mark as skipped. One read and one write for all of them.
    Anything filled in the meantime is left alone. Returns how many values were written."""
    if not rows:
        return 0
    for attempt in (1, 2, 3):
        cur = groq(STATE_Q, {"id": ch_id})
        if not cur:
            return 0
        now = {(u["kind"], u["_key"], t["_key"]): t for u in cur.get("units") or [] for t in u.get("teekas") or []}
        sets, n = {}, 0
        for w, value, flags in rows:
            t = now.get((w["kind"], w["unit"], w["teeka"]))
            if t is None or t.get("pm" if field == "padaccheda" else "am") or (value is not None and t.get(field)):
                continue
            base = _path(w)
            if value is None:
                sets[f"{base}.{field}Meta"] = _meta(["not-sanskrit"], source="skipped")
            else:
                sets[f"{base}.{field}"] = value
                sets[f"{base}.{field}Meta"] = _meta(flags)
                n += 1
        if not sets:
            return 0
        try:
            mutate([{"patch": {"id": ch_id, "ifRevisionID": cur["_rev"], "set": sets}}])
            return n
        except RuntimeError as e:                      # another job changed the chapter just now: read again
            if "409" not in str(e) or attempt == 3:
                raise


# ------------------------------------------------------------------ one chapter
def process_chapter(c, mode, langs=None):
    ch = groq(CHAPTER_Q, {"id": c["_id"]})
    if not ch:
        return 0
    if ch.get("hasDraft"):
        log(f"skip {ch['title']}: open Studio draft")
        return 0
    work, skipped = build_work(ch, mode, langs)
    if mode != "translate":
        write_batch(c["_id"], mode, [(w, None, []) for w in skipped])
    if not work:
        return 0
    log(f"{ch['title']}: {len(work)} teekas for {mode} ({sum(len(w['chunks']) for w in work)} passages)")
    got, written = {}, 0
    for batch in batches(work):
        ids = dict(batch)
        try:
            if mode == "translate":
                req = {k: work[int(k.split('.')[0])]["langs"] for k, _ in batch}
                payload = json.dumps({"items": [{"key": k, "kind": "commentary", "text": t, "languages": req[k]} for k, t in batch]},
                                     ensure_ascii=False)
                _, res = generate(batch, system=tr.SYSTEM_TR, payload=payload, validate=lambda d, req=req: tr.validate(d, req))
            else:
                system, check = (SYSTEM_PADA, validate_pada) if mode == "padaccheda" else (SYSTEM_ANV, validate_anv)
                payload = json.dumps({"items": [{"key": k, "text": t} for k, t in batch]}, ensure_ascii=False)
                _, res = generate(batch, system=system, payload=payload, validate=lambda d, ids=ids, check=check: check(d, ids))
        except (Exhausted, FatalConfig):
            raise
        except Exception as e:                          # one stubborn batch must not stop the chapter
            log(f"batch skipped ({e}); its teekas stay as they are for the next run")
            continue
        got.update(res)
        ready, muts = [], []
        for wi, w in enumerate(work):                   # write every teeka whose pieces are all done
            if w.get("done") or not all(f"{wi}.{ci}" in got for ci in range(len(w["chunks"]))):
                continue
            parts = [got[f"{wi}.{ci}"] for ci in range(len(w["chunks"]))]
            if mode == "translate":
                texts = {L: "\n".join(p["translations"][L] for p in parts) for L in w["langs"]}
                muts += tr.patches(c["_id"], w, texts)
                ok = True
            else:
                joined = "\n".join(p[mode] for p in parts)
                flags = []
                for p in parts:
                    flags += [f for f in p["flags"] if f not in flags]
                if mode == "anvaya":
                    flags += [f for f in anvaya_flags(w["text"], joined, False, w["padaccheda"]) if f not in flags]
                ready.append((w, joined, flags))
                ok = False
            w["done"] = True
            written += 1 if ok else 0
        if muts:
            mutate(muts)
        if mode != "translate":
            written += write_batch(c["_id"], mode, ready)
    return written


# ------------------------------------------------------------------ all three steps together (--mode all)
MAX_MINUTES = int(E("TEEKA_MAX_MINUTES", "165"))    # stop cleanly before the workflow's 180-minute cap


def _id(w):
    return (w["kind"], w["unit"], w["teeka"])


def ai_step(work, mode, out):
    """Runs one step for the given teekas. Finished ones are put in out[teeka] = (work, value, flags)."""
    got = {}
    for batch in batches(work):
        ids = dict(batch)
        try:
            if mode == "translate":
                req = {k: work[int(k.split('.')[0])]["langs"] for k, _ in batch}
                payload = json.dumps({"items": [{"key": k, "kind": "commentary", "text": t, "languages": req[k]} for k, t in batch]},
                                     ensure_ascii=False)
                _, res = generate(batch, system=tr.SYSTEM_TR, payload=payload, validate=lambda d, req=req: tr.validate(d, req))
            else:
                system, check = (SYSTEM_PADA, validate_pada) if mode == "padaccheda" else (SYSTEM_ANV, validate_anv)
                payload = json.dumps({"items": [{"key": k, "text": t} for k, t in batch]}, ensure_ascii=False)
                _, res = generate(batch, system=system, payload=payload, validate=lambda d, ids=ids, check=check: check(d, ids))
        except (Exhausted, FatalConfig):
            raise
        except Exception as e:
            log(f"batch skipped ({e}); it stays for the next run")
            continue
        got.update(res)
        for wi, w in enumerate(work):
            if _id(w) in out or not all(f"{wi}.{ci}" in got for ci in range(len(w["chunks"]))):
                continue
            parts = [got[f"{wi}.{ci}"] for ci in range(len(w["chunks"]))]
            if mode == "translate":
                out[_id(w)] = (w, {L: "\n".join(p["translations"][L] for p in parts) for L in w["langs"]}, [])
                continue
            joined = "\n".join(p[mode] for p in parts)
            flags = []
            for p in parts:
                flags += [f for f in p["flags"] if f not in flags]
            if mode == "anvaya":
                flags += [f for f in anvaya_flags(w["text"], joined, False, w["padaccheda"]) if f not in flags]
            out[_id(w)] = (w, joined, flags)


def save_all(ch_id, pada, anv, trans, skips):
    """One read and one write for everything. Whatever was filled in the meantime is left alone."""
    if not (pada or anv or trans or skips):
        return 0
    for attempt in (1, 2, 3):
        cur = groq(STATE_Q, {"id": ch_id})
        if not cur:
            return 0
        now = {(u["kind"], u["_key"], t["_key"]): t for u in cur.get("units") or [] for t in u.get("teekas") or []}
        sets, muts, touched = {}, [], set()
        for field, meta, done in (("padaccheda", "pm", pada), ("anvaya", "am", anv)):
            for key, (w, value, flags) in done.items():
                t = now.get(key)
                if t is None or t.get(meta) or t.get(field):
                    continue
                sets[f"{_path(w)}.{field}"] = value
                sets[f"{_path(w)}.{field}Meta"] = _meta(flags)
                touched.add(key)
        for w, field in skips:
            t = now.get(_id(w))
            if t is not None and not t.get("pm" if field == "padaccheda" else "am"):
                sets[f"{_path(w)}.{field}Meta"] = _meta(["not-sanskrit"], source="skipped")
        if sets:
            muts.append({"patch": {"id": ch_id, "set": sets}})
        for key, (w, texts, _) in trans.items():
            t = now.get(key)
            have = {str(x).lower() for x in (t or {}).get("have") or [] if x}
            missing = {L: x for L, x in texts.items() if L.lower() not in have}
            if t is not None and missing:
                muts += tr.patches(ch_id, w, missing)
                touched.add(key)
        if not muts:
            return 0
        muts[0]["patch"]["ifRevisionID"] = cur["_rev"]
        try:
            mutate(muts)
            return len(touched)
        except RuntimeError as e:
            if "409" not in str(e) or attempt == 3:
                raise


def process_combined(c, langs, deadline):
    ch = groq(CHAPTER_Q, {"id": c["_id"]})
    if not ch:
        return 0
    if ch.get("hasDraft"):
        log(f"skip {ch['title']}: open Studio draft")
        return 0
    teekas = [(u, t) for u in ch.get("units") or [] for t in u.get("teekas") or []]
    skips, todo = [], []
    for u, t in teekas:
        one = {"units": [{**u, "teekas": [t]}]}
        pw, ps = build_work(one, "padaccheda")
        aw, as_ = build_work(one, "anvaya")
        rw = build_work(one, "translate", langs)[0] if langs else []
        skips += [(w, "padaccheda") for w in ps] + [(w, "anvaya") for w in as_]
        if pw or aw or rw:
            todo.append((u, t))
    if not todo:
        save_all(c["_id"], {}, {}, {}, skips)
        return 0
    log(f"{ch['title']}: {len(todo)} teekas to finish")
    written = 0
    for i in range(0, len(todo), BATCH_ITEMS):
        if time.monotonic() > deadline:
            break
        group = todo[i:i + BATCH_ITEMS]
        units = lambda: {"units": [{**u, "teekas": [t]} for u, t in group]}
        pada, anv, trans = {}, {}, {}
        try:
            ai_step(build_work(units(), "padaccheda")[0], "padaccheda", pada)
            for u, t in group:                       # the new padaccheda is what anvaya works from
                key = (u["kind"], u["_key"], t["_key"])
                if key in pada:
                    t["padaccheda"] = pada[key][1]
            ai_step(build_work(units(), "anvaya")[0], "anvaya", anv)
            if langs:
                ai_step(build_work(units(), "translate", langs)[0], "translate", trans)
        finally:                                     # keep what is done, even when the AI quota ends
            written += save_all(c["_id"], pada, anv, trans, skips)
            skips = []
    return written


def run_combined(max_chapters, busy=frozenset()):
    deadline = time.monotonic() + MAX_MINUTES * 60
    chapters = {c["_id"]: c for mode in ("padaccheda", "anvaya", "translate") for c in pending(mode) if c["_id"] not in busy}
    todo = sorted(chapters.values(), key=lambda c: (granth_rank(c.get("samhitaCode")), str(c.get("samhitaCode")),
                                                   c.get("sthana") or 0, c.get("chapter") or 0))
    by_book = book_languages()
    log(f"[all] {len(todo)} chapters waiting")
    core.log_granth_order(todo)
    done = 0
    for c in todo:
        if (max_chapters and done >= max_chapters) or time.monotonic() > deadline:
            break
        langs = [L for L in langs_for_translate() if by_book.get(c.get("samhitaCode")) != L.lower()]
        try:
            done += 1 if process_combined(c, langs, deadline) else 0
        except Exhausted:
            log("no key/model could answer; stopping. Done so far is saved.")
            break
        except FatalConfig as e:
            log("FATAL:", e)
            sys.exit(1)
        except Exception as e:
            log(f"chapter {c['title']} failed: {e}")
    log(f"[all] chapters with new results this run: {done}")


# ------------------------------------------------------------------ verses (mula) come first
def mula_remaining():
    """Chapters the verse jobs still have work on: sandhi / anvaya (daily.yml) or a verse translation (translate.yml).
    A chapter with an open Studio draft is left out: those jobs skip it, so it would hold the teekas back for ever."""
    drafts = {i[len("drafts."):] for i in groq('*[_type == "chapter" && _id in path("drafts.**")]._id') or []}
    waiting = {}
    for query in (core.PENDING_Q, tr.pending_query("verses", core.LANGS)):
        for c in groq(query) or []:
            if c["_id"] not in drafts:
                waiting[c["_id"]] = c
    return list(waiting.values())


# ------------------------------------------------------------------ run
def pending(mode):
    if mode != "translate":
        return groq(pending_query(mode))
    skip_by_lang = {}
    for code, lang in book_languages().items():
        skip_by_lang.setdefault(lang, []).append(code)
    seen = {}
    for L in langs_for_translate():
        for c in groq(pending_query("translate", L), {"skip": skip_by_lang.get(L.lower(), [])}):
            seen[c["_id"]] = c
    return list(seen.values())


def langs_for_translate():
    return TRANSLATE_LANGS


def run_mode(mode, max_chapters, busy=frozenset()):
    langs = langs_for_translate() if mode == "translate" else None
    todo = sorted((c for c in pending(mode) if c["_id"] not in busy),
                  key=lambda c: granth_rank(c.get("samhitaCode")))        # your Studio order
    log(f"[{mode}] {len(todo)} chapters waiting")
    core.log_granth_order(todo)
    done = 0
    for c in todo:
        if max_chapters and done >= max_chapters:
            break
        try:
            done += 1 if process_chapter(c, mode, langs) else 0
        except Exhausted:
            log("no key/model could answer (daily quota used up, or overloaded for too long); stopping. Done so far is saved.")
            return False
        except FatalConfig as e:
            log("FATAL:", e)
            sys.exit(1)
        except Exception as e:
            log(f"chapter {c['title']} failed: {e}")
    log(f"[{mode}] chapters with new results this run: {done}")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["padaccheda", "anvaya", "translate", "all"], default="all")
    ap.add_argument("--max-chapters", type=int, default=MAX_CHAPTERS)
    ap.add_argument("--force", action="store_true", help="also do chapters whose verses (mula) are still pending")
    a = ap.parse_args()
    if not (core.PROJECT and core.TOKEN):
        sys.exit("Set SANITY_PROJECT_ID and SANITY_TOKEN")
    for L in TRANSLATE_LANGS:
        if not re.fullmatch(r"[A-Za-z][A-Za-z ()\-]*", L):
            sys.exit(f"Bad language name {L!r} in settings.env")
    log(f"teeka [{a.mode}]: " + " | ".join(f"{p}: {len(KEYS[p])} key(s), models {MODEL_CHAIN[p]}" for p in PROVIDERS)
        + f" | languages {TRANSLATE_LANGS} | batch {BATCH_ITEMS} passages / {BATCH_CHARS} chars | chunk {CHUNK}")
    waiting = mula_remaining() if WAIT_FOR_MULA and not a.force else []
    busy = {c["_id"] for c in waiting}
    if waiting:
        names = ", ".join(str(c.get("title") or c["_id"]) for c in waiting[:5])
        log(f"verses (mula) still pending in {len(waiting)} chapter(s), their teekas wait, e.g. {names}")
    if a.mode == "all":
        run_combined(a.max_chapters, busy)
    for m in ([] if a.mode == "all" else [a.mode]):
        if not run_mode(m, a.max_chapters, busy):
            break                                        # quota is gone: the next scheduled run continues
    print_stats()


if __name__ == "__main__":
    main()
