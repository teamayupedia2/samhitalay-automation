// Same API as the old Express server.js, as a Cloudflare Pages Function.
// Variables (Pages > Settings > Variables and secrets): SANITY_PROJECT_ID, SANITY_TOKEN, REVIEW_USERS (optional SESSION_SECRET)
// Optional: SANITY_DATASET (default production), SAMPLE_SIZE (default 5)

import {json, handleAuth} from '../../lib/session.js'
import {scoresOf} from '../../lib/similarity.js'
import {bookRank, catalogGroups, bookInfo, withBook} from '../../lib/catalog.js'
import {isMachineMeta, isDraftMeta, isMachineTranslation, wasEdited} from '../../lib/markers.js'
import {onRequest as pdfApi} from './pdf/[[path]].js'
import {onRequest as importApi} from './import/[[path]].js'
import {onRequest as booksApi} from './books/[[path]].js'
import {onRequest as koshaApi} from './kosha/[[path]].js'
import {onRequest as glossApi} from './gloss/[[path]].js'
import {onRequest as linksApi} from './links/[[path]].js'

const LIST = `*[_type == "chapter" && aiBatch.reviewStatus == "unreviewed" && !(_id in path("drafts.**"))]
  | order(aiBatch.generatedAt asc){_id, title, samhitaCode, sthana, chapter, "units": aiBatch.units, "flagged": aiBatch.flagged}`
const HISTORY = `*[_type == "chapter" && aiBatch.reviewStatus in ["approved", "rejected"] && !(_id in path("drafts.**"))]
  | order(aiBatch.reviewedAt desc)[0...100]{_id, title, samhitaCode, "status": aiBatch.reviewStatus,
  "by": aiBatch.reviewedBy, "at": aiBatch.reviewedAt, "units": aiBatch.units}`
const KEY_RE = /^[A-Za-z0-9_-]{1,64}$/
const FIELDS = '_key, citation, verseNumber, mula, sandhiviccheda, anvaya, translations, analysisMeta, anvayaMeta'
const BOOKS_Q = `*[_type == "chapter" && defined(aiBatch.reviewStatus) && !(_id in path("drafts.**"))]
  | order(samhitaCode asc, sthana asc, chapter asc){_id, title, samhitaCode, sthana, chapter,
  "status": aiBatch.reviewStatus, "units": aiBatch.units, "flagged": aiBatch.flagged, "by": aiBatch.reviewedBy, "at": aiBatch.reviewedAt}`
const CH = `*[_id == $id][0]{_id, _rev, title, samhitaCode, "batch": aiBatch{reviewStatus, reviewedBy, reviewedAt}, "hasDraft": count(*[_id == "drafts." + ^._id]) > 0,
  "units": coalesce(verses[coalesce(isGrouped, false) == false]{"kind": "verses", ${FIELDS}}, [])
         + coalesce(groups[]{"kind": "groups", ${FIELDS}}, [])}`

const isAi = isDraftMeta
const aiUnits = (d) => d.units.filter((u) => isAi(u.analysisMeta) || isAi(u.anvayaMeta))
const flagsOf = (u) => [...new Set([...(u.analysisMeta?.qualityFlags || []), ...(u.anvayaMeta?.qualityFlags || [])])]
const statusOf = (u) => {
  const ai = [u.analysisMeta, u.anvayaMeta].filter(isMachineMeta)
  return !ai.length ? 'human' : ai.some((m) => m.reviewStatus === 'unreviewed') ? 'unreviewed' : 'approved'
}
const decorate = (u) => ({...u, flags: flagsOf(u), status: statusOf(u), ...scoresOf(u)})

