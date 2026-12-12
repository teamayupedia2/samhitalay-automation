# New Ashtanga Hridayam (AHS): one master book + several commentaries

**The idea.** One PDF gives the master verses (code `AHS`). Every other PDF is imported as its own *staged* book, reviewed on the
review site, and then `merge_books.py` adds its commentary under the matching master verse. The master's verses are never rewritten.
Your existing `AH` book is never touched: give every book below its own new code.

## 1. Import the master (verses only)

`Ashtang-Hridyam1504` has all six sthanas, and the chapter numbers start again in every sthana. So it is imported as six books
from page ranges of the same PDF. Open each sthana's first page in the archive.org viewer; the number in `Page (265/1037)` is the page.

```
AHS Master Sutrasthana  | https://archive.org/download/in.ernet.dli.2015.319909/2015.319909.Ashtang-Hridyam1504.pdf | AHS | lang=No commentary | sthana=1 | pages=FIRST-LAST
AHS Master Sharirasthana | ...same link... | AHS | lang=No commentary | sthana=2 | pages=FIRST-LAST
AHS Master Nidanasthana  | ...same link... | AHS | lang=No commentary | sthana=3 | pages=FIRST-LAST
AHS Master Chikitsasthana| ...same link... | AHS | lang=No commentary | sthana=4 | pages=FIRST-LAST
AHS Master Kalpasthana   | ...same link... | AHS | lang=No commentary | sthana=5 | pages=FIRST-LAST
AHS Master Uttarasthana  | ...same link... | AHS | lang=No commentary | sthana=6 | pages=FIRST-LAST
```
Replace FIRST-LAST with real numbers before you commit a line. A line without `pages=` would read the whole PDF for that sthana.
Test the first one with 5 pages: GitHub > Actions > PDF import > Run workflow (url, name, code, sthana, first_page, last_page,
language `No commentary`, max_pages 5). Check the verses on the review site before reading the rest.

## 2. Import the commentary books (each its own code)

| Code | Book | Language | Sthana |
|---|---|---|---|
| `AHS_HINDI` | Hindi Book Astanga Hrdayam: verse, Hindi translation, "वक्तव्य" | Hindi | check the last pages; if it goes past Sutrasthana, one line per sthana |
| `AHS_SARVANG` | Sarvangasundari, Lal Chandra Vaidya (bad scan) | Hindi | read the contents page for the ranges |
| `AHS_GUJ1899` | Gujarati translation, 1899 | Gujarati | all six: one line per sthana with ranges |
| `AHS_TATTVA` | Tattvabodha (Shivadasasena) | Sanskrit | 6 (the headers say Uttaratantra); whole PDF |
| `AHS_CHIKITSA` | Chikitsasthana with Sarvangasundari and Sasilekha | Sanskrit | 4; whole PDF |

```
AHS Tattvabodha | https://archive.org/download/astangahrdaya-tattvabodha/A%E1%B9%A3%E1%B9%AD%C4%81%E1%B9%85gah%E1%B9%9Bdaya%20Tattvabodha.pdf | AHS_TATTVA | lang=Sanskrit | sthana=6
AHS Chikitsa Sarvangasundari Sasilekha | https://archive.org/details/dli.ministry.22357 | AHS_CHIKITSA | lang=Sanskrit | sthana=4
AHS Hindi Book | https://archive.org/download/HindiBookAstangaHrdayam/Hindi%20Book-Astanga-hrdayam.pdf | AHS_HINDI | lang=Hindi | sthana=1
AHS Sarvangasundari Hindi | https://archive.org/download/YDfd_ashtang-hridaya-of-vagbhatta-with-sarvang-sundari-explanation-by-lal-chandra-vai/Ashtang%20Hridaya%20of%20Vagbhatta%20with%20Sarvang%20Sundari%20Explanation%20by%20Lal%20Chandra%20Vaidya%20%28bad%20printing%29%20-%20Motilal%20Banarasi%20Das.pdf | AHS_SARVANG | lang=Hindi | sthana=1 | pages=FIRST-LAST
AHS Gujarati 1899 Sutrasthana | https://archive.org/details/in.ernet.dli.2015.305911 | AHS_GUJ1899 | lang=Gujarati | sthana=1 | pages=FIRST-LAST
```
The last two lines need real page numbers. A book that covers more than one sthana gets one line per sthana (same code, different `sthana=` and `pages=`).

**The 1890 Jivanand Vidyasagar edition** (verses only) is not merged. Import it as `AHS_1890` (`lang=No commentary`, one line per sthana)
and run `compare`: it lists the verses where the 1890 and the 1923 text differ, which finds OCR errors in the master.

## 3. Review, then merge

1. Review each staged book on the review site (PDF review tab) and fix what is wrong. Approve nothing for the master that is not checked.
2. GitHub > Actions > **Merge books** > action `plan`. It changes nothing. Download the `merge-results` artifact and open `merge-plan.csv`
   in Excel. Statuses: `auto` and `order` are written by `apply`; `weak` and `unmatched` need you.
3. To accept a `weak` pair or to attach an `unmatched` verse by hand, make `pdf-import/merge-approvals.csv`
   (columns `id,decision,target`; `decision` = yes or no; `target` = the master verse number, for `unmatched` rows) and commit it.
4. Action `apply`, confirm `yes`. Every added entry has a key starting `mrg-<code>-`. The run also saves `merge-backup.json`.
5. Not happy? Action `undo`, confirm `yes`: removes only what `apply` added for the sources in `merge-config.json`.

## Limits to know

- Commentary printed for a *range* of verses (Tattvabodha) or on the facing page (the Chikitsa volume) is read in page order by the importer,
  so expect more flags there and more `weak` pairs.
- The matching needs the chapter numbers to be read right in both books. A chapter missing in the master gives a `no-chapter` row.
- Check the rights of the modern Hindi, Gujarati and Motilal texts before you show them publicly.
