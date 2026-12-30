#!/usr/bin/env python3
"""
import_text_book.py - import a DIGITAL text edition (no PDF, no OCR) as a book.

Input: a folder of .txt or .json files (for example shloks.json), one per adhyaya. Each file is a JSON list of half-verse lines (the grouping of lines into
lists is ignored). A verse ends with ||N||; an unnumbered line ending in || ends an unnumbered verse (introduction, mangala);
the colophon line ("इति श्रीवैद्यपति... ||N||") gives the adhyaya number and is not a verse.

What it does
  * builds the same chapter documents as the PDF import (chapter-<CODE>-S<sthana>-NN), so the review site, the
    comparison of editions and the Studio treat it like any other book;
  * keeps the text exactly as in the file (only | -> ।, || -> ॥ and the verse number is cut off, as the PDF import does);
  * flags what needs a human eye (it never "fixes" anything): sequence gaps, duplicate numbers, a verse in brackets,
    unnumbered lines, nukta letters, odd vowel signs, a verse whose line count or metre is unusual;
  * writes report.txt and flagged.html (every flagged verse, with the reason, to read and decide) next to the chapter files.

Sthana and adhyaya come from the COLOPHON of each file ("... सूत्रस्थाने ... ||N||"). Where the files are kept only needs to
be consistent with it: one sub-folder per sthana, files named by their adhyaya number inside the sthana, for example
    texts/AH/sutra/1.txt ... 30.txt     texts/AH/sharira/1.txt ...     texts/AH/nidana/1.txt ...
    texts/AH/chikitsa/  texts/AH/kalpasiddhi/  texts/AH/uttara/        (folder names: sutra, sharira, nidana, chikitsa,
    kalpasiddhi, uttara, or 1..6; a file name like sutra-3.txt works too). The folder + file number are only a cross-check
and the fallback when a colophon is missing. If ALL files are in one folder numbered 1..120 use --global-numbers.
A part of the book can be imported first and the rest later: chapters of an earlier run are replaced (unless a reviewer
edited them) and never deleted.

Usage (from pdf-import/):
  python import_text_book.py texts/AH --code AH                 # DRY RUN: report.txt, flagged.html and preview files only
  python import_text_book.py texts/AH --code AH --apply         # send to Sanity (live)
  options: --sthana N (all files belong to that one sthana)  --global-numbers (one folder, files 1..120)
           --sizes 30,6,16,22,6,40  --draft  --replace (also replace
           chapters of ANOTHER import; edited/reviewed ones are still skipped)  --force (also those)  --name  --source  --out DIR
"""
import sanity_guard  # noqa: F401  GUARD201: request tag and limit
import argparse, datetime as dt, json, re, sys, unicodedata
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pdf_import as m            # noqa: E402
import meter                      # noqa: E402

DIG = str.maketrans("०१२३४५६७८९", "0123456789")
END_NUM = re.compile(r"\|\|\s*([०-९0-9]+)\s*\|\|\s*\)?\s*$")
END_PLAIN = re.compile(r"\|\|\s*\)?\s*$")
STRAY_NUM = re.compile(r"\|\s*([०-९0-9]+)\s*\|\s*$")                  # "...कफः|१२|" (a broken marker inside the verse)
NAME_RE = re.compile(r"^अथात(ो|ः)?(ऽ)?\s*(.+?)(?:मध्यायं|ध्यायं)\s*व्याख्यास्यामः")
NAME_RE2 = re.compile(r"^अथात(ो|ः)?(ऽ)?\s*(.+?)\s+व्याख्यास्यामः")      # "अथातो रक्तपित्तचिकित्सितं व्याख्यास्यामः"
NUKTA = re.compile("[\u093c\u0958-\u095f]")
LATIN = re.compile(r"[A-Za-z0-9]")


def load_lines(path: Path) -> list[str]:
    raw = path.read_text(encoding="utf-8-sig").strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = json.loads("[" + raw + "]")          # some files are a list of lists without the outer brackets
    out: list[str] = []

    def walk(x):
        if isinstance(x, str):
            out.append(x.strip())
        elif isinstance(x, list):
            for y in x:
                walk(y)
        elif isinstance(x, dict):                         # {"text": "..."}-style entries
            key = next((k for k in ("text", "shlok", "shloka", "sanskrit", "mula", "line") if isinstance(x.get(k), (str, list))), None)
            if key:
                walk(x[key])
            else:
                for y in x.values():
                    walk(y)
    walk(data)
    lines: list[str] = []
    for x in out:                                       # one entry may hold both halves of a verse: split after each bar
        x = x.replace("॥", "||").replace("।।", "||").replace("।", "|")      # some files use the real danda signs
        lines += [y.strip() for y in re.split(r"(?<=\|)\s+", x) if y.strip()]
    return lines


