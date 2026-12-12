> **Start with `START-HERE.md`** (merged final version). Hindi guide: `docs/GUIDE-HI.md`. This README is the detailed reference.

# Samhita automation – GitHub + Cloudflare version

| Piece | Where it runs | Cost |
|---|---|---|
| Daily AI job (`job/`) | **GitHub Actions** (cron, `.github/workflows/daily.yml`) | free |
| Review website (`review-app/`) | **Cloudflare Pages** + Pages Functions (login, Sanity proxy) | free |
| **PDF import** (`pdf-import/`) | **GitHub Actions** (`.github/workflows/pdf-import.yml`) | free (Gemini quota only) |
| WhatsApp message | GitHub Action step `job/notify_whatsapp.py` (replaces n8n) | needs an Evolution API server (see below) |

The old Docker/n8n files are kept as an alternative; you don't need them for this setup.

## 1. Push to GitHub
Create a repo and push this folder (`.env` is git-ignored; never commit secrets).
Public repo = unlimited free Actions minutes. Private repo = 2,000 min/month, and a run that waits on
Gemini's 5 requests/minute can take hours, so use a public repo or set `MAX_CHAPTERS_PER_RUN`.

## 2. GitHub Actions (daily job)
Repo → Settings → Secrets and variables → Actions.

**Secrets:** `SANITY_PROJECT_ID`, `SANITY_TOKEN`, `GEMINI_API_KEYS`, `DEEPSEEK_API_KEYS`
(WhatsApp only: `EVOLUTION_APIKEY`)

**Variables (optional, defaults in the workflow):** `SANITY_DATASET`, `PROVIDERS`, `GEMINI_MODEL`, `GEMINI_RPM`,
`BATCH_SIZE`, `TRANSLATION_LANGS`, `CHAPTER_FILTER`, `MAX_CHAPTERS_PER_RUN`
(WhatsApp only: `EVOLUTION_URL`, `EVOLUTION_INSTANCE`, `REVIEWER_NUMBERS` e.g. `919999999999,918888888888`, `APP_URL`)

Then Actions tab → "Samhita daily AI job" → **Run workflow** once to test. After that it runs daily at 09:00 UTC.
Progress is cached between runs, so a quota stop resumes the next day.
Note: GitHub pauses scheduled workflows after 60 days without repo activity; re-enable with one click.

## 3. Cloudflare Pages (review website)
Dashboard → Workers & Pages → Create → Pages → Connect to Git → pick the repo, then:
- Root directory: `review-app`
- Build command: `npm run build`
- Build output directory: `dist`

Do NOT add a `wrangler.toml` to the repo: it locks the dashboard's variables.
After the first deploy: Settings → Variables and secrets (Production) → add
`SANITY_PROJECT_ID` (Text), `SANITY_TOKEN` (Secret) and `REVIEW_USERS` (Text), e.g. `alice:pass1,bob:pass2`
(letters/digits only, no spaces, no commas inside passwords). Optional: `SANITY_DATASET`, `SAMPLE_SIZE`.
Redeploy. Opening the site shows a browser login popup; the username is saved as `reviewedBy`.
If the page says "Setup problem: REVIEW_USERS is not set", the variable did not reach the deployment.
Your site is `https://<project>.pages.dev` - set that as `APP_URL`.

## 4. WhatsApp (Evolution API)
Evolution API keeps a live WhatsApp Web session, so it must run on a normal server/VPS (it cannot run on
GitHub or Cloudflare). If you already have it running, just set the variables in step 2.
Don't want a server at all? Run the job without `--no-notify` and set the SMTP_* / REVIEWERS secrets to get
the review link by email instead (the script already supports that).
If you'd rather keep n8n, set `N8N_WEBHOOK_URL` / `N8N_WEBHOOK_SECRET` secrets and import `n8n/samhita_whatsapp_review.json`.

## 5. Sanity schema
Add the `aiBatch` field to `chapter` as before.

## Review website: what reviewers see
- **Sign-in page** (username + password from the `REVIEW_USERS` variable, e.g. `alice:pass1,bob:pass2`). Sessions last
  7 days; removing a user or changing their password signs them out. Optional variable `SESSION_SECRET` (any long text)
  signs the session cookie; if absent, `SANITY_TOKEN` is used.
