# START HERE — samhitalay-automation (merged, final)

One repo, three jobs, all writing into your Sanity Studio:

| Folder | Runs on | Does |
|---|---|---|
| `pdf-import/` | GitHub Actions | PDF/link -> OCR -> checks -> `chapter` documents (+ book info in `granth-<CODE>`) |
| `job/` | GitHub Actions | sandhi/anvaya, translations, chandas, tags, cross-refs, word-level layer (only for approved chapters) |
| `review-app/` | Cloudflare Pages | review site: PDF review, sample review, translations, add book, history |
| `studio/schema/` | your Studio | 3 files: `chapter.ts` (one adhyaya), `structure.ts` (categories, granths, sthanas + the `granth` document), `glossary.ts` (Koshalaya, unchanged). Which field lives where: `docs/FIELD-MAP.md` |

Scrapers (AyuReader, DCS, NIIMH ...) are **not** part of this zip and were not touched. `pdf-import/sources.json` keeps every scraper `command` empty.
Full guide in Hindi: `docs/GUIDE-HI.md`.

## Deploy in 6 steps
1. **Studio first.** Replace your `chapter.ts` and `structure.ts` with the ones in `studio/schema/`, add `...automationTypes` and `...structureTypes` to your schema types (`import {chapter, automationTypes} from './chapter'`, `import {structureTypes} from './structure'`), then `npx sanity deploy`. Then run the data migration with its undo option: `docs/FIELD-MAP.md`.
2. **GitHub.** New (public) repo, `git init && git add -A && git commit -m first && git push`.
3. **GitHub secrets** (Settings > Secrets and variables > Actions): `SANITY_PROJECT_ID`, `SANITY_TOKEN` (Editor), `GEMINI_API_KEYS`; optional `DEEPSEEK_API_KEYS`, `PDF_GEMINI_API_KEYS`, `TELEGRAM_*`.
4. **Cloudflare Pages:** Create > Pages > Connect to Git > this repo. Root directory `review-app`, build `npm run build`, output `dist`. No `wrangler.toml`.
5. **Cloudflare variables** (Production, then redeploy): `SANITY_PROJECT_ID`, `SANITY_TOKEN` (secret), `REVIEW_USERS` (`alice:pass1,bob:pass2`);
   for the "Add book" tab also `GITHUB_TOKEN` (secret, fine-grained, this repo, Actions: Read and write) and `GITHUB_REPO` (`owner/name`);
   optional `GITHUB_DISPATCH_TOKEN` (start the daily job on approve), `SESSION_SECRET`, `TELEGRAM_*`.
6. **Test:** Actions > "PDF import" > Run workflow (`url`, `name`, `max_pages=5`, `auto_push=off`); then Actions > "Samhita daily AI job" > Run workflow.
   Put the Pages address into the GitHub variable `REVIEW_URL`.

## Latest change: AyuPedia name + teeka workflow
* The review site and everything the jobs store use **AyuPedia** / neutral wording; no AI, Gemini or model name is shown or stored.
  (Provider names remain only in `settings.env`, the code and Actions logs, which are not part of the live site.)
  Fix older data once with Actions > "Apply AyuPedia credit and remove tool names from Sanity" (dry run first).
* New workflow **AyuPedia teekas**: padaccheda, anvaya and English / Hindi translation of teekas. Guide and Studio fields: `docs/TEEKA-WORKFLOW.md`.
* If the repo is public, its files and Actions logs still mention the providers. A private repo hides that (Actions minutes are then limited).

## What changed in this merge
* `pdf-import/` now holds the **newest** importer (re-read of flagged pages, syllable check, catalog matching, notifications, export/compare, bad-OCR re-read loop).
* `review-app` has the **newest** "PDF review" page (page picture with a red box, OCR-vs-edit diff, Book info, Bad OCR button) **and** keeps the "Add book" tab.
* New workflow `export-compare.yml`; `pdf-import.yml` updated (messages, status summary, extra artifacts). The `reimport_rejected` input is gone: the new Bad-OCR button replaces it.
* Fixed `granth-info.yml`: three expressions had lost their quotes (`production`, `--push`, empty string), which made the workflow invalid.
* Fixed `studio/schema/chapter.ts`: one missing `}` (the file did not compile).
* Fixed `pdf-import/tools/make_catalog.py`: it counted the commented-out `NYAYASUTRA` example in `structure.ts` as a real book (64 -> 63).
* **Structure / chapter / glossary split (this version).** `granthInfo` + `granthStats` are merged into one `granth-<CODE>` document that also holds what used to be repeated on every chapter (book name, sthana names, source link, commentary language). `chapter` keeps only per-adhyaya data. A migration script with `plan` / `apply` / `undo` moves the existing data (workflow "Granth structure migration"). The Koshalaya word layer is **not** moved yet: see the end of `docs/FIELD-MAP.md`.
* Project renamed `samhita-pipeline` -> `samhitalay-automation`.
* (Earlier) two things were both called `granthInfo` (PDF book info vs. job counts) and would have overwritten each other; that is why they are now one document.
* The PDF-import schema gained the new fields (`pdfImport.redo`, `pdfMeta.boxes/ocrMula/ocrTika`); `RASENDRACINTAMANI` added to flat books.
* Catalogs: after changing `structure.ts` run `sh tools/update-catalogs.sh path/to/structure.ts` (updates both the review site's and the importer's).

## Checks run before packaging
All offline tests pass (sanskrit tools, crossref, words, granth info, assemble, auto end-to-end, intake). All 7 workflows parse as YAML.
Studio schema files and the Cloudflare functions parse; JSX parses. **Not run:** a real Vite build, a real Sanity write, a real OCR call (no network here) — the first run on GitHub/Cloudflare is the real test.
`GEMINI_MODEL` / `PDF_OCR_MODEL` names in the settings files are yours; confirm they exist for your Google account.