def plain(s: str) -> str:
    """For MATCHING only (the saved text is never changed): nukta letters like ख़ read as ख."""
    return unicodedata.normalize("NFD", s).replace("\u093c", "")


def clean(s: str) -> str:
    s = s.replace("||", " ॥").replace("|", " ।")
    return re.sub(r"\s+", " ", s).strip()


def is_colophon(s: str) -> bool:
    return "ध्याय" in s and (s.startswith("इति श्र") or "वैद्यपति" in s or "वाग्भट" in s or "संहितायां" in s)


def parse_chapter(path: Path) -> dict:
    lines = load_lines(path)
    verses: list[dict] = []
    buf: list[str] = []
    bbuf: list[str] = []              # a block printed in (brackets): kept as its own, unnumbered, flagged verse
    in_bracket = False
    stray = False
    name, chn, colophon = None, None, None
    name_plain = False

    def sig(x):                       # a line without bars, digits and spaces: for finding repeated lines
        return re.sub(r"[|\s0-9०-९]", "", x)

    def add(lines_, num, extra):
        mula = clean(" ".join(lines_))
        flags = list(extra)
        if len({sig(x) for x in lines_}) < len(lines_):
            flags.append("repeated-line")
        verses.append({"number": num, "mula": mula, "tika": "", "pages": [], "flags": flags, "boxes": [], "heading": None,
                       "notes": [], "refs": [], "_lines": len(lines_), "_printed": None})

    def finish(num, tail=False):
        nonlocal buf, stray
        extra = (["unnumbered-tail"] if tail else []) + (["stray-marker"] if stray else [])
        add(buf, num, extra)
        buf, stray = [], False

    def finish_bracket():
        nonlocal bbuf
        txt = " ".join(bbuf)
        em = END_NUM.search(txt.rstrip())
        printed = int(em.group(1).translate(DIG)) if em else None
        txt = re.sub(r"^\(\s*", "", txt)
        txt = re.sub(r"\s*\)\s*$", "", txt)
        txt = END_NUM.sub("||", txt) if em else txt
        extra = ["bracketed-verse"] + (["inserted-in-verse"] if buf else [])
        add([txt], None, extra)
        verses[-1]["_lines"] = len(bbuf)
        verses[-1]["_printed"] = printed
        bbuf = []

    skip_to = -1
    for idx, s in enumerate(lines):
        if idx <= skip_to:
            continue
        if is_colophon(s):
            if buf:
                finish(None, tail=True)
            colophon = s
            em_c = END_NUM.search(s) or re.search(r"([०-९0-9]+)\s*\|*\s*$", s)
            chn = int(em_c.group(1).translate(DIG)) if em_c else None      # no number: the folder/file number is used
            continue
        if name is None:
            mm = NAME_RE.match(plain(s))
            mm2 = None if mm else NAME_RE2.match(plain(s))
            if mm or mm2:
                g = mm or mm2
                name = ("अ" if g.group(2) else "") + g.group(3).strip()
                name_plain = bool(mm2)                       # "अथातो X व्याख्यास्यामः": the colophon spells the title better
        if s.startswith("("):                                   # a whole verse in brackets: closes at the END of a line
            end = next((j for j in range(idx, min(idx + 4, len(lines))) if lines[j].rstrip().endswith(")")), None)
            if end is not None:
                bbuf.extend(lines[idx:end + 1]); finish_bracket(); skip_to = end
                continue
        sm = STRAY_NUM.search(s)
        if sm:
            s = s[:sm.start()].rstrip() + "|"
            stray = True
        em = END_NUM.search(s)
        if em:
            buf.append(s[:em.start()] + "||")
            finish(int(em.group(1).translate(DIG)))
        elif END_PLAIN.search(s):
            buf.append(s)
            finish(None)
        else:
            buf.append(s)
            if plain(s).startswith("इति ह स्माहुरात्रेयादयो"):          # the introduction ("अथातो ... इति ह स्माहुः ...") is a verse of its own
                finish(None)
    if bbuf:
        finish_bracket()
    if buf:
        finish(None, tail=True)

    # ----- checks (flags only; nothing is changed) -----
    issues: list[str] = []
    nums = [(i, v["number"]) for i, v in enumerate(verses) if v["number"] is not None]
    exp, j = None, 0                    # exp = the last verse number that fits the sequence
    while j < len(nums):
        i, x = nums[j]
        if exp is None or x == exp + 1:
            exp, j = x, j + 1
            continue
        # a verse whose number does not follow. (a) extra verse(s) with a number of their own, the sequence goes on at exp+1
        m = next((m for m in range(1, 7) if j + m < len(nums) and nums[j + m][1] == exp + 1), None)
        # (b) wrong number(s) in a row, the sequence is back on track k verses later
        k = next((k for k in range(1, 41) if j + k < len(nums) and nums[j + k][1] == exp + k + 1), None)
        if m is not None and (k is None or m <= k):
            for t in range(m):
                vi, xv = nums[j + t]
                verses[vi]["flags"].append("number-off")
                verses[vi]["hint"] = f"an extra verse printed with its own number {xv}; it sits between verse {exp} and verse {exp + 1}"
                issues.append(f"verse {xv} (extra, between {exp} and {exp + 1})")
            j += m
        elif k is not None:
            for t in range(k):
                vi, xv = nums[j + t]
                verses[vi]["flags"].append("number-off")
                verses[vi]["hint"] = (f"printed as {xv}, but it is probably verse {exp + 1 + t} "
                                      f"(the verse before it is {exp + t}, the sequence is right again at {nums[j + k][1]})")
                issues.append(f"verse printed {xv} is probably {exp + 1 + t}")
            exp, j = nums[j + k][1], j + k + 1
        else:
            verses[i]["flags"].append("sequence-gap" if x > exp + 1 else "duplicate-number")
            verses[i]["hint"] = (f"verse {x} follows verse {exp}: " + (f"verse(s) {exp + 1}-{x - 1} may be missing in the file" if x > exp + 1 else "the number is not higher than the one before"))
            issues.append(f"verse {x} follows {exp}")
            exp, j = x, j + 1
    prev = None
    for i, v in enumerate(verses):
        n = v["number"]
        if n is not None:
            prev = n
        if "bracketed-verse" in v["flags"]:
            issues.append(f"verse in brackets (printed as ||{v['_printed']}||) kept unnumbered, after verse {prev}"
                          + (" - it was printed INSIDE the next verse" if "inserted-in-verse" in v["flags"] else ""))
        if "repeated-line" in v["flags"]:
            issues.append(f"verse {n if n is not None else '-'}: a line is repeated (check the source)")
        intro = (n is None or i < 2) and "व्याख्यास्यामः" in plain(v["mula"])
        if intro and n is not None:
            v["flags"].append("intro-numbered")
        if re.search(r"[()\[\]]", v["mula"]) and "bracketed-verse" not in v["flags"]:
            v["flags"].append("bracket-in-verse"); issues.append(f"verse {n if n is not None else '-'}: text in brackets inside the verse (kept as printed)")
        if "\ufffd" in v["mula"]:
            v["flags"].append("broken-character")
        if re.search("[\u200b\u200e\u200f\u2060\ufeff\u00a0]", v["mula"]):
            v["flags"].append("hidden-char")
        if NUKTA.search(v["mula"]):
            v["flags"].append("nukta")
        if LATIN.search(v["mula"]):
            v["flags"].append("stray-latin")
        if v["_lines"] not in (1, 2, 4) and not intro and "bracketed-verse" not in v["flags"]:
            v["flags"].append(f"lines-{v['_lines']}")
        if not intro:
            for f in meter.check_mula(v["mula"], numbered=False):
                if f not in v["flags"]:
                    v["flags"].append(f)
    flagged = sum(1 for v in verses if v["flags"])
    for v in verses:
        v.pop("_lines"); v.pop("_printed")
    cn = None                                                   # the colophon says how the name ends ("...नीयो नाम" = ...नीयः)
    cm = re.search(r"स्थाने(ऽ)?\s*(.+?)\s+नाम", colophon or "")
    if cm:
        cn = ("अ" if cm.group(1) else "") + cm.group(2)
    title = name or (cn[:-1] + "ः" if cn and cn.endswith("ो") else cn) or ""
    if name and cn and name_plain:
        title = cn
    elif name and cn and (cn.endswith("ो") or cn.endswith("ः")):
        title = (name[:-1] if name.endswith("ा") else name) + "ः"
    return {"chapter": chn, "chapterName": title, "verses": verses, "flagged": flagged,
            "colophon": colophon, "file": path.name, "issues": issues}