- **Sample review**: random verses of each unreviewed chapter, with **Approve / Reject**, book name, and **✎ Edit**.
- **All verses**: every verse of every chapter, grouped by book. Filter by flagged / low match / unreviewed / approved,
  sort by lowest match or most flags, search by Devanagari text, open a verse to read or edit it.
  *Match %* (Sandhi / Anvaya) is a heuristic: how closely the AI output follows the original verse.
- **History**: latest 100 approvals/rejections with the reviewer's name and time.
- Editing a verse saves to Sanity and adds the quality flag `edited-by-<username>`.
- Approving/rejecting stores the username and time on the chapter (`aiBatch.reviewedBy` / `reviewedAt`) and on each AI field.

## Order of granths (your Studio classification)
`review-app/lib/granth-catalog.json` is generated from your Studio's `structure.ts` (groups and books in the same order as
the Studio sidebar: Bruhattrayi, Laghu Trayi, Nighantu ...). The daily job generates chapters in that order, and the review
website lists groups > books > sthana > chapters the same way. Books whose `samhitaCode` is not in the catalog come last.
When you add or reorder books in `structure.ts`, regenerate it:
`node tools/make_granth_catalog.mjs path/to/structure.ts` (run from the Studio folder, which has the `typescript` package), then commit.
The job prints a `book order for this run` line at the start of every run.

## Public name: AyuPedia (no AI / model names anywhere visible)
Machine-written translations are credited to **AyuPedia** (`TRANSLATION_AUTHOR=AyuPedia` in `settings.env`) with a hidden `auto: true`
flag. Everything else the jobs write is neutral: `source: auto-draft`, no `modelVersion`, no provider. Approving sets `auto-approved` /
`auto-edited`. The review site says "AyuPedia review"; it never shows a tool or model name.
To fix data written by **earlier runs**: Actions > "Apply AyuPedia credit and remove tool names from Sanity" > Run workflow
(apply = false first, then true). It covers verses, groups and teekas: source values, model names, `AI (...)` authors, machine
translations without an author, `ai-uncertain` flags and `aiBatch.provider`.
The hidden chapter field is still called `aiBatch` (renaming it needs a data migration + Studio change). Do not select it on the public site.
Tool names still appear in **GitHub Actions logs and in this repo's files**: use a private repo if that matters (see the note in START-HERE).

## More API keys
Add them to the `GEMINI_API_KEYS` GitHub secret, comma-separated, then run the workflow. Keys only add quota if each one
was created in a **different Google project** (limits are per project). Check the per-key table at the end of a run.

## Translations: extra languages (verses)
Teekas now have their own workflow (padaccheda, anvaya, English / Hindi): see `docs/TEEKA-WORKFLOW.md`.
`.github/workflows/translate.yml` (twice a day, or "Run workflow") runs `job/translate_daily.py`:
- **teekas**: every teeka (commentary) of every verse/group gets a translation in each language of `TEEKA_LANGS`
  (empty = same as `TRANSLATION_LANGS`) in settings.env. Long teekas are cut at sentence ends and joined again.
- **verses**: when you add a language to `TRANSLATION_LANGS`, verses that are already done get the new language added.
- Chapters are processed in your Studio order (Bruhattrayi first). Safe to stop and restart: only what is missing is translated.
- Everything is a draft (`auto: true`, `reviewStatus: unreviewed`, no author name). Reviewers use the site's
  **Translations** screen: sample, edit, approve all / delete & redo. Edits are recorded as `editedBy`, approvals as `reviewedBy`/`reviewedAt`.
- `vivechan` (explanatory notes) is deliberately NOT generated: it is interpretation and should be written or approved by scholars.
- Languages must exist in your schema's language list (Hindi, Marathi, English, Gujarati, Telugu today; add others there first).

## Enrichment: chandas, scripts, tags, summaries, cross references, learning from reviewers
Workflow **Samhita enrichment** (`.github/workflows/enrich.yml`, twice a day or "Run workflow") runs `job/enrich_daily.py`.
Settings are in the ENRICHMENT block of `job/settings.env`. Before the first run add the fields from
`studio/schema/chapter.ts` to the Studio's verse and group objects.

