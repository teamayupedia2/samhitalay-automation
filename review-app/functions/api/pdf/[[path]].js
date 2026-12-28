// PDF review API (Cloudflare Pages Function). Lives next to the existing api/[[path]].js and is more specific, so
// /api/pdf/* lands here. Sign-in is enforced by functions/_middleware.js (data.reviewer = signed-in name).
// Uses the variables the app already has: SANITY_PROJECT_ID, SANITY_TOKEN (+ optional SANITY_DATASET, PDF_SAMPLE_SIZE).
// Optional, all silent when not set:
//   GITHUB_DISPATCH_TOKEN + GITHUB_REPO (owner/name) [+ GITHUB_WORKFLOW=daily.yml, GITHUB_REF=main]
//       -> approving a chapter starts the daily job right away
//   TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID, or N8N_WEBHOOK_URL (+ N8N_WEBHOOK_HEADER / N8N_WEBHOOK_SECRET) -> a message
import {json} from '../../../lib/session.js'
import {bookInfo, withBook} from '../../../lib/catalog.js'
import {ALL_Q, GRANTHS_Q, groupAll, publishDraft, discardEmptyDraft} from '../../../lib/pdfdrafts.js'
import {relocate} from '../../../lib/footnotes.js'

const KEY_RE = /^[A-Za-z0-9_-]{1,64}$/
const CODE_RE = /^[A-Z0-9_]{1,60}$/
const IMG_RE = /^image-([a-f0-9]{20,64})-(\d+x\d+)-([a-z0-9]+)$/

// Book name, source link and commentary language are the same for the whole granth: they come from the `granth-<CODE>` document
// (structure.ts), not from the chapter. `withGranth` adds them back under the old names so the review screens stay unchanged.
const GRANTH = `*[_type == "granth" && code == ^.samhitaCode && !(_id in path("drafts.**"))][0]{titleEn, titleSa, commentaryLanguage, "sourceUrl": source.url}`
const withGranth = (d) => {
  const g = d.granth || {}, b = bookInfo(d.samhitaCode) || {}
  return {...d, samhita: g.titleEn || b.en || d.samhitaCode || '', samhitaSanskrit: g.titleSa || b.sa || '',
    sourceUrl: g.sourceUrl || '', language: g.commentaryLanguage || ''}
}

const LIST = `*[_type == "chapter" && pdfImport.reviewStatus == "unreviewed" && !(_id in path("drafts.**"))]
  | order(samhitaCode asc, chapter asc){_id, title, chapterName, samhitaCode, chapter, "granth": ${GRANTH},
  "units": count(verses[defined(pdfMeta)]), "flagged": count(verses[count(pdfMeta.flags[!(@ match "edited-by-*" || @ == "prose")]) > 0])}`
const CH = `*[_id == $id][0]{_id, _rev, title, chapterName, samhitaCode, "granth": ${GRANTH},
  "imp": pdfImport{reviewStatus, reviewedBy, reviewedAt, "pages": pages[]{page, "ref": image.asset._ref}},
  "hasDraft": count(*[_id == "drafts." + ^._id]) > 0,
  "sections": sections[]{title, verseStart, verseEnd},
  "units": coalesce(verses[coalesce(isGrouped, false) == false && defined(pdfMeta)]{_key, citation, verseNumber, mula, heading,
    "notes": footnotes[]{_key, target, offset, anchor, mark, text}, "refs": sourceRefs,
    "meta": pdfMeta{page, pages, tikaKey, flags, reviewStatus, editedBy, boxes, ocrMula, ocrTika, heading, commentaryCovers, commentaryOn},
    "teeka": teekas[0]{name, text},
    "tika": translations[_key == ^.pdfMeta.tikaKey][0]{_key, text, language}}, [])}`
const HISTORY = `*[_type == "chapter" && defined(pdfImport.reviewedAt) && !(_id in path("drafts.**"))] | order(pdfImport.reviewedAt desc)[0...150]{
  _id, title, samhitaCode, "granth": ${GRANTH}, "status": pdfImport.reviewStatus, "by": pdfImport.reviewedBy, "at": pdfImport.reviewedAt,
  "verses": count(verses[defined(pdfMeta)]), "edited": count(verses[defined(pdfMeta.editedBy)]), "redo": pdfImport.redo}`