STHANA_WORDS = [("कल्पसिद्ध", 5), ("सूत्र", 1), ("शारीर", 2), ("निदान", 3), ("चिकित्स", 4), ("चितित्स", 4), ("उत्तर", 6)]
STHANA_EN = {1: "Sutrasthana", 2: "Sharirasthana", 3: "Nidanasthana", 4: "Chikitsasthana", 5: "Kalpasiddhisthana", 6: "Uttarasthana"}
WHY = {
    "sequence-gap": "the verse number jumps: a verse may be missing in the file",
    "duplicate-number": "this verse number is used twice",
    "bracketed-verse": "printed in brackets in the source; kept as its own unnumbered verse",
    "inserted-in-verse": "this bracketed verse was printed in the middle of the next verse (it is placed before it)",
    "repeated-line": "a line appears twice in this verse: check the source",
    "stray-marker": "a broken number marker (like |१२|) was removed from this verse",
    "unnumbered-tail": "half a verse without a verse number (usually just before the colophon)",
    "intro-numbered": "the introduction carries verse number 1, so the real first verse is numbered 2",
    "number-off": "the printed verse number looks wrong (see the hint); the text itself may be fine",
    "broken-character": "contains a broken character (shown as a black diamond): the file is damaged here",
    "hidden-char": "contains an invisible character (zero-width or non-breaking space) that can break search",
    "nukta": "contains a nukta letter (ख़ ग़ ज़ ड़ ...): most probably a typing error",
    "stray-latin": "contains English letters or digits",
    "bracket-in-verse": "part of this verse is in brackets in the source (kept as printed, with the brackets)",
}


