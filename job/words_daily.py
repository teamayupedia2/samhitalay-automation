"""Word-level layer for every verse: padartha (meaning), vyakarana tags, samasa vigraha, dhatu index, links to Koshalaya.

    python job/enrich_daily.py --mode words         AI: analyse the words of verses that already have a sandhiviccheda
    python job/enrich_daily.py --mode words-stale   FREE: words made from a sandhiviccheda that was edited later are redone / flagged
    python job/enrich_daily.py --mode missing       FREE: writes missing_lemmas.csv = lemmas that have no Koshalaya entry yet (most frequent first)
    python job/enrich_daily.py --mode check-links   FREE: tests the Koshalaya connection

How it stays honest: CODE splits the sandhiviccheda into words and compound members. The AI only annotates them, and its answer
is rejected unless it returns exactly the same words in the same order. Field names follow Koshalaya's `wordRef` / `formItem` /
`dhatuItem` (form, lemma, entryId, gram, pos, grp; vibhakti, vachana, linga, lakara, purusha, pada; root, upasarga, pratyaya) and
its language codes (en, hi, mr ...), so the data can be moved into Koshalaya later without renaming anything.
Everything is a draft: wordsMeta.source "auto-draft", reviewStatus "unreviewed". No AI or model name is stored.
"""
import csv
import hashlib
import json
import re
import uuid
from collections import Counter
from datetime import datetime, timezone

import sanity_ai_daily as core
import sanskrit_tools as st
from enrich_daily import chapters_pending, has_draft
from sanity_ai_daily import E, Exhausted, FatalConfig, LANGS, generate, groq, log, mutate, _split

WORDS_LANGS = _split(E("WORDS_LANGS")) or _split(E("ENRICH_LANGS")) or LANGS
WORDS_BATCH = int(E("WORDS_BATCH", "4"))               # verses per AI request

LANG_CODE = {"sanskrit": "sa", "english": "en", "hindi": "hi", "marathi": "mr", "gujarati": "gu", "bengali": "bn", "tamil": "ta",
             "telugu": "te", "kannada": "kn", "malayalam": "ml", "punjabi": "pa", "odia": "or", "oriya": "or", "nepali": "ne",
             "urdu": "ur", "german": "de", "french": "fr", "latin": "la", "russian": "ru", "czech": "cs"}
POS = ["noun", "pronoun", "adjective", "numeral", "verb", "participle", "indeclinable", "upasarga", "nipata", "dhatu", "compound",
       "prefix", "suffix", "other"]
NOMINAL = {"noun", "pronoun", "adjective", "numeral", "participle", "compound"}
LINGA = ["masculine", "feminine", "neuter", "any"]
VACHANA = ["eka", "dvi", "bahu"]
LAKARA = ["lat", "lit", "lut", "lrt", "let", "lot", "lan", "vidhilin", "ashirlin", "lun", "lrn"]
PURUSHA = ["prathama", "madhyama", "uttama"]
PADA = ["parasmaipada", "atmanepada", "ubhayapada"]
SAMASA = ["tatpurusha", "karmadharaya", "dvigu", "dvandva", "bahuvrihi", "avyayibhava", "upapada", "nan", "other"]
CASE = {1: "prathama", 2: "dvitiya", 3: "tritiya", 4: "chaturthi", 5: "panchami", 6: "shashthi", 7: "saptami", 8: "sambodhana"}
CASE_ABBR = {1: "Nom.", 2: "Acc.", 3: "Instr.", 4: "Dat.", 5: "Abl.", 6: "Gen.", 7: "Loc.", 8: "Voc."}
NUM_ABBR = {"eka": "Sg.", "dvi": "Du.", "bahu": "Pl."}
GEN_ABBR = {"masculine": "m.", "feminine": "f.", "neuter": "n.", "any": ""}
PADA_ABBR = {"parasmaipada": "Para.", "atmanepada": "Atm.", "ubhayapada": "Ubh."}
PUR_NUM = {"prathama": "3", "madhyama": "2", "uttama": "1"}
ALIAS = {
    "vachana": {"sg": "eka", "singular": "eka", "ekavachana": "eka", "1": "eka", "du": "dvi", "dual": "dvi", "dvivachana": "dvi",
                "2": "dvi", "pl": "bahu", "plural": "bahu", "bahuvachana": "bahu", "3": "bahu"},
    "linga": {"m": "masculine", "masc": "masculine", "pumlinga": "masculine", "f": "feminine", "fem": "feminine", "strilinga": "feminine",
              "n": "neuter", "neut": "neuter", "napumsaka": "neuter", "napumsakalinga": "neuter", "all": "any", "none": "any"},
    "purusha": {"3": "prathama", "first": "prathama", "third": "prathama", "2": "madhyama", "second": "madhyama", "1": "uttama"},
    "pada": {"parasmai": "parasmaipada", "para": "parasmaipada", "atmane": "atmanepada", "atmanepad": "atmanepada",
             "atm": "atmanepada", "ubhaya": "ubhayapada"},
    "lakara": {"present": "lat", "perfect": "lit", "imperfect": "lan", "imperative": "lot", "optative": "vidhilin",
               "potential": "vidhilin", "aorist": "lun", "future": "lrt", "periphrastic future": "lut", "benedictive": "ashirlin"},
}


