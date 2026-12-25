"""Cross references between verses of the whole dataset. Free: no AI, no quota.

  parallel  the same verse (or nearly) in another place / another book         (letter 5-gram overlap, Dice >= XREF_PARALLEL_MIN)
  partial   about one line is shared with another verse                        (>= XREF_PARTIAL_SHARED shared letter 5-grams)
  related   different words, same subject: shares specific tags (disease, drug, formulation, therapy ...)
            (idf-weighted cosine of the verses' tags, needs >= 2 shared tags, other chapter)

Written to each verse as `crossRefs[]`. A run only writes verses whose list changed, and never touches chapters with an open
Studio draft. "related" appears only after the tagging job has run (enrich_daily.py --mode ai).
"""
import hashlib
import re
from collections import Counter, defaultdict
from math import log as ln, sqrt

import sanskrit_tools as st
from sanity_ai_daily import E, groq, log, mutate

SHINGLE = int(E("XREF_SHINGLE", "5"))
STOP_DF = int(E("XREF_STOP_DF", "30"))             # a letter 5-gram found in more verses than this is ignored (formulaic phrases)
PARALLEL_MIN = float(E("XREF_PARALLEL_MIN", "0.55"))
PARTIAL_MIN = float(E("XREF_PARTIAL_MIN", "0.35"))          # share of the shorter verse that is also in the other one
PARTIAL_SHARED = int(E("XREF_PARTIAL_SHARED", "20"))        # ... and at least this many shared letter 5-grams (about one line)
MAX_PARALLEL = int(E("XREF_MAX", "5"))
MAX_RELATED = int(E("XREF_MAX_RELATED", "3"))
REL_MIN = float(E("REL_MIN_SCORE", "0.5"))
REL_MAX_DF = int(E("REL_MAX_DF", "300"))           # a tag on more verses than this says nothing specific
REL_CATS = {"roga", "dravya", "kalpa", "chikitsa", "concept", "dosha", "srotas", "lakshana", "anga", "dhatu"}


def norm(t):
    return "".join(re.findall(r"[\u0900-\u0963]", t or ""))


def tag_key(tag):
    term = norm(tag.get("term"))
    forms = [f for f in st.base_forms(term) if len(f) >= 2]
    return (tag.get("category"), min(forms, key=len) if forms else term)


def find_parallels(units):
    """units: [{'mula': ...}]. Returns {index: [(other_index, 'parallel'|'partial', score)]}."""
    sh = []
    for u in units:
        t = norm(u.get("mula"))
        sh.append({hash(t[i:i + SHINGLE]) for i in range(len(t) - SHINGLE + 1)} if len(t) >= 12 else set())
    index = defaultdict(list)
    for i, s in enumerate(sh):
        for h in s:
            index[h].append(i)
    stop = {h for h, lst in index.items() if len(lst) > STOP_DF}
    out = defaultdict(list)
    for i, s in enumerate(sh):
        if not s:
            continue
        cnt = Counter()
        for h in s:
            if h in stop:
                continue
            for j in index[h]:
                if j > i:
                    cnt[j] += 1
        for j, c in cnt.items():
            if c < 8:
                continue
            inter = len(s & sh[j])
            dice, cont = 2 * inter / (len(s) + len(sh[j])), inter / min(len(s), len(sh[j]))
            if dice >= PARALLEL_MIN:
                rel, score = "parallel", dice
            elif cont >= PARTIAL_MIN and inter >= PARTIAL_SHARED:
                rel, score = "partial", cont
            else:
                continue
            out[i].append((j, rel, round(score, 2)))
            out[j].append((i, rel, round(score, 2)))
    return out


def find_related(units, skip):
    """Related by shared tags. skip: {(i, j)} pairs already linked as parallel/partial."""
    keys = []
    for u in units:
        ks = {tag_key(t) for t in (u.get("tags") or []) if t.get("explicit") and t.get("category") in REL_CATS and norm(t.get("term"))}
        keys.append(ks)
    df = Counter(k for ks in keys for k in ks)
    n_tagged = sum(1 for ks in keys if ks) or 1
    idf = {k: ln(n_tagged / c) + 0.01 for k, c in df.items() if c <= REL_MAX_DF}
    index = defaultdict(list)
    for i, ks in enumerate(keys):
        for k in ks:
            if k in idf:
                index[k].append(i)
    norms = [sqrt(sum(idf[k] ** 2 for k in ks if k in idf)) for ks in keys]
    out = defaultdict(list)
    for i, ks in enumerate(keys):
        if not norms[i]:
            continue
        dot, shared = Counter(), Counter()
        for k in ks:
            if k not in idf:
                continue
            for j in index[k]:
                if j > i:
                    dot[j] += idf[k] ** 2
                    shared[j] += 1
        for j, d in dot.items():
            if shared[j] < 2 or units[j].get("chapterId") == units[i].get("chapterId") or (i, j) in skip:
                continue
            score = d / (norms[i] * norms[j])
            if score >= REL_MIN:
                out[i].append((j, "related", round(score, 2)))
                out[j].append((i, "related", round(score, 2)))
    return out


