// Your Studio's book classification (generated from structure.ts by tools/make_granth_catalog.mjs).
import CATALOG from './granth-catalog.json'

const BOOKS = new Map()
for (const g of CATALOG.groups) for (const b of g.books) BOOKS.set(b.code, {...b, group: g.title, rank: BOOKS.size})

export const bookInfo = (code) => BOOKS.get(code)
export const bookRank = (code) => BOOKS.get(code)?.rank ?? BOOKS.size          // unknown codes go last
export const catalogGroups = CATALOG.groups
export const sthanaLabel = (code, sthana) => {
  const s = BOOKS.get(code)?.sthanas?.[String(sthana)]
  return s ? `${s[0]} · ${s[1]}` : ''
}
// Adds readable book info to a chapter row.
export const withBook = (c) => {
  const i = BOOKS.get(c.samhitaCode)
  return {...c, book: i?.en || c.samhitaCode || '', bookSa: i?.sa || '', sthanaLabel: sthanaLabel(c.samhitaCode, c.sthana)}
}
