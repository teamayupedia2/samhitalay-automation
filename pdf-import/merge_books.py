#!/usr/bin/env python3
"""
merge_books.py - put the commentary of several imported books under the verses of ONE master book.

The master's verses (mula) are NEVER written. Each source book (imported separately, e.g. a Hindi translation, a Sanskrit teeka)
is matched to the master verse by verse, and its commentary is ADDED to the master verse as one more entry:
    role "translation"  ->  verses[].translations[]   (language + author + text)
    role "teeka"        ->  verses[].teekas[]         (name + author + text)
Every added entry has a key starting with  mrg-<source code>-  so it can be found again and removed (undo).

  python merge_books.py plan    --config merge-config.json     dry run: writes merge-plan.csv + merge-plan.json, changes nothing
  python merge_books.py apply   --config merge-config.json [--approve merge-approvals.csv]
  python merge_books.py undo    --config merge-config.json     removes everything this tool added for the sources in the config
  python merge_books.py compare --master AHS --other AHS_1890  differences between two editions' verses (writes nothing to Sanity)

How verses are matched: inside one chapter the printed verses are lined up IN ORDER (best total similarity of the Sanskrit text,
spelling differences such as अं / न्, danda, numbers and punctuation ignored); equal verse numbers add a bonus.
  auto       similar enough (config minAuto, default 0.75)  -> written by `apply`
  order      a poor score, but the verse sits between two sure pairs in the same order (an OCR slip) -> written by `apply`
  weak       a plausible pair (0.45 - 0.75)                 -> written only when approved in the approvals CSV (decision = yes)
  unmatched  no master verse found                          -> written only when the approvals CSV gives target = the master verse number

merge-config.json:
  {"master": "AHS", "minAuto": 0.75, "minWeak": 0.45,
   "sources": [{"code": "AHS_HINDI", "role": "translation", "language": "Hindi", "label": "Hindi Book Astanga Hrdayam",
                "author": "", "splitVaktavya": true, "sthanaMap": {"null": 1}}]}
  sthanaMap: the source book's sthana -> the master's sthana ("null" = the source has no sthana, "*" = any). Default: same number.
  splitVaktavya: text after the word "वक्तव्य—" becomes its own teeka entry ("<label> - वक्तव्य"), the rest stays the translation.

Needs SANITY_PROJECT_ID, SANITY_TOKEN (SANITY_DATASET defaults to production).
"""
import sanity_guard  # noqa: F401  GUARD201: request tag and limit
import argparse, csv, difflib, hashlib, json, os, re, sys, unicodedata
from pathlib import Path

# --------------------------------------------------------------------------------------------
# text helpers
# --------------------------------------------------------------------------------------------
_NASAL = re.compile("[\u0919\u091e\u0923\u0928\u092e]\u094d(?=[\u0915-\u0939])")      # ङ ञ ण न म + virama before a consonant


def skeleton(s: str) -> str:
    """Devanagari letters only, spelling variants folded together: the thing two editions of one verse have in common."""
    s = unicodedata.normalize("NFC", s or "")
    s = s.replace("\u0901", "\u0902")                      # chandrabindu -> anusvara
    s = _NASAL.sub("\u0902", s)                            # सम्बन्ध = संबंध
    s = re.sub("[^\u0900-\u097f]", "", s)                  # drops Latin, spaces, punctuation, zero-width marks
    return re.sub("[\u0964-\u096f\u093c\u093d]", "", s)    # danda, digits, nukta, avagraha