| What | Needs AI? | Field on the verse | Notes |
|---|---|---|---|
| Chandas (metre) + laghu/guru pattern | no | `chandas`, `chandasNote`, `laghuGuru`, `syllableCount` | Anushtubh (pathya or variant), Indravajra, Upendravajra, Upajati, Vamshastha, Indravamsha, Vasantatilaka, Malini, Mandakranta, Shikharini, Shardulavikridita, Sragdhara, Drutavilambita, Rathoddhata, Shalini, Totaka, Bhujangaprayata, Arya. Prose or an unknown metre leaves `chandas` empty. A broken Anushtubh says "irregular: check the text", which also helps find typos in the mula. |
| Transliteration | no | `transliterations[]` | IAST, Harvard-Kyoto (ASCII, good for search), Bengali, Gujarati, Odia, Telugu, Kannada, Malayalam (`TRANSLITERATE_SCRIPTS`). Tamil is left out: it cannot spell Sanskrit's aspirates and voiced stops. |
| Consistency checks | no | flags `sandhi-letters`, `anvaya-words` on `analysisMeta` / `anvayaMeta` | Only on machine drafts nobody has reviewed. Also added to the daily sandhi/anvaya job. They only raise a flag for a human. Tune with the **calibrate** mode. |
| Unknown-word check | no | `lexiconMiss[]` | Off until a dictionary is linked (see below). Informational. |
| Verse type, tags, one-line summary | yes | `verseType`, `tags[]`, `summaries[]`, `enrichMeta` | Drafts (`auto-draft`, `unreviewed`). A tag the AI names that is not found in the verse gets `explicit: false`. |
| Cross references | no | `crossRefs[]` | `parallel` = same verse elsewhere, `partial` = about a line shared, `related` = shares specific tags (needs the tags to exist). Chapters with an open Studio draft are skipped. |
| Learn from reviewers | n/a | none | The sandhi/anvaya job adds up to `FEWSHOT_K` examples to each request: verses your reviewers **edited** first, then approved ones without any flag, picked to resemble the verses in that batch. |

**Why "edited" counts more than "approved":** approving a chapter marks every verse in it approved after a sample was read. Only
edited verses are certain to have been looked at by a person. Without any edits the AI still learns only from the 2 fixed examples
plus approved, unflagged verses, so the more your reviewers correct, the better it gets.

**Calibrate:** after reviewing some chapters run the workflow with mode `calibrate`. It reports how many *good* verses the two checks
would wrongly flag and suggests `SANDHI_MIN_RATIO` / `ANVAYA_MAX_MISSING`. The defaults come from only two verified verses.

### Your other projects (Koshalaya, Dravyaguna, Kalpa)
Koshalaya is read by **lookup** (one query per batch of words against `glossaryPage.entries`), never downloaded: the glossary is too big to load. Dravyaguna and Kalpa are small and are read whole.

They stay separate projects. This project only stores a link (`{source, id, url}`) on a tag, and the website joins the two when it
shows a verse. Configure each in `settings.env` (`LINK_SOURCES`, `LINK_<NAME>_PROJECT_ID`, `LINK_<NAME>_QUERY`, see `job/links.py`) or drop an
export in `job/lexicon/<name>.json`. Tags of category `dravya` are looked up in Dravyaguna first, `kalpa` in Kalpa, everything else in Koshalaya.

### Tests
`python tests/test_sanskrit_tools.py` and `python tests/test_crossref.py` (offline). The workflow runs both before every enrichment run.


