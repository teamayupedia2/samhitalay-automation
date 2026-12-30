"""Enrichment job (separate from the sandhi/anvaya job and from the translation job).

    python job/enrich_daily.py --mode det        FREE, no AI: chandas, laghu-guru, transliterations, consistency checks, unknown words
    python job/enrich_daily.py --mode ai         AI: verse type, tags, one-line summary (needs sandhi + anvaya to exist already)
    python job/enrich_daily.py --mode refs       FREE: cross references (parallel / partial / related) over the whole dataset
    python job/enrich_daily.py --mode words      AI: word-level layer (padartha, grammar tags, samasa vigraha, dhatus, Koshalaya links), see words_daily.py
    python job/enrich_daily.py --mode all        det, ai, refs, words-stale, then words (the heavy one goes last)
    python job/enrich_daily.py --mode calibrate  prints how today's check thresholds behave on verses your reviewers approved

Safe to stop and restart: each run only does what is still missing. Everything the AI writes is a draft
(source "auto-draft", reviewStatus "unreviewed"); no AI or model name is stored anywhere.
Chapters with an open Studio draft are skipped, exactly like the other jobs.
"""
import sanity_guard  # noqa: F401  GUARD201: request tag and limit
import argparse
import json
import re
import statistics
import sys
import uuid
from datetime import datetime, timezone

import sanity_ai_daily as core
import sanskrit_tools as st
from sanity_ai_daily import (E, Exhausted, FatalConfig, LANGS, generate, granth_rank, groq, log, mutate, print_stats,
                             _split, KEYS, MODEL_CHAIN, PROVIDERS)

CHECKS_VERSION = 1            # raise it to recompute the free fields everywhere after improving the rules
SCRIPTS = _split(E("TRANSLITERATE_SCRIPTS", "iast,hk,gujarati,telugu,kannada"))
ENRICH_LANGS = _split(E("ENRICH_LANGS")) or LANGS          # summary languages
ENRICH_BATCH = int(E("ENRICH_BATCH", "6"))                 # verses per AI request
AUTO_FLAGS = {"sandhi-letters", "anvaya-words"}
CHAPTER_ORDER = "order(samhitaCode asc, sthana asc, chapter asc)"

VERSE_TYPES = ["definition", "enumeration", "etiology", "symptoms", "treatment", "formulation", "diet_regimen",
               "dravya_properties", "anatomy_physiology", "prognosis", "procedure_surgery", "pharmacy", "principle",
               "conduct_ethics", "narrative", "other"]
TAG_CATEGORIES = ["dosha", "dhatu", "mala", "srotas", "rasa", "guna", "viryavipaka", "roga", "lakshana", "dravya", "kalpa",
                  "chikitsa", "ahara", "vihara", "anga", "kala", "concept", "person", "other"]


# ------------------------------------------------------------------ helpers
def is_draft_meta(m):
    """Machine-written and not yet reviewed (same rule as the review website)."""
    return bool(m) and re.match(r"^(ai-|auto)", str(m.get("source") or "")) is not None and m.get("reviewStatus") == "unreviewed"


def chapters_pending(cond, params=None):
    q = (f'*[_type == "chapter" && !(_id in path("drafts.**"))]{{_id, title, samhitaCode, sthana, chapter, '
         f'"n": count(verses[coalesce(isGrouped, false) == false && {cond}]) + count(groups[{cond}])}}[n > 0] | {CHAPTER_ORDER}')
    return sorted(groq(q, params), key=lambda c: granth_rank(c.get("samhitaCode")))


def has_draft(cid):
    return bool(groq('count(*[_id == $d]) > 0', {"d": "drafts." + cid}))


# ------------------------------------------------------------------ 1. FREE fields
DET_COND = 'defined(mula) && mula != "" && coalesce(autoChecks.version, 0) < $v'
META = "{source, reviewStatus, qualityFlags}"
DET_UNIT = f'{{_key, mula, sandhiviccheda, anvaya, analysisMeta{META}, anvayaMeta{META}}}'
DET_CH = (f'*[_id == $id][0]{{_id, title, '
          f'"v": verses[coalesce(isGrouped, false) == false && {DET_COND}]{DET_UNIT}, "g": groups[{DET_COND}]{DET_UNIT}}}')