# ------------------------------------------------------------------ 1. words are split by CODE
def tokenize(sandhi):
    """sandhiviccheda -> [[member, ...], ...]  one list per word; hyphen-joined members form a compound."""
    text = re.sub(r"[।॥|\d\u0966-\u096f]+", " ", sandhi or "")
    words = []
    for w in text.split():
        members = ["".join(re.findall(r"[\u0900-\u0963]", m)) for m in re.split(r"[-\u2010\u2011]", w)]
        members = [m for m in members if m]
        if members:
            words.append(members)
    return words


def sandhi_hash(sandhi):
    return hashlib.md5(re.sub(r"\s+", "", sandhi or "").encode()).hexdigest()[:10]


# ------------------------------------------------------------------ 2. the AI only annotates
SYSTEM_WORDS = f"""You are a Sanskrit grammarian annotating the words of classical Ayurvedic verses for a digital library.
Input JSON: {{"languages": ["English", ...], "verses": [{{"key": "...", "mula": "<verse>", "anvaya": "<prose order>",
  "words": [["member", ...], ...]}}]}}
"words" is ALREADY split for you: each inner list is one word of the verse; several members in one list are the parts of a
compound. Do not add, remove, merge or reorder anything. For every word return one object in the SAME order:
  members: one object per member, in order: {{"form": "<the member exactly as given>", "lemma": ..., "pos": ..., "meaning": {{"English": "..."}}}}
     lemma: nouns, adjectives, pronouns, numerals: the stem as in a dictionary (धर्म, लता, भगवत्, तद्), NOT the inflected form.
            verbs, participles, gerunds and infinitives: the dhatu in dictionary form (गम्, भू, कृ), without prefix.
            indeclinables: the word itself.
     pos: one of {", ".join(POS)}   (participle = क्त, क्तवतु, शतृ, शानच्, तव्य, अनीयर्, यत् ...; gerund क्त्वा / ल्यप् and infinitive तुमुन् = indeclinable)
     meaning: the meaning IN THIS VERSE, 1 to 4 words, per requested language (Hindi in Devanagari). Keep technical Ayurvedic terms
            transliterated with a short gloss, e.g. "vata (a dosha)". No sentences.
  Then the grammar of the word AS A WHOLE as it stands in the verse (for a compound: the inflection of the whole compound,
  i.e. of its last member):
  vibhakti: 1 to 8 (1 prathama ... 7 saptami, 8 sambodhana), vachana: eka | dvi | bahu, linga: masculine | feminine | neuter | any
     (nominals, participles and pronouns; null for finite verbs and indeclinables)
  finite verbs: lakara ({", ".join(LAKARA)}), purusha ({", ".join(PURUSHA)}), vachana, pada ({", ".join(PADA)})
  dhatu: the root for every verbal form (finite verb, participle, gerund, infinitive, or a word formed with a krit suffix), else null.
  upasarga: the prefix(es) joined with the dhatu, e.g. "वि", "सम्" (else null).  pratyaya: the suffix such as "क्त", "शतृ", "क्त्वा",
     "तुमुन्", "ल्यप्", "ण्वुल्" (else null).
  samasa: ONLY for words with more than one member: {{"type": one of {", ".join(SAMASA)}, "subtype": "<e.g. षष्ठी-तत्पुरुष, इतरेतर, समाहार>",
     "vigraha": "<the compound resolved in Sanskrit, in Devanagari>"}}. Otherwise null.
  uncertain: true if you are not sure of this word's analysis, else false.
Rules: follow the verse and its anvaya; where a form could be analysed in two ways choose the one the anvaya needs. Never invent a word.
Return ONLY JSON: {{"results": [{{"key": "...", "words": [{{"members": [{{"form": "...", "lemma": "...", "pos": "noun",
  "meaning": {{"English": "..."}}}}], "vibhakti": 2, "vachana": "eka", "linga": "neuter", "lakara": null, "purusha": null, "pada": null,
  "dhatu": null, "upasarga": null, "pratyaya": null, "samasa": null, "uncertain": false}}]}}]}}"""