def sthana_from_colophon(col: str | None):
    mm = re.search(r"संहितायां.*?(\S+?)स्थान", col or "", re.S)
    word = mm.group(1) if mm else ""
    return next((st for w, st in STHANA_WORDS if w in word), None)


NAME_HINTS = [("kalpa", 5), ("कल्प", 5), ("sutra", 1), ("sūtra", 1), ("सूत्र", 1), ("sharir", 2), ("sarir", 2), ("शारीर", 2),
              ("nidan", 3), ("निदान", 3), ("chikits", 4), ("cikits", 4), ("चिकित्स", 4), ("uttar", 6), ("उत्तर", 6)]


def sthana_from_path(rel: Path):
    """Sthana named by the folder (or file name): sutra, sharira, nidana, chikitsa, kalpasiddhi, uttara, or 1..6 / S1..S6."""
    for part in list(rel.parts[:-1]) + [rel.stem]:
        low = part.lower()
        for w, st in NAME_HINTS:
            if w in low:
                return st
        mm = re.fullmatch(r"(?:s|st|sthana)?[ _-]?([1-6])", low)
        if mm and part is not rel.stem:
            return int(mm.group(1))
    return None


def expected_pos(n: int, sizes: list[int]):
    k = n
    for st, size in enumerate(sizes, 1):
        if k <= size:
            return st, k
        k -= size
    return None, None


def why(flag: str) -> str:
    if flag in WHY:
        return WHY[flag]
    mm = re.match(r"meter-(\d+)-of-(\d+)", flag)
    if mm:
        return f"{mm.group(1)} syllables where {mm.group(2)} are expected: look for a typo or a missing/extra letter"
    mm = re.match(r"lines-(\d+)", flag)
    if mm:
        return f"{mm.group(1)} lines in this verse (2 or 4 expected)"
    return "automatic check (spelling or metre): please look at it"