def det_unit(kind, u, lexicon, now):
    base = f'{kind}[_key=="{u["_key"]}"]'
    sets, unsets = {}, []
    pr = st.analyze_prosody(u["mula"])
    for f in ("laghuGuru", "syllableCount", "chandas", "chandasNote"):
        unsets.append(f"{base}.{f}")
    if pr:
        sets[f"{base}.laghuGuru"], sets[f"{base}.syllableCount"] = pr["laghuGuru"], pr["syllables"]
        unsets = [x for x in unsets if not x.endswith(("laghuGuru", "syllableCount"))]
        if pr["chandas"]:
            sets[f"{base}.chandas"], sets[f"{base}.chandasNote"] = pr["chandas"], pr["note"]
            unsets = [x for x in unsets if not x.endswith(("chandas", "chandasNote"))]
    sets[f"{base}.transliterations"] = [{"_type": "transliteration", "_key": sc, "script": sc, "text": st.transliterate(u["mula"], sc)}
                                        for sc in SCRIPTS]
    sandhi, anv = (u.get("sandhiviccheda") or "").strip(), (u.get("anvaya") or "").strip()
    if sandhi and anv:
        flags = st.check_analysis(u["mula"], sandhi, anv)
        for meta, flag in (("analysisMeta", "sandhi-letters"), ("anvayaMeta", "anvaya-words")):
            m = u.get(meta)
            if is_draft_meta(m):                       # never touch verses a person has already reviewed or edited
                old = list(m.get("qualityFlags") or [])
                new = [x for x in old if x not in AUTO_FLAGS] + ([flag] if flag in flags else [])
                if new != old:
                    sets[f"{base}.{meta}.qualityFlags"] = new
    if lexicon and sandhi:
        miss = st.unknown_words(sandhi, lexicon)
        if miss:
            sets[f"{base}.lexiconMiss"] = miss
        else:
            unsets.append(f"{base}.lexiconMiss")
    sets[f"{base}.autoChecks"] = {"version": CHECKS_VERSION, "at": now}
    return sets, unsets


def run_det(a, lexicon):
    todo = chapters_pending(DET_COND, {"v": CHECKS_VERSION})
    log(f"free fields: {len(todo)} chapters to do")
    done = 0
    for c in todo:
        if a.max_chapters and done >= a.max_chapters:
            break
        try:
            if has_draft(c["_id"]):
                log(f"skip {c['title']}: open Studio draft")
                continue
            ch = groq(DET_CH, {"id": c["_id"], "v": CHECKS_VERSION})
            now = datetime.now(timezone.utc).isoformat()
            units = [("verses", u) for u in ch.get("v") or []] + [("groups", u) for u in ch.get("g") or []]
            for i in range(0, len(units), 50):                 # keep each write small
                sets, unsets = {}, []
                for kind, u in units[i:i + 50]:
                    s_, u_ = det_unit(kind, u, lexicon, now)
                    sets.update(s_)
                    unsets += u_
                patch = {"id": c["_id"], "set": sets}
                if unsets:
                    patch["unset"] = unsets
                mutate([{"patch": patch}])
            done += 1
            log(f"  {c['title']}: {len(units)} verses/groups")
        except Exception as e:
            log(f"chapter {c['title']} failed: {' '.join(str(e).split())[:150]}")
    log(f"free fields written for {done} chapters")