const INFO_FIELDS = `_id, _rev, "samhitaCode": code, titleSa, titleEn, group, subtitle, authors, commentators, commentaryName, translators, editors, period,
  publisher, printer, publicationPlace, publicationYear, publicationYearLabel, edition, languages, subject, summary, notes, stats, source,
  reviewStatus, reviewedBy, reviewedAt, editedBy, "coverRef": cover.asset._ref, "contents": contents[]{number, title}, "structure": structure[]{number, title, verses}`
// field -> kind (str | list | year) and maximum length
const INFO_EDIT = {titleSa: ['str', 200], titleEn: ['str', 200], subtitle: ['str', 300], authors: ['list'], commentators: ['list'], commentaryName: ['str', 300],
  translators: ['list'], editors: ['list'], period: ['str', 300], publisher: ['str', 300], printer: ['str', 300], publicationPlace: ['str', 200],
  publicationYear: ['year'], publicationYearLabel: ['str', 200], edition: ['str', 200], languages: ['list'], subject: ['str', 500], summary: ['str', 4000]}

const clean = (v) => String(v ?? '').replace(/\r\n/g, '\n').trim()

async function handoff(env, text, runDaily) {
  const out = {}
  if (runDaily && env.GITHUB_DISPATCH_TOKEN && env.GITHUB_REPO) {
    try {
      const r = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/${env.GITHUB_WORKFLOW || 'daily.yml'}/dispatches`, {
        method: 'POST', body: JSON.stringify({ref: env.GITHUB_REF || 'main'}),
        headers: {Authorization: `Bearer ${env.GITHUB_DISPATCH_TOKEN}`, Accept: 'application/vnd.github+json', 'User-Agent': 'samhita-review', 'X-GitHub-Api-Version': '2022-11-28'},
      })
      out.daily = r.status === 204 ? 'started' : `not started (GitHub ${r.status})`
    } catch (e) { out.daily = 'not started' }
  }
  try {
    if (env.TELEGRAM_BOT_TOKEN && env.TELEGRAM_CHAT_ID) {
      await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({chat_id: env.TELEGRAM_CHAT_ID, text})})
      out.message = 'sent'
    }
    if (env.N8N_WEBHOOK_URL) {
      await fetch(env.N8N_WEBHOOK_URL, {method: 'POST', headers: {'Content-Type': 'application/json', [env.N8N_WEBHOOK_HEADER || 'X-Secret']: env.N8N_WEBHOOK_SECRET || ''}, body: JSON.stringify({text, message: text, source: 'samhita-review'})})
      out.message = 'sent'
    }
  } catch (e) { /* a failed message never blocks the review */ }
  return out
}

export async function onRequest({request, env, data}) {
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
  const openChapter = async (id) => {
    const d0 = await sq(CH, {id})
    if (!d0) return [null, json({error: 'Chapter not found'}, 404)]
    const d = withGranth(d0)
    if (d.hasDraft) return [null, json({error: 'This chapter has an open Studio draft. Publish or discard it first.'}, 409)]
    return [d, null]
  }

  try {
    const path = new URL(request.url).pathname.replace(/\/+$/, '')
    if (!P || !T) throw new Error('Set SANITY_PROJECT_ID and SANITY_TOKEN in Cloudflare Pages settings')
    let m

    if (request.method === 'GET' && path === '/api/pdf/chapters') return json((await sq(LIST)).map(withGranth))

    if (request.method === 'GET' && path === '/api/pdf/history') {
      const rows = (await sq(HISTORY)).map(withGranth)
      const people = {}
      for (const r of rows) { const p = (people[r.by || '?'] ||= {name: r.by || '?', approved: 0, rejected: 0, edited: 0}); if (r.status === 'approved') p.approved++; else p.rejected++; p.edited += r.edited || 0 }
      return json({rows, people: Object.values(people).sort((a, b) => b.approved - a.approved)})
    }

    // page picture, proxied so the Sanity token never reaches the browser and private datasets work
    if (request.method === 'GET' && (m = path.match(/^\/api\/pdf\/img\/([^/]+)$/))) {
      const mm = IMG_RE.exec(decodeURIComponent(m[1]))
      if (!mm) return json({error: 'Bad image id'}, 400)
      const r = await fetch(`https://cdn.sanity.io/images/${P}/${D}/${mm[1]}-${mm[2]}.${mm[3]}`, {headers: {Authorization: `Bearer ${T}`}})
      if (!r.ok) return json({error: 'Image not found'}, 404)
      return new Response(r.body, {headers: {'Content-Type': r.headers.get('Content-Type') || 'image/jpeg', 'Cache-Control': 'private, max-age=86400'}})
    }

    if (request.method === 'GET' && (m = path.match(/^\/api\/pdf\/chapters\/([^/]+)$/))) {
      const d0 = await sq(CH, {id: decodeURIComponent(m[1])})
      if (!d0) return json({error: 'Chapter not found'}, 404)
      const d = withGranth(d0)
      const pages = Object.fromEntries((d.imp?.pages || []).map((p) => [p.page, `/api/pdf/img/${encodeURIComponent(p.ref)}`]))
      return json({_id: d._id, title: d.title, chapterName: d.chapterName || '', book: d.samhita || '', bookSa: d.samhitaSanskrit || '',
        status: d.imp?.reviewStatus || '', sourceUrl: d.sourceUrl || '', sample: Number(env.PDF_SAMPLE_SIZE || 8), pages,
        sections: (d.sections || []).map((x) => ({title: x.title || '', verseStart: x.verseStart ?? null, verseEnd: x.verseEnd ?? null})),
        units: d.units.map((u) => ({_key: u._key, citation: u.citation || '', verseNumber: u.verseNumber ?? null, heading: u.heading || u.meta?.heading || '',
          teeka: u.teeka?.text || '', teekaName: u.teeka?.name || '', covers: u.meta?.commentaryCovers || '', commentaryOn: u.meta?.commentaryOn ?? null,
          notes: u.notes || [], refs: u.refs || [], mula: u.mula || '', tika: u.tika?.text || '', hasTika: !!u.tika,
          language: u.tika?.language || d.language || '', page: u.meta?.page ?? null, pages: u.meta?.pages || [],
          flags: u.meta?.flags || [], editedBy: u.meta?.editedBy || '', status: u.meta?.reviewStatus || '',
          boxes: u.meta?.boxes || [], ocrMula: u.meta?.ocrMula ?? u.mula ?? '', ocrTika: u.meta?.ocrTika ?? u.tika?.text ?? ''}))})
    }

    if (request.method === 'POST' && (m = path.match(/^\/api\/pdf\/chapters\/([^/]+)\/units\/([^/]+)\/edit$/))) {
      const key = m[2]
      if (!KEY_RE.test(key)) return json({error: 'Bad request'}, 400)
      const [d, err] = await openChapter(decodeURIComponent(m[1]))
      if (err) return err
      const u = d.units.find((x) => x._key === key)
      if (!u) return json({error: 'Verse not found'}, 404)
      const body = await request.json().catch(() => ({}))
      const b = `verses[_key=="${key}"]`
      const set = {}, out = {}
      if (body.mula !== undefined) {
        const v = clean(body.mula)
        if (!v || v.length > 5000) return json({error: 'Sanskrit: 1-5000 characters'}, 400)
        if (v !== (u.mula || '').trim()) set[`${b}.mula`] = v
        out.mula = v
      }
      let newTr = null
      if (body.tika !== undefined) {
        const v = clean(body.tika)
        if (v.length > 30000) return json({error: 'Commentary: at most 30000 characters'}, 400)
        out.tika = v
        if (u.tika) { if (v !== (u.tika.text || '').trim()) set[`${b}.translations[_key=="${u.tika._key}"].text`] = v }
        else if (v) {
          const k = crypto.randomUUID().replace(/-/g, '').slice(0, 12)
          newTr = {_key: k, _type: 'translation', language: d.imp?.language || 'Hindi', author: 'Original commentary', text: v}
          set[`${b}.pdfMeta.tikaKey`] = k
        }
      }
      if (!Object.keys(set).length) return json({ok: true, changed: 0, ...out})
      for (const [field, edited] of [['mula', set[`${b}.mula`] !== undefined ? out.mula : null], ['tika', set[`${b}.translations[_key=="${u.tika?._key}"].text`] !== undefined ? out.tika : null]]) {
        if (edited === null) continue                    // footnote marks stay after the same words (found again by their anchor)
        for (const r of relocate(edited, u.notes, field)) {
          if (!KEY_RE.test(String(r._key))) continue
          set[`${b}.footnotes[_key=="${r._key}"].offset`] = r.offset
          set[`${b}.footnotes[_key=="${r._key}"].anchor`] = r.anchor
        }
      }
      const flags = [...new Set([...(u.meta?.flags || []), `edited-by-${data.reviewer}`])]
      set[`${b}.pdfMeta.flags`] = flags
      set[`${b}.pdfMeta.editedBy`] = data.reviewer
      const muts = [{patch: {id: d._id, ifRevisionID: d._rev, set}}]
      if (newTr) muts.push({patch: {id: d._id, setIfMissing: {[`${b}.translations`]: []}}},
        {patch: {id: d._id, insert: {after: `${b}.translations[-1]`, items: [newTr]}}})
      await mutate(muts)
      return json({ok: true, changed: Object.keys(set).length, flags, ...out})
    }

    if (request.method === 'POST' && (m = path.match(/^\/api\/pdf\/chapters\/([^/]+)\/(approve|reject)$/))) {
      const [d, err] = await openChapter(decodeURIComponent(m[1]))
      if (err) return err
      const now = new Date().toISOString()
      const approve = m[2] === 'approve'
      const set = {'pdfImport.reviewStatus': approve ? 'approved' : 'rejected', 'pdfImport.reviewedBy': data.reviewer, 'pdfImport.reviewedAt': now}
      if (!approve) set['pdfImport.redo'] = true          // the importer re-reads these pages and sends the chapter back to this list
      for (const u of d.units) set[`verses[_key=="${u._key}"].pdfMeta.reviewStatus`] = approve ? (u.meta?.editedBy ? 'edited' : 'approved') : 'rejected'
      await mutate([{patch: {id: d._id, ifRevisionID: d._rev, set}}])
      const label = `${d.samhita || ''} ${d.title || ''}`.trim()
      const sent = await handoff(env, approve ? `✅ ${label} approved by ${data.reviewer}. The AyuPedia job can now enrich it.` : `🔁 ${label} rejected by ${data.reviewer}: it will be read again.`, approve)
      return json({ok: true, ...sent})
    }

    // ---- every imported chapter (Studio drafts included) and one-click publishing of drafts
    if (request.method === 'GET' && path === '/api/pdf/all') {
      const [rows, granths] = await Promise.all([sq(ALL_Q), sq(GRANTHS_Q)])
      return json(groupAll(rows, granths, (code) => withBook({samhitaCode: code})))
    }
    if (request.method === 'POST' && (path === '/api/pdf/publish' || path === '/api/pdf/discard')) {
      const body = await request.json().catch(() => ({}))
      const r = path === '/api/pdf/publish'
        ? await publishDraft({sq, mutate, id: body.id, overwrite: body.overwrite === true})
        : await discardEmptyDraft({sq, mutate, id: body.id})
      return json(r.body, r.status)
    }

    // ---- book info for the public page of each granth
    if (request.method === 'GET' && path === '/api/pdf/info') {
      return json(await sq(`*[_type == "granth" && defined(reviewStatus) && !(_id in path("drafts.**"))] | order(titleEn asc){"samhitaCode": code, titleEn, titleSa, reviewStatus, "chapters": stats.chapters, "verses": stats.verses}`))
    }
    if (request.method === 'GET' && (m = path.match(/^\/api\/pdf\/info\/([A-Z0-9_]+)$/))) {
      const d = await sq(`*[_id == "granth-" + $code][0]{${INFO_FIELDS}}`, {code: m[1]})
      if (!d) return json({error: 'Not found'}, 404)
      return json({...d, cover: d.coverRef ? `/api/pdf/img/${encodeURIComponent(d.coverRef)}` : ''})
    }
    if (request.method === 'POST' && (m = path.match(/^\/api\/pdf\/info\/([A-Z0-9_]+)\/(save|approve)$/))) {
      if (!CODE_RE.test(m[1])) return json({error: 'Bad request'}, 400)
      const id = `granth-${m[1]}`
      const d = await sq(`*[_id == $id][0]{_rev}`, {id})
      if (!d) return json({error: 'Not found'}, 404)
      const now = new Date().toISOString()
      if (m[2] === 'approve') {
        await mutate([{patch: {id, ifRevisionID: d._rev, set: {reviewStatus: 'approved', reviewedBy: data.reviewer, reviewedAt: now}}}])
        return json({ok: true})
      }
      const body = await request.json().catch(() => ({}))
      const set = {}
      for (const [k, [kind, max]] of Object.entries(INFO_EDIT)) {
        if (body[k] === undefined) continue
        if (kind === 'str') { const v = clean(body[k]); if (v.length > max) return json({error: `${k}: at most ${max} characters`}, 400); set[k] = v }
        else if (kind === 'list') {
          const arr = (Array.isArray(body[k]) ? body[k] : String(body[k] || '').split(/[,\n;]/)).map(clean).filter(Boolean)
          if (arr.length > 20 || arr.some((x) => x.length > 200)) return json({error: `${k}: at most 20 entries of 200 characters`}, 400)
          set[k] = arr
        } else {
          const n = body[k] === '' || body[k] === null ? null : Number(body[k])
          if (n !== null && !(Number.isInteger(n) && n >= 1000 && n <= 2100)) return json({error: 'Year must be a four-digit year'}, 400)
          set[k] = n
        }
      }
      if (!Object.keys(set).length) return json({ok: true, changed: 0})
      set.editedBy = data.reviewer; set.editedAt = now
      set.reviewStatus = 'unreviewed'                     // any edit needs a fresh approval
      await mutate([{patch: {id, ifRevisionID: d._rev, set}}])
      return json({ok: true, changed: Object.keys(set).length - 3})
    }
    // ---- "Map pages": every page the importer read (picture + all text blocks), corrected by hand.
    // The importer keeps the pages as `pdfPage` documents; a page saved here is used instead of the automatic read in the next run.
    if (path.startsWith('/api/pdf/map/')) {
      const KINDS = ['chapter_title', 'section_heading', 'mula', 'tika', 'colophon', 'footnote', 'reference', 'other']
      const pid = (code, n) => `pdfpage-${code}-${String(n).padStart(4, '0')}`
      const ghDispatch = async (inputs) => {
        const tok = env.GITHUB_TOKEN || env.GITHUB_DISPATCH_TOKEN
        if (!tok || !env.GITHUB_REPO) throw new Error('GITHUB_TOKEN / GITHUB_REPO are not set in Cloudflare Pages, so the importer cannot be started from here. Press "Run workflow" on GitHub instead.')
        const r = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/${env.IMPORT_WORKFLOW || 'pdf-import.yml'}/dispatches`, {
          method: 'POST', body: JSON.stringify({ref: env.GITHUB_REF || 'main', inputs}),
          headers: {Authorization: `Bearer ${tok}`, Accept: 'application/vnd.github+json', 'User-Agent': 'samhita-review', 'X-GitHub-Api-Version': '2022-11-28'},
        })
        if (r.status !== 204) throw new Error(`GitHub said ${r.status}: ${(await r.text()).slice(0, 200)}`)
      }

      if (request.method === 'GET' && path === '/api/pdf/map/books') {
        const codes = new Set((await sq(`array::unique(*[_type == "pdfPage"].samhitaCode)`)) || [])
        const gr = (await sq(`*[_type == "granth" && defined(reviewStatus) && !(_id in path("drafts.**"))]{"code": code, titleEn}`)) || []
        const titles = Object.fromEntries(gr.map((g) => [g.code, g.titleEn]))
        gr.forEach((g) => g.code && codes.add(g.code))
        const rows = []
        for (const code of [...codes].filter((c) => CODE_RE.test(c)).sort()) {
          const c = await sq(`{"pages": count(*[_type == "pdfPage" && samhitaCode == $c]), "edited": count(*[_type == "pdfPage" && samhitaCode == $c && manual == true]),
            "chapters": count(*[_type == "chapter" && samhitaCode == $c])}`, {c: code})
          rows.push({code, title: titles[code] || bookInfo(code)?.en || code, ...c})
        }
        return json(rows)
      }

      if (request.method === 'GET' && (m = path.match(/^\/api\/pdf\/map\/([A-Z0-9_]+)\/pages$/)) && CODE_RE.test(m[1])) {
        return json(await sq(`*[_type == "pdfPage" && samhitaCode == $c] | order(page asc){page, manual, "n": count(blocks),
          "t": count(blocks[kind == "chapter_title"]), "m": count(blocks[kind == "mula"]), "k": count(blocks[kind == "tika"])}`, {c: m[1]}))
      }

      if (request.method === 'GET' && (m = path.match(/^\/api\/pdf\/map\/([A-Z0-9_]+)\/page\/(\d{1,5})$/)) && CODE_RE.test(m[1])) {
        const d = await sq(`*[_id == $id][0]{_rev, page, manual, editedBy, "ref": image.asset._ref, blocks, "orig": ocrBlocks}`, {id: pid(m[1], Number(m[2]))})
        if (!d) return json({error: 'Page not found'}, 404)
        return json({page: d.page, rev: d._rev, manual: !!d.manual, editedBy: d.editedBy || '', blocks: d.blocks || [], orig: d.orig || d.blocks || [],
          img: d.ref ? `/api/pdf/img/${encodeURIComponent(d.ref)}` : ''})
      }

      if (request.method === 'POST' && (m = path.match(/^\/api\/pdf\/map\/([A-Z0-9_]+)\/page\/(\d{1,5})$/)) && CODE_RE.test(m[1])) {
        const body = await request.json().catch(() => ({}))
        if (!Array.isArray(body.blocks) || body.blocks.length > 300) return json({error: 'A page has at most 300 blocks'}, 400)
        const seen = new Set(), blocks = []
        for (const b of body.blocks) {
          if (!KINDS.includes(b.kind)) return json({error: `Unknown kind: ${b.kind}`}, 400)
          const text = clean(b.text)
          if (text.length > 30000) return json({error: 'A block can have at most 30000 characters'}, 400)
          let number = null
          if (b.number !== null && b.number !== undefined && b.number !== '') {
            number = Number(b.number)
            if (!Number.isInteger(number) || number < 0 || number > 99999) return json({error: 'Numbers must be whole numbers'}, 400)
          }
          let key = KEY_RE.test(String(b._key || '')) && !seen.has(b._key) ? b._key : crypto.randomUUID().replace(/-/g, '').slice(0, 12)
          seen.add(key)
          const item = {_key: key, kind: b.kind, text}
          if (number !== null) item.number = number
          if (b.end) item.end = true
          if (Array.isArray(b.box) && b.box.length === 4 && b.box.every((x) => Number.isFinite(x))) item.box = b.box.map((x) => Math.round(x))
          blocks.push(item)
        }
        const patch = {id: pid(m[1], Number(m[2])), setIfMissing: {manualRev: 0}, set: {blocks, manual: true, editedBy: data.reviewer, editedAt: new Date().toISOString()}, inc: {manualRev: 1}}
        if (body.rev) patch.ifRevisionID = body.rev
        try { await mutate([{patch}]) } catch (e) {
          if (/409|revision/i.test(e.message)) return json({error: 'Someone else saved this page meanwhile. Reload the page and try again.'}, 409)
          throw e
        }
        const d = await sq(`*[_id == $id][0]{_rev}`, {id: patch.id})
        return json({ok: true, rev: d?._rev, blocks})
      }

      if (request.method === 'POST' && (m = path.match(/^\/api\/pdf\/map\/([A-Z0-9_]+)\/(rebuild|send)$/)) && CODE_RE.test(m[1])) {
        if (m[2] === 'send') await ghDispatch({map_code: m[1]})
        else {
          const key = await sq(`*[_type == "pdfPage" && samhitaCode == $c][0].bookKey`, {c: m[1]})
          await ghDispatch({books: key || ''})
        }
        return json({ok: true})
      }
      return json({error: 'Not found'}, 404)
    }

    return json({error: 'Not found'}, 404)
  } catch (e) {
    return json({error: e.message}, 500)
  }
}