def _enum(v, allowed, kind=None):
    if v is None:
        return None
    s = str(v).strip().lower()
    if s in allowed:
        return s
    return ALIAS.get(kind, {}).get(s) if kind else None


def _vibhakti(v):
    if isinstance(v, (int, float)) and 1 <= int(v) <= 8:
        return int(v)
    s = str(v or "").strip().lower()
    if s.isdigit() and 1 <= int(s) <= 8:
        return int(s)
    return next((k for k, n in CASE.items() if n == s), None)


def _dev(s, maxlen=40):
    s = "".join(re.findall(r"[\u0900-\u0963]", str(s or "")))
    return s if 0 < len(s) <= maxlen else ""


def validate_words(data, expected, langs):
    """expected: {key: [[member,...],...]}. Returns {key: {"words": [...], "uncertain": bool}} or raises ValueError."""
    items = data.get("results") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("no results list")
    rows = {r.get("key"): r for r in items if isinstance(r, dict)}
    out = {}
    for key, words in expected.items():
        r = rows.get(key)
        if not r or not isinstance(r.get("words"), list):
            raise ValueError(f"missing words for {key}")
        if len(r["words"]) != len(words):
            raise ValueError(f"{key}: {len(r['words'])} words returned, {len(words)} expected")
        norm, unsure = [], False
        for wi, (w, members) in enumerate(zip(r["words"], words)):
            ms = w.get("members") if isinstance(w, dict) else None
            if not isinstance(ms, list) or len(ms) != len(members):
                raise ValueError(f"{key}: word {wi + 1} has the wrong number of members")
            nm = []
            for m, want in zip(ms, members):
                if not isinstance(m, dict) or _dev(m.get("form"), 80) != want:
                    raise ValueError(f"{key}: word {wi + 1} does not match the verse")
                meaning = m.get("meaning") if isinstance(m.get("meaning"), dict) else {}
                low = {str(k).lower(): v for k, v in meaning.items()}
                mean = {L: " ".join(str(low[L.lower()]).split())[:120] for L in langs
                        if isinstance(low.get(L.lower()), str) and low[L.lower()].strip()}
                pos = str(m.get("pos") or "").strip().lower()
                nm.append({"form": want, "lemma": _dev(m.get("lemma")), "pos": pos if pos in POS else "other", "meaning": mean})
            sam = w.get("samasa") if isinstance(w.get("samasa"), dict) and len(members) > 1 else None
            if sam:
                t = str(sam.get("type") or "").strip().lower()
                sam = {"type": t if t in SAMASA else "other", "subtype": " ".join(str(sam.get("subtype") or "").split())[:60],
                       "vigraha": " ".join(str(sam.get("vigraha") or "").split())[:200]}
            unc = bool(w.get("uncertain"))
            unsure |= unc
            norm.append({"members": nm, "vibhakti": _vibhakti(w.get("vibhakti")), "vachana": _enum(w.get("vachana"), VACHANA, "vachana"),
                         "linga": _enum(w.get("linga"), LINGA, "linga"), "lakara": _enum(w.get("lakara"), LAKARA, "lakara"),
                         "purusha": _enum(w.get("purusha"), PURUSHA, "purusha"), "pada": _enum(w.get("pada"), PADA, "pada"),
                         "dhatu": _dev(w.get("dhatu")) or None, "upasarga": _dev(w.get("upasarga")) or None,
                         "pratyaya": _dev(w.get("pratyaya"), 20) or None, "samasa": sam, "uncertain": unc})
        if not any(m["meaning"] for w in norm for m in w["members"]):
            raise ValueError(f"{key}: no meanings returned")
        out[key] = {"words": norm, "uncertain": unsure}
    return out