## Word-level layer (`job/words_daily.py`)
For every verse that has a sandhiviccheda: **padartha** (meaning of each word in this verse, `meanings[]` with Koshalaya's language codes),
**vyakarana tags** (pos, vibhakti, vachana, linga; for verbs lakara, purusha, pada), **samasa vigraha** (type, subtype, vigraha),
**dhatu index** (`dhatus[]`: root, upasarga, pratyaya) and the Koshalaya `entryId` of each lemma. Stored as `words[]`, `dhatus[]`, `wordsMeta`.

* **Code splits the words, the AI only annotates them.** A reply that drops, adds, reorders or changes a word or a compound member is rejected.
* One item per member (like Koshalaya's `wordRef`): `grp` = word number, the grammar is on the last member of a word, `samasa` on the first member of a compound.
* `entryId` is filled only when exactly one Koshalaya entry fits (same `pos` if there are several). Ambiguous or unknown lemmas are left empty, never guessed.
* Flags in `wordsMeta.qualityFlags`: `word-uncertain`, `word-grammar-incomplete`, `lemma-missing`, `sandhi-changed`.
* Run modes: `words` (AI, at most `WORDS_MAX_CHAPTERS_PER_RUN` chapters per run), `words-stale` (words built from a sandhiviccheda that was edited
  later: unreviewed ones are redone, reviewed ones flagged), `missing` (writes `missing_lemmas.csv`: lemmas used in the verses with no Koshalaya
  entry, most frequent first. This is Koshalaya's to-do list), `check-links` (tests the Koshalaya connection).
* Koshalaya's own `chapterWords` (from DCS) is untouched and stays the authority where it exists. Both use the same field names.
* Add the fields from `studio/schema/chapter.ts` to the Studio first.

### Not done yet
The review website has no screen for tags, summaries, cross references or words. Until it does, scholars check them in the Studio.

## PDF import: scanned books -> Sanity chapters (new)
Folder `pdf-import/`, workflow `.github/workflows/pdf-import.yml`. **It does not change the daily jobs.** It only creates chapters.

```
PDF / link -> page pictures -> Gemini reads each page -> verses stitched across pages -> one chapter per adhyaya
   -> Sanity (draft or live) -> reviewers compare page picture and text on the site ("PDF review" tab) -> Approve
   -> the daily jobs (sandhi, anvaya, translations, words, enrichment) pick the approved chapter up as usual
```

- **Add a book:** Actions > "PDF import" > Run workflow, paste the link (Internet Archive, Google Drive, direct PDF) and the book name; or
  add a line `Name | link` to `pdf-import/links.txt`; or commit the PDF into `pdf-import/pdfs/`. The book code is taken from
  `review-app/lib/granth-catalog.json` when the book is listed there (Rasendra Chintamani = `RASENDRACINTAMANI`).
- **Test first:** run with `max_pages = 5` and `auto_push = off`, then read `report.txt` and the chapter JSON in the run's Artifacts.
- **Settings:** `pdf-import/settings.env` (OCR model, speed, `AUTO_PUSH = off | draft | live`, page pictures on/off). `draft` is recommended:
  you publish from the Studio and the chapter then appears in the review tab.
- **Gate:** `CHAPTER_FILTER` in `job/settings.env` makes the daily job wait until a PDF chapter is **approved**, so no quota is spent on
  sandhi/anvaya built from unchecked OCR text. Chapters that did not come from a PDF are unaffected. Empty the line to switch the wait off.
  (Translations, words and enrichment need sandhi + anvaya, so they wait too.)
- **The book's own commentary** (e.g. the Hindi bhashatika) is stored as an ordinary translation without the `auto` flag: the daily job never
  replaces it, and the translation reviewer never deletes it. The daily job adds only the languages that are missing (e.g. English).
- **Never overwritten:** a chapter that is approved, edited by a reviewer, edited in the Studio, or already enriched is skipped on re-import.
  Rejected chapters are replaced only when you tick "reimport_rejected" in the workflow.
- **Optional secret `PDF_GEMINI_API_KEYS`:** keys from a different Google project, so OCR does not use the daily jobs' quota.
- **Studio:** add the fields from `studio/schema/chapter.ts` (instructions at the top of that file).
- **Review site:** new tab **PDF review**: page picture on the left, Sanskrit + commentary on the right (editable), flagged verses first,
  then a random sample; "Approve chapter" records who approved it. Cloudflare Pages only: the old Docker `server.js` has no PDF screen.
- **Books that already exist in your dataset** (CS, AH ...): check how your existing chapter `_id`s look before importing again;
  the importer creates `chapter-<CODE>-<NN>`. Use a different `docId` in `pdf-import/books/<book>.json` if yours differ.


## Add a book by link or upload, and public pages (new)
* **Review site > "Add book" tab**: paste a link or upload a PDF (up to 95 MB). It starts the "PDF import" workflow for you.
  Needs the Cloudflare variables `GITHUB_TOKEN` (Secret) and `GITHUB_REPO` (see `GRANTH-PAGE.md`).
* **`pdf-import/intake.py`**: one command for a link, a PDF on your computer, or a website that has its own scraper (`pdf-import/sources.json`).
* **Public page of each granth**: `job/granth_info.py` + workflow "Granth public-page info" write `public-data/granth/<CODE>.json`.
  What goes on the page, what you must write yourself (`job/granth-about.json`) and how the site reads it: `GRANTH-PAGE.md`.
* `--push` saves the counts into the `granth-<CODE>` documents; their schema (`granthType`) is in `studio/schema/structure.ts`.
