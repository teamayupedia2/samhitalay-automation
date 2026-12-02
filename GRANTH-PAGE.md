# Public page of each granth: what it needs and where it comes from

> One document exists per book: **`granth-<CODE>`**. It holds the book details read from the PDF (author, commentator, year, contents; reviewed on the review site, see `docs/PUBLIC-PAGE.md`),
> the structure (names, category, sthanas) and, in its `publicPage` field, the counts and coverage from this job (below). It replaces the old `granthInfo` + `granthStats` pair.

`job/granth_info.py` (workflow **Granth public-page info**) builds one JSON file per book: `public-data/granth/<CODE>.json`,
plus `public-data/index.json` for the list page. Optional `--push` also saves the same data into each book's `granth-<CODE>` document (`publicPage`) in Sanity.

## What a granth page shows

| Block | Field in the JSON | Comes from |
|---|---|---|
| Title (Devanagari + English), group, order | `nameSa`, `nameEn`, `group`, `rank` | your Studio `structure.ts` (via `review-app/lib/granth-catalog.json`) |
| Counts | `stats`: sthanas, chapters, verses, groups, units | counted in Sanity |
| What is available | `coverage`: sandhi, anvaya, reviewed, translated, teeka, chandas, words, tagged, each `{count, percent}` | counted in Sanity |
| Languages / commentaries | `languages[]`, `teekas[{name, chapters}]` | counted in Sanity |
| Table of contents | `contents[]`: sthana (Sa/En) > `chapters[{id, chapter, name, units}]` | Sanity chapters |
| Author, period, tradition, summary (en/hi/mr/sa) | `about.*` | **you write it** in `job/granth-about.json` |
| Commentators, edition, source credit, licence, cover image, links | `about.*` | **you write it** |
| Is this page ready to publish? | `publicReady`, `todo[]` | computed: needs content + English summary + licence/edition/credit |

Nothing in "you write it" is guessed by the script. It stays empty and appears in `todo` until you fill it.
`about.public = false` keeps a book off the public site whatever else is true.

## Licence matters more for scanned books

A book imported from a PDF carries the printed commentary of its editor/translator (for example the Hindi bhashatika of Rasendra Chintamani).
Before its page goes public, fill `edition`, `sourceCredit` and `license` honestly, or set `public: false` for that book.
PDF-imported chapters that no reviewer has approved yet are listed in `todo`.

## Reading it on the website

Static files: `fetch('/public-data/granth/CS.json')` (copy or deploy the `public-data/` folder with the site).

Or from Sanity, after `--push`:

```groq
// list page
*[_type == "granth" && publicPage.ready == true] | order(rank asc){code, "nameEn": titleEn, "nameSa": titleSa, group, "units": publicPage.units}

// one granth page
*[_type == "granth" && code == $code][0]{"json": publicPage.json}      // JSON.parse(result.json)
```

Chapter and verse pages stay as they are; `contents[].chapters[].id` is the chapter `_id`, so the table of contents can link straight to them.

## Running it

* First test: Actions > **Granth public-page info** > Run workflow, `book = CS`. Read the log: it prints each book's `todo`.
* Add a new book to `granth-about.json`: `python job/granth_info.py --init-about` (keeps what you already wrote).
* The Monday run commits changed counts to `public-data/`.
* The Sanity query is read-only. It has not been run against your live dataset yet: if the first run reports a query error, send me the message.

---

# Adding a book: link, upload, or website

| You have | Do this |
|---|---|
| a link (Internet Archive, public Google Drive, direct .pdf) | review site > **Add book** > Paste a link; or `python pdf-import/intake.py <link> --name "..."`; or one line in `pdf-import/links.txt` |
| a PDF file (up to 95 MB) | review site > **Add book** > Upload a PDF; or `python pdf-import/intake.py D:\books\x.pdf --name "..."` then push |
| a bigger PDF | put it on Internet Archive / Drive and use the link |
| a website that has its own scraper (AyuReader, NIIMH, GRETIL, CCRAS ...) | `python pdf-import/intake.py <url>`: it looks the domain up in `pdf-import/sources.json`. Put each scraper's command there (empty until the scrapers are merged into the project) |
| any other page | `intake.py <url>` lists the PDF links found on it |

Upload from the review site needs two Cloudflare variables: `GITHUB_TOKEN` (Secret, fine-grained, this repo only, *Actions: Read and write*)
and `GITHUB_REPO` (`owner/name`). Optional: `GITHUB_REF` (default `main`), `MAX_PDF_MB`.
An uploaded PDF is stored as a file in your Sanity project so the GitHub job can fetch it; anyone with that file link can open it.