# ------------------------------------------------------------------ 2. AI: verse type, tags, one-line summary
SYSTEM_ENRICH = f"""You index classical Sanskrit verses of Ayurveda (Samhitas, Nighantus) for a digital library.
Input JSON: {{"languages": ["English", ...], "verses": [{{"key": "...", "mula": "<verse, Devanagari>", "anvaya": "<prose order>"}}]}}

For EVERY verse return:
  verseType - exactly one of: {", ".join(VERSE_TYPES)}
     definition = defines a term / the science;  enumeration = lists items (types, qualities, members);
     etiology = causes of disease;  symptoms = signs and symptoms;  treatment = therapy / what to do for a condition;
     formulation = a recipe or named preparation with its contents;  diet_regimen = pathya-apathya, ahara, vihara, dinacharya;
     dravya_properties = properties/actions of a drug or food;  anatomy_physiology = body, its parts and functions;
     prognosis = curable/incurable, omens, signs of death;  procedure_surgery = a surgical or para-surgical procedure, instruments;
     pharmacy = how to collect, prepare, store, dose;  principle = a general doctrine (siddhanta, a rule);
     conduct_ethics = duties of physician/patient/student, sadvritta;  narrative = introductory or dialogue lines, colophons;  other.
  tags - the specific things the verse speaks about, at most 10, each {{"category": ..., "term": "<Devanagari>"}}.
     category is one of: {", ".join(TAG_CATEGORIES)}
     dosha (vata, pitta, kapha and their subtypes), dhatu (rasa, rakta, mamsa ... as tissues), mala, srotas,
     rasa (the six tastes), guna (qualities such as guru, laghu, ushna), viryavipaka (virya, vipaka, prabhava),
     roga (a named disease), lakshana (a symptom or sign), dravya (a named drug, plant, mineral, animal product),
     kalpa (a type of preparation or a named formulation: ghrita, taila, churna, kwatha, arishta, vati, a named yoga),
     chikitsa (a therapy or procedure: vamana, virechana, basti, snehana, langhana ...), ahara (food and drink),
     vihara (regimen and conduct), anga (a body part or organ, marma), kala (season, time of day, age), concept (a technical
     idea such as agni, ojas, prakriti, pramana), person (a sage, king or physician), other.
     term: the base form (nominative singular, no case ending, compounds split into their separate items) as it is used in the verse.
     Tag ONLY what the verse itself names or plainly refers to. Do not add what a commentary might say. Do not invent. No English.
  summaries - an object with one entry per requested language: ONE plain sentence (at most 30 words) saying what the verse states.
     Be faithful to the verse; no commentary, no modern medical claims, no advice.
  uncertain - true if the verse is corrupt, fragmentary or you are unsure what it says; otherwise false.
Return ONLY JSON: {{"results": [{{"key": "...", "verseType": "...", "tags": [{{"category": "roga", "term": "ज्वर"}}],
  "summaries": {{"English": "..."}}, "uncertain": false}}]}}"""


def validate_ai(data, mulas, langs):
    items = data.get("results") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("no results list")
    rows = {r.get("key"): r for r in items if isinstance(r, dict)}
    out = {}
    for key, mula in mulas.items():
        r = rows.get(key)
        if not r:
            raise ValueError(f"missing result for {key}")
        vt = str(r.get("verseType") or "").strip().lower()
        vt = vt if vt in VERSE_TYPES else "other"
        sm = r.get("summaries") if isinstance(r.get("summaries"), dict) else {}
        low = {str(k).lower(): v for k, v in sm.items()}
        summaries = {}
        for lang in langs:
            v = low.get(lang.lower())
            if not isinstance(v, str) or not 8 <= len(v.strip()) <= 600:
                raise ValueError(f"bad {lang} summary for {key}")
            summaries[lang] = v.strip()
        corpus = st.wskel(mula)
        tags, seen = [], set()
        for t in r.get("tags") or []:
            if not isinstance(t, dict):
                continue
            term = re.sub(r"\s+", " ", str(t.get("term") or "")).strip()
            cat = str(t.get("category") or "").strip().lower()
            cat = cat if cat in TAG_CATEGORIES else "other"
            if not re.fullmatch(r"[\u0900-\u0963 ]{2,60}", term) or (cat, term) in seen:
                continue                                       # not Devanagari / duplicate: dropped
            seen.add((cat, term))
            stem = st.wskel(term)
            stem = stem[:max(2, len(stem) - 1)] if len(stem) >= 3 else stem
            tags.append({"category": cat, "term": term, "explicit": bool(stem) and stem in corpus})
        out[key] = {"verseType": vt, "tags": tags[:10], "summaries": summaries, "uncertain": bool(r.get("uncertain"))}
    return out


AI_COND = ('defined(mula) && mula != "" && defined(sandhiviccheda) && sandhiviccheda != "" && defined(anvaya) && anvaya != "" '
           '&& !defined(verseType)')
AI_U = '{"kind": "%s", _key, citation, mula, anvaya, "hasTags": count(tags) > 0, "have": summaries[].language}'
AI_CH = (f'*[_id == $id][0]{{_id, title, "units": coalesce(verses[coalesce(isGrouped, false) == false && {AI_COND}]{AI_U % "verses"}, []) '
         f'+ coalesce(groups[{AI_COND}]{AI_U % "groups"}, [])}}')


