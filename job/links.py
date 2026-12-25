"""Links from this project to your OTHER projects (Koshalaya = glossary, Dravyaguna, Kalpa).

Each of those projects keeps owning its own data. Here we only look words up and store a small reference
(Koshalaya: the glossaryEntry.entryId) on a word or tag, so the website can join them when it shows a verse.

KOSHALAYA (lookup mode, the default). Your glossary can reach 20 lakh terms, far too many to load at once, so each batch of
lemmas is looked up with ONE query against the `glossaryPage` documents (narrowed by their `letter` field):
    LINK_SOURCES=koshalaya
    LINK_KOSHALAYA_PROJECT_ID=...   LINK_KOSHALAYA_DATASET=production   LINK_KOSHALAYA_TOKEN=... (GitHub secret; optional if public)
    LINK_KOSHALAYA_URL=https://koshalaya.example/entry/{id}      (optional)
At start-up it probes one page and checks the `letter` assumption; run `enrich_daily.py --mode check-links` to see the result.

SMALL SOURCES (Dravyaguna, Kalpa), or Koshalaya with LINK_KOSHALAYA_MODE=index: the whole list is read once.
    LINK_DRAVYAGUNA_PROJECT_ID=...  LINK_DRAVYAGUNA_QUERY=*[_type == "dravya"]{"id": _id, "names": [name]}
    -> the query must return [{id, names: [Devanagari headwords]}]. Or put an export in job/lexicon/<name>.json.
"""
import json
import os
import re
from pathlib import Path

import requests

import sanskrit_tools as st

API = "2024-01-01"
LEX_DIR = Path(__file__).resolve().parent / "lexicon"
# which source to ask first for each tag category (first hit wins)
PREFERENCE = {"dravya": ["dravyaguna", "koshalaya"], "ahara": ["dravyaguna", "koshalaya"], "kalpa": ["kalpa", "koshalaya"]}
DEFAULT_ORDER = ["koshalaya", "dravyaguna", "kalpa"]


def _norm(w):
    return "".join(re.findall(r"[\u0900-\u0963]", w or ""))


def _env(name, key, default=""):
    return os.environ.get(f"LINK_{name.upper()}_{key}") or default


def _variants(lemma):
    """Spellings to try for a lemma: as given, and without a final virama (गम् / गम)."""
    lemma = _norm(lemma)
    out = [lemma]
    if lemma.endswith("्") and len(lemma) > 2:
        out.append(lemma[:-1])
    return [x for x in out if x]


# ------------------------------------------------------------------ Koshalaya: batch lookup
class KoshalayaLookup:
    """Looks lemmas up in `glossaryPage.entries[]` (lemma, entryId, pos) a batch at a time, with a cache."""

    def __init__(self, log=print):
        self.log = log
        self.project = _env("koshalaya", "PROJECT_ID")
        self.dataset = _env("koshalaya", "DATASET", "production")
        self.token = _env("koshalaya", "TOKEN")
        self.url = _env("koshalaya", "URL")
        self.use_letter = True
        self.cache = {}                       # lemma -> [{"entryId", "pos"}]
        self.enabled = bool(self.project)

    def _query(self, query, params):
        r = requests.post(f"https://{self.project}.api.sanity.io/v{API}/data/query/{self.dataset}",
                          json={"query": query, "params": params}, timeout=120,
                          headers={"Authorization": f"Bearer {self.token}"} if self.token else {})
        r.raise_for_status()
        return r.json()["result"]

    def lookup(self, lemmas):
        """Fills the cache for every lemma (and its variants). Never raises: a failed query just means 'not linked'."""
        want = sorted({v for l in lemmas for v in _variants(l)} - set(self.cache))
        for i in range(0, len(want), 150):
            chunk = want[i:i + 150]
            q = ('*[_type == "glossaryPage" && !(_id in path("drafts.**"))' + (' && letter in $letters' if self.use_letter else '')
                 + ']{"e": entries[lemma in $lemmas]{entryId, lemma, pos}}')
            try:
                rows = self._query(q, {"lemmas": chunk, "letters": sorted({x[0] for x in chunk})})
            except Exception as e:
                self.log(f"Koshalaya lookup failed ({' '.join(str(e).split())[:120]}); these words stay unlinked this run")
                continue
            found = {}
            for row in rows or []:
                for e in row.get("e") or []:
                    if e.get("entryId") and e.get("lemma"):
                        found.setdefault(e["lemma"], []).append({"entryId": e["entryId"], "pos": e.get("pos") or ""})
            for l in chunk:
                self.cache[l] = found.get(l, [])

    def resolve(self, lemma, pos=""):
        """entryId when exactly one entry fits (same pos if there are several), else None (missing or ambiguous)."""
        for v in _variants(lemma):
            hits = self.cache.get(v)
            if hits is None:
                self.lookup([v])
                hits = self.cache.get(v) or []
            if not hits:
                continue
            same = [h for h in hits if pos and h["pos"] == pos]
            pick = same if same else hits
            ids = {h["entryId"] for h in pick}
            return next(iter(ids)) if len(ids) == 1 else None
        return None

    def probe(self):
        """Checks that the page `letter` really is the first letter of its lemmas, so the cheap query works."""
        try:
            rows = self._query('*[_type == "glossaryPage" && !(_id in path("drafts.**")) && count(entries) > 0][0...1]'
                               '{letter, firstLemma, "n": count(entries), "e": entries[0...1]{entryId, lemma, pos}}', {})
        except Exception as e:
            self.log(f"Koshalaya probe failed ({' '.join(str(e).split())[:140]}): check LINK_KOSHALAYA_* settings")
            self.enabled = False
            return None
        if not rows:
            self.log("Koshalaya: no glossary pages found (empty dataset or wrong dataset name)")
            self.enabled = False
            return None
        page = rows[0]
        lemma = ((page.get("e") or [{}])[0]).get("lemma") or page.get("firstLemma") or ""
        self.cache.clear()
        self.use_letter = True
        self.lookup([lemma])
        ok = bool(self.cache.get(_norm(lemma)))
        if not ok:
            self.use_letter = False                  # fall back to scanning all pages (slower, still correct)
            self.cache.clear()
            self.lookup([lemma])
            ok = bool(self.cache.get(_norm(lemma)))
            self.log("Koshalaya: page `letter` is not the first letter of its lemmas; using the slower full scan" if ok
                     else "Koshalaya: could not find a known lemma with either query; linking is off")
        self.enabled = ok
        self.cache.clear()
        return {"letter": page.get("letter"), "sample_lemma": lemma, "terms_on_page": page.get("n"),
                "letter_filter": self.use_letter, "ok": ok}