# ------------------------------------------------------------------ 3. stored shape
def gram_string(w, pos):
    """A short display string in the style of Koshalaya's `gram` (DCS): 'Acc. Sg. n.' or 'lat 3 Sg. Para.'"""
    if w.get("lakara"):
        return " ".join(x for x in [w["lakara"], PUR_NUM.get(w.get("purusha") or "", ""), NUM_ABBR.get(w.get("vachana") or "", ""),
                                    PADA_ABBR.get(w.get("pada") or "", "")] if x)
    if w.get("vibhakti"):
        return " ".join(x for x in [CASE_ABBR[w["vibhakti"]], NUM_ABBR.get(w.get("vachana") or "", ""), GEN_ABBR.get(w.get("linga") or "", "")] if x)
    return ""


def _meanings(meaning):
    return [{"_type": "wordMeaning", "_key": LANG_CODE.get(L.lower(), L.lower()[:2]), "lang": LANG_CODE.get(L.lower(), L.lower()[:2]),
             "words": [t.strip() for t in re.split(r"[;]", txt) if t.strip()]} for L, txt in meaning.items()]


def build_items(expected, norm, links=None):
    """-> (words[], dhatus[], flags[], unlinked count). One item per MEMBER (like Koshalaya's wordRef): `grp` = word number,
    grammar sits on the last member of the word, `samasa` on the first member of a compound."""
    items, dhatus, seen = [], [], set()
    flags, unlinked = set(), 0
    for gi, (members, w) in enumerate(zip(expected, norm)):
        n = len(members)
        for mi, (form, m) in enumerate(zip(members, w["members"])):
            item = {"_type": "wordItem", "_key": f"w{gi + 1}-{mi + 1}", "grp": gi + 1, "idx": mi + 1, "count": n,
                    "form": form, "lemma": m["lemma"], "pos": m["pos"]}
            if m["meaning"]:
                item["meanings"] = _meanings(m["meaning"])
            if not m["lemma"]:
                flags.add("lemma-missing")
            elif links and links.kosh:
                eid = links.entry_id(m["lemma"], m["pos"])
                if eid:
                    item["entryId"] = eid
                else:
                    unlinked += 1
            if mi == 0 and w["samasa"]:
                item["samasa"] = w["samasa"]
            if mi == n - 1:                                  # the inflection belongs to the whole word = its last member
                for k in ("vibhakti", "vachana", "linga", "lakara", "purusha", "pada", "dhatu", "upasarga", "pratyaya"):
                    if w[k]:
                        item[k] = w[k]
                if w["vibhakti"]:
                    item["vibhaktiName"] = CASE[w["vibhakti"]]
                g = gram_string(w, m["pos"])
                if g:
                    item["gram"] = g
                verbal = bool(w["lakara"]) or m["pos"] == "verb"
                if verbal and not (w["lakara"] and w["purusha"] and w["vachana"]):
                    flags.add("word-grammar-incomplete")
                if m["pos"] in NOMINAL and m["pos"] != "compound" and not (w["vibhakti"] and w["vachana"] and (w["linga"] or m["pos"] in ("pronoun", "numeral"))):
                    flags.add("word-grammar-incomplete")
                if w["dhatu"]:
                    key = (w["upasarga"], w["dhatu"], w["pratyaya"])
                    if key not in seen:
                        seen.add(key)
                        d = {"_type": "verseDhatu", "_key": f"d{len(dhatus) + 1}", "root": w["dhatu"],
                             "roman": st.transliterate(w["dhatu"], "iast")}
                        if w["upasarga"]:
                            d["upasarga"] = w["upasarga"]
                        if w["pratyaya"]:
                            d["pratyaya"] = w["pratyaya"]
                        if links and links.kosh:
                            e = links.entry_id(w["dhatu"], "dhatu")
                            if e:
                                d["entryId"] = e
                        dhatus.append(d)
            if w["uncertain"]:
                item["uncertain"] = True
                flags.add("word-uncertain")
            items.append(item)
    return items, dhatus, sorted(flags), unlinked


