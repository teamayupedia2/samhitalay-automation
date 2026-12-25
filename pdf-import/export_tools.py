"""Export a finished book out of Sanity (JSON / Markdown / EPUB) and compare two editions verse by verse."""
from __future__ import annotations

import difflib
import html
import json
import re
import unicodedata
import zipfile
from pathlib import Path

CH_Q = """*[_type == "chapter" && samhitaCode == $code && !(_id in path("drafts.**"))] | order(sthana asc, chapter asc){
  title, chapterName, chapter, sthana, "verses": verses[coalesce(isGrouped, false) == false]{citation, verseNumber, mula, sandhiviccheda, anvaya,
  "translations": translations[]{language, author, text}}}"""


def load_chapters(sanity, code: str) -> list[dict]:
    return sanity.query(CH_Q, {"code": code}) or []


# ---------------------------------------------------------------- export
def to_markdown(code: str, chapters: list[dict]) -> str:
    out = [f"# {code}", ""]
    for c in chapters:
        out += [f"## {c.get('title', '')} {('- ' + c['chapterName']) if c.get('chapterName') else ''}".strip(), ""]
        for v in c["verses"]:
            out += [f"### {v.get('citation') or v.get('verseNumber') or ''}", "", (v.get("mula") or "").replace("\n", "  \n"), ""]
            if v.get("sandhiviccheda"):
                out += [f"*Sandhi-viccheda:* {v['sandhiviccheda']}", ""]
            if v.get("anvaya"):
                out += [f"*Anvaya:* {v['anvaya']}", ""]
            for t in v.get("translations") or []:
                out += [f"**{t.get('language', '')}{(' (' + t['author'] + ')') if t.get('author') else ''}:** {t.get('text', '')}", ""]
    return "\n".join(out)


def to_epub(code: str, chapters: list[dict], path: Path, title: str = "", lang: str = "sa"):
    esc = html.escape
    title = title or code
    items, nav = [], []
    for i, c in enumerate(chapters, 1):
        body = [f"<h2>{esc(str(c.get('title', '')))} {esc(c.get('chapterName') or '')}</h2>"]
        for v in c["verses"]:
            body.append(f"<h3>{esc(str(v.get('citation') or v.get('verseNumber') or ''))}</h3>")
            body.append("<p class='mula'>" + esc(v.get("mula") or "").replace("\n", "<br/>") + "</p>")
            for k, lab in (("sandhiviccheda", "Sandhi-viccheda"), ("anvaya", "Anvaya")):
                if v.get(k):
                    body.append(f"<p><i>{lab}:</i> {esc(v[k])}</p>")
            for t in v.get("translations") or []:
                body.append(f"<p><b>{esc(t.get('language') or '')}:</b> {esc(t.get('text') or '')}</p>")
        x = ("<?xml version='1.0' encoding='utf-8'?><html xmlns='http://www.w3.org/1999/xhtml' xml:lang='%s'><head><title>%s</title>"
             "<link rel='stylesheet' href='style.css'/></head><body>%s</body></html>") % (lang, esc(str(c.get("title", ""))), "".join(body))
        items.append((f"ch{i:03d}.xhtml", x)); nav.append((f"ch{i:03d}.xhtml", f"{c.get('title', '')} {c.get('chapterName') or ''}".strip()))
    opf = ("<?xml version='1.0' encoding='utf-8'?><package xmlns='http://www.idpf.org/2007/opf' version='3.0' unique-identifier='id'>"
           f"<metadata xmlns:dc='http://purl.org/dc/elements/1.1/'><dc:identifier id='id'>samhita-{esc(code)}</dc:identifier>"
           f"<dc:title>{esc(title)}</dc:title><dc:language>{lang}</dc:language><meta property='dcterms:modified'>2026-01-01T00:00:00Z</meta></metadata><manifest>"
           "<item id='nav' href='nav.xhtml' media-type='application/xhtml+xml' properties='nav'/><item id='css' href='style.css' media-type='text/css'/>"
           + "".join(f"<item id='c{i}' href='{n}' media-type='application/xhtml+xml'/>" for i, (n, _) in enumerate(items))
           + "</manifest><spine>" + "".join(f"<itemref idref='c{i}'/>" for i in range(len(items))) + "</spine></package>")
    navx = ("<?xml version='1.0' encoding='utf-8'?><html xmlns='http://www.w3.org/1999/xhtml' xmlns:epub='http://www.idpf.org/2007/ops'><head><title>Contents</title></head>"
            "<body><nav epub:type='toc'><ol>" + "".join(f"<li><a href='{n}'>{esc(t)}</a></li>" for n, t in nav) + "</ol></nav></body></html>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", "<?xml version='1.0'?><container version='1.0' xmlns='urn:oasis:names:tc:opendocument:xmlns:container'>"
                   "<rootfiles><rootfile full-path='OEBPS/content.opf' media-type='application/oebps-package+xml'/></rootfiles></container>", zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/nav.xhtml", navx, zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/style.css", "body{font-family:serif;line-height:1.6}.mula{font-size:1.2em}", zipfile.ZIP_DEFLATED)
        for n, x in items:
            z.writestr(f"OEBPS/{n}", x, zipfile.ZIP_DEFLATED)


