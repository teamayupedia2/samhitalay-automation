"""One-time cleanup: removes AI / model names from data written by earlier versions of the job and credits the
machine-written text to the public name from settings.env (TRANSLATION_AUTHOR=AyuPedia).

    python job/clean_metadata.py            dry run - only shows what would change
    python job/clean_metadata.py --apply    does it

What it changes (only on chapters the job has touched, i.e. that have an `aiBatch`):
  * source "ai-gemini" / "ai-deepseek" ...  ->  "auto-draft" / "auto-approved" / "auto-edited"
  * modelVersion containing a model name    ->  removed
  * translation author "AI (gemini)"        ->  TRANSLATION_AUTHOR (AyuPedia), flagged auto: true
  * machine translations with NO author    ->  TRANSLATION_AUTHOR (AyuPedia), also those inside teekas
  * enrichMeta / wordsMeta / teeka padaccheda + anvaya metadata get the same source / model-name cleanup
  * quality flag "ai-uncertain"             ->  "uncertain"
  * aiBatch.provider                        ->  removed
Values your own earlier pipeline wrote ("ai-approved", "ai-edited", "dcs-import" ...) are left alone.
Chapters with an open Studio draft are skipped (publish or discard the draft, then run again).
"""
import sanity_guard  # noqa: F401  GUARD201: request tag and limit
import argparse
import re
import sys

from sanity_ai_daily import groq, mutate, log, TRANSLATION_AUTHOR

KEEP_SOURCES = {"ai-approved", "ai-edited"}      # your own earlier pipeline; renamed only with --include-legacy
OLD_NAMES = re.compile(r"^AI \(|gemini|deepseek|^AyuPedia$", re.I)   # earlier credits, renamed to TRANSLATION_AUTHOR
MODEL_WORDS = re.compile(r"gemini|deepseek|gpt|claude|llama|qwen|mistral|gemma", re.I)
TEEKA_FIELDS = 'teekas[]{_key, translations, padacchedaMeta, anvayaMeta}'
UNIT_FIELDS = '{_key, analysisMeta, anvayaMeta, enrichMeta, wordsMeta, translations, ' + TEEKA_FIELDS + '}'
CHAPTER_Q = f'''*[_id == $id][0]{{_id, _rev, title, "hasDraft": count(*[_id == "drafts." + ^._id]) > 0,
  "provider": aiBatch.provider, "verses": verses[]{UNIT_FIELDS}, "groups": groups[]{UNIT_FIELDS}}}'''


def _is_machine_translation(t):
    return t.get("auto") is True or str(t.get("author") or "").startswith("AI (")


def _credit_translations(st, un, n, tbase, translations):
    """Machine-written translations get the public name (or none) instead of 'AI (model)' / an empty author."""
    for t in translations or []:
        if not (_is_machine_translation(t) or re.search("gemini|deepseek", str(t.get("author") or ""), re.I)):
            continue
        author = str(t.get("author") or "")
        if (OLD_NAMES.search(author) and author != TRANSLATION_AUTHOR) or (not author and TRANSLATION_AUTHOR):
            tp = f'{tbase}.translations[_key=="{t["_key"]}"]'
            st[f"{tp}.auto"] = True
            if TRANSLATION_AUTHOR:
                st[f"{tp}.author"] = TRANSLATION_AUTHOR
            else:
                un.append(f"{tp}.author")
            n["author"] += 1


def clean_patch(ch, include_legacy=False):
    """Returns (set, unset, counts) for one chapter document."""
    keep = set() if include_legacy else KEEP_SOURCES
    st, un = {}, []
    n = {"source": 0, "model": 0, "author": 0, "flag": 0, "batch": 0}
    for kind in ("verses", "groups"):
        for u in ch.get(kind) or []:
            base = f'{kind}[_key=="{u["_key"]}"]'
            metas = [(base, name, u.get(name)) for name in ("analysisMeta", "anvayaMeta", "enrichMeta", "wordsMeta")]
            for t in u.get("teekas") or []:
                tb = f'{base}.teekas[_key=="{t["_key"]}"]'
                metas += [(tb, name, t.get(name)) for name in ("padacchedaMeta", "anvayaMeta")]
                _credit_translations(st, un, n, tb, t.get("translations"))
            for mbase, meta, m in metas:
                m = m or {}
                flags = m.get("qualityFlags") or []
                src = str(m.get("source") or "")
                path = f"{mbase}.{meta}"
                if src.startswith("ai-") and src not in keep:
                    rs = m.get("reviewStatus")
                    edited = rs == "edited" or any(str(f).startswith("edited-by-") for f in flags)
                    st[f"{path}.source"] = "auto-draft" if rs == "unreviewed" else ("auto-edited" if edited else "auto-approved")
                    n["source"] += 1
                if m.get("modelVersion") and MODEL_WORDS.search(str(m["modelVersion"])):
                    un.append(f"{path}.modelVersion")
                    n["model"] += 1
                if "ai-uncertain" in flags:
                    new = []
                    for f in flags:
                        f = "uncertain" if f == "ai-uncertain" else f
                        if f not in new:
                            new.append(f)
                    st[f"{path}.qualityFlags"] = new
                    n["flag"] += 1
            _credit_translations(st, un, n, base, u.get("translations"))
    if ch.get("provider"):
        un.append("aiBatch.provider")
        n["batch"] += 1
    return st, un, n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="really write the changes (default: dry run)")
    ap.add_argument("--include-legacy", action="store_true",
                    help='also rename your own older values "ai-approved" / "ai-edited" to "auto-approved" / "auto-edited"')
    a = ap.parse_args()
    ids = groq('*[_type == "chapter" && defined(aiBatch) && !(_id in path("drafts.**"))]._id')
    log(f"{len(ids)} chapters touched by the job; {'APPLYING' if a.apply else 'dry run (nothing will be written)'}")
    total = {"source": 0, "model": 0, "author": 0, "flag": 0, "batch": 0}
    changed = skipped = 0
    for cid in ids:
        ch = groq(CHAPTER_Q, {"id": cid})
        if not ch:
            continue
        st, un, n = clean_patch(ch, a.include_legacy)
        if not st and not un:
            continue
        if ch.get("hasDraft"):
            log(f"skip {ch['title']}: open Studio draft")
            skipped += 1
            continue
        changed += 1
        for k in total:
            total[k] += n[k]
        if a.apply:
            patch = {"id": cid, "ifRevisionID": ch["_rev"]}
            if st:
                patch["set"] = st
            if un:
                patch["unset"] = un
            mutate([{"patch": patch}])
    log(f"{'changed' if a.apply else 'would change'} {changed} chapters (skipped {skipped}): "
        f"{total['source']} source values, {total['model']} model names, {total['author']} translations credited, "
        f"{total['flag']} flag lists, {total['batch']} batch provider names")
    if not a.apply and changed:
        log("run again with --apply to write these changes")


if __name__ == "__main__":
    sys.exit(main())