# ------------------------------------------------------------------ 4. the run
WORDS_COND = 'defined(mula) && mula != "" && defined(sandhiviccheda) && sandhiviccheda != "" && !defined(wordsMeta)'
WORDS_U = '{"kind": "%s", _key, citation, mula, anvaya, sandhiviccheda}'
WORDS_CH = (f'*[_id == $id][0]{{_id, title, "units": coalesce(verses[coalesce(isGrouped, false) == false && {WORDS_COND}]{WORDS_U % "verses"}, []) '
            f'+ coalesce(groups[{WORDS_COND}]{WORDS_U % "groups"}, [])}}')


def write_words(cid, batch, res, expected, links):
    now = datetime.now(timezone.utc).isoformat()
    sets = {}
    for kind, u in batch:
        k = f"{kind}:{u['_key']}"
        base = f'{kind}[_key=="{u["_key"]}"]'
        words = expected[k]
        if not words:
            sets[f"{base}.wordsMeta"] = {"source": "auto-draft", "reviewStatus": "unreviewed", "importedAt": now,
                                         "sandhiHash": sandhi_hash(u["sandhiviccheda"]), "qualityFlags": ["no-words"], "unlinked": 0}
            continue
        r = res[k]
        items, dhatus, flags, unlinked = build_items(words, r["words"], links)
        sets[f"{base}.words"] = items
        if dhatus:
            sets[f"{base}.dhatus"] = dhatus
        sets[f"{base}.wordsMeta"] = {"source": "auto-draft", "reviewStatus": "unreviewed", "importedAt": now,
                                     "sandhiHash": sandhi_hash(u["sandhiviccheda"]), "qualityFlags": flags, "unlinked": unlinked}
    mutate([{"patch": {"id": cid, "set": sets}}])


def run_words(a, links):
    langs = WORDS_LANGS
    for L in langs:
        if not re.fullmatch(r"[A-Za-z][A-Za-z ()\-]*", L):
            raise SystemExit(f"Bad language name {L!r} in settings.env")
    todo = chapters_pending(WORDS_COND)
    limit = a.max_chapters or int(E("WORDS_MAX_CHAPTERS_PER_RUN", "3"))
    log(f"words: {len(todo)} chapters waiting; this run does at most {limit or 'all'} | languages {langs} | {WORDS_BATCH} verses per request"
        + (" | Koshalaya linking ON" if links and links.kosh else " | Koshalaya linking OFF"))
    done = 0
    for c in todo:
        if limit and done >= limit:
            break
        try:
            ch = groq(WORDS_CH, {"id": c["_id"]})
            if not ch or has_draft(c["_id"]):
                log(f"skip {c['title']}: " + ("open Studio draft" if ch else "not found"))
                continue
            units = ch.get("units") or []
            log(f"{ch['title']}: {len(units)} verses/groups")
            n_ok = 0
            for i in range(0, len(units), WORDS_BATCH):
                part = units[i:i + WORDS_BATCH]
                exp = {f"{u['kind']}:{u['_key']}": tokenize(u["sandhiviccheda"]) for u in part}
                ask = {k: v for k, v in exp.items() if v}
                res = {}
                if ask:
                    payload = json.dumps({"languages": langs, "verses": [
                        {"key": k, "mula": next(u["mula"] for u in part if f"{u['kind']}:{u['_key']}" == k),
                         "anvaya": next((u.get("anvaya") or "") for u in part if f"{u['kind']}:{u['_key']}" == k), "words": v}
                        for k, v in ask.items()]}, ensure_ascii=False)
                    try:
                        _, res = generate([(k, "") for k in ask], system=SYSTEM_WORDS, payload=payload,
                                          validate=lambda d, ask=ask: validate_words(d, ask, langs))
                    except (Exhausted, FatalConfig):
                        raise
                    except Exception as e:
                        log(f"batch skipped ({' '.join(str(e).split())[:140]}); it stays for the next run")
                        continue
                    if links and links.kosh:                # one lookup for the whole batch
                        links.prefetch([m["lemma"] for r in res.values() for w in r["words"] for m in w["members"] if m["lemma"]]
                                       + [w["dhatu"] for r in res.values() for w in r["words"] if w["dhatu"]])
                write_words(c["_id"], [(u["kind"], u) for u in part], res, exp, links)
                n_ok += len(part)
            done += 1 if n_ok else 0
        except Exhausted:
            log("no key/model could answer (daily quota used up, or Google overloaded for too long); stopping. Done so far is saved.")
            return False
        except FatalConfig as e:
            log("FATAL:", e)
            raise SystemExit(1)
        except Exception as e:
            log(f"chapter {c['title']} failed: {' '.join(str(e).split())[:150]}")
    log(f"chapters analysed this run: {done}")
    return True


