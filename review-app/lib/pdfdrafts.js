// "Drafts & published" screen of the PDF review tab: lists every chapter the PDF import made (Studio drafts included)
// and publishes drafts. Pure functions: the Sanity calls (sq = query, mutate = write) are passed in, so they can be tested.

export const ID_RE = /^[A-Za-z0-9_-]{1,100}$/
export const baseId = (id) => String(id || '').replace(/^drafts\./, '')

// Same query shape for drafts and published chapters.
export const ALL_Q = `*[_type == "chapter" && defined(pdfImport)] | order(samhitaCode asc, chapter asc){_id, title, chapterName, samhitaCode, chapter,
  "status": pdfImport.reviewStatus, "updated": _updatedAt,
  "units": count(verses[defined(pdfMeta)]),
  "noTika": count(verses[defined(pdfMeta) && "missing-tika" in pdfMeta.flags]),
  "flagged": count(verses[count(pdfMeta.flags[!(@ match "edited-by-*" || @ == "prose")]) > 0]),
  "edited": count(verses[defined(pdfMeta.editedBy)]),
  "enriched": count(verses[defined(sandhiviccheda) || defined(anvaya)])}`
export const GRANTHS_Q = '*[_type == "granth" && !(_id in path("drafts.**"))]{code, titleEn, titleSa}'
const PUB_Q = `*[_id == $id][0]{_id, "status": pdfImport.reviewStatus, "has": defined(pdfImport),
  "edited": count(verses[defined(pdfMeta.editedBy)]), "enriched": count(verses[defined(sandhiviccheda) || defined(anvaya)])}`

// Why a published chapter must not be replaced by a draft (the same rules as the importer's own push).
export function protectedReason(pub) {
  if (!pub) return ''
  if (pub.enriched > 0) return 'already enriched (sandhi/anvaya present)'
  if (pub.edited > 0) return 'a reviewer has edited it'
  if (pub.status !== 'unreviewed') return `review status: ${pub.status || 'not from a PDF import'}`
  return ''
}

// rows: ALL_Q result. One entry per chapter (draft and published copy of the same chapter are one entry), grouped by book.
export function groupAll(rows, granths = [], bookOf = () => ({})) {
  const names = new Map((granths || []).map((g) => [g.code, g]))
  const byId = new Map()
  for (const r of rows || []) {
    const id = baseId(r._id)
    const e = byId.get(id) || {id, published: null, draft: null}
    if (String(r._id).startsWith('drafts.')) e.draft = r; else e.published = r
    byId.set(id, e)
  }
  const books = new Map()
  for (const e of byId.values()) {
    const shown = e.draft || e.published
    const blocked = e.draft && e.published ? protectedReason(e.published) : ''
    const item = {
      id: e.id, viewId: shown._id, title: shown.title || '', chapterName: shown.chapterName || '', chapter: shown.chapter ?? null,
      state: e.draft ? (e.published ? 'both' : 'draft') : 'published',
      status: e.published?.status || '', noTika: shown.noTika || 0, units: shown.units || 0, flagged: shown.flagged || 0, updated: shown.updated || '',
      empty: !shown.units, blocked, canPublish: !!e.draft && !!shown.units && !blocked,
    }
    const code = shown.samhitaCode || ''
    if (!books.has(code)) {
      const g = names.get(code), b = bookOf(code) || {}
      books.set(code, {code, en: g?.titleEn || b.book || code, sa: g?.titleSa || b.bookSa || '', chapters: []})
    }
    books.get(code).chapters.push(item)
  }
  const out = [...books.values()]
  for (const b of out) {
    b.chapters.sort((x, y) => (Number(x.chapter) || 0) - (Number(y.chapter) || 0) || x.id.localeCompare(y.id))
    b.units = b.chapters.reduce((n, c) => n + c.units, 0)
    b.flagged = b.chapters.reduce((n, c) => n + c.flagged, 0)
    b.drafts = b.chapters.filter((c) => c.state !== 'published').length
  }
  return out.sort((a, b) => a.en.localeCompare(b.en))
}

const fail = (status, error) => ({status, body: {error}})

// Publishes `drafts.<id>` as `<id>` in one transaction (create or replace the published chapter, remove the draft).
export async function publishDraft({sq, mutate, id, overwrite = false}) {
  const base = baseId(id)
  if (!ID_RE.test(base)) return fail(400, 'Bad request')
  const draft = await sq('*[_id == $id][0]', {id: `drafts.${base}`})
  if (!draft) return fail(404, 'There is no draft of this chapter (already published?)')
  if (draft._type !== 'chapter' || !draft.pdfImport) return fail(400, 'This draft was not made by the PDF import, so it is not published from here. Publish it in Studio.')
  const verses = (draft.verses || []).filter((v) => v.pdfMeta).length
  if (!verses) return fail(409, 'This draft has no verses; nothing to publish.')
  const pub = await sq(PUB_Q, {id: base})
  const why = pub ? (pub.has ? protectedReason(pub) : 'not from a PDF import') : ''
  if (why && !overwrite) return fail(409, `A published version already exists and was kept: ${why}.`)
  const doc = {...draft, _id: base}
  for (const k of ['_rev', '_updatedAt', '_createdAt']) delete doc[k]
  await mutate([{createOrReplace: doc}, {delete: {id: `drafts.${base}`}}])
  return {status: 200, body: {ok: true, id: base, verses, replaced: !!pub}}
}

// Removes a draft that has no verses (table-of-contents leftovers). Never touches a published chapter.
export async function discardEmptyDraft({sq, mutate, id}) {
  const base = baseId(id)
  if (!ID_RE.test(base)) return fail(400, 'Bad request')
  const d = await sq('*[_id == $id][0]{_id, "units": count(verses[defined(pdfMeta)]), "has": defined(pdfImport)}', {id: `drafts.${base}`})
  if (!d) return fail(404, 'There is no draft of this chapter')
  if (!d.has) return fail(400, 'This draft was not made by the PDF import')
  if (d.units) return fail(409, 'This draft has verses, so it is not discarded here')
  await mutate([{delete: {id: `drafts.${base}`}}])
  return {status: 200, body: {ok: true, id: base}}
}
