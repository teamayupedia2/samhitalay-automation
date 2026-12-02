#!/usr/bin/env python3
"""Reads your Studio's structure.ts and writes catalog.json (code, Sanskrit name, English name, group, flat).
Run again whenever you add a book to structure.ts:   python tools/make_catalog.py path/to/structure.ts"""
import json, re, sys
from pathlib import Path

src = Path(sys.argv[1] if len(sys.argv) > 1 else "structure.ts").read_text(encoding="utf-8")
src = re.sub(r"(?m)^[ \t]*//.*$", "", src)      # ignore commented-out example books (e.g. NYAYASUTRA in structure.ts)
GROUPS = {"BRUHATTRAYI": "Bruhattrayi", "LAGHU_TRAYI": "Laghu Trayi", "NIGHANTU": "Nighantu", "RASA_SHASTRA": "Rasa Shastra",
          "VRIKSHAYURVEDA": "Vrikshayurveda", "COMPLEMENTARY": "Complementary", "DARSHANA": "Darshana", "OTHERS": "Others"}
starts = sorted((m.start(), m.group(1)) for m in re.finditer(r"^const ([A-Z_]+) = \[", src, re.M) if m.group(1) in GROUPS)
rx = re.compile(r"code:\s*'([^']+)',\s*sa:\s*'([^']+)',\s*en:\s*(?:'([^']*)'|\"([^\"]*)\")(.*?)(?=\n\s*\{?\s*code:|\n\]|\Z)", re.S)
books = []
for m in rx.finditer(src):
    group = next((GROUPS[n] for pos, n in reversed(starts) if pos < m.start()), "Others")
    rest = m.group(5)
    flat = bool(re.search(r"flat:\s*true", rest)) or bool(re.search(r"sthanas:\s*\{\s*\}", rest))
    books.append({"code": m.group(1), "sa": m.group(2).strip(), "en": (m.group(3) or m.group(4) or "").strip(), "group": group, "flat": flat})
Path(__file__).resolve().parents[1].joinpath("catalog.json").write_text(json.dumps({"books": books}, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(books)} books written to catalog.json")
