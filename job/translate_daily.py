"""Translation workflow, separate from the verse analysis job.

    python job/translate_daily.py --mode teeka     translate every teeka (commentary) into TEEKA_LANGS
    python job/translate_daily.py --mode verses    add missing TRANSLATION_LANGS to verses that are already analysed

Everything is written as a DRAFT (auto: true, reviewStatus: "unreviewed") and appears on the review site's
"Translations" screen, where a reviewer can read, edit and approve it. Nothing here names an AI or a model.
It is safe to stop and restart at any time: each run translates only what is still missing.
"""
import sanity_guard  # noqa: F401  GUARD201: request tag and limit
import argparse
import json
import re
import sys
import uuid

import sanity_ai_daily as core
from sanity_ai_daily import (E, Exhausted, FatalConfig, LANGS, TRANSLATION_AUTHOR, generate, granth_rank, groq, log,
                             mutate, print_stats, _split, KEYS, MODEL_CHAIN, PROVIDERS)

TEEKA_LANGS = _split(E("TEEKA_LANGS")) or LANGS
CHUNK = int(E("TRANSLATE_CHUNK_CHARS", "3000"))          # a longer passage is cut at sentence ends and translated in pieces
BATCH_CHARS = int(E("TRANSLATE_BATCH_CHARS", "6000"))    # Sanskrit characters per AI request
BATCH_ITEMS = int(E("TRANSLATE_BATCH_ITEMS", "6"))       # passages per AI request

SYSTEM_TR = """You translate classical Sanskrit texts of Ayurveda (Samhitas, nighantus, and their commentaries / teekas).
Input JSON: {"items": [{"key": "...", "kind": "verse" | "commentary", "text": "<Sanskrit, Devanagari>", "languages": ["English", ...]}]}

For EVERY item, translate the text into EACH language listed for that item.
Rules:
- Be faithful and complete. Do not summarise, explain, add notes, or leave anything out.
- kind "verse": translate the verse as it reads. kind "commentary": translate the argument in clear connected prose;
  keep the commentator's references and quoted verses (translate them, or transliterate if they are names/citations).
- Keep technical terms (dosha, dhatu, drug and disease names, procedures) in their usual transliterated form, with a short
  gloss in brackets only when the text itself gives one.
- Write each language naturally in its own script (Hindi/Marathi in Devanagari, Gujarati in Gujarati script, English and French in Latin script).
- If a passage is corrupt or genuinely ambiguous, give your best faithful rendering and set "uncertain": true.
Output ONLY valid JSON, no markdown:
{"results": [{"key": "<same key>", "translations": {"<Language>": "<translation>", ...}, "uncertain": false}]}
"""


# ------------------------------------------------------------------ helpers
def split_text(text, limit):
    """Cut long Sanskrit at sentence ends (। ॥ or line breaks) into pieces of at most `limit` characters."""
    text = (text or "").strip()
    if len(text) <= limit:
        return [text]
    chunks, cur = [], ""
    for part in (x.strip() for x in re.split(r"(?<=[।॥])\s+|\n+", text)):
        if not part:
            continue
        while len(part) > limit:                       # one huge sentence: cut it at a space
            cut = part.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(part[:cut].strip())
            part = part[cut:].strip()
        if cur and len(cur) + 1 + len(part) > limit:
            chunks.append(cur)
            cur = part
        else:
            cur = f"{cur} {part}".strip()
    if cur:
        chunks.append(cur)
    return chunks


def validate(data, required):
    """required: {key: [languages]} -> {key: {"translations": {...}, "uncertain": bool}} or ValueError (retried elsewhere)."""
    items = data.get("results") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("no results list")
    out = {}
    for r in items:
        if not isinstance(r, dict) or r.get("key") not in required:
            continue
        tr = r.get("translations")
        if not isinstance(tr, dict):
            raise ValueError(f"no translations for {r.get('key')}")
        lower = {str(k).lower(): v for k, v in tr.items()}
        got = {}
        for lang in required[r["key"]]:
            v = lower.get(lang.lower())
            if not isinstance(v, str) or len(v.strip()) < 2:
                raise ValueError(f"empty {lang} translation for {r['key']}")
            got[lang] = v.strip()
        out[r["key"]] = {"translations": got, "uncertain": bool(r.get("uncertain"))}
    missing = [k for k in required if k not in out]
    if missing:
        raise ValueError(f"missing results for {missing[:3]}")
    return out