def write_ai(cid, batch, res, links):
    now = datetime.now(timezone.utc).isoformat()
    sets, inserts = {}, []
    for kind, u in batch:
        r, base = res[f"{kind}:{u['_key']}"], f'{kind}[_key=="{u["_key"]}"]'
        have = {str(x).lower() for x in (u.get("have") or []) if x}
        flags = ["uncertain"] if r["uncertain"] else []
        sets[f"{base}.verseType"] = r["verseType"]
        sets[f"{base}.enrichMeta"] = {"source": "auto-draft", "reviewStatus": "unreviewed", "importedAt": now, "qualityFlags": flags}
        if not u.get("hasTags"):
            items = []
            for t in r["tags"]:
                item = {"_type": "verseTag", "_key": uuid.uuid4().hex[:12], "category": t["category"], "term": t["term"],
                        "termIast": st.transliterate(t["term"], "iast"), "explicit": t["explicit"]}
                ref = links.find(t["term"], t["category"]) if links else None
                if ref:
                    item["ref"] = ref
                items.append(item)
            sets[f"{base}.tags"] = items
        items = [{"_type": "verseSummary", "_key": uuid.uuid4().hex[:12], "language": lang, "text": txt, "auto": True,
                  "reviewStatus": "unreviewed"} for lang, txt in r["summaries"].items() if lang.lower() not in have]
        if items and not have:
            sets[f"{base}.summaries"] = items
        elif items:
            inserts.append({"patch": {"id": cid, "insert": {"after": f"{base}.summaries[-1]", "items": items}}})
    mutate([{"patch": {"id": cid, "set": sets}}] + inserts)


def run_ai(a, links):
    langs = ENRICH_LANGS
    for L in langs:
        if not re.fullmatch(r"[A-Za-z][A-Za-z ()\-]*", L):
            sys.exit(f"Bad language name {L!r} in settings.env")
    todo = chapters_pending(AI_COND)
    core.log_granth_order(todo)
    log(f"tags & summaries: {len(todo)} chapters waiting | languages {langs} | {ENRICH_BATCH} verses per request")
    done = 0
    for c in todo:
        if a.max_chapters and done >= a.max_chapters:
            break
        try:
            ch = groq(AI_CH, {"id": c["_id"]})
            if not ch or has_draft(c["_id"]):
                log(f"skip {c['title']}: open Studio draft" if ch else f"skip {c['title']}")
                continue
            units = ch.get("units") or []
            log(f"{ch['title']}: {len(units)} verses/groups")
            n_ok = 0
            for i in range(0, len(units), ENRICH_BATCH):
                part = units[i:i + ENRICH_BATCH]
                ids = {f"{u['kind']}:{u['_key']}": u["mula"] for u in part}
                payload = json.dumps({"languages": langs, "verses": [{"key": k, "mula": u["mula"], "anvaya": u.get("anvaya") or ""}
                                                                     for k, u in zip(ids, part)]}, ensure_ascii=False)
                try:
                    _, res = generate(list(ids.items()), system=SYSTEM_ENRICH, payload=payload,
                                      validate=lambda d, ids=ids: validate_ai(d, ids, langs))
                except (Exhausted, FatalConfig):
                    raise
                except Exception as e:
                    log(f"batch skipped ({' '.join(str(e).split())[:120]}); it stays for the next run")
                    continue
                if links:
                    links.prefetch([t["term"] for r in res.values() for t in r["tags"]])   # one Koshalaya query for the batch
                write_ai(c["_id"], [(u["kind"], u) for u in part], res, links)
                n_ok += len(part)
            done += 1 if n_ok else 0
        except Exhausted:
            log("no key/model could answer (daily quota used up, or Google overloaded for too long); stopping. Done so far is saved.")
            return False
        except FatalConfig as e:
            log("FATAL:", e)
            sys.exit(1)
        except Exception as e:
            log(f"chapter {c['title']} failed: {' '.join(str(e).split())[:150]}")
    log(f"chapters tagged this run: {done}")
    return True