def run_stale():
    """Words were made from the sandhiviccheda as it was then. If a reviewer edited it since:
    unreviewed words are deleted (they are redone on the next run); reviewed words are kept and flagged `sandhi-changed`."""
    U = '{"kind": "%s", _key, sandhiviccheda, "h": wordsMeta.sandhiHash, "s": wordsMeta.reviewStatus, "f": wordsMeta.qualityFlags}'
    ids = groq('*[_type == "chapter" && !(_id in path("drafts.**")) && (count(verses[defined(wordsMeta)]) > 0 || count(groups[defined(wordsMeta)]) > 0)]._id') or []
    drafts = {d.replace("drafts.", "", 1) for d in groq('*[_type == "chapter" && _id in path("drafts.**")]._id') or []}
    redo = flagged = 0
    for i in range(0, len(ids), 10):
        for ch in groq(f'*[_id in $ids]{{_id, "u": coalesce(verses[defined(wordsMeta)]{U % "verses"}, []) + coalesce(groups[defined(wordsMeta)]{U % "groups"}, [])}}',
                       {"ids": ids[i:i + 10]}) or []:
            if ch["_id"] in drafts:
                continue
            sets, unsets = {}, []
            for u in ch.get("u") or []:
                if u.get("h") == sandhi_hash(u.get("sandhiviccheda")):
                    continue
                base = f'{u["kind"]}[_key=="{u["_key"]}"]'
                if u.get("s") in (None, "unreviewed"):
                    unsets += [f"{base}.words", f"{base}.dhatus", f"{base}.wordsMeta"]
                    redo += 1
                elif "sandhi-changed" not in (u.get("f") or []):
                    sets[f"{base}.wordsMeta.qualityFlags"] = list(u.get("f") or []) + ["sandhi-changed"]
                    flagged += 1
            if sets or unsets:
                patch = {"id": ch["_id"]}
                if sets:
                    patch["set"] = sets
                if unsets:
                    patch["unset"] = unsets
                try:
                    mutate([{"patch": patch}])
                except Exception as e:
                    log(f"stale words: chapter {ch['_id']} not updated ({' '.join(str(e).split())[:100]})")
    log(f"stale words: {redo} unreviewed word lists reset for redoing, {flagged} reviewed ones flagged 'sandhi-changed'")


def run_missing(path="missing_lemmas.csv"):
    """Lemmas used in the verses that have no Koshalaya entry yet, most frequent first: Koshalaya's to-do list."""
    ids = groq('*[_type == "chapter" && !(_id in path("drafts.**"))]._id') or []
    cnt, first = Counter(), {}
    for i in range(0, len(ids), 20):
        for ch in groq('*[_id in $ids]{title, "w": coalesce(verses[].words[!defined(entryId) && defined(lemma) && lemma != ""]{lemma, pos}, []) '
                       '+ coalesce(groups[].words[!defined(entryId) && defined(lemma) && lemma != ""]{lemma, pos}, [])}', {"ids": ids[i:i + 20]}) or []:
            for w in ch.get("w") or []:
                k = (w["lemma"], w.get("pos") or "")
                cnt[k] += 1
                first.setdefault(k, ch.get("title") or "")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        wr = csv.writer(f)
        wr.writerow(["lemma", "iast", "pos", "times_used", "first_seen_in"])
        for (lemma, pos), n in cnt.most_common():
            wr.writerow([lemma, st.transliterate(lemma, "iast"), pos, n, first[(lemma, pos)]])
    log(f"{len(cnt)} different lemmas without a Koshalaya entry, written to {path}")
