#!/usr/bin/env python3
"""
One front door for adding a book to Samhitalaya: give it a LINK or a PDF FILE and it picks the right importer.

  python intake.py "D:\\books\\rasendra.pdf" --name "Rasendra Chintamani"        a PDF on your computer
  python intake.py https://archive.org/details/xxxx --name "Rasendra Chintamani"  Internet Archive / Google Drive / direct .pdf
  python intake.py https://ayureader.in/samhita/RRS                              a website with its own scraper (sources.json)
  python intake.py https://some-site.org/library.html                            any other page: lists the PDF links found on it

What happens (add --run to also start the OCR on this computer; without it the next step is printed):
  PDF file     -> copied to pdfs/<slug>.pdf and books/<slug>.json is written   (commit + push: the GitHub workflow does the rest)
  PDF link     -> "Name | link" is added to links.txt                           (commit + push: the GitHub workflow does the rest)
  website      -> the command you put in sources.json for that domain is run with {url} replaced
  unknown page -> the .pdf links on that page are listed; run intake again with the one you want

The same thing is available on the review site: "Add book" tab (link or upload).
"""
from __future__ import annotations

import sanity_guard  # noqa: F401  GUARD201: request tag and limit
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse, urljoin

HERE = Path(__file__).resolve().parent
PDF_HOSTS = ("archive.org", "drive.google.com")            # pages that resolve to a PDF (pdf_import.resolve_url knows them)


def slugify(s: str) -> str:
    from pdf_import import slugify as same_rule
    return same_rule(s)


def load_sources(path: Path = HERE / "sources.json") -> dict:
    try:
        d = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if not k.startswith("_")}


def classify(target: str, sources: dict | None = None) -> dict:
    """Pure function (no network): what kind of thing is this?  -> {kind, ...}
    kinds: pdf-file | missing-file | pdf-link | site | page"""
    t = target.strip().strip('"')
    if not re.match(r"^https?://", t, re.I):
        p = Path(t).expanduser()
        if p.suffix.lower() == ".pdf":
            return {"kind": "pdf-file" if p.is_file() else "missing-file", "path": str(p)}
        return {"kind": "missing-file", "path": str(p)}
    u = urlparse(t)
    host = (u.hostname or "").lower().removeprefix("www.")
    if u.path.lower().endswith(".pdf") or any(host == h or host.endswith("." + h) for h in PDF_HOSTS):
        return {"kind": "pdf-link", "url": t}
    for dom, cfg in (sources if sources is not None else load_sources()).items():
        if host == dom or host.endswith("." + dom):
            return {"kind": "site", "url": t, "domain": dom, "config": cfg}
    return {"kind": "page", "url": t}


def pdf_links_in(html: str, base: str) -> list[str]:
    seen, out = set(), []
    for m in re.finditer(r"""href\s*=\s*["']([^"']+?\.pdf(?:\?[^"']*)?)["']""", html, re.I):
        link = urljoin(base, m.group(1))
        if link not in seen:
            seen.add(link); out.append(link)
    return out


def add_to_links(name: str, url: str, path: Path = HERE / "links.txt") -> bool:
    """Append 'Name | url' unless that link is already there. Returns True when a line was added."""
    text = path.read_text("utf-8") if path.is_file() else ""
    if url in text:
        return False
    path.write_text(text + ("" if text.endswith("\n") or not text else "\n") + f"{name} | {url}\n", encoding="utf-8")
    return True


def _name_from(target: str, given: str) -> str:
    if given:
        return given
    stem = Path(urlparse(target).path).stem if target.startswith("http") else Path(target).stem
    return re.sub(r"[-_]+", " ", stem).strip().title() or "Book"


def _run(cmd: list[str]) -> int:
    print("$", " ".join(cmd), flush=True)
    return subprocess.call(cmd, cwd=HERE)


def _pdf_link(url: str, a) -> int:
    name = _name_from(url, a.name)
    if a.run:
        rc = _run([sys.executable, "pdf_import.py", "add", "--name", name, "--url", url, "--language", a.language, "--code", a.code])
        return rc or _run([sys.executable, "pdf_import.py", "auto", "--books", slugify(name)])
    print("added to links.txt" if add_to_links(name, url) else "this link is already in links.txt")
    print('Next: git add -A && git commit -m "add ' + name + '" && git push   -> the GitHub workflow reads it automatically.')
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="link, or path of a PDF on this computer")
    ap.add_argument("--name", default="", help="book name as in your Studio list, e.g. \"Rasendra Chintamani\"")
    ap.add_argument("--language", default="Hindi", help="language of the commentary printed in the book")
    ap.add_argument("--code", default="", help="samhitaCode from your Studio list (empty = found by name)")
    ap.add_argument("--run", action="store_true", help="also start the OCR here (needs GEMINI_API_KEYS; add SANITY_* to push)")
    a = ap.parse_args(argv)

    c = classify(a.target)
    k = c["kind"]
    if k == "missing-file":
        sys.exit(f"Not found, or not a .pdf: {c['path']}")

    if k == "pdf-file":
        name = _name_from(a.target, a.name); slug = slugify(name)
        import pdf_import as pi
        dest = HERE / "pdfs" / f"{slug}.pdf"
        dest.parent.mkdir(exist_ok=True)
        if Path(c["path"]).resolve() != dest.resolve():
            shutil.copyfile(c["path"], dest)
        book = pi.make_book(name, "", a.language, a.code)
        book["pdf"] = f"pdfs/{slug}.pdf"
        (HERE / "books").mkdir(exist_ok=True)
        (HERE / "books" / f"{slug}.json").write_text(json.dumps(book, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"saved {dest.name} and books/{slug}.json (code {book['samhitaCode']})")
        print("Next: git add -A && git commit -m \"add " + name + "\" && git push   -> the GitHub workflow reads it automatically.")
        return _run([sys.executable, "pdf_import.py", "auto", "--books", slug]) if a.run else 0

    if k == "pdf-link":
        return _pdf_link(c["url"], a)

    if k == "site":
        cfg = c["config"]
        cmd = (cfg.get("command") or "").strip()
        print(f"{cfg.get('label', c['domain'])}: handled by {cfg.get('script', 'your own scraper')}")
        if not cmd:
            print(f"No command is set for {c['domain']} in sources.json yet. Put the command that runs your scraper there, e.g.\n"
                  f'  "command": "python {cfg.get("script", "scraper.py")} --url {{url}}"')
            return 2
        return _run(cmd.format(url=c["url"], name=a.name, language=a.language, code=a.code).split())

    # unknown page: look for PDFs on it
    import requests
    try:
        r = requests.get(c["url"], timeout=60, headers={"User-Agent": "Mozilla/5.0 samhita-intake"})
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        sys.exit(f"Could not open the page: {e}")
    if r.headers.get("content-type", "").lower().startswith("application/pdf"):
        return _pdf_link(c["url"], a)
    links = pdf_links_in(r.text, c["url"])
    if not links:
        print("No PDF links on that page and no scraper is registered for its website. Add the domain to sources.json.")
        return 2
    print(f"{len(links)} PDF link(s) on that page. Run intake again with the one you want:")
    for x in links[:50]:
        print("  ", x)
    return 0


if __name__ == "__main__":
    sys.exit(main())
