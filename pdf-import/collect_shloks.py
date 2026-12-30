#!/usr/bin/env python3
r"""
collect_shloks.py - run on YOUR PC. Collects the shloks.json of every adhyaya from the video folders into the repo.

Your layout:   D:\Shlok\1Sutrasthan\1\shloks.json ... D:\Shlok\6Uttarasthan\40\shloks.json
Repo layout:   pdf-import\texts\AH\sutra\1.json ... pdf-import\texts\AH\uttara\40.json   (what "Import a text book" reads)

Only folders  <number><sthan name>\<adhyaya number>\shloks.json  are used. Everything else (0Raw Shloks, 1Final, aatur raksha,
Final, wav files, fonts ...) is ignored and listed. Nothing in D:\Shlok is changed or deleted.

Run from the repo root (D:\samhitalay-automation):
  python collect_shloks.py                       # DRY RUN: shows what it found, copies nothing
  python collect_shloks.py --copy                # copies into pdf-import\texts\AH\
  options: --src D:\Shlok   --dest pdf-import\texts\AH
Then: git add -A, git commit, git pull --rebase, git push, and run the workflow "Import a text book".
"""
import sanity_guard  # noqa: F401  GUARD201: request tag and limit
import argparse, json, re, shutil, sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SIZES = {1: 30, 2: 6, 3: 16, 4: 22, 5: 6, 6: 40}
FOLDER = {1: "sutra", 2: "sharira", 3: "nidana", 4: "chikitsa", 5: "kalpasiddhi", 6: "uttara"}
NAMES = [("kalpa", 5), ("sutra", 1), ("sharir", 2), ("nidan", 3), ("chikits", 4), ("uttar", 6)]


def sthana_of(name: str):
    low = name.lower()
    m = re.match(r"^([1-6])", low)
    if m:
        return int(m.group(1))
    return next((st for w, st in NAMES if w in low), None)


def count_lines(path: Path):
    raw = path.read_text(encoding="utf-8-sig").strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = json.loads("[" + raw + "]")
    n, colophon = 0, False

    def walk(x):
        nonlocal n, colophon
        if isinstance(x, str):
            n += 1
            colophon = colophon or x.strip().startswith("इति श्री")
        elif isinstance(x, list):
            for y in x:
                walk(y)
        elif isinstance(x, dict):
            for y in x.values():
                walk(y)
    walk(data)
    return n, colophon


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", default=r"D:\Shlok")
    ap.add_argument("--dest", default=r"pdf-import\texts\AH")
    ap.add_argument("--copy", action="store_true")
    a = ap.parse_args()
    src, dest = Path(a.src), Path(a.dest)
    if not src.is_dir():
        sys.exit(f"Folder not found: {src}")
    found: dict[int, dict[int, Path]] = {}
    ignored, problems = [], []
    for sd in sorted(p for p in src.iterdir() if p.is_dir()):
        st = sthana_of(sd.name)
        if st is None:
            ignored.append(str(sd)); continue
        for cd in sorted((p for p in sd.iterdir() if p.is_dir()), key=lambda p: p.name):
            if not cd.name.isdigit():
                ignored.append(str(cd)); continue
            f = next((x for x in cd.iterdir() if x.is_file() and x.name.lower() == "shloks.json"), None)
            if not f:
                problems.append(f"{cd}: no shloks.json"); continue
            found.setdefault(st, {})[int(cd.name)] = f
    total = 0
    for st in sorted(found):
        print(f"\n{sthana_of(FOLDER[st]) and FOLDER[st]}  ({len(found[st])} adhyaya folder(s) with shloks.json)")
        for ch in sorted(found[st]):
            f = found[st][ch]
            try:
                n, col = count_lines(f)
            except Exception as e:
                problems.append(f"{f}: cannot be read ({str(e)[:80]})"); continue
            note = "" if col else "   <- no colophon line (इति श्री...)"
            print(f"  adhyaya {ch:>2}: {n:>3} lines{note}")
            if not col:
                problems.append(f"{f}: no colophon line; the importer then relies on the folder and the number")
            if a.copy:
                d = dest / FOLDER[st] / f"{ch}.json"
                d.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, d)
            total += 1
        miss = [i for i in range(1, SIZES[st] + 1) if i not in found[st]]
        extra = [i for i in found[st] if i > SIZES[st]]
        if miss:
            print(f"  not found yet: {miss}")
        if extra:
            problems.append(f"{FOLDER[st]}: adhyaya number(s) {extra} are more than the {SIZES[st]} of this sthana")
    for st in SIZES:
        if st not in found:
            print(f"\n{FOLDER[st]}: no adhyaya folders found")
    if ignored:
        print("\nIgnored (not <number><sthan>\\<number>):")
        for i in ignored:
            print("  " + i)
    if problems:
        print("\nLook at:")
        for p in problems:
            print("  ! " + p)
    print(f"\n{total} file(s) " + (f"copied to {dest}" if a.copy else "found. DRY RUN: nothing copied. Add --copy."))


if __name__ == "__main__":
    main()