// ---- Translations review: drafts written by job/translate_daily.py (teeka translations, extra languages for verses)
const PEND = 'count(translations[auto == true && reviewStatus == "unreviewed"]) > 0'
const TRP = 'translations[auto == true && reviewStatus == "unreviewed"]{_key, language, text, editedBy}'
const TR_FILTER = `(${PEND} || count(teekas[${PEND}]) > 0)`
const trUnit = (kind) => `{"kind": "${kind}", _key, citation, mula, "tr": ${TRP}, "teekas": teekas[${PEND}]{_key, name, author, text, "tr": ${TRP}}}`
const TR_LIST = `*[_type == "chapter" && !(_id in path("drafts.**")) && (count(verses[${TR_FILTER}]) > 0 || count(groups[${TR_FILTER}]) > 0)]
  | order(samhitaCode asc, sthana asc, chapter asc){_id, title, samhitaCode, sthana, chapter}`
const TR_CH = `*[_id == $id][0]{_id, _rev, title, samhitaCode, "hasDraft": count(*[_id == "drafts." + ^._id]) > 0,
  "units": coalesce(verses[${TR_FILTER}]${trUnit('verses')}, []) + coalesce(groups[${TR_FILTER}]${trUnit('groups')}, [])}`
const clip = (t, n = 1500) => (String(t || '').length > n ? String(t).slice(0, n) + '…' : String(t || ''))
const trItems = (d) => {
  const out = []
  for (const u of d.units || []) {
    const base = {kind: u.kind, unitKey: u._key, citation: u.citation || ''}
    for (const t of u.tr || []) out.push({...base, teekaKey: '', trKey: t._key, label: 'Verse', language: t.language, text: t.text || '', editedBy: t.editedBy || '', src: clip(u.mula)})
    for (const k of u.teekas || []) {
      for (const t of k.tr || []) out.push({...base, teekaKey: k._key, trKey: t._key, label: `Teeka · ${k.name || 'teeka'}${k.author ? ` (${k.author})` : ''}`,
        language: t.language, text: t.text || '', editedBy: t.editedBy || '', src: clip(k.text)})
    }
  }
  return out
}
const trPath = (i) => `${i.kind}[_key=="${i.unitKey}"]${i.teekaKey ? `.teekas[_key=="${i.teekaKey}"]` : ''}.translations[_key=="${i.trKey}"]`

function pick(units, n) { // flagged units first, then random
  const flagged = units.filter((u) => flagsOf(u).length)
  const rest = units.filter((u) => !flagsOf(u).length)
  for (let i = rest.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [rest[i], rest[j]] = [rest[j], rest[i]] }
  return [...flagged, ...rest].slice(0, n)
}

// /api/pdf/* belongs to the PDF review handler. Cloudflare should route it there by itself (more specific file),
// but this guard makes it work whatever the router does with two catch-all files.
export async function onRequest(ctx) {
  const pth = new URL(ctx.request.url).pathname
  if (pth.startsWith('/api/pdf/')) return pdfApi(ctx)
  if (pth === '/api/books' || pth.startsWith('/api/books/')) return booksApi(ctx)
  if (pth === '/api/kosha' || pth.startsWith('/api/kosha/')) return koshaApi(ctx)
  if (pth === '/api/links' || pth.startsWith('/api/links/')) return linksApi(ctx)
  if (pth === '/api/gloss' || pth.startsWith('/api/gloss/')) return glossApi(ctx)
  if (pth === '/api/import' || pth.startsWith('/api/import/')) return importApi(ctx)
  return mainApi(ctx)
}

