import assert from 'node:assert/strict'
import {groupAll, publishDraft, discardEmptyDraft, protectedReason} from './lib/pdfdrafts.js'

const row = (id, o = {}) => ({_id: id, title: 'Adhyaya', chapter: 1, samhitaCode: 'PARADSAMHITA', units: 10, flagged: 2, status: 'unreviewed', edited: 0, enriched: 0, ...o})
const rows = [
  row('drafts.chapter-PARADSAMHITA-02', {chapter: 2}), row('drafts.chapter-PARADSAMHITA-01', {chapter: 1}),
  row('drafts.chapter-PARADSAMHITA-10', {chapter: 10, units: 0, flagged: 0}),                       // empty leftover
  row('chapter-PARADSAMHITA-03', {chapter: 3, status: 'approved'}),                                  // published only
  row('drafts.chapter-PARADSAMHITA-04', {chapter: 4}), row('chapter-PARADSAMHITA-04', {chapter: 4, status: 'approved'}),   // blocked
  row('drafts.chapter-PARADSAMHITA-05', {chapter: 5}), row('chapter-PARADSAMHITA-05', {chapter: 5}),                         // replaceable
]
const g = groupAll(rows, [{code: 'PARADSAMHITA', titleEn: 'Parad Samhita', titleSa: 'पारदसंहिता'}])
assert.equal(g.length, 1); const ch = g[0].chapters
assert.deepEqual(ch.map((c) => c.chapter), [1, 2, 3, 4, 5, 10])
const by = Object.fromEntries(ch.map((c) => [c.chapter, c]))
assert.equal(by[1].state, 'draft'); assert.ok(by[1].canPublish)
assert.equal(by[3].state, 'published'); assert.ok(!by[3].canPublish)
assert.equal(by[4].state, 'both'); assert.ok(!by[4].canPublish); assert.match(by[4].blocked, /approved/)
assert.ok(by[5].canPublish)
assert.ok(by[10].empty && !by[10].canPublish)
assert.equal(g[0].drafts, 5); assert.equal(g[0].en, 'Parad Samhita')

// fake Sanity
const mkStore = (docs) => {
  const store = new Map(docs.map((d) => [d._id, d])); const writes = []
  const sq = async (q, p = {}) => {
    const d = store.get(p.id); if (!d) return null
    if (q.includes('"units": count')) return {_id: d._id, units: (d.verses || []).filter((v) => v.pdfMeta).length, has: !!d.pdfImport}
    if (q.includes('"has": defined')) return {_id: d._id, status: d.pdfImport?.reviewStatus, has: !!d.pdfImport,
      edited: (d.verses || []).filter((v) => v.pdfMeta?.editedBy).length, enriched: (d.verses || []).filter((v) => v.sandhiviccheda || v.anvaya).length}
    return d
  }
  const mutate = async (m) => { writes.push(m); for (const x of m) { if (x.createOrReplace) store.set(x.createOrReplace._id, x.createOrReplace); if (x.delete) store.delete(x.delete.id) } }
  return {store, sq, mutate, writes}
}
const chap = (id, o = {}) => ({_id: id, _type: 'chapter', _rev: 'r', _updatedAt: 'x', _createdAt: 'y', pdfImport: {reviewStatus: 'unreviewed'}, verses: [{_key: 'a', pdfMeta: {}}, {_key: 'b', pdfMeta: {}}], ...o})

let s = mkStore([chap('drafts.chapter-X-01')])
let r = await publishDraft({...s, id: 'chapter-X-01'})
assert.equal(r.status, 200); assert.equal(r.body.verses, 2)
assert.ok(s.store.has('chapter-X-01') && !s.store.has('drafts.chapter-X-01'))
assert.ok(!('_rev' in s.store.get('chapter-X-01')) && s.store.get('chapter-X-01')._id === 'chapter-X-01')
assert.equal(s.writes.length, 1); assert.equal(s.writes[0].length, 2)                 // one atomic transaction
r = await publishDraft({...s, id: 'drafts.chapter-X-01'}); assert.equal(r.status, 404)   // nothing left to publish

s = mkStore([chap('drafts.chapter-X-02'), chap('chapter-X-02', {pdfImport: {reviewStatus: 'approved'}})])
r = await publishDraft({...s, id: 'chapter-X-02'}); assert.equal(r.status, 409); assert.match(r.body.error, /approved/); assert.equal(s.writes.length, 0)
r = await publishDraft({...s, id: 'chapter-X-02', overwrite: true}); assert.equal(r.status, 200); assert.ok(r.body.replaced)

s = mkStore([chap('drafts.chapter-X-03'), chap('chapter-X-03', {verses: [{_key: 'a', pdfMeta: {editedBy: 'bob'}}]})])
r = await publishDraft({...s, id: 'chapter-X-03'}); assert.equal(r.status, 409); assert.match(r.body.error, /edited/)

s = mkStore([chap('drafts.chapter-X-04', {verses: []}), {_id: 'drafts.chapter-X-05', _type: 'chapter', verses: [{pdfMeta: {}}]}])
r = await publishDraft({...s, id: 'chapter-X-04'}); assert.equal(r.status, 409)       // empty
r = await publishDraft({...s, id: 'chapter-X-05'}); assert.equal(r.status, 400)       // not an importer draft
r = await publishDraft({...s, id: 'chapter-X/../9'}); assert.equal(r.status, 400)

s = mkStore([chap('drafts.chapter-X-06', {verses: []}), chap('drafts.chapter-X-07'), chap('chapter-X-06')])
r = await discardEmptyDraft({...s, id: 'chapter-X-06'}); assert.equal(r.status, 200); assert.ok(s.store.has('chapter-X-06') && !s.store.has('drafts.chapter-X-06'))
r = await discardEmptyDraft({...s, id: 'chapter-X-07'}); assert.equal(r.status, 409); assert.ok(s.store.has('drafts.chapter-X-07'))
console.log('pdfdrafts tests passed')
