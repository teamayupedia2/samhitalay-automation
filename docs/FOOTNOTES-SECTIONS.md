# Footnotes, source references and sections (for the public page)

The PDF import now reads three more things from every printed page and saves them on the chapter in Sanity.

| What | Where it is printed | Where it is saved |
|---|---|---|
| Footnote (टिप्पणी) | small number in the text (१ २), note at the bottom of the page | `verses[].footnotes[]` |
| Source reference | after the verse number: `(र० रा० प० २ र० सा० प० १)` | `verses[].sourceRefs[]` (array of text) |
| Small heading above a verse (रसमहिमा) | above the verse | `verses[].heading` on the FIRST verse of its section, and `sections[]` on the chapter |

## Footnotes: show the note where the number is

`mula` and `tika` are stored **clean**, without the number inside. Each footnote says where its number belongs:

```json
{"_key": "...", "target": "mula", "offset": 41, "anchor": "हतो हन्ति बद्धः", "mark": 1, "text": "दत्ते च खे गति बद्धः ।"}
```

* `target`: `mula` or `tika`: the text the number belongs to.
* `offset`: the number sits after this many characters of that stored text.
* `anchor`: the (up to 12) characters just before the number. When a reviewer edits the text, the review site finds the anchor again, so the number stays after the same words.
* `mark`: the number printed in the book (stored `1`, show `१`). `text`: the note.

Draw it with `placeMarks()` from `review-app/lib/footnotes.js` (copy the file to the public site; no imports needed):

```js
import {placeMarks, devNum} from './footnotes.js'
placeMarks(verse.mula, verse.footnotes, 'mula').map((p) =>
  typeof p === 'string' ? p : <sup title={p.text}>{devNum(p.mark)}</sup>)   // click / hover opens p.text
```

Also list the notes under the verse (`footnotes` and `sourceRefs`). Source references are plain text, shown as printed.

## Sections: group verses by the small heading

A heading starts a section that runs until the next heading. Verses before the first heading of a chapter form a first section with an empty `title`.

```groq
*[_id == $id][0]{
  title, sections[]{title, verseStart, verseEnd, shlokaIds},
  verses[]{shlokaId, citation, verseNumber, heading, mula, footnotes, sourceRefs, "tika": translations[0].text}
}
```

Show, for each section: the title, then the verses whose `shlokaId` is in its `shlokaIds`, in that order. (`heading` on a verse is the same title, kept so a single verse page can show it.)
`sections` and `heading` exist only when the book has such headings.

## Studio

`studio/schema/chapter.ts` has the three new fields (`footnotes`, `sourceRefs` on the verse, `sections` on the chapter). Deploy the Studio once. Without that the data is still saved; the Studio only warns about unknown fields.

## Pages read before this existed

Pages OCR'd earlier have no footnotes or references. The importer reads them again (after any new pages), 150 pages a day by default, and the next import run rebuilds the chapters. Pages you corrected by hand in **Map pages** are never read again: add `footnote` and `reference` blocks there yourself (write a footnote mark in a verse as `[[1]]` after its word). To switch re-reading off: `PDF_REREAD_NOTES=off` in `pdf-import/settings.env`.