def write_flagged_html(chapters: list[dict], out: Path, code: str):
    from html import escape
    total = Counter(f for c in chapters for v in c["verses"] for f in v["flags"])
    nflag = sum(1 for c in chapters for v in c["verses"] if v["flags"])
    parts = [f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Flagged verses - {escape(code)}</title><style>
:root{{--bg:#fff;--fg:#1c1c1c;--card:#f6f3ee;--mut:#6b6b6b;--chip:#fbe7b2;--chipfg:#5a3d00;--line:#ddd}}
@media (prefers-color-scheme:dark){{:root{{--bg:#1a1a1a;--fg:#eee;--card:#262626;--mut:#a0a0a0;--chip:#5a4300;--chipfg:#ffe9a8;--line:#444}}}}
body{{margin:0;padding:16px;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,"Noto Sans Devanagari",sans-serif;max-width:900px;margin-inline:auto}}
h1{{font-size:1.4rem}} h2{{font-size:1.1rem;margin-top:28px;border-bottom:1px solid var(--line);padding-bottom:4px}}
.card{{background:var(--card);border-radius:10px;padding:12px 14px;margin:10px 0}}
.v{{font-size:1.25rem;line-height:1.7;margin:6px 0}} .chip{{display:inline-block;background:var(--chip);color:var(--chipfg);border-radius:999px;padding:1px 10px;font-size:.8rem;margin-right:6px}}
.why{{color:var(--mut);font-size:.9rem;margin:2px 0}} .mut{{color:var(--mut);font-size:.9rem}}
</style></head><body><h1>Flagged verses of {escape(code)}</h1>
<p class="mut">{nflag} verses need a look in {len(chapters)} adhyaya(s). Nothing was changed: the text is exactly as in your files.
Flags: {", ".join(f"{escape(k)} x{n}" for k, n in sorted(total.items())) or "none"}.</p>"""]
    for c in sorted(chapters, key=lambda c: (c["sthana"] or 0, c["chapter"] or 0)):
        fl = [(i, v) for i, v in enumerate(c["verses"]) if v["flags"]]
        if not fl:
            continue
        parts.append(f'<h2>{escape(STHANA_EN.get(c["sthana"], "Sthana " + str(c["sthana"])))} · Adhyaya {c["chapter"]} {escape(c["chapterName"])} '
                     f'<span class="mut">({escape(c["file"])}, {len(fl)} flagged)</span></h2>')
        for i, v in fl:
            prev = next((c["verses"][j]["number"] for j in range(i - 1, -1, -1) if c["verses"][j]["number"] is not None), None)
            label = f"verse {v['number']}" if v["number"] is not None else f"unnumbered verse (after verse {prev if prev is not None else 'the start'})"
            chips = "".join(f'<span class="chip">{escape(f)}</span>' for f in v["flags"])
            reasons = "".join(f'<div class="why">{escape(f)}: {escape(why(f))}</div>' for f in v["flags"])
            hint = f'<div class="why"><b>Hint:</b> {escape(v["hint"])}</div>' if v.get("hint") else ""
            parts.append(f'<div class="card"><div><b>{escape(label)}</b> {chips}</div><div class="v">{escape(v["mula"])}</div>{hint}{reasons}</div>')
    parts.append("</body></html>")
    (out / "flagged.html").write_text("".join(parts), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder")
    ap.add_argument("--code", required=True)
    ap.add_argument("--sthana", type=int, default=None, help="all files belong to this sthana (default: read from each colophon)")
    ap.add_argument("--sizes", default="30,6,16,22,6,40", help="adhyayas per sthana, in order (Ashtanga Hridayam)")
    ap.add_argument("--global-numbers", action="store_true", help="one folder, files numbered 1..120 across all sthanas")
    ap.add_argument("--name", default="Ashtanga Hridayam")
    ap.add_argument("--source", default="Digital text (supplied files)")
    ap.add_argument("--language", default="No commentary")
    ap.add_argument("--out", default=None)
    ap.add_argument("--apply", action="store_true", help="send to Sanity (default: dry run)")
    ap.add_argument("--draft", action="store_true")
    ap.add_argument("--replace", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    root = Path(a.folder)
    files = sorted((p for p in list(root.rglob("*.txt")) + list(root.rglob("*.json")) if not p.name.endswith(".sanity.json")),
                   key=lambda p: (str(p.parent), int(re.sub(r"\D", "", p.stem) or 0)))
    if not files:
        sys.exit(f"No .txt or .json files in {a.folder}")
    sizes = [int(x) for x in a.sizes.split(",") if x.strip()]
    chapters = []
    for f in files:
        c = parse_chapter(f)
        c["file"] = str(f.relative_to(root)).replace("\\", "/")
        c["_rel"] = f.relative_to(root)
        chapters.append(c)

    problems, warnings, pend = [], [], []
    for c in chapters:
        rel = c.pop("_rel")
        fn = int(re.sub(r"\D", "", rel.stem) or 0)
        col_ch = c["chapter"]
        st_col = sthana_from_colophon(c["colophon"])
        if a.global_numbers:
            st_hint, ch_hint = expected_pos(fn, sizes) if fn else (None, None)
        else:
            st_hint, ch_hint = sthana_from_path(rel), fn or None
        if a.sthana:
            st, ch = a.sthana, col_ch or fn
            if fn and col_ch and fn != col_ch:
                problems.append(f"{c['file']}: the file name says {fn}, the colophon says adhyaya {col_ch}")
        else:
            st, ch = st_col or st_hint, col_ch or ch_hint
            if st_hint and st_col and st_hint != st_col:
                problems.append(f"{c['file']}: it is kept under {STHANA_EN[st_hint]}, but its colophon says {STHANA_EN[st_col]}")
            elif col_ch and ch_hint and col_ch != ch_hint:
                pend.append((c, ch_hint, f"{c['file']}: the file number says adhyaya {ch_hint}, the colophon says adhyaya {col_ch}"))
            if not st_col and c["colophon"]:
                (warnings if st_hint else problems).append(f"{c['file']}: the sthana in the colophon was not recognised"
                                                           + (f"; using the folder ({STHANA_EN.get(st_hint)})" if st_hint else ""))
            if not c["colophon"]:
                warnings.append(f"{c['file']}: no colophon line found; adhyaya {ch_hint} taken from the file number")
        if st is None or ch is None:
            problems.append(f"{c['file']}: sthana or adhyaya number unknown (no usable colophon, and the folder/file name does not say it)")
        c["sthana"], c["chapter"] = st, ch
    pos = Counter((c["sthana"], c["chapter"]) for c in chapters if c["sthana"] and c["chapter"])
    for c, ch_hint, msg in pend:                    # colophon number != folder number
        old = (c["sthana"], c["chapter"])
        if pos[old] > 1 and pos.get((old[0], ch_hint), 0) == 0:
            # the colophon's number belongs to another file and the folder's number is free: the colophon number is a typo
            c["chapter"] = ch_hint
            pos[old] -= 1; pos[(old[0], ch_hint)] += 1
            warnings.append(f"{msg}. Adhyaya {old[1]} belongs to another file and {ch_hint} is free, so the folder/file number {ch_hint} was used. "
                            f"Please correct the number in the colophon of that file")
        else:
            problems.append(msg)
    for (st, ch), k in pos.items():
        if k > 1:
            problems.append(f"{STHANA_EN.get(st, st)} adhyaya {ch} is in {k} files: {[c['file'] for c in chapters if (c['sthana'], c['chapter']) == (st, ch)]}")

    out = Path(a.out) if a.out else Path(".pdf_cache") / "_text" / f"{a.code}"
    rep = [f"Text import {a.code}: {len(chapters)} file(s) from {a.folder}", ""]
    for c in sorted(chapters, key=lambda c: (c["sthana"] or 0, c["chapter"] or 0)):
        numbered = [v["number"] for v in c["verses"] if v["number"] is not None]
        kinds = Counter(f for v in c["verses"] for f in v["flags"])
        rep.append(f"{STHANA_EN.get(c['sthana'], c['sthana'])} adhyaya {c['chapter']}  {c['chapterName']}   ({c['file']})")
        rep.append(f"  verses {len(c['verses'])} ({len(numbered)} numbered, last number {numbered[-1] if numbered else '-'}), "
                   f"{c['flagged']} flagged: " + (", ".join(f"{k} x{n}" for k, n in sorted(kinds.items())) or "none"))
        for x in c["issues"]:
            rep.append("  ! " + x)
        for v in c["verses"]:
            if v["flags"]:
                rep.append(f"    [{v['number'] if v['number'] is not None else '-'}] {','.join(v['flags'])}: {v['mula'][:70]}"
                           + (f"\n        hint: {v['hint']}" if v.get("hint") else ""))
        rep.append("")
    if not a.sthana and sizes:                                       # what is still to come
        have = {(c["sthana"], c["chapter"]) for c in chapters}
        todo = []
        for st, size in enumerate(sizes, 1):
            miss = [i for i in range(1, size + 1) if (st, i) not in have]
            if miss and len(miss) < size:
                todo.append(f"{STHANA_EN.get(st, st)}: adhyaya {miss[0]}-{miss[-1]}" if miss == list(range(miss[0], miss[-1] + 1)) else f"{STHANA_EN.get(st, st)}: missing {miss}")
            elif miss:
                todo.append(f"{STHANA_EN.get(st, st)}: none yet")
        if todo:
            rep += ["NOT IN THIS RUN (upload the rest later):"] + [" - " + t for t in todo] + [""]
    if warnings:
        rep = ["NOTES (not blocking):"] + [" - " + w for w in warnings] + [""] + rep
    if problems:
        rep = ["PROBLEMS IN THE FILES:"] + [" * " + p for p in problems] + [""] + rep
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.txt").write_text("\n".join(rep), encoding="utf-8")
    write_flagged_html(chapters, out, a.code)
    print("\n".join(rep[:400]))
    nv = sum(len(c["verses"]) for c in chapters)
    nf = sum(1 for c in chapters for v in c["verses"] if v["flags"])
    print(f"\nreport: {out / 'report.txt'}\nflagged verses to read: {out / 'flagged.html'}")
    print(f"SUMMARY: {len(chapters)} file(s), {nv} verses, {nf} flagged verses, {len(problems)} problem(s), {len(warnings)} note(s)")
    if problems and a.apply:
        print("\nNOT SENT TO SANITY because of these problems (fix the files, or the folder names, and run again):")
        for x in problems:
            print("  * " + x)
        sys.exit(1)

    book = m.make_book(a.name, "", language=a.language, code=a.code, sthana=None)
    book["source"] = a.source
    m.BOOK.clear(); m.BOOK.update(book)
    m.WRITE_HEADINGS = True
    orig_to_sanity = m.to_sanity

    def to_sanity_text(c, now, refs=None):                          # marks the chapter as coming from a text import
        d = orig_to_sanity(c, now, refs)
        d["textImport"] = {"file": c.get("file"), "importedAt": now, "source": a.source}
        return d
    m.to_sanity = to_sanity_text

    groups: dict[int, list[dict]] = {}
    for c in chapters:
        if c["sthana"] and c["chapter"]:
            groups.setdefault(c["sthana"], []).append(c)
    for st, chs in groups.items():
        cdir = out / f"S{st}" / "chapters"; cdir.mkdir(parents=True, exist_ok=True)
        for c in chs:
            (cdir / f"chapter-{c['chapter']:02d}.json").write_text(
                json.dumps({k: v for k, v in c.items() if k != "issues"}, ensure_ascii=False, indent=1), encoding="utf-8")

    if not a.apply:
        for st, chs in sorted(groups.items()):
            with m._sthana_book(st):
                m.push(out / f"S{st}" / "chapters", False, False, a.draft, None)
        print("\nDRY RUN: nothing was sent. Add --apply to send.")
        return

    sanity = m.Sanity()
    foreign = []
    for st, chs in sorted(groups.items()):
        with m._sthana_book(st):
            for c in chs:
                doc_id = m.BOOK["docId"].format(ch=c["chapter"])
                old = sanity.get(("drafts." if a.draft else "") + doc_id)
                if old and not old.get("textImport"):
                    foreign.append((doc_id, (old.get("pdfImport") or {}).get("reviewStatus") or "not from an import"))
    if foreign and not (a.replace or a.force):
        print("\nSTOPPED: these chapters already exist in Sanity and come from ANOTHER import, so nothing was sent:")
        for i, st_ in foreign:
            print(f"  {i}  ({st_})")
        print("\nIf they are an OLDER import of this book that should now become another edition, rename that book's code first "
              "(review site > Book codes, or the 'Rename a book code' action), then run this again.\n"
              "To replace them anyway use --replace (chapters a reviewer edited are still kept) or --force.")
        sys.exit(2)
    for st, chs in sorted(groups.items()):
        with m._sthana_book(st):
            m.push(out / f"S{st}" / "chapters", True, a.force, a.draft, {c["chapter"] for c in chs})
    print("\nDone.")


if __name__ == "__main__":
    main()