def _have(u):
    return {str(x).lower() for x in (u.get("have") or []) if x}


def _missing_expr(langs):
    return " || ".join(f'count(coalesce(translations, [])[language == "{L}"]) == 0' for L in langs)


def pending_query(mode, langs):
    m = _missing_expr(langs)
    if mode == "teeka":
        unit = f'count(teekas[defined(text) && text != "" && ({m})]) > 0'
        flt = f"count(verses[{unit}]) > 0 || count(groups[{unit}]) > 0"
    else:
        unit = f'defined(mula) && mula != "" && defined(sandhiviccheda) && sandhiviccheda != "" && defined(anvaya) && anvaya != "" && ({m})'
        flt = f"count(verses[coalesce(isGrouped, false) == false && {unit}]) > 0 || count(groups[{unit}]) > 0"
    return (f'*[_type == "chapter" && !(_id in path("drafts.**")) && ({flt})] | order(samhitaCode asc, sthana asc, chapter asc)'
            f'{{_id, title, samhitaCode, sthana, chapter}}')


def chapter_query(mode):
    if mode == "teeka":
        proj = '{_key, citation, "teekas": teekas[defined(text) && text != ""]{_key, name, author, text, "have": translations[].language}}'
        sel = "count(teekas) > 0"
        return (f'*[_id == $id][0]{{_id, title, "hasDraft": count(*[_id == "drafts." + ^._id]) > 0, '
                f'"units": coalesce(verses[{sel}]{{"kind": "verses", {proj[1:-1]}}}, []) + '
                f'coalesce(groups[{sel}]{{"kind": "groups", {proj[1:-1]}}}, [])}}')
    proj = '{_key, citation, mula, "have": translations[].language}'
    cond = 'defined(mula) && mula != "" && defined(sandhiviccheda) && sandhiviccheda != "" && defined(anvaya) && anvaya != ""'
    return (f'*[_id == $id][0]{{_id, title, "hasDraft": count(*[_id == "drafts." + ^._id]) > 0, '
            f'"units": coalesce(verses[coalesce(isGrouped, false) == false && {cond}]{{"kind": "verses", {proj[1:-1]}}}, []) + '
            f'coalesce(groups[{cond}]{{"kind": "groups", {proj[1:-1]}}}, [])}}')


def build_work(ch, mode, langs):
    """One entry per passage that still lacks some of `langs`."""
    work = []
    for u in ch.get("units") or []:
        if mode == "verses":
            missing = [L for L in langs if L.lower() not in _have(u)]
            if missing and (u.get("mula") or "").strip():
                work.append({"kind": u["kind"], "unit": u["_key"], "teeka": "", "role": "verse", "langs": missing,
                             "chunks": split_text(u["mula"], CHUNK), "name": u.get("citation") or u["_key"]})
        else:
            for t in u.get("teekas") or []:
                missing = [L for L in langs if L.lower() not in _have(t)]
                if missing and (t.get("text") or "").strip():
                    work.append({"kind": u["kind"], "unit": u["_key"], "teeka": t["_key"], "role": "commentary", "langs": missing,
                                 "chunks": split_text(t["text"], CHUNK), "name": f"{u.get('citation') or u['_key']} / {t.get('name') or 'teeka'}"})
    return work


def batches(work):
    """Groups chunks into requests of at most BATCH_ITEMS passages / BATCH_CHARS characters."""
    cur, size = [], 0
    for wi, w in enumerate(work):
        for ci, text in enumerate(w["chunks"]):
            if cur and (len(cur) >= BATCH_ITEMS or size + len(text) > BATCH_CHARS):
                yield cur
                cur, size = [], 0
            cur.append((f"{wi}.{ci}", w["role"], text, w["langs"]))
            size += len(text)
    if cur:
        yield cur


