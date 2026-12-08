// Footnotes (टिप्पणी) of a verse. The Sanskrit / commentary text is stored CLEAN (no marks inside it); each footnote says where its
// mark belongs: verse.footnotes[] = {_key, target: 'mula' | 'tika', offset, anchor, mark, text}
//   offset  the mark sits after this many characters of the stored text (a JavaScript string index)
//   anchor  the (up to 12) characters just before the mark: finds the place again after somebody edited the text
//   mark    the number printed in the book (१, २ ...; stored as 1, 2 ...), text = the note
// The public page uses the same two functions (copy this file): placeMarks() to draw the marks, relocate() after an edit.

export const ANCHOR = 12
export const devNum = (n) => String(n).replace(/[0-9]/g, (d) => '०१२३४५६७८९'[d])

// text -> [string | note, string | note, ...] in reading order: draw each note object as a raised mark (title/popover = note.text)
export function placeMarks(text, notes, target) {
  const t = String(text || '')
  const mine = (notes || []).filter((n) => n.target === target).map((n, i) => ({n, i}))
    .sort((a, b) => (Number(a.n.offset) || 0) - (Number(b.n.offset) || 0) || a.i - b.i)
  const out = []
  let pos = 0
  for (const {n} of mine) {
    const off = Math.max(pos, Math.min(t.length, Number(n.offset) || 0))
    if (off > pos) out.push(t.slice(pos, off))
    out.push(n); pos = off
  }
  if (pos < t.length) out.push(t.slice(pos))
  return out
}

// After `target` was edited to newText: [{_key, offset, anchor}] so that every mark stays after the same words.
export function relocate(newText, notes, target) {
  const t = String(newText || '')
  return (notes || []).filter((n) => n.target === target).map((n) => {
    const a = n.anchor || '', old = Number(n.offset) || 0
    let off = Math.min(old, t.length)
    if (a && t.slice(Math.max(0, old - a.length), old) !== a) {
      let best = -1, i = t.indexOf(a)
      while (i !== -1) {
        if (best === -1 || Math.abs(i + a.length - old) < Math.abs(best + a.length - old)) best = i
        i = t.indexOf(a, i + 1)
      }
      if (best !== -1) off = best + a.length
    }
    return {_key: n._key, offset: off, anchor: t.slice(Math.max(0, off - ANCHOR), off)}
  })
}