# ------------------------------------------------------------------ 3. calibration of the free checks
def run_calibrate():
    q = """*[_type == "chapter" && defined(aiBatch.reviewStatus) && !(_id in path("drafts.**"))]
      | order(coalesce(aiBatch.reviewedAt, _updatedAt) desc)[0...60]{"u": verses[coalesce(isGrouped, false) == false
      && analysisMeta.reviewStatus in ["approved", "edited"] && anvayaMeta.reviewStatus in ["approved", "edited"]]
      {mula, sandhiviccheda, anvaya, "f": analysisMeta.qualityFlags, "g": anvayaMeta.qualityFlags}}"""
    rows = [u for ch in groq(q) or [] for u in ch.get("u") or []
            if (u.get("mula") or "").strip() and (u.get("sandhiviccheda") or "").strip() and (u.get("anvaya") or "").strip()]
    if not rows:
        print("No reviewed verses yet (approve or edit some chapters on the review website first).")
        return
    edited = [u for u in rows if any(str(x).startswith("edited-by-") for x in (u.get("f") or []) + (u.get("g") or []))]
    pool = edited or rows
    print(f"{len(rows)} reviewed verses read, {len(edited)} of them edited by a person. Calibrating on "
          f"{'the edited ones (a person wrote the final text)' if edited else 'all approved ones (only a sample of each chapter was really read)'}.\n")
    ratios = sorted(r for r in (st.sandhi_ratio(u["mula"], u["sandhiviccheda"]) for u in pool) if r is not None)
    miss = sorted(m for m in (st.missing_fraction(u["sandhiviccheda"], u["anvaya"]) for u in pool) if m is not None)

    def pct(xs, p):
        return xs[min(len(xs) - 1, int(len(xs) * p))] if xs else None
    if ratios:
        print(f"sandhi letters match  : min {ratios[0]:.2f}  1st percentile {pct(ratios, .01):.2f}  5th {pct(ratios, .05):.2f}  median {statistics.median(ratios):.2f}")
        flagged = sum(1 for r in ratios if r < st.SANDHI_MIN)
        print(f"   current SANDHI_MIN_RATIO={st.SANDHI_MIN}: would flag {flagged} of {len(ratios)} good verses ({100 * flagged / len(ratios):.1f}%)")
        print(f"   suggestion: SANDHI_MIN_RATIO={max(0.80, min(0.97, (pct(ratios, .02) or 0.95) - 0.01)):.2f}  (flags about 1-2% of good verses)")
    if miss:
        print(f"anvaya words missing  : max {miss[-1]:.2f}  95th percentile {pct(miss, .95):.2f}  median {statistics.median(miss):.2f}")
        flagged = sum(1 for m in miss if m > st.ANVAYA_MAX_MISSING)
        print(f"   current ANVAYA_MAX_MISSING={st.ANVAYA_MAX_MISSING}: would flag {flagged} of {len(miss)} good verses ({100 * flagged / len(miss):.1f}%)")
        print(f"   suggestion: ANVAYA_MAX_MISSING={max(0.2, min(0.6, (pct(miss, .98) or 0.25) + 0.05)):.2f}")
    print("\nPut the numbers in job/settings.env, then re-run  --mode det  after raising CHECKS_VERSION in this file to re-check old verses.")


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["det", "ai", "refs", "words", "words-stale", "missing", "check-links", "all", "calibrate"], default="all")
    ap.add_argument("--max-chapters", type=int, default=int(E("ENRICH_MAX_CHAPTERS_PER_RUN", "0")))
    ap.add_argument("--dry-run", action="store_true", help="refs: show what would change, write nothing")
    a = ap.parse_args()
    if not (core.PROJECT and core.TOKEN):
        sys.exit("Set SANITY_PROJECT_ID and SANITY_TOKEN")
    for sc in SCRIPTS:
        if sc not in st.SCRIPTS:
            sys.exit(f"Unknown script {sc!r} in TRANSLITERATE_SCRIPTS; choose from {st.SCRIPTS}")
    if a.mode == "calibrate":
        return run_calibrate()
    links = None
    if a.mode in ("det", "ai", "words", "check-links", "all"):
        import links as L
        links = L.Links(log)
    if a.mode == "check-links":
        print("Koshalaya probe:", json.dumps(links.probe_info, ensure_ascii=False) if links.probe_info else "not configured or failed (see messages above)")
        return
    import words_daily
    if a.mode in ("det", "all"):
        run_det(a, links.lexicon if links else set())
    if a.mode in ("ai", "all"):
        log("enrich [ai]: " + " | ".join(f"{p}: {len(KEYS[p])} key(s), models {MODEL_CHAIN[p]}" for p in PROVIDERS))
        run_ai(a, links)
    if a.mode in ("refs", "all"):
        import crossref
        crossref.run(dry=a.dry_run)
    if a.mode in ("words-stale", "all"):
        words_daily.run_stale()
    if a.mode == "words" or (a.mode == "all" and E("WORDS_ENABLED", "1") == "1"):
        log("enrich [words]: " + " | ".join(f"{p}: {len(KEYS[p])} key(s), models {MODEL_CHAIN[p]}" for p in PROVIDERS))
        words_daily.run_words(a, links)
    if a.mode == "missing":
        words_daily.run_missing()
    if a.mode in ("ai", "words", "all"):
        print_stats()


if __name__ == "__main__":
    main()