async function mainApi({request, env, data}) {
  const P = env.SANITY_PROJECT_ID, T = env.SANITY_TOKEN, D = env.SANITY_DATASET || 'production'
  const base = `https://${P}.api.sanity.io/v2024-01-01`
  const sq = async (query, params = {}) => {
    const qs = new URLSearchParams({query})
    for (const [k, v] of Object.entries(params)) qs.set(`$${k}`, JSON.stringify(v))
    const r = await fetch(`${base}/data/query/${D}?${qs}`, {headers: {Authorization: `Bearer ${T}`}})
    if (!r.ok) throw new Error(`Sanity ${r.status}: ${await r.text()}`)
    return (await r.json()).result
  }
  const mutate = async (mutations) => {
    const r = await fetch(`${base}/data/mutate/${D}`, {
      method: 'POST', headers: {Authorization: `Bearer ${T}`, 'Content-Type': 'application/json'}, body: JSON.stringify({mutations}),
    })
    if (!r.ok) throw new Error(`Sanity ${r.status}: ${await r.text()}`)
  }

  const decide = async (id, action) => {
    const d = await sq(CH, {id})
    if (!d) return json({error: 'Chapter not found'}, 404)
    if (d.hasDraft) return json({error: 'This chapter has an open Studio draft. Publish or discard it first.'}, 409)
    const now = new Date().toISOString()
    const set = {}, unset = []
    for (const u of aiUnits(d)) {
      const b = `${u.kind}[_key=="${u._key}"]`
      for (const m of ['analysisMeta', 'anvayaMeta']) {
        if (!isAi(u[m])) continue
        if (action === 'approve') {
          const edited = wasEdited(u[m].qualityFlags)
          set[`${b}.${m}.source`] = edited ? 'auto-edited' : 'auto-approved'      // neutral wording, no model or AI names
          set[`${b}.${m}.reviewStatus`] = edited ? 'edited' : 'approved'
          set[`${b}.${m}.reviewedBy`] = data.reviewer
          set[`${b}.${m}.reviewedAt`] = now
          set[`${b}.${m}.qualityFlags`] = [...new Set([...(u[m].qualityFlags || []), 'sample-approved'])]
          if (u[m].modelVersion !== undefined) unset.push(`${b}.${m}.modelVersion`)
        } else {
          unset.push(`${b}.${m}`, `${b}.${m === 'analysisMeta' ? 'sandhiviccheda' : 'anvaya'}`)
        }
      }
      if (action === 'reject') {
        const all = u.translations || []
        const keep = all.filter((t) => !isMachineTranslation(t))
        if (keep.length !== all.length) set[`${b}.translations`] = keep
      }
    }
    Object.assign(set, {'aiBatch.reviewStatus': action === 'approve' ? 'approved' : 'rejected', 'aiBatch.reviewedBy': data.reviewer, 'aiBatch.reviewedAt': now})
    await mutate([
      {patch: {id: d._id, ifRevisionID: d._rev, setIfMissing: {aiBatch: {}}}},
      {patch: {id: d._id, set, ...(unset.length ? {unset} : {})}},
    ])
    return json({ok: true})
  }

  const edit = async (id, kind, key, body) => {
    if (!['verses', 'groups'].includes(kind) || !KEY_RE.test(key)) return json({error: 'Bad request'}, 400)
    const d = await sq(CH, {id})
    if (!d) return json({error: 'Chapter not found'}, 404)
    if (d.hasDraft) return json({error: 'This chapter has an open Studio draft. Publish or discard it first.'}, 409)
    const u = d.units.find((x) => x.kind === kind && x._key === key)
    if (!u) return json({error: 'Verse not found'}, 404)
    const b = `${kind}[_key=="${key}"]`
    const clean = (v) => String(v ?? '').replace(/\r\n/g, '\n').trim()
    const set = {}, touched = new Set(), out = {}
    for (const [field, meta] of [['sandhiviccheda', 'analysisMeta'], ['anvaya', 'anvayaMeta']]) {
      if (body[field] === undefined) continue
      const v = clean(body[field])
      if (!v || v.length > 5000) return json({error: `${field}: must be 1-5000 characters`}, 400)
      if (v !== (u[field] || '').trim()) { set[`${b}.${field}`] = v; touched.add(meta) }
      out[field] = v
    }
    const trs = u.translations || []
    for (const [tk, raw] of Object.entries(body.translations || {})) {
      const t = KEY_RE.test(tk) && trs.find((x) => x._key === tk)
      if (!t || !isMachineTranslation(t)) return json({error: 'Only machine-written translations can be edited'}, 400)
      const v = clean(raw)
      if (!v || v.length > 5000) return json({error: 'Translation must be 1-5000 characters'}, 400)
      if (v !== (t.text || '').trim()) { set[`${b}.translations[_key=="${tk}"].text`] = v; touched.add(u.analysisMeta ? 'analysisMeta' : 'anvayaMeta') }
      out[tk] = v
    }
    if (!Object.keys(set).length) return json({ok: true, changed: 0})
    // who edited: recorded as a quality flag on the AI metadata (visible in Studio and in this app)
    const flags = {}
    for (const meta of touched) {
      if (!u[meta]) continue
      flags[meta] = [...new Set([...(u[meta].qualityFlags || []), `edited-by-${data.reviewer}`])]
      set[`${b}.${meta}.qualityFlags`] = flags[meta]
    }
    await mutate([{patch: {id: d._id, ifRevisionID: d._rev, set}}])
    const all = [...new Set([...(flags.analysisMeta || u.analysisMeta?.qualityFlags || []), ...(flags.anvayaMeta || u.anvayaMeta?.qualityFlags || [])])]
    return json({ok: true, changed: Object.keys(set).length, flags: all, values: out,
      ...scoresOf({mula: u.mula, sandhiviccheda: out.sandhiviccheda ?? u.sandhiviccheda, anvaya: out.anvaya ?? u.anvaya})})
  }

  try {
    const path = new URL(request.url).pathname.replace(/\/+$/, '')
    if (path.startsWith('/api/auth/')) return await handleAuth(request, env, path)
    if (!P || !T) throw new Error('Set SANITY_PROJECT_ID and SANITY_TOKEN in Cloudflare Pages settings')
    let m
    if (request.method === 'GET' && path === '/api/me') return json({user: data.reviewer})
    if (request.method === 'GET' && path === '/api/chapters') return json((await sq(LIST)).map(withBook).sort((a, b) => bookRank(a.samhitaCode) - bookRank(b.samhitaCode)))   // stable: keeps oldest-first inside a book
    if (request.method === 'GET' && path === '/api/books') {
      const byCode = new Map()
      for (const c of (await sq(BOOKS_Q)).map(withBook)) {
        if (!byCode.has(c.samhitaCode)) byCode.set(c.samhitaCode, [])
        byCode.get(c.samhitaCode).push(c)
      }
      const pack = (code, chapters) => ({code, en: withBook({samhitaCode: code}).book, sa: withBook({samhitaCode: code}).bookSa, chapters,
        units: chapters.reduce((n, c) => n + (c.units || 0), 0), flagged: chapters.reduce((n, c) => n + (c.flagged || 0), 0),
        unreviewed: chapters.filter((c) => c.status === 'unreviewed').length})
      const groups = catalogGroups.map((g) => ({title: g.title, books: g.books.filter((b) => byCode.has(b.code)).map((b) => pack(b.code, byCode.get(b.code)))}))
      const unlisted = [...byCode.keys()].filter((c) => !bookInfo(c)).sort().map((c) => pack(c, byCode.get(c)))
      if (unlisted.length) groups.push({title: 'Not in structure.ts', books: unlisted})
      return json(groups.filter((g) => g.books.length))
    }
    if (request.method === 'GET' && (m = path.match(/^\/api\/chapters\/([^/]+)\/units$/))) {
      const d = await sq(CH, {id: decodeURIComponent(m[1])})
      if (!d) return json({error: 'Chapter not found'}, 404)
      return json({_id: d._id, title: d.title, book: withBook(d).book, bookSa: withBook(d).bookSa, status: d.batch?.reviewStatus || '',
        by: d.batch?.reviewedBy || '', at: d.batch?.reviewedAt || '', units: d.units.map(decorate)})
    }
    if (request.method === 'GET' && path === '/api/history') return json((await sq(HISTORY)).map(withBook))
    if (request.method === 'POST' && (m = path.match(/^\/api\/chapters\/([^/]+)\/units\/(verses|groups)\/([^/]+)\/edit$/)))
      return await edit(decodeURIComponent(m[1]), m[2], m[3], await request.json().catch(() => ({})))
    if (request.method === 'GET' && (m = path.match(/^\/api\/chapters\/([^/]+)\/sample$/))) {
      const d = await sq(CH, {id: decodeURIComponent(m[1])})
      if (!d) return json({error: 'Chapter not found'}, 404)
      const units = aiUnits(d)
      return json({title: d.title, book: withBook(d).book, bookSa: withBook(d).bookSa, total: units.length, sample: pick(units, Number(env.SAMPLE_SIZE || 5)).map(decorate)})
    }
    if (request.method === 'POST' && (m = path.match(/^\/api\/chapters\/([^/]+)\/(approve|reject)$/)))
      return await decide(decodeURIComponent(m[1]), m[2])
    if (request.method === 'GET' && path === '/api/tr/chapters') return json((await sq(TR_LIST)).map(withBook).sort((a, b) => bookRank(a.samhitaCode) - bookRank(b.samhitaCode)))
    if (request.method === 'GET' && (m = path.match(/^\/api\/tr\/chapters\/([^/]+)$/))) {
      const d = await sq(TR_CH, {id: decodeURIComponent(m[1])})
      if (!d) return json({error: 'Chapter not found'}, 404)
      return json({_id: d._id, title: d.title, book: withBook(d).book, bookSa: withBook(d).bookSa, items: trItems(d)})
    }
    if (request.method === 'POST' && (m = path.match(/^\/api\/tr\/chapters\/([^/]+)\/(edit|approve|reject)$/))) {
      const d = await sq(TR_CH, {id: decodeURIComponent(m[1])})
      if (!d) return json({error: 'Chapter not found'}, 404)
      if (d.hasDraft) return json({error: 'This chapter has an open Studio draft. Publish or discard it first.'}, 409)
      const items = trItems(d), now = new Date().toISOString()
      if (m[2] === 'edit') {
        const b = await request.json().catch(() => ({}))
        const keys = [b.unitKey, b.trKey, ...(b.teekaKey ? [b.teekaKey] : [])]
        if (!['verses', 'groups'].includes(b.kind) || !keys.every((k) => KEY_RE.test(String(k)))) return json({error: 'Bad request'}, 400)
        const it = items.find((x) => x.kind === b.kind && x.unitKey === b.unitKey && x.teekaKey === (b.teekaKey || '') && x.trKey === b.trKey)
        if (!it) return json({error: 'This translation is no longer waiting for review'}, 404)
        const text = String(b.text ?? '').replace(/\r\n/g, '\n').trim()
        if (!text || text.length > 30000) return json({error: 'Translation must be 1-30000 characters'}, 400)
        if (text !== it.text.trim()) await mutate([{patch: {id: d._id, ifRevisionID: d._rev, set: {[`${trPath(it)}.text`]: text, [`${trPath(it)}.editedBy`]: data.reviewer}}}])
        return json({ok: true, text})
      }
      if (!items.length) return json({ok: true, changed: 0})
      if (m[2] === 'approve') {
        const set = {}
        for (const i of items) {
          set[`${trPath(i)}.reviewStatus`] = i.editedBy ? 'edited' : 'approved'
          set[`${trPath(i)}.reviewedBy`] = data.reviewer
          set[`${trPath(i)}.reviewedAt`] = now
        }
        await mutate([{patch: {id: d._id, ifRevisionID: d._rev, set}}])
      } else {
        await mutate([{patch: {id: d._id, ifRevisionID: d._rev, unset: items.map(trPath)}}])
      }
      return json({ok: true, changed: items.length})
    }
    return json({error: 'Not found'}, 404)
  } catch (e) {
    return json({error: e.message}, 500)
  }
}
