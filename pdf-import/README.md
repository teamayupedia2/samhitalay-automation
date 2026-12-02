# samhita-pdf-automation

Turns a scanned or digital PDF of a Sanskrit text into Sanity `chapter` documents, checks the reading, builds the book
information for the public page, and hands the chapters to a person for review. Give it a **link** (Internet Archive,
Google Drive, any direct PDF URL) or drop the PDF in `pdfs/`.

## Setup (once)
This folder is part of the combined `samhitalay-automation` repo. Secrets (GitHub > Settings > Secrets and variables > Actions):
`GEMINI_API_KEYS` (comma separated, ideally from different Google projects; or `PDF_GEMINI_API_KEYS` for OCR only),
`SANITY_PROJECT_ID`, `SANITY_TOKEN` (Editor token). Optional: `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`, or `N8N_WEBHOOK_URL`
(+ `N8N_WEBHOOK_SECRET`) for messages, and a *variable* `REVIEW_URL` (your review site address) for the link in those messages.
The full step-by-step guide (Hindi) is `docs/GUIDE-HI.md`; English summary: `START-HERE.md`.

## Add a book (no JSON)
1. **Paste a link** - Actions > "PDF import" > Run workflow > `url` + `name`.
2. **links.txt** - one line `Book name | link` (optionally `| STUDIO_CODE`), commit. Starts by itself and is kept for good.
3. **Upload the PDF** to `pdfs/` (book name = file name).

The book name is matched against **your Studio structure** (`catalog.json`, made from `structure.ts`: 64 books today). A match gives the
right Studio code (e.g. *Rasendra Chintamani* -> `RASENDRACINTAMANI`), Sanskrit name and group, so chapters appear in the right place
in the Studio. No match: chapters show under "Unlisted books" and the run log says so. After you add books to structure.ts, run
`python tools/make_catalog.py path/to/structure.ts` and commit the new `catalog.json`.
Books that are split into sthanas in structure.ts get `sthana: 1`; check those by hand.

## What a run does
1. Reads every page with Gemini (Sanskrit, commentary, headings, colophon, verse number, where the verse sits on the page).
2. **Checks the reading** automatically: verse-number gaps, missing commentary, Latin letters, impossible letter combinations,
   missing closing danda, and the **syllable count** (a sloka has 32 syllables; 31 or 33 almost always means a misread letter).
3. **Reads flagged pages again** once, with a cleaned-up (straightened, contrast-stretched) image and a hint about the problem. The
   new reading is kept only if the book ends up with fewer flags.
4. Builds chapters and the **book information** (see `docs/PUBLIC-PAGE.md`), uploads the page pictures and cover.
5. Pushes as `AUTO_PUSH` says: `off`, `draft` (recommended) or `live`. Chapters a reviewer has edited, approved or that already have
   sandhi/anvaya are never overwritten; anything it replaces is first saved in `backups/` (run artifacts).
6. Sends a message when a book is fully read and when it is pushed, and writes a **Summary** on the run page: pages read, flagged
   verses, re-reads, chapters pushed, Gemini requests used per key.
It runs on every change and every 6 hours until everything is read (progress is cached; quota stops are fine). `PDF_MAX_PAGES_PER_RUN`
is shared by all books in a run, so several links in `links.txt` are processed in order.

## Review, rejection and re-read
Reviewers use the **PDF review** tab of the review site. **Bad OCR - read again** marks the chapter; the next run deletes its page
readings, reads those pages again, and sends a fresh copy back to the review list. Approving a chapter can start the daily AI job at
once (Cloudflare variables `GITHUB_DISPATCH_TOKEN` + `GITHUB_REPO`, see `START-HERE.md`).

## Export and compare
Actions > "Export / compare" (from the `pdf-import/` folder):
- **export** a finished book out of Sanity as JSON, Markdown and EPUB (with sandhi, anvaya and translations if present).
- **compare** two editions verse by verse: HTML report with differing words marked. `A` = a book name from this tool, `B` = `sanity:CODE`.

## Commands (local or Docker; run inside `pdf-import/`)
    python pdf_import.py status
    python pdf_import.py auto [--books name1,name2]
    python pdf_import.py add --name "Rasendra Chintamani" --url https://archive.org/details/xyz [--code CODE]
    python pdf_import.py all|retry|info --book <name>        # manual steps
    python pdf_import.py push --book <name> [--commit] [--draft] [--chapters 1,2] [--force]
    python pdf_import.py export --code CODE --formats json,md,epub
    python pdf_import.py compare --a <book name> --b sanity:CODE
    python tests/test_assemble.py && python tests/test_auto.py     # offline self-tests

## The Samhita daily job does not overwrite the imported commentary
The imported Hindi is stored as the book's original text (not machine-written). The daily job only fills empty fields. The importer
uses its own `pdfImport` / `pdfMeta` fields, never `aiBatch`. To make the daily job wait until a PDF chapter is approved, set in its
`settings.env`: `CHAPTER_FILTER=!defined(pdfImport) || pdfImport.reviewStatus == "approved"`.