def sim(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    if sm.real_quick_ratio() < 0.3 or sm.quick_ratio() < 0.3:      # cannot reach the lowest accepted score: skip the slow exact ratio
        return 0.0
    return sm.ratio()


_VAK = re.compile(r"(?:^|\s)\u0935\u0915\u094d\u0924\u0935\u094d\u092f\s*[\u2014\u2013:\-]")      # वक्तव्य—


def split_vaktavya(text: str) -> tuple[str, str]:
    """(translation, vaktavya): the explanation printed after the word वक्तव्य is separated from the translation."""
    m = _VAK.search(text or "")
    if not m:
        return (text or "").strip(), ""
    return text[:m.start()].strip(), text[m.end():].strip()


def slug(code: str) -> str:
    return re.sub(r"[^a-z0-9]", "", code.lower())


def mkkey(source: str, src_key: str, kind: str) -> str:
    return f"mrg-{slug(source)}-{hashlib.sha1(f'{source}|{src_key}'.encode()).hexdigest()[:10]}-{kind}"


def source_commentary(v: dict) -> str:
    """The book's own printed commentary of a source verse (the importer stores it as translations[0] / pdfMeta.tikaKey)."""
    tk = (v.get("pdfMeta") or {}).get("tikaKey")
    trs = v.get("translations") or []
    t = next((x for x in trs if tk and x.get("_key") == tk), None) or (trs[0] if trs else None)
    return ((t or {}).get("text") or (v.get("pdfMeta") or {}).get("ocrTika") or "").strip()


def map_sthana(s, table: dict):
    k = "null" if s is None else str(s)
    if k in table:
        return table[k]
    return table.get("*", s)


# --------------------------------------------------------------------------------------------
# alignment of two verse lists inside one chapter
# --------------------------------------------------------------------------------------------

def _promote(pairs: list, n: int, k: int) -> list:
    """A weak pair (or a run of up to 6) that sits on the SAME diagonal between two sure pairs - verse i+1 follows verse i in both
    books - is almost certainly right: its poor score is an OCR slip. It becomes status "order" and is written like an auto pair.
    A chapter of 3+ verses that lines up 1:1 (same number of verses, all in order, every text at least 50% alike) is accepted whole."""
    out = [list(p) for p in pairs]
    if n == k and n >= 3 and len(out) == n and all(q[0] == q[1] and q[2] >= 0.5 for q in out):
        for q in out:
            if q[3] == "weak":
                q[3] = "order"
        return [tuple(q) for q in out]
    idx = 0
    while idx < len(out):
        end = idx
        while end + 1 < len(out) and out[end + 1][0] == out[end][0] + 1 and out[end + 1][1] == out[end][1] + 1:
            end += 1
        a = idx
        while a <= end:
            if out[a][3] != "weak":
                a += 1; continue
            b = a
            while b + 1 <= end and out[b + 1][3] == "weak":
                b += 1
            b_sure, a_sure = a > idx and out[a - 1][3] == "auto", b < end and out[b + 1][3] == "auto"
            b_edge, a_edge = a == idx and out[a][0] == 0 and out[a][1] == 0, b == end and out[b][0] == n - 1 and out[b][1] == k - 1
            # between two sure pairs, or between a sure pair and the chapter's own start / end: never between two edges (nothing sure)
            if b - a + 1 <= 6 and (b_sure or b_edge) and (a_sure or a_edge) and (b_sure or a_sure):
                for x in range(a, b + 1):
                    out[x][3] = "order"
            a = b + 1
        idx = end + 1
    return [tuple(p) for p in out]


def align(master: list[dict], source: list[dict], min_weak: float, min_auto: float):
    """-> (pairs [(i, j, similarity, status)], unmatched source indexes). Monotone matching with the best total score."""
    ms = [skeleton(v.get("mula")) for v in master]
    ss = [skeleton(v.get("mula")) for v in source]
    n, k = len(master), len(source)
    cache: dict = {}

    def score(i, j):
        if (i, j) not in cache:
            s = sim(ms[i], ss[j])
            same_no = master[i].get("verseNumber") is not None and master[i].get("verseNumber") == source[j].get("verseNumber")
            ok = s >= min_weak or (same_no and s >= 0.3)
            cache[(i, j)] = (s + (0.15 if same_no else 0.0), s, same_no) if ok else None
        return cache[(i, j)]

    band = max(40, abs(n - k) + 25)
    dp = [[0.0] * (k + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        centre = i * k / max(n, 1)
        for j in range(1, k + 1):
            best = max(dp[i - 1][j], dp[i][j - 1])
            if abs(j - centre) <= band:
                sc = score(i - 1, j - 1)
                if sc:
                    best = max(best, dp[i - 1][j - 1] + sc[0])
            dp[i][j] = best
    pairs, i, j = [], n, k
    while i > 0 and j > 0:
        sc = score(i - 1, j - 1) if abs(j - 1 - i * k / max(n, 1)) <= band else None
        if sc and abs(dp[i][j] - (dp[i - 1][j - 1] + sc[0])) < 1e-9:
            _, s, same_no = sc
            pairs.append((i - 1, j - 1, s, "auto" if (s >= min_auto or (same_no and s >= 0.6)) else "weak"))
            i -= 1; j -= 1
        elif dp[i][j] == dp[i - 1][j]:
            i -= 1
        else:
            j -= 1
    pairs.reverse()
    pairs = _promote(pairs, n, k)
    matched = {p[1] for p in pairs}
    return pairs, [j for j in range(k) if j not in matched]


# --------------------------------------------------------------------------------------------
# Sanity
# --------------------------------------------------------------------------------------------
CH_QUERY = """*[_type=="chapter" && samhitaCode==$code]{_id, _rev, samhitaCode, sthana, chapter, chapterName,
  "verses": verses[]{_key, verseNumber, mula, pdfMeta{tikaKey, ocrTika},
     "translations": translations[]{_key, language, author, text}, "teekas": teekas[]{_key, name, author, text}}}"""


class SanityStore:
    API = "v2024-01-01"

    def __init__(self):
        import requests
        pid, tok = os.environ.get("SANITY_PROJECT_ID"), os.environ.get("SANITY_TOKEN")
        if not (pid and tok):
            sys.exit("Set SANITY_PROJECT_ID and SANITY_TOKEN (SANITY_DATASET defaults to production)")
        self.ds = os.environ.get("SANITY_DATASET", "production")
        self.pid, self.r = pid, requests.Session()
        self.r.headers["Authorization"] = f"Bearer {tok}"

    def chapters(self, code: str) -> list[dict]:
        res = self.r.get(f"https://{self.pid}.api.sanity.io/{self.API}/data/query/{self.ds}",
                         params={"query": CH_QUERY, "$code": json.dumps(code)}, timeout=120)
        res.raise_for_status()
        best: dict = {}
        for d in res.json().get("result") or []:               # a draft is the working copy: it wins over the published one
            base = d["_id"].removeprefix("drafts.")
            if base not in best or d["_id"].startswith("drafts."):
                best[base] = d
        return list(best.values())

    def mutate(self, muts: list) -> None:
        res = self.r.post(f"https://{self.pid}.api.sanity.io/{self.API}/data/mutate/{self.ds}", json={"mutations": muts}, timeout=180)
        if res.status_code >= 400:
            raise RuntimeError(f"{res.status_code}: {res.text[:500]}")


# --------------------------------------------------------------------------------------------
# plan
# --------------------------------------------------------------------------------------------

def _by_chapter(docs: list[dict]) -> dict:
    return {(d.get("sthana"), d.get("chapter")): d for d in docs}


def make_plan(store, cfg: dict, master_docs: list[dict] | None = None) -> list[dict]:
    min_weak, min_auto = float(cfg.get("minWeak", 0.45)), float(cfg.get("minAuto", 0.75))
    master = _by_chapter(master_docs if master_docs is not None else store.chapters(cfg["master"]))
    if not master:
        sys.exit(f"The master book {cfg['master']} has no chapters in Sanity")
    rows: list[dict] = []
    for src in cfg["sources"]:
        smap = src.get("sthanaMap") or {}
        docs = store.chapters(src["code"])
        if not docs:
            print(f"[{src['code']}] no chapters found in Sanity (import it first)")
        for d in sorted(docs, key=lambda x: (x.get("sthana") or 0, x.get("chapter") or 0)):
            msth = map_sthana(d.get("sthana"), smap)
            md = master.get((msth, d.get("chapter")))
            base = {"source": src["code"], "sthana": msth, "chapter": d.get("chapter")}
            svs = [v for v in (d.get("verses") or [])]
            if not md:
                rows.append({**base, "id": f"{src['code']}|{msth}|{d.get('chapter')}|*", "status": "no-chapter", "similarity": 0,
                             "note": f"master has no chapter {d.get('chapter')} in sthana {msth} (source sthana {d.get('sthana')}; check sthanaMap)"})
                continue
            mvs = md.get("verses") or []
            pairs, unmatched = align(mvs, svs, min_weak, min_auto)
            for i, j, s, status in pairs:
                rows.append({**base, "id": f"{src['code']}|{msth}|{d.get('chapter')}|{svs[j]['_key']}", "status": status,
                             "similarity": round(s, 3), "master_doc": md["_id"], "master_rev": md.get("_rev"),
                             "master_key": mvs[i]["_key"], "master_verse": mvs[i].get("verseNumber"), "source_verse": svs[j].get("verseNumber"),
                             "master_text": (mvs[i].get("mula") or "")[:90], "source_text": (svs[j].get("mula") or "")[:90],
                             "commentary": source_commentary(svs[j]), "src_key": svs[j]["_key"]})
            for j in unmatched:
                best = max(range(len(mvs)), key=lambda i: sim(skeleton(mvs[i].get("mula")), skeleton(svs[j].get("mula"))), default=None)
                rows.append({**base, "id": f"{src['code']}|{msth}|{d.get('chapter')}|{svs[j]['_key']}", "status": "unmatched",
                             "similarity": round(sim(skeleton(mvs[best].get("mula")), skeleton(svs[j].get("mula"))), 3) if best is not None else 0,
                             "master_doc": md["_id"], "master_rev": md.get("_rev"),
                             "master_key": "", "master_verse": mvs[best].get("verseNumber") if best is not None else None,
                             "source_verse": svs[j].get("verseNumber"), "master_text": (mvs[best].get("mula") or "")[:90] if best is not None else "",
                             "source_text": (svs[j].get("mula") or "")[:90], "commentary": source_commentary(svs[j]), "src_key": svs[j]["_key"],
                             "note": "nearest master verse shown; give target = its number in the approvals file to attach it"})
    return rows


COLS = ["id", "status", "source", "sthana", "chapter", "master_verse", "source_verse", "similarity", "decision", "target",
        "master_text", "source_text", "commentary_start", "note"]


def write_plan(rows: list[dict], out: Path) -> None:
    out.with_suffix(".json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(out.with_suffix(".csv"), "w", encoding="utf-8-sig", newline="") as f:     # utf-8-sig: Excel shows Devanagari correctly
        w = csv.DictWriter(f, COLS, extrasaction="ignore"); w.writeheader()
        for r in rows:
            w.writerow({**r, "decision": "", "target": "", "commentary_start": (r.get("commentary") or "")[:70]})


def summary(rows: list[dict]) -> str:
    out = []
    for code in dict.fromkeys(r["source"] for r in rows):
        c = {}
        for r in rows:
            if r["source"] == code:
                c[r["status"]] = c.get(r["status"], 0) + 1
        out.append(f"  {code}: " + ", ".join(f"{v} {k}" for k, v in sorted(c.items())))
    return "\n".join(out)


def read_approvals(path: str | None) -> dict:
    if not path or not Path(path).is_file():
        return {}
    res = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if r.get("id"):
                res[r["id"].strip()] = {"decision": (r.get("decision") or "").strip().lower(), "target": (r.get("target") or "").strip()}
    return res


# --------------------------------------------------------------------------------------------
# apply / undo
# --------------------------------------------------------------------------------------------

def build_items(src_cfg: dict, row: dict) -> tuple[list[dict], list[dict]]:
    """-> (translations to add, teekas to add) for one planned pair"""
    text = (row.get("commentary") or "").strip()
    if not text:
        return [], []
    role, label = src_cfg.get("role", "translation"), src_cfg.get("label") or src_cfg["code"]
    author = src_cfg.get("author") or ""
    name_author = f"{label} - {author}" if (author and role == "translation") else label
    tr, tk = [], []
    vak = ""
    if src_cfg.get("splitVaktavya"):
        text, vak = split_vaktavya(text)
    if text:
        if role == "teeka":
            tk.append({"_key": mkkey(src_cfg["code"], row["src_key"], "tk"), "_type": "teeka", "name": label, "author": author, "text": text})
        else:
            tr.append({"_key": mkkey(src_cfg["code"], row["src_key"], "tr"), "_type": "translation",
                       "language": src_cfg.get("language") or "Hindi", "author": name_author, "text": text})
    if vak:
        tk.append({"_key": mkkey(src_cfg["code"], row["src_key"], "vk"), "_type": "teeka", "name": f"{label} - \u0935\u0915\u094d\u0924\u0935\u094d\u092f",
                   "author": author, "text": vak})
    return tr, tk


def select_rows(rows: list[dict], approvals: dict, master_by_doc: dict) -> list[dict]:
    """rows that will be written: auto ones (unless vetoed) + approved weak ones + unmatched ones that got a target"""
    chosen = []
    for r in rows:
        if r["status"] == "no-chapter":
            continue
        a = approvals.get(r["id"], {})
        dec = a.get("decision", "")
        if r["status"] in ("auto", "order") and dec != "no":
            chosen.append(r)
        elif r["status"] == "weak" and dec == "yes":
            chosen.append(r)
        elif r["status"] == "unmatched" and dec == "yes" and a.get("target"):
            doc = master_by_doc.get(r["master_doc"])
            hit = next((v for v in (doc or {}).get("verses", []) if str(v.get("verseNumber")) == a["target"]), None)
            if hit:
                chosen.append({**r, "master_key": hit["_key"], "master_verse": hit.get("verseNumber")})
            else:
                print(f"approvals: {r['id']}: no master verse numbered {a['target']} in that chapter; skipped")
    return chosen


def apply(store, cfg: dict, approvals: dict, out_dir: Path) -> int:
    docs = store.chapters(cfg["master"])                  # ONE read: the plan, the verse keys and the revision ids all come from it
    rows = make_plan(store, cfg, docs)
    print(summary(rows))
    master_docs = {d["_id"]: d for d in docs}
    src_cfg = {s["code"]: s for s in cfg["sources"]}
    todo: dict = {}                                         # (doc id, verse key) -> {"tr": [], "tk": []}
    for r in select_rows(rows, approvals, master_docs):
        tr, tk = build_items(src_cfg[r["source"]], r)
        e = todo.setdefault((r["master_doc"], r["master_key"]), {"tr": [], "tk": []})
        e["tr"] += tr; e["tk"] += tk
    by_doc: dict = {}
    for (doc, vkey), e in todo.items():
        by_doc.setdefault(doc, {})[vkey] = e
    written = skipped = 0
    backup, applied = {}, []
    for doc_id, verses in by_doc.items():
        d = master_docs[doc_id]
        vmap = {v["_key"]: v for v in d.get("verses") or []}
        muts = []
        for vkey, e in verses.items():
            v = vmap[vkey]
            for field, items in (("translations", e["tr"]), ("teekas", e["tk"])):
                have = {x.get("_key") for x in (v.get(field) or [])}
                new = [x for x in items if x["_key"] not in have]
                skipped += len(items) - len(new)
                if not new:
                    continue
                path = f'verses[_key=="{vkey}"].{field}'
                backup.setdefault(doc_id, {}).setdefault(vkey, {})[field] = v.get(field) or []
                if v.get(field) is None:
                    muts.append({"patch": {"id": doc_id, "setIfMissing": {path: []}}})
                muts.append({"patch": {"id": doc_id, "insert": {"after": path + "[-1]", "items": new}}})
                applied += [{"doc": doc_id, "verse": vkey, "field": field, "key": x["_key"]} for x in new]
                written += len(new)
        if muts:
            if d.get("_rev"):
                muts[0]["patch"]["ifRevisionID"] = d["_rev"]       # someone edited the chapter since it was read: nothing is written
            store.mutate(muts)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "merge-backup.json").write_text(json.dumps(backup, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "merge-applied.json").write_text(json.dumps(applied, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"apply: {written} entr{'y' if written == 1 else 'ies'} added to {len(by_doc)} chapter(s); {skipped} already there; "
          f"{sum(1 for r in rows if r['status'] not in ('auto', 'order', 'no-chapter'))} pair(s) left for review")
    return 0


def undo(store, cfg: dict) -> int:
    prefixes = tuple(f"mrg-{slug(s['code'])}-" for s in cfg["sources"])
    n = 0
    for d in store.chapters(cfg["master"]):
        paths = []
        for v in d.get("verses") or []:
            for field in ("translations", "teekas"):
                for x in v.get(field) or []:
                    if str(x.get("_key", "")).startswith(prefixes):
                        paths.append(f'verses[_key=="{v["_key"]}"].{field}[_key=="{x["_key"]}"]')
        if paths:
            store.mutate([{"patch": {"id": d["_id"], "unset": paths}}]); n += len(paths)
    print(f"undo: removed {n} entr{'y' if n == 1 else 'ies'}")
    return 0


# --------------------------------------------------------------------------------------------
# compare two editions (verse text only)
# --------------------------------------------------------------------------------------------

def compare(store, master: str, other: str, smap: dict, out: Path) -> int:
    M, O = _by_chapter(store.chapters(master)), store.chapters(other)
    rows = []
    for d in O:
        msth = map_sthana(d.get("sthana"), smap)
        md = M.get((msth, d.get("chapter")))
        if not md:
            continue
        mvs, ovs = md.get("verses") or [], d.get("verses") or []
        pairs, _ = align(mvs, ovs, 0.3, 0.75)
        for i, j, s, _st in pairs:
            if s >= 0.999:
                continue
            a, b = (mvs[i].get("mula") or "").split(), (ovs[j].get("mula") or "").split()
            ops = [f"{' '.join(a[x1:x2])} -> {' '.join(b[y1:y2])}" for tag, x1, x2, y1, y2 in
                   difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if tag != "equal"]
            rows.append({"sthana": msth, "chapter": d.get("chapter"), "master_verse": mvs[i].get("verseNumber"),
                         "other_verse": ovs[j].get("verseNumber"), "similarity": round(s, 3), "differences": " | ".join(ops)[:600]})
    rows.sort(key=lambda r: r["similarity"])
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, ["sthana", "chapter", "master_verse", "other_verse", "similarity", "differences"]); w.writeheader(); w.writerows(rows)
    print(f"compare: {len(rows)} verse(s) differ between {master} and {other}; lowest similarity first -> {out}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["plan", "apply", "undo", "compare"])
    ap.add_argument("--config", default="merge-config.json")
    ap.add_argument("--approve", default="", help="approvals CSV (columns: id, decision yes/no, target)")
    ap.add_argument("--out", default="merge-out", help="folder for the plan / backup files")
    ap.add_argument("--master", default=""); ap.add_argument("--other", default="")
    ap.add_argument("--sthana-map", default="{}", help='compare: e.g. {"null": 1}')
    a = ap.parse_args()
    store = SanityStore()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    if a.step == "compare":
        if not (a.master and a.other):
            sys.exit("compare needs --master and --other (Studio codes)")
        return compare(store, a.master, a.other, json.loads(a.sthana_map), out / "merge-compare.csv")
    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    if a.step == "plan":
        rows = make_plan(store, cfg); write_plan(rows, out / "merge-plan")
        print(summary(rows)); print(f"plan written to {out}/merge-plan.csv (nothing was changed in Sanity)")
        return 0
    if a.step == "apply":
        return apply(store, cfg, read_approvals(a.approve), out)
    return undo(store, cfg)


if __name__ == "__main__":
    sys.exit(main())
