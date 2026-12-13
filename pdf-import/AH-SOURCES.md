# New Ashtanga Hridayam (code AH): one master book + several commentaries

The old Ashtanga Hridaya book was moved to another code, so `AH` is free for this one. The master gets its verses from ONE PDF ("No commentary");
every other PDF is attached to those verses as one more commentary. Nothing is ever written over the master's verses.

**A PDF may hold the whole Samhita, or two or more sthanas, or just one.** You do not cut it by hand: the sthanas are found from the printed titles
(a chapter numbered 1 that follows a chapter with verses starts the next sthana; the words सूत्रस्थान, शारीरस्थान, निदानस्थान, चिकित्सा..., कल्पसिद्धि, उत्तरस्थान
in the titles tell which one). Every sthana is saved as its own chapters (`chapter-AH-S1-01`, `chapter-AH-S2-01` ...). After the import,
"My imports" lists what was found ("Sthanas found: sthana 1: 30 chapters from pdf p20 (from the printed titles), ..."). Check that list first.

## 0. Check first (Studio > Vision)

```
count(*[_type == "chapter" && samhitaCode == "AH"])          // must be 0 (drafts count too)
*[_id in ["granth-AH", "drafts.granth-AH"]]                  // the old granth document must have moved with the rename
```
If the first number is not 0, some old chapters still carry `AH`: finish the rename (`rename_code.py`) before you import anything.
The old book's NEW code must be in your Studio list (`studio/schema/structure.ts`, `review-app/lib/granth-catalog.json`, `pdf-import/catalog.json`) or it shows under "Unlisted books".
The `AH` entry stays: it now belongs to this book.

## 1. The master: Add book tab, ONE entry

| Field | Value |
|---|---|
| Paste a link | `https://archive.org/download/in.ernet.dli.2015.319909/2015.319909.Ashtang-Hridyam1504.pdf` |
| Book name | `Ashtanga Hridaya` (the form says: in your Studio list, code AH) |
| Language of the commentary | `No commentary` |

When "My imports" says "Done: chapters ready", read the "Sthanas found" line and check the chapters in the **PDF review** tab before you attach anything.
It reads about 150 pages per run and continues by itself every 6 hours (your daily Gemini quota decides how fast).

If the cut is wrong (a sthana missing, two joined, or a PDF that starts in a later sthana whose titles do not show it), tick
"Options for a big volume" in the form:
- **This PDF starts in** = the sthana of the first pages (the later sthanas then follow in order), or
- give the **sthana + first/last page** of one part and add the same PDF once per part (the form moves on to the next sthana by itself).

Switch the automatic cut off for every book with `PDF_AUTO_STHANA=off` in `pdf-import/settings.env`.

## 2. Attach the commentary books, in this order

Add book tab > "This PDF is a commentary on a book that is already in Sanity" > choose **Ashtanga Hridaya (AH)** > a name for the commentary > the link.
A commentary PDF is cut into sthanas the same way. Wait for "Ready to attach" (a dry run: nothing is written), read the numbers, open a few matches in Studio,
then press **Attach to Sanity**. "Check the matches again" runs the dry run again (use it after the master got more chapters).

| # | Book | Language | "This PDF starts in" | Why in this place |
|---|---|---|---|---|
| 1 | Hridayabodhika (already read: press "Check the matches again" once the master chapters exist) | Sanskrit | as the titles show | no new OCR; shows what the order matching does on real data |
| 2 | Hindi Book Astanga Hrdayam | Hindi | 1 | clean layout: verse, Hindi translation, "वक्तव्य" |
| 3 | Tattvabodha (Shivadasasena) | Sanskrit | 6 | Uttara sthana only; comments on ranges of verses |
| 4 | Chikitsasthana with Sarvangasundari and Sasilekha | Sanskrit | 4 | commentary is on the facing page: more flags |
| 5 | Gujarati translation, 1899 | Gujarati | 1 | 1049 pages, all sthanas |
| 6 | Sarvangasundari, Lal Chandra Vaidya | Hindi | 1 | the "bad printing" scan, last |

Verses whose numbers were not read are placed by their ORDER in the chapter. "My imports" shows how many; check a few of those first.
Turn it off with `PDF_MATCH_BY_ORDER=off` in `pdf-import/settings.env`.

## 3. The 1890 edition (verses only) is only for checking

Add it like the master (No commentary) but give it its own **Book code** `AH_1890`, so it never mixes with `AH`. (A book with its own code that is not in the
Studio list is saved as one flat set of chapters, not cut into sthanas.) Then Actions > **Merge books** > `compare` with master `AH` and other `AH_1890`:
it lists the verses where the two editions differ (OCR errors in the master).

## 4. Optional: the merge tool (plan CSV, per-verse approval, teekas[])

Import each book as its own staged book (a **Book code** such as `AH_HINDI`, never `AH`), list it in `pdf-import/merge-config.json`
(master `AH`), then Actions > **Merge books**: `plan` (changes nothing), `apply` (type yes), `undo`. Its entries have keys starting `mrg-<code>-`.

## Limits to know

- The automatic cut needs chapter titles that were read with their numbers. A sthana whose titles are unreadable can be glued to the one before it: that shows in the
  "Sthanas found" list. Then use the options above.
- Commentary printed for a range of verses (Tattvabodha) or on the facing page (the Chikitsa volume) is read in page order: expect more flags.
- Re-importing rejected chapters (the review site's "redo") is not done yet for a book that was cut into several sthanas.
- Check the rights of the modern Hindi, Gujarati and Motilal texts before showing them publicly.
