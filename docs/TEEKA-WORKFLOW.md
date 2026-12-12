# Teeka workflow: padaccheda, anvaya, English / Hindi translation

Workflow **AyuPedia teekas** (`.github/workflows/teeka.yml`, script `job/teeka_daily.py`). It is separate from the verse job
and runs twice a day (or *Run workflow*). It works on every teeka (commentary) inside each verse / group, in your Studio order
(Bruhattrayi first), and has three independent steps so that a quota stop in one never blocks the others:

| Step | Writes (on `teekas[]`) | Needs |
|---|---|---|
| **padaccheda** | `padaccheda`, `padacchedaMeta` | a Sanskrit teeka text |
| **anvaya** | `anvaya`, `anvayaMeta` | the teeka's padaccheda (setting `TEEKA_ANVAYA_AFTER_PADACCHEDA=1`), so the anvaya can be checked against it |
| **translate** | `translations[]` (English, Hindi = `TEEKA_LANGS`) | any teeka text |

Run it by hand: Actions > *AyuPedia teekas* > Run workflow, `mode` = all / padaccheda / anvaya / translate, `max_chapters` = 1 for a first test.

## Rules it follows
* **Only Sanskrit teekas get padaccheda / anvaya.** Hindi, Marathi or English commentary is detected and gets a marker
  (`padacchedaMeta.source = "skipped"`, flag `not-sanskrit`) so it is never offered again and nothing is invented for it.
* **A teeka is never translated into its own language** (a Hindi teeka gets English only). Books whose `granth.commentaryLanguage`
  is Hindi are left out of the Hindi query completely.
* **Nothing is overwritten.** Each result is written only if the field is still empty, and with the chapter's revision, so an
  edit made meanwhile wins. Chapters with an open Studio draft are skipped.
* **PDF imports wait for approval.** `CHAPTER_FILTER` from `settings.env` is applied, so scanned chapters are not processed
  before a reviewer approved them.
* **Drafts only.** `source: "auto-draft"`, `reviewStatus: "unreviewed"`, translations credited to `TRANSLATION_AUTHOR` (**AyuPedia**)
  with `auto: true`. No tool or model name is stored.
* **Checks that only raise a flag** (`sandhi-letters`, `anvaya-words`, `latin-chars`, `line-count`, `uncertain`); an answer that
  drops or invents most of the text is rejected and retried on the next key / model.
* Long teekas are cut at sentence ends (`TEEKA_CHUNK_CHARS`) and joined again. Settings: the TEEKA_* block of `job/settings.env`.

## Studio: add these fields first
Sanity stores unknown fields, but the Studio only shows (and lets you correct) fields that are in the schema. Add to the
`teeka` object (the one inside `verses[]` and `groups[]` in `chapter.ts`; it already has `text`, `name`, `author`, `translations`):

```ts
defineField({name: 'padaccheda', type: 'text', title: 'Padaccheda (word split)', rows: 4}),
defineField({name: 'padacchedaMeta', type: 'analysisMeta', title: 'Padaccheda: status', hidden: true}),   // the same type as the verse's analysisMeta
defineField({name: 'anvaya', type: 'text', title: 'Anvaya (prose order)', rows: 4}),
defineField({name: 'anvayaMeta', type: 'analysisMeta', title: 'Anvaya: status', hidden: true}),
```
If your verse's `analysisMeta` type has a different name in `chapter.ts`, use that name. Its `source` list must accept
`auto-draft` and `skipped` (the verse job already uses `auto-draft`; add `skipped`).

## Review
There is no review-site screen for teeka padaccheda / anvaya yet: scholars check them in the Studio (`reviewStatus`). Translations
of teekas appear on the review site's **Translations** screen like before.

## Why `translate.yml` changed
Teeka translation now lives here. `translate.yml` keeps the extra languages for **verses**; its manual `mode` still offers
`teeka` / `both`, which do the same thing as this workflow's translate step (each only fills what is missing, so running both is harmless).
