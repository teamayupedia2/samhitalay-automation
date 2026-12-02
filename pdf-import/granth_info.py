"""Book information for the public page of each granth.
Collected from three places, then reviewed by a person on the review site ("Book info" tab):
  1. archive.org record (if the book came from an archive.org link): title, creator, publisher, date, subjects, rights
  2. the front matter of the PDF itself (title page, preface, contents, printer's page), read by Gemini
  3. the imported chapters: real counts of chapters / verses / verses with commentary
Written to Sanity as one `granth` document per book: _id = granth-<CODE> (the same document also holds the book's structure:
names, category, sthanas, see studio/schema/structure.ts).  Never overwrites a reviewed one."""
from __future__ import annotations

import io
import json
import re
import time
from pathlib import Path

PROMPT = """These are the first and last pages of a printed Ayurveda / Sanskrit book (title page, preface, contents, printer's
page). Read them and fill the record. Use ONLY what is printed on these pages. Never guess; use null or [] when it is not
printed. Names exactly as printed (keep Devanagari for Sanskrit/Hindi names, also give a Latin spelling in the English fields).
- titleSa / titleEn: the title of the work.  subtitle: e.g. "with Hindi commentary".
- authors: author(s) of the ORIGINAL work.  commentators: who wrote the commentary (tika).  translators, editors: as printed.
- commentaryName: the name of the commentary, if it has one.
- period: when the original author lived, ONLY if the book states it.
- publisher, printer, publicationPlace, edition, publicationYear (integer, CE; convert a printed Samvat/Shaka year and
  say so in publicationYearLabel, e.g. "Samvat 1981 (1924 CE)").
- languages: languages of the text and commentary.  subject: one line (e.g. "Rasashastra - alchemy and mineral medicine").
- summary: 2-4 plain English sentences about what the book is, based only on the preface/contents/title page.
- contents: the table of contents as printed (number, title), if present.
- notes: anything uncertain or unreadable."""


def _schema():
    from typing import Optional
    from pydantic import BaseModel

    class Item(BaseModel):
        number: Optional[int] = None
        title: str

    class Info(BaseModel):
        titleSa: Optional[str] = None
        titleEn: Optional[str] = None
        subtitle: Optional[str] = None
        authors: list[str] = []
        commentators: list[str] = []
        translators: list[str] = []
        editors: list[str] = []
        commentaryName: Optional[str] = None
        period: Optional[str] = None
        publisher: Optional[str] = None
        printer: Optional[str] = None
        publicationPlace: Optional[str] = None
        edition: Optional[str] = None
        publicationYear: Optional[int] = None
        publicationYearLabel: Optional[str] = None
        languages: list[str] = []
        subject: Optional[str] = None
        summary: Optional[str] = None
        contents: list[Item] = []
        notes: list[str] = []

    return Info


def archive_id(url: str) -> str:
    m = re.search(r"archive\.org/(?:details|download|stream)/([^/?#]+)", url or "")
    return m.group(1) if m else ""


def archive_record(url: str) -> dict:
    ident = archive_id(url)
    if not ident:
        return {}
    try:
        import requests
        md = requests.get(f"https://archive.org/metadata/{ident}", timeout=60).json().get("metadata", {})
    except Exception as e:
        print(f"info: archive.org record not read ({e})")
        return {}
    one = lambda v: ", ".join(v) if isinstance(v, list) else (v or "")
    subj = md.get("subject") or []
    return {"id": ident, "title": one(md.get("title")), "creator": one(md.get("creator")), "publisher": one(md.get("publisher")),
            "date": one(md.get("date")), "language": one(md.get("language")), "subjects": subj if isinstance(subj, list) else [subj],
            "description": re.sub(r"<[^>]+>", " ", one(md.get("description")))[:1500].strip(),
            "license": one(md.get("licenseurl")), "rights": one(md.get("rights")) or one(md.get("possible-copyright-status")),
            "page": f"https://archive.org/details/{ident}"}


def read_front_matter(pool, model: str, pages_dir: Path, first: int = 8, last: int = 2) -> dict:
    """One request with the first and last pages as pictures."""
    from PIL import Image
    from google import genai
    from google.genai import types
    imgs = sorted(p for p in pages_dir.iterdir() if p.suffix in (".jpg", ".png") and p.stem.startswith("p"))
    chosen = imgs[:first] + [p for p in imgs[-last:] if p not in imgs[:first]]
    parts = []
    for p in chosen:
        im = Image.open(p).convert("RGB")
        if im.width > 1100:
            im = im.resize((1100, round(im.height * 1100 / im.width)))
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=70)
        parts.append(types.Part.from_bytes(data=buf.getvalue(), mime_type="image/jpeg"))
    if not parts:
        return {}
    cfg = types.GenerateContentConfig(temperature=0, response_mime_type="application/json", response_schema=_schema())
    delay = 5.0
    for attempt in range(5):
        j, key = pool.take()
        try:
            resp = genai.Client(api_key=key).models.generate_content(model=model, contents=parts + [PROMPT], config=cfg)
            return json.loads(resp.text)
        except Exception as e:
            print(f"info: front matter read failed ({str(e)[:120]}), retry")
            time.sleep(delay); delay = min(delay * 2, 60)
    return {}