def patches(ch_id, w, texts):
    base = f'{w["kind"]}[_key=="{w["unit"]}"]' + (f'.teekas[_key=="{w["teeka"]}"]' if w["teeka"] else "")
    items = [{"_key": uuid.uuid4().hex[:12], "_type": "translation", "language": lang,
              **({"author": TRANSLATION_AUTHOR} if TRANSLATION_AUTHOR else {}),
              "text": txt, "auto": True, "reviewStatus": "unreviewed"} for lang, txt in texts.items()]
    return [{"patch": {"id": ch_id, "setIfMissing": {f"{base}.translations": []}}},
            {"patch": {"id": ch_id, "insert": {"after": f"{base}.translations[-1]", "items": items}}}]


def write(ch_id, w, texts):
    mutate(patches(ch_id, w, texts))


def process_chapter(c, mode, langs):
    ch = groq(chapter_query(mode), {"id": c["_id"]})
    if not ch:
        return 0
    if ch.get("hasDraft"):
        log(f"skip {ch['title']}: open Studio draft")
        return 0
    work = build_work(ch, mode, langs)
    if not work:
        return 0
    n_chunks = sum(len(w["chunks"]) for w in work)
    log(f"{ch['title']}: {len(work)} {'teekas' if mode == 'teeka' else 'verses'} to translate ({n_chunks} passages)")
    got, written = {}, 0
    for batch in batches(work):
        req = {k: langs_ for k, _, _, langs_ in batch}
        payload = json.dumps({"items": [{"key": k, "kind": role, "text": text, "languages": langs_} for k, role, text, langs_ in batch]},
                             ensure_ascii=False)
        try:
            _, res = generate([(k, text) for k, _, text, _ in batch], system=SYSTEM_TR, payload=payload,
                              validate=lambda d, req=req: validate(d, req))
        except (Exhausted, FatalConfig):
            raise
        except Exception as e:                       # one stubborn batch must not stop the chapter
            log(f"batch skipped ({e}); its passages stay untranslated for the next run")
            continue
        for k, r in res.items():
            got[k] = r["translations"]
        for wi, w in enumerate(work):                # write every passage whose pieces are all done
            if w.get("done") or not all(f"{wi}.{ci}" in got for ci in range(len(w["chunks"]))):
                continue
            texts = {L: "\n".join(got[f"{wi}.{ci}"][L] for ci in range(len(w["chunks"]))) for L in w["langs"]}
            write(c["_id"], w, texts)
            w["done"] = True
            written += 1
    return written


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["teeka", "verses"], default="teeka")
    ap.add_argument("--max-chapters", type=int, default=int(E("TRANSLATE_MAX_CHAPTERS_PER_RUN", "0")))
    a = ap.parse_args()
    if not (core.PROJECT and core.TOKEN):
        sys.exit("Set SANITY_PROJECT_ID and SANITY_TOKEN")
    langs = TEEKA_LANGS if a.mode == "teeka" else LANGS
    for L in langs:
        if not re.fullmatch(r"[A-Za-z][A-Za-z ()\-]*", L):
            sys.exit(f"Bad language name {L!r} in settings.env")
    log(f"translate [{a.mode}]: " + " | ".join(f"{p}: {len(KEYS[p])} key(s), models {MODEL_CHAIN[p]}" for p in PROVIDERS)
        + f" | languages {langs} | batch {BATCH_ITEMS} passages / {BATCH_CHARS} chars | thinking {E('GEMINI_THINKING_LEVEL') or 'default'}")
    todo = sorted(groq(pending_query(a.mode, langs)), key=lambda c: granth_rank(c.get("samhitaCode")))   # your Studio order
    core.log_granth_order(todo)
    done = 0
    for c in todo:
        if a.max_chapters and done >= a.max_chapters:
            break
        try:
            n = process_chapter(c, a.mode, langs)
            done += 1 if n else 0
        except Exhausted:
            log("no key/model could answer (daily quota used up, or Google overloaded for too long); stopping. Done so far is saved.")
            break
        except FatalConfig as e:
            log("FATAL:", e)
            sys.exit(1)
        except Exception as e:
            log(f"chapter {c['title']} failed: {e}")
    log(f"chapters with new translations this run: {done}")
    print_stats()


if __name__ == "__main__":
    main()