def export_book(sanity, code: str, fmts: list[str], out_dir: Path, title: str = "") -> list[Path]:
    chapters = load_chapters(sanity, code)
    if not chapters:
        raise SystemExit(f"No published chapters for {code} in Sanity")
    out_dir.mkdir(parents=True, exist_ok=True)
    made = []
    for f in fmts:
        p = out_dir / f"{code}.{'md' if f == 'markdown' else f}"
        if f == "json":
            p.write_text(json.dumps(chapters, ensure_ascii=False, indent=1), encoding="utf-8")
        elif f in ("md", "markdown"):
            p = out_dir / f"{code}.md"; p.write_text(to_markdown(code, chapters), encoding="utf-8")
        elif f == "epub":
            to_epub(code, chapters, p, title)
        else:
            raise SystemExit(f"Unknown format {f} (json, md, epub)")
        made.append(p); print(f"export: {p} ({p.stat().st_size // 1024} KB)")
    return made


# ---------------------------------------------------------------- compare two editions
def _norm(s: str) -> str:
    s = unicodedata.normalize("NFC", s or "")
    s = re.sub(r"[।॥|\u200c\u200d0-9\u0966-\u096f]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def load_verses(spec: str, sanity=None) -> dict[tuple, str]:
    """spec: 'sanity:CODE' (published chapters) or 'dir:PATH' (chapters made by this tool, not pushed yet)."""
    kind, _, ref = spec.partition(":")
    out: dict[tuple, str] = {}
    if kind == "sanity":
        for c in load_chapters(sanity, ref):
            for v in c["verses"]:
                if v.get("verseNumber") is not None:
                    out[(c["chapter"], v["verseNumber"])] = v.get("mula") or ""
    elif kind == "dir":
        for f in sorted(Path(ref).glob("chapter-*.json")):
            if f.name.endswith(".sanity.json"):
                continue
            c = json.loads(f.read_text(encoding="utf-8"))
            for v in c["verses"]:
                if v.get("number") is not None:
                    out[(c["chapter"], v["number"])] = v.get("mula") or ""
    else:
        raise SystemExit("compare sources look like sanity:CODE or dir:PATH")
    return out


def _worddiff(a: str, b: str) -> str:
    wa, wb = a.split(), b.split()
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, wa, wb, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(html.escape(" ".join(wa[i1:i2])))
        else:
            if i2 > i1: out.append("<del>" + html.escape(" ".join(wa[i1:i2])) + "</del>")
            if j2 > j1: out.append("<ins>" + html.escape(" ".join(wb[j1:j2])) + "</ins>")
    return " ".join(out)


def compare(a_spec: str, b_spec: str, out_dir: Path, sanity=None, only_below: float = 0.999) -> Path:
    A, B = load_verses(a_spec, sanity), load_verses(b_spec, sanity)
    same, diff = 0, []
    for k in sorted(set(A) & set(B)):
        na, nb = _norm(A[k]), _norm(B[k])
        r = difflib.SequenceMatcher(None, na, nb, autojunk=False).ratio()
        if r >= only_below:
            same += 1
        else:
            diff.append((r, k, na, nb))
    diff.sort()
    only_a, only_b = sorted(set(A) - set(B)), sorted(set(B) - set(A))
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = "".join(f"<tr><td>{k[0]}.{k[1]}</td><td>{r:.0%}</td><td lang='sa'>{_worddiff(na, nb)}</td></tr>" for r, k, na, nb in diff)
    page = (f"<!doctype html><meta charset='utf-8'><title>Compare</title><style>body{{font-family:system-ui,'Noto Sans Devanagari';margin:24px}}"
            "td{padding:4px 10px;vertical-align:top;border-bottom:1px solid #eee}del{background:#ffd9d6}ins{background:#dcedc8;text-decoration:none}</style>"
            f"<h2>{html.escape(a_spec)} (red = only here) vs {html.escape(b_spec)} (green = only here)</h2>"
            f"<p>{same} verses identical, {len(diff)} differ, {len(only_a)} only in the first, {len(only_b)} only in the second.</p>"
            f"<p>Only in first: {', '.join(f'{c}.{v}' for c, v in only_a) or '-'}<br>Only in second: {', '.join(f'{c}.{v}' for c, v in only_b) or '-'}</p>"
            f"<table><tr><th>Verse</th><th>Match</th><th>Difference</th></tr>{rows}</table>")
    p = out_dir / "compare.html"
    p.write_text(page, encoding="utf-8")
    print(f"compare: {same} identical, {len(diff)} differ, {len(only_a)}/{len(only_b)} only in one edition -> {p}")
    return p