def build_refs(units):
    """-> {uid: [crossRef objects]}"""
    par = find_parallels(units)
    skip = {(i, j) for i, lst in par.items() for j, _, _ in lst} | {(j, i) for i, lst in par.items() for j, _, _ in lst}
    rel = find_related(units, skip)
    res = {}
    for i, u in enumerate(units):
        p = sorted(par.get(i, []), key=lambda x: (x[1] != "parallel", -x[2]))[:MAX_PARALLEL]
        r = sorted(rel.get(i, []), key=lambda x: -x[2])[:MAX_RELATED]
        refs = []
        for j, relation, score in p + r:
            t = units[j]
            refs.append({"_type": "crossRef", "_key": hashlib.md5(f"{t['uid']}|{relation}".encode()).hexdigest()[:12],
                         "relation": relation, "chapterId": t["chapterId"], "unitKind": t["kind"], "unitKey": t["key"],
                         "citation": t.get("citation") or "", "samhitaCode": t.get("code") or "",
                         "chapterTitle": t.get("title") or "", "score": score})
        res[u["uid"]] = refs
    return res


def _sig(refs):
    return sorted((r.get("relation"), r.get("chapterId"), r.get("unitKey"), round(float(r.get("score") or 0), 2)) for r in refs or [])


# ------------------------------------------------------------------ whole dataset
UNIT = '{_key, citation, mula, tags[]{category, term, explicit}, crossRefs}'
CORPUS_Q = f"""*[_id in $ids]{{_id, title, samhitaCode,
  "v": verses[coalesce(isGrouped, false) == false && defined(mula) && mula != ""]{UNIT},
  "g": groups[defined(mula) && mula != ""]{UNIT}}}"""


def load_corpus():
    chapters = groq('*[_type == "chapter" && !(_id in path("drafts.**"))]._id')
    drafts = {d.replace("drafts.", "", 1) for d in groq('*[_type == "chapter" && _id in path("drafts.**")]._id') or []}
    units = []
    for i in range(0, len(chapters), 20):
        for ch in groq(CORPUS_Q, {"ids": chapters[i:i + 20]}) or []:
            for kind, lst in (("verses", ch.get("v")), ("groups", ch.get("g"))):
                for u in lst or []:
                    units.append({"uid": f"{ch['_id']}|{kind}|{u['_key']}", "chapterId": ch["_id"], "kind": kind, "key": u["_key"],
                                  "citation": u.get("citation"), "code": ch.get("samhitaCode"), "title": ch.get("title"),
                                  "mula": u.get("mula"), "tags": u.get("tags"), "old": u.get("crossRefs")})
    return units, drafts


def run(dry=False):
    units, drafts = load_corpus()
    log(f"cross references: {len(units)} verses/groups read from {len({u['chapterId'] for u in units})} chapters")
    refs = build_refs(units)
    by_ch = defaultdict(list)
    stats = Counter()
    for u in units:
        new = refs[u["uid"]]
        if _sig(new) == _sig(u["old"]):
            continue
        if u["chapterId"] in drafts:
            stats["skipped (open draft)"] += 1
            continue
        by_ch[u["chapterId"]].append((u, new))
    for u in units:
        for r in refs[u["uid"]]:
            stats[r["relation"]] += 1
    found = ", ".join(f"{k} {stats[k]}" for k in ("parallel", "partial", "related") if stats[k])
    log("links found: " + (found or "none"))
    changed = sum(len(v) for v in by_ch.values())
    log(f"verses whose list changed: {changed} in {len(by_ch)} chapters" + ("  (dry run, nothing written)" if dry else ""))
    if dry:
        return
    for cid, items in by_ch.items():
        sets, unsets = {}, []
        for u, new in items:
            path = f'{u["kind"]}[_key=="{u["key"]}"].crossRefs'
            (sets.__setitem__(path, new) if new else unsets.append(path))
        patch = {"id": cid}
        if sets:
            patch["set"] = sets
        if unsets:
            patch["unset"] = unsets
        try:
            mutate([{"patch": patch}])
        except Exception as e:
            log(f"chapter {cid}: could not write cross references ({' '.join(str(e).split())[:120]})")