def build(book: dict, chapters: list[dict], front: dict, archive: dict, cat: dict | None, page_count: int, cover_ref: str | None, now: str) -> dict:
    verses = sum(len(c["verses"]) for c in chapters)
    with_tika = sum(1 for c in chapters for v in c["verses"] if v.get("tika"))
    code = book["samhitaCode"]
    pick = lambda *xs: next((x for x in xs if x), None)
    year = front.get("publicationYear")
    if not year and archive.get("date"):
        m = re.search(r"\b(1[5-9]\d\d|20[0-2]\d)\b", archive["date"]); year = int(m.group(1)) if m else None
    doc = {
        "_id": f"granth-{code}", "_type": "granth", "code": code,
        "titleSa": pick(cat and cat["sa"], book.get("samhitaSanskrit"), front.get("titleSa")) or "",
        "titleEn": pick(cat and cat["en"], book.get("samhita"), front.get("titleEn")) or "",
        "group": (cat or {}).get("group", ""),
        "flat": bool((cat or {}).get("flat", False)),
        "commentaryLanguage": book.get("translationLanguage") or "",
        "subtitle": front.get("subtitle") or "",
        "authors": front.get("authors") or ([archive["creator"]] if archive.get("creator") else []),
        "commentators": front.get("commentators") or [], "translators": front.get("translators") or [], "editors": front.get("editors") or [],
        "commentaryName": front.get("commentaryName") or "", "period": front.get("period") or "",
        "publisher": pick(front.get("publisher"), archive.get("publisher")) or "", "printer": front.get("printer") or "",
        "publicationPlace": front.get("publicationPlace") or "", "edition": front.get("edition") or "",
        "publicationYear": year, "publicationYearLabel": front.get("publicationYearLabel") or "",
        "languages": front.get("languages") or ([archive["language"]] if archive.get("language") else []),
        "subject": pick(front.get("subject"), ", ".join(archive.get("subjects", [])[:4])) or "",
        "summary": pick(front.get("summary"), archive.get("description")) or "",
        "contents": [{"_key": f"t{i}", "number": c.get("number"), "title": c["title"]} for i, c in enumerate(front.get("contents") or [])],
        "stats": {"chapters": len(chapters), "verses": verses, "versesWithCommentary": with_tika, "pdfPages": page_count},
        "structure": [{"_key": f"c{c['chapter']}", "number": c["chapter"], "title": c.get("chapterName") or f"Adhyaya {c['chapter']}",
                       "verses": len(c["verses"])} for c in chapters],
        "source": {"url": book.get("url") or "", "archiveId": archive.get("id", ""), "archivePage": archive.get("page", ""),
                   "license": archive.get("license", ""), "rights": archive.get("rights", "")},
        "notes": front.get("notes") or [],
        "reviewStatus": "unreviewed", "generatedAt": now,
    }
    if cover_ref:
        doc["cover"] = {"_type": "image", "asset": {"_type": "reference", "_ref": cover_ref}}
    return doc


def save(sanity, doc: dict) -> str:
    """Create or refresh. A reviewed or hand-edited record only gets its counts and chapter list refreshed."""
    old = sanity.get(doc["_id"])
    if old and (old.get("reviewStatus") != "unreviewed" or old.get("editedBy")):
        res = sanity.r.post(f"{sanity.base}/mutate/{sanity.ds}", json={"mutations": [{"patch": {
            "id": doc["_id"], "set": {"stats": doc["stats"], "structure": doc["structure"]}}}]}, timeout=60)
        res.raise_for_status()
        return "refreshed counts only (already reviewed)"
    if old:   # keep what other jobs wrote into the same document (rank, sthanas, publicPage ...)
        doc = {**{k: v for k, v in old.items() if k not in doc and not k.startswith("_")}, **doc}
    sanity.replace(doc)
    return "created" if not old else "replaced"


def card(doc: dict) -> str:
    """Readable summary for the run's artifacts."""
    L = lambda k, v: f"- **{k}:** {v}" if v else None
    s = doc["stats"]
    rows = [f"# {doc['titleEn']} ({doc['titleSa']})", "",
            L("Group", doc["group"]), L("Subtitle", doc["subtitle"]), L("Author", ", ".join(doc["authors"])),
            L("Commentary", ", ".join(filter(None, [doc["commentaryName"], ", ".join(doc["commentators"])]))),
            L("Translator", ", ".join(doc["translators"])), L("Editor", ", ".join(doc["editors"])),
            L("Original author's period", doc["period"]), L("Publisher", doc["publisher"]), L("Printer", doc["printer"]),
            L("Place", doc["publicationPlace"]), L("Year", doc["publicationYearLabel"] or doc["publicationYear"]),
            L("Edition", doc["edition"]), L("Languages", ", ".join(doc["languages"])), L("Subject", doc["subject"]),
            L("Rights (archive.org)", doc["source"]["rights"] or doc["source"]["license"]), L("Source", doc["source"]["url"]),
            f"- **Size:** {s['chapters']} chapters, {s['verses']} verses ({s['versesWithCommentary']} with commentary), {s['pdfPages']} PDF pages",
            "", doc["summary"], "", "## Chapters"] + [f"{c['number']}. {c['title']} ({c['verses']} verses)" for c in doc["structure"]]
    if doc["notes"]:
        rows += ["", "## Please check"] + [f"- {n}" for n in doc["notes"]]
    return "\n".join(r for r in rows if r is not None)
