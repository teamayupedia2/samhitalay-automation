# Where every field lives: chapter, structure, glossary

Three places, one rule each.

| File | Sanity project | Holds | Rule |
|---|---|---|---|
| `studio/schema/chapter.ts` | Samhitalaya | **chapter** = one adhyaya of one granth | what differs from adhyaya to adhyaya |
| `studio/schema/structure.ts` | Samhitalaya | **structure**: category > granth > sthana, plus the `granth-<CODE>` document | what is the same for the **whole granth** |
| `studio/schema/glossary.ts` | Koshalaya | words, their forms (rupa), dhatus, meanings | what belongs to a **word** |

## Moved in this version (granth-wide values leave the chapter)

| Was | Now |
|---|---|
| `granthInfo-<CODE>` document (book details) | `granth-<CODE>` document |
| `granthStats-<CODE>` document (counts, public page data) | same `granth-<CODE>` document, field `publicPage` |
| `chapter.samhita` | `granth.titleEn` |
| `chapter.samhitaSanskrit` and `verse.samhitaSanskrit` (repeated on every verse) | `granth.titleSa` |
| `chapter.sthanaName` | `granth.sthanas[].nameSa` (the names are also in structure.ts) |
| `chapter.pdfImport.language` | `granth.commentaryLanguage` |
| `chapter.pdfImport.sourceUrl` | `granth.source.url` |
| `isFlatBook` list and the sthana-name table inside `chapter.ts` | `FLAT_BOOKS`, `sthanaLabel()` in `structure.ts` (chapter.ts imports them) |
| Studio sidebar entry "Granth information" | "About this granth" inside every book's own folder |

What stays on the chapter as the link back: `samhitaCode`, `sthana`, `chapter`.

The `granth-<CODE>` document has four tabs: **Structure** (code, names, category, order, no-sthana flag, sthana list),
**Book information** (authors, commentators, edition, languages, summary, cover ...), **Source and review**, **Automatic** (counts, public page data).
Names, category, order and the sthana list come from `structure.ts`; the weekly job (`granth_info.py --push`) and the PDF importer keep them in step
and never overwrite what a scholar wrote in the information tab.

### What your website must change
Anything that read `chapter.samhita`, `chapter.samhitaSanskrit`, `chapter.sthanaName` or `granthInfo` / `granthStats` now reads the granth document:

```groq
*[_type == "chapter" && samhitaCode == $code]{_id, title, chapter, sthana,
  "granth": *[_type == "granth" && code == ^.samhitaCode][0]{titleEn, titleSa, sthanas}}   // pick the sthana name from granth.sthanas by `number`
```
(This query has not been run against your live dataset. The review site uses the same `^.samhitaCode` join.)

Until the site is changed, run the migration with `--keep-chapter-fields` (the chapters keep their old values, the granth documents are still created).
The public-page JSON no longer has `contents[].sthanaName`; use `sthanaSa` / `sthanaEn`.

## Migration, step by step (and how to undo it)

Do the Studio first (UPDATE-STEPS.md step 5), then:

1. GitHub > Actions > **Granth structure migration** > Run workflow, `action = plan`. Read the log: it lists what would change and any disagreements.
2. Run again with `action = apply` (tick *keep_chapter_fields* if your site is not updated yet). The backup is written **before** anything else.
3. Check the Studio: each book now opens with "About this granth".

**Undo:** run the same workflow with `action = undo`. It recreates `granthInfo` / `granthStats` exactly as they were (including Studio drafts),
deletes the `granth` documents the migration created, restores any `granth` document it replaced, and puts every removed value back on the chapters.
The backup lives in Sanity (`migrationBackup-<time>` document) and as a workflow artifact (90 days); locally: `python tools/migrate_granth_structure.py undo --backup backups/<file>.json`.
`undo --dry-run` shows what would be restored without writing. Edits you made to a granth document after `apply` are lost by undo.

To undo the **files** (schemas, jobs, review site): put your previous zip's files back (or `git revert` the commit) and redeploy the Studio.
Do the data undo first, otherwise the old Studio will not know the `granth` documents.

## Koshalaya (glossary): the word-by-word layer. Decision needed, nothing has been changed yet

Today `job/words_daily.py` stores the word analysis **inside every verse of the chapter**: `words[]` (form, lemma, `entryId`, pos, padartha meanings,
samasa, vibhakti, vachana, linga, lakara, purusha, pada, dhatu, upasarga, pratyaya), `dhatus[]`, `wordsMeta`, and `lexiconMiss`.
These field names are copies of Koshalaya's. `entryId` already points at Koshalaya's `glossaryEntry.entryId` as a plain string.
`glossary.ts` already has the types made for this: `chapterWords` > `verseWords` > `wordRef` (keyed by `chapterKey` such as `CS-1-1` and `shlokaId`).

**If you say yes, this is exactly what happens (as a second step, after the structure migration is checked):**
* `chapter.ts` loses `words`, `dhatus`, `wordsMeta`, `lexiconMiss` (the heaviest fields: chapter documents become much smaller).
* `glossary.ts` (Koshalaya) gets the missing fields on `wordRef` (meanings, samasa, vibhakti ... same names as now), so nothing is renamed.
* `words_daily.py` still **reads** the verse and its sandhi-viccheda from Samhitalaya but **writes** the result into Koshalaya as `chapterWords-<CODE>-<sthana>-<chapter>`.
  New secrets: `KOSHALAYA_PROJECT_ID`, `KOSHALAYA_TOKEN` (Editor), optional `KOSHALAYA_DATASET`. The job needs both tokens.
* A migration like the one above copies existing `words` / `dhatus` into Koshalaya, then removes them from the chapters, with the same backup and `undo`.
* Review of words happens in the Koshalaya Studio, not in Samhitalaya.
* Your website shows a verse's words with a second request to Koshalaya (GROQ cannot join two projects), matched by `shlokaId`.
* The "words" coverage figure on the public page would be counted in Koshalaya.

What does **not** move even then: `tags[].ref` and `analysisMeta.glossaryIds` stay in the chapter. They are only pointers to Koshalaya, not word data.

**Suggestion:** yes, but later. The structure migration is safe to check first, and the word layer needs the second Sanity project and token wired in,
which is a separate risk. If you prefer one place for everything now, say so and it is the next change.
