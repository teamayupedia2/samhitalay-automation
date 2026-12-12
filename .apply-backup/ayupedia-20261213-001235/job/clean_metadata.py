"""One-time cleanup: removes AI / model names from data written by earlier versions of the job.

    python job/clean_metadata.py            dry run - only shows what would change
    python job/clean_metadata.py --apply    does it

What it changes (only on chapters the job has touched, i.e. that have an `aiBatch`):
  * source "ai-gemini" / "ai-deepseek" ...  ->  "auto-draft" / "auto-approved" / "auto-edited"
  * modelVersion containing a model name    ->  removed
  * translation author "AI (gemini)"        ->  removed (or TRANSLATION_AUTHOR from settings.env), and flagged auto: true
  * quality flag "ai-uncertain"             ->  "uncertain"
  * aiBatch.provider                        ->  removed
Values your own earlier pipeline wrote ("ai-approved", "ai-edited", "dcs-import" ...) are left alone.
Chapters with an open Studio draft are skipped (publish or discard the draft, then run again).
"""
import argparse
import re
import sys

from sanity_ai_daily import groq, mutate, log, TRANSLATION_AUTHOR

KEEP_SOURCES = {"ai-approved", "ai-edited"}
MODEL_WORDS = re.compile(r"gemini|deepseek|gpt|claude|llama|qwen|mistral|gemma", re.I)
UNIT_FIELDS = '{_key, analysisMeta, anvayaMeta, translations}'
CHAPTER_Q = f'''*[_id == $id][0]{{_id, _rev, title, "hasDraft": count(*[_id == "drafts." + ^._id]) > 0,
  "provider": aiBatch.provider, "verses": verses[]{UNIT_FIELDS}, "groups": groups[]{UNIT_FIELDS}}}'''


def clean_patch(ch):
    """Returns (set, unset, counts) for one chapter document."""
    st, un = {}, []
    n = {"source": 0, "model": 0, "author": 0, "flag": 0, "batch": 0}
    for kind in ("verses", "groups"):
        for u in ch.get(kind) or []:
            base = f'{kind}[_key=="{u["_key"]}"]'
            for meta in ("analysisMeta", "anvayaMeta"):
                m = u.get(meta) or {}
                flags = m.get("qualityFlags") or []
                src = str(m.get("source") or "")
                if src.startswith("ai-") and src not in KEEP_SOURCES:
                    rs = m.get("reviewStatus")
                    edited = rs == "edited" or any(str(f).startswith("edited-by-") for f in flags)
                    st[f"{base}.{meta}.source"] = "auto-draft" if rs == "unreviewed" else ("auto-edited" if edited else "auto-approved")
                    n["source"] += 1
                if m.get("modelVersion") and MODEL_WORDS.search(str(m["modelVersion"])):
                    un.append(f"{base}.{meta}.modelVersion")
                    n["model"] += 1
                if "ai-uncertain" in flags:
                    new = []
                    for f in flags:
                        f = "uncertain" if f == "ai-uncertain" else f
                        if f not in new:
                            new.append(f)
                    st[f"{base}.{meta}.qualityFlags"] = new
                    n["flag"] += 1
            for t in u.get("translations") or []:
                if str(t.get("author") or "").startswith("AI ("):
                    tp = f'{base}.translations[_key=="{t["_key"]}"]'
                    st[f"{tp}.auto"] = True
                    if TRANSLATION_AUTHOR:
                        st[f"{tp}.author"] = TRANSLATION_AUTHOR
                    else:
                        un.append(f"{tp}.author")
                    n["author"] += 1
    if ch.get("provider"):
        un.append("aiBatch.provider")
        n["batch"] += 1
    return st, un, n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="really write the changes (default: dry run)")
    a = ap.parse_args()
    ids = groq('*[_type == "chapter" && defined(aiBatch) && !(_id in path("drafts.**"))]._id')
    log(f"{len(ids)} chapters touched by the job; {'APPLYING' if a.apply else 'dry run (nothing will be written)'}")
    total = {"source": 0, "model": 0, "author": 0, "flag": 0, "batch": 0}
    changed = skipped = 0
    for cid in ids:
        ch = groq(CHAPTER_Q, {"id": cid})
        if not ch:
            continue
        st, un, n = clean_patch(ch)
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
        f"{total['source']} source values, {total['model']} model names, {total['author']} translation authors, "
        f"{total['flag']} flag lists, {total['batch']} batch provider names")
    if not a.apply and changed:
        log("run again with --apply to write these changes")


if __name__ == "__main__":
    sys.exit(main())
