# Public page of each granth: what information exists and how to read it

For every imported book the import creates **one document**, `_type = "granth"`, `_id = granth-<STUDIO CODE>` (for example
`granth-RASENDRACINTAMANI`; the same document also holds the book's structure, see `docs/FIELD-MAP.md`). It is filled from three sources: the **archive.org record** (if the book came from an archive.org link),
the **title page / preface / contents of the PDF** (read by the AI from the printed pages only), and the **real counts** of the imported
chapters. A person checks and corrects it in the review site (**PDF review > Book info**) and presses *Approve for the public page*.
**Show only `reviewStatus == "approved"` on the public site.** Any later edit puts it back to "unreviewed" until approved again.

| Field | What it is | Where it comes from |
|---|---|---|
| `code` | Studio code (CS, RASENDRACINTAMANI ...) | your structure.ts |
| `titleSa`, `titleEn` | Title in Devanagari / Latin | your structure.ts (if the book is listed), else the title page |
| `group`, `rank`, `flat`, `sthanas[]` | Category, order in the sidebar, has-no-sthana flag, sthana names | your structure.ts |
| `commentaryLanguage` | Language of the printed commentary | PDF import |
| `subtitle` | e.g. "with Hindi commentary" | title page |
| `authors[]` | Author(s) of the original work | title page, else archive.org `creator` |
| `commentators[]`, `commentaryName` | Who wrote the commentary (ṭīkā), and its name | title page |
| `translators[]`, `editors[]` | As printed | title page |
| `period` | Era of the original author, only if the book states it | preface |
| `publisher`, `printer`, `publicationPlace` | Printing details | title page / last page, else archive.org |
| `publicationYear` (CE), `publicationYearLabel` | e.g. 1924 and "Samvat 1981 (1924 CE)" | title page, else archive.org `date` |
| `edition` | e.g. "First edition" | title page |
| `languages[]`, `subject` | Languages of text and commentary; one-line subject | front matter / archive.org |
| `summary` | 2-4 sentence description (no invented facts) | preface, contents |
| `contents[]` | Table of contents as printed (`number`, `title`) | contents pages |
| `structure[]` | Chapters really imported: `number`, `title`, `verses` | counted from the text |
| `stats` | `chapters`, `verses`, `versesWithCommentary`, `pdfPages` | counted |
| `cover` | Picture of the first page | uploaded by the import |
| `source` | `url`, `archiveId`, `archivePage`, `license`, `rights` | the link / archive.org |
| `notes[]` | Things the AI was unsure about (shown to the reviewer, hide on the public page) | |
| `reviewStatus`, `reviewedBy`, `reviewedAt`, `editedBy` | Review trail | review site |

**Rights:** the `source.rights` / `source.license` fields only repeat what archive.org says. Whether you may publish a scan or the
commentary is for you to decide for each book; the public page should link to the source rather than copy it unless you are sure.

## Reading it (GROQ)
```groq
// card for the book list
*[_type == "granth" && reviewStatus == "approved"] | order(titleEn asc){
  code, titleSa, titleEn, group, subtitle, authors, commentators, publicationYear, "cover": cover.asset->url, "chapters": stats.chapters, "verses": stats.verses}

// one book page
*[_id == "granth-" + $code && reviewStatus == "approved"][0]{
  ..., "cover": cover.asset->url}

// its chapters (only the ones a person approved)
*[_type == "chapter" && samhitaCode == $code && pdfImport.reviewStatus == "approved"] | order(chapter asc){_id, title, chapterName, chapter}
```
Public pages should read **published** documents only (the default for the Sanity CDN query API). Chapters that did not come from a PDF
have no `pdfImport` field; use `!defined(pdfImport) || pdfImport.reviewStatus == "approved"` to include them.

## Also useful for the page
- `python pdf_import.py export --code RASENDRACINTAMANI --formats json,md,epub` makes a downloadable copy of a finished book
  (workflow "Export / compare"). Link it from the book page if you want to offer downloads.
- Chapter documents imported from PDFs keep `pdfMeta.page` (the PDF page number): you can show "page 12 of the scan" next to a verse.