# ------------------------------------------------------------------ small sources: full index
def _fetch_sanity(name):
    project, query = _env(name, "PROJECT_ID"), _env(name, "QUERY")
    if not (project and query):
        return None
    ds, token = _env(name, "DATASET", "production"), _env(name, "TOKEN")
    r = requests.get(f"https://{project}.api.sanity.io/v{API}/data/query/{ds}", params={"query": query},
                     headers={"Authorization": f"Bearer {token}"} if token else {}, timeout=120)
    r.raise_for_status()
    return r.json()["result"]


def _load_index(name, log):
    rows = None
    try:
        rows = _fetch_sanity(name)
    except Exception as e:
        log(f"link source {name}: Sanity read failed ({' '.join(str(e).split())[:100]})")
    if rows is None:
        f = LEX_DIR / f"{name}.json"
        if f.is_file():
            rows = json.loads(f.read_text("utf-8"))
    if not rows:
        return {}
    url, index = _env(name, "URL"), {}
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        for n in row.get("names") or []:
            k = _norm(n)
            if k and k not in index:
                index[k] = {"source": name, "id": str(row["id"]),
                            **({"url": url.replace("{id}", str(row["id"]))} if url else {})}
    return index


class Links:
    def __init__(self, log=print):
        names = [x.strip().lower() for x in (os.environ.get("LINK_SOURCES") or "").split(",") if x.strip()]
        self.log, self.sources, self.kosh, self.probe_info = log, {}, None, None
        for n in names:
            if n == "koshalaya" and _env(n, "MODE", "lookup").lower() != "index" and _env(n, "PROJECT_ID"):
                k = KoshalayaLookup(log)
                self.probe_info = k.probe()
                if k.enabled:
                    self.kosh = k
                    log(f"link source koshalaya: lookup mode (sample lemma {self.probe_info['sample_lemma']}, "
                        f"letter filter {'on' if self.probe_info['letter_filter'] else 'off'})")
                continue
            idx = _load_index(n, log)
            if idx:
                self.sources[n] = idx
                log(f"link source {n}: {len(idx)} headwords")
            else:
                log(f"link source {n}: nothing loaded (check LINK_{n.upper()}_* settings or job/lexicon/{n}.json)")
        self.words = set()
        extra = LEX_DIR / "words.txt"            # plain list of known words, one per line (for the crude unknown-word check only)
        if extra.is_file():
            self.words = {_norm(x) for x in extra.read_text("utf-8").splitlines() if x.strip()}

    @property
    def lexicon(self):
        """Headwords of the small sources (+ words.txt) for the crude unknown-word check; empty = switched off.
        (With Koshalaya the exact answer is a word's missing entryId: see words_daily.py and --mode missing.)"""
        out = set(self.words)
        for idx in self.sources.values():
            out |= set(idx)
        return out

    def prefetch(self, terms):
        if self.kosh:
            self.kosh.lookup(terms)

    def entry_id(self, lemma, pos=""):
        return self.kosh.resolve(lemma, pos) if self.kosh else None

    def find(self, term, category):
        """Reference object for a tag: {source, id, url?} or None."""
        order = PREFERENCE.get(category, DEFAULT_ORDER)
        for src in order + [s for s in list(self.sources) + (["koshalaya"] if self.kosh else []) if s not in order]:
            if src == "koshalaya":
                if self.kosh:
                    eid = self.kosh.resolve(term)
                    if eid:
                        return {"source": "koshalaya", "id": eid,
                                **({"url": self.kosh.url.replace("{id}", eid)} if self.kosh.url else {})}
                continue
            idx = self.sources.get(src)
            if not idx:
                continue
            for form in st.base_forms(_norm(term)):
                if form in idx:
                    return idx[form]
        return None
