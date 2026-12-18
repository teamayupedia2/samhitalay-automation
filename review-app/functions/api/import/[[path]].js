// "Add book" API (Cloudflare Pages Function). Sign-in is enforced by functions/_middleware.js.
//
//   POST /api/import?name=..&language=..&code=..&filename=..   body = the raw PDF file (Content-Type: application/pdf)
//        -> the PDF is stored as a file in Sanity assets, then the "PDF import" GitHub workflow is started with its link
//   POST /api/import      JSON {url, name, language, code}      -> the workflow is started with that link
//   GET  /api/import/runs                                       -> the last runs of the workflow (status + link to the log)
//   GET  /api/import/jobs                                       -> every requested book: status, pages read, chapters, link to open the PDF
//   POST /api/import/continue  JSON {slug, attach?}             -> run the importer again for that book now (attach: true = write a commentary to Sanity)
//   (commentary: add mode=commentary, author=.., firstSthana=.. and code = the existing book's code to /api/import)
//   (each request is also written to Sanity as a `pdfImportJob-<slug>` document; the importer updates it as it reads pages)
//
// Variables (Cloudflare Pages > Settings > Variables and secrets), in addition to SANITY_PROJECT_ID / SANITY_TOKEN:
//   GITHUB_TOKEN   (Secret) fine-grained token, only this repo, permission "Actions: Read and write"
//   GITHUB_REPO    (Text)   owner/name, e.g. drxyz/samhitalay-automation
//   optional: GITHUB_REF (default main), IMPORT_WORKFLOW (default pdf-import.yml), MAX_PDF_MB (default 95; Cloudflare allows 100)
import {json} from '../../../lib/session.js'

const GH = 'https://api.github.com'

const ghHeaders = (env) => ({
  Authorization: `Bearer ${env.GITHUB_TOKEN}`,
  Accept: 'application/vnd.github+json',
  'X-GitHub-Api-Version': '2022-11-28',
  'User-Agent': 'samhita-review',
})

function missing(env) {
  const need = ['GITHUB_TOKEN', 'GITHUB_REPO', 'SANITY_PROJECT_ID', 'SANITY_TOKEN'].filter((k) => !env[k])
  return need.length ? `Setup problem: ${need.join(', ')} not set in Cloudflare Pages (see UPDATE-STEPS.md, step 9).` : ''
}

const clean = (s, max) => String(s || '').replace(/[\u0000-\u001f]/g, ' ').trim().slice(0, max)
const num = (v, max) => { const n = parseInt(String(v || '').replace(/\D/g, ''), 10); return n > 0 && n <= max ? String(n) : '' }   // '' = not given


// same rule as slugify() in pdf_import.py: a name with non-English letters gets a short fingerprint, so books never share an ID
export async function slugify(s) {
  const name = String(s || '')
  const base = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'book'
  if (!/(?![\x00-\x7f])\p{L}/u.test(name)) return base
  const hash = await crypto.subtle.digest('SHA-1', new TextEncoder().encode(name.trim().normalize('NFC')))
  return `${base}-${[...new Uint8Array(hash)].slice(0, 4).map((b) => b.toString(16).padStart(2, '0')).join('')}`
}

const sanityBase = (env) => `https://${env.SANITY_PROJECT_ID}.api.sanity.io/v2024-01-01/data`
const ds = (env) => env.SANITY_DATASET || 'production'

async function sanityMutate(env, mutations) {
  const r = await fetch(`${sanityBase(env)}/mutate/${ds(env)}`, {
    method: 'POST', headers: {Authorization: `Bearer ${env.SANITY_TOKEN}`, 'Content-Type': 'application/json'}, body: JSON.stringify({mutations}),
  })
  if (!r.ok) throw new Error(`Sanity ${r.status}: ${(await r.text()).slice(0, 200)}`)
}

async function sanityQuery(env, query) {
  const r = await fetch(`${sanityBase(env)}/query/${ds(env)}?${new URLSearchParams({query})}`, {headers: {Authorization: `Bearer ${env.SANITY_TOKEN}`}})
  if (!r.ok) throw new Error(`Sanity ${r.status}: ${(await r.text()).slice(0, 200)}`)
  return (await r.json()).result
}

// the request is recorded first, so it shows in "My imports" even before the GitHub run has started
async function recordRequest(env, {name, language, code, url, kind, by, mode, author, sthana, firstPage, lastPage}) {
  const slug = await slugify(name), id = `pdfImportJob-${slug}`, now = new Date().toISOString()
  await sanityMutate(env, [
    {createIfNotExists: {_id: id, _type: 'pdfImportJob', name, slug, requestedAt: now}},
    // a new request starts a clean card: numbers of an earlier run must not show up as if they were this one's
    {patch: {id, unset: ['pagesRead', 'pagesTotal', 'chapters', 'verses', 'flaggedVerses', 'matched', 'skippedCount', 'alreadyAttached',
      'unmatched', 'missingChapters', 'pushedMode', 'lastRunUrl', 'inCatalog', 'kind', 'commentaryAuthor', 'commentaryTarget', 'code',
      'byOrder', 'sthana', 'firstPage', 'lastPage']}},
    {patch: {id, set: {status: 'queued', message: 'Waiting for the importer to start', book: name, language, sourceUrl: url, sourceKind: kind,
      requestedBy: by || '', requestedAt: now, updatedAt: now, ...(code ? {code} : {}),
      ...(sthana ? {sthana: Number(sthana)} : {}), ...(firstPage ? {firstPage: Number(firstPage)} : {}), ...(lastPage ? {lastPage: Number(lastPage)} : {}),
      ...(mode === 'commentary' ? {kind: 'commentary', commentaryAuthor: author, commentaryTarget: code} : {})}}},
  ])
}

const JOBS_Q = `*[_type == "pdfImportJob" && _id != "pdfImportJob-book"] | order(requestedAt desc)[0...100]{
  _id, name, slug, book, code, language, sourceUrl, sourceKind, status, message, pagesRead, pagesTotal, chapters, verses, flaggedVerses,
  pushedMode, requestedAt, requestedBy, updatedAt, lastRunUrl, inCatalog,
  kind, commentaryAuthor, commentaryTarget, matched, skippedCount, alreadyAttached, unmatched, missingChapters, byOrder, sthana, firstPage, lastPage,
  "chLive": count(*[_type == "chapter" && defined(^.code) && samhitaCode == ^.code && defined(pdfImport) && !(_id in path("drafts.**"))]),
  "chDraft": count(*[_type == "chapter" && defined(^.code) && samhitaCode == ^.code && _id in path("drafts.**")]),
  "chUnreviewed": count(*[_type == "chapter" && defined(^.code) && samhitaCode == ^.code && pdfImport.reviewStatus == "unreviewed" && !(_id in path("drafts.**"))]),
  "chApproved": count(*[_type == "chapter" && defined(^.code) && samhitaCode == ^.code && pdfImport.reviewStatus == "approved" && !(_id in path("drafts.**"))])
}`

async function dispatch(env, inputs) {
  const wf = env.IMPORT_WORKFLOW || 'pdf-import.yml'
  const r = await fetch(`${GH}/repos/${env.GITHUB_REPO}/actions/workflows/${wf}/dispatches`, {
    method: 'POST', headers: ghHeaders(env), body: JSON.stringify({ref: env.GITHUB_REF || 'main', inputs}),
  })
  if (r.status !== 204) {
    const t = await r.text()
    throw new Error(`GitHub said ${r.status}: ${t.slice(0, 300)}`)
  }
}

// ---- publish drafts: drafts.<id> -> published <id> (used by the "Publish drafts" button in My imports) ----
async function sanityQueryP(env, query, params) {
  const r = await fetch(`${sanityBase(env)}/query/${ds(env)}`, {
    method: 'POST', headers: {Authorization: `Bearer ${env.SANITY_TOKEN}`, 'Content-Type': 'application/json'}, body: JSON.stringify({query, params: params || {}}),
  })
  if (!r.ok) throw new Error(`Sanity ${r.status}: ${(await r.text()).slice(0, 200)}`)
  return (await r.json()).result
}

const DRAFTS_Q = '*[_type == "chapter" && samhitaCode == $c && _id in path("drafts.**") && defined(pdfImport) && !(_id in $skip)]'

// Publishes as many drafts of one book as fit in ~15 s. The page calls this again until `remaining` is 0.
async function publishDrafts(env, slug, skip) {
  const t0 = Date.now()
  const code = await sanityQueryP(env, '*[_id == $id][0].code', {id: `pdfImportJob-${slug}`})
  if (!code) throw new Error('This book has no code yet, so its chapters cannot be found.')
  skip = Array.isArray(skip) ? skip.slice(0, 500) : []
  let published = 0, cleaned = 0
  const skipped = []
  for (let round = 0; round < 10 && Date.now() - t0 < 15000; round++) {
    const drafts = await sanityQueryP(env, DRAFTS_Q + '[0...3]', {c: code, skip})
    if (!drafts?.length) break
    const pubIds = drafts.map((d) => d._id.replace(/^drafts\./, ''))
    const existing = Object.fromEntries((await sanityQueryP(env, '*[_id in $ids]', {ids: pubIds}) || []).map((x) => [x._id, x]))
    const muts = []
    let bytes = 0
    for (const d of drafts) {
      const pid = d._id.replace(/^drafts\./, ''), st = d.pdfImport?.reviewStatus, ex = existing[pid]
      let why = ''
      const stale = ex && ex.pdfImport && ex.pdfImport.reviewStatus === 'unreviewed' && ex._updatedAt > d._updatedAt && !(ex.verses || []).some((v) => v.pdfMeta?.editedBy)
      if (!(d.verses || []).length || stale) {                        // empty leftovers, and drafts older than the (newer, untouched) live copy: just remove them
        muts.push({delete: {id: d._id}}); cleaned++
        continue
      }
      if (st && st !== 'unreviewed') why = `review status is ${st}`
      else if (ex) {
        const vs = ex.verses || []
        if (!ex.pdfImport) why = 'a published chapter that is not from a PDF import already exists'
        else if (ex.pdfImport.reviewStatus !== 'unreviewed') why = `the published copy is ${ex.pdfImport.reviewStatus}`
        else if (vs.some((v) => v.sandhiviccheda || v.anvaya)) why = 'the published copy already has sandhi/anvaya added'
        else if (vs.some((v) => v.pdfMeta?.editedBy)) why = 'a reviewer edited the published copy'
      }
      if (why) { skip.push(d._id); skipped.push({id: d._id, why: `${d.samhitaCode} ch ${d.chapter}: ${why}`}); continue }
      const doc = {...d, _id: pid}
      delete doc._rev; delete doc._createdAt; delete doc._updatedAt
      const size = JSON.stringify(doc).length
      if (muts.length && bytes + size > 1500000) break                 // keep every transaction small; the rest comes in the next round
      bytes += size
      muts.push({createOrReplace: doc}, {delete: {id: d._id}})
      published++
    }
    if (muts.length) await sanityMutate(env, muts)
  }
  const remaining = await sanityQueryP(env, `count(${DRAFTS_Q})`, {c: code, skip})
  return {ok: true, code, published, cleaned, skipped, remaining}
}

// ---- publish drafts: drafts.<id> -> published <id> (used by the "Publish drafts" button in My imports) ----
async function sanityQueryP(env, query, params) {
  const r = await fetch(`${sanityBase(env)}/query/${ds(env)}`, {
    method: 'POST', headers: {Authorization: `Bearer ${env.SANITY_TOKEN}`, 'Content-Type': 'application/json'}, body: JSON.stringify({query, params: params || {}}),
  })
  if (!r.ok) throw new Error(`Sanity ${r.status}: ${(await r.text()).slice(0, 200)}`)
  return (await r.json()).result
}

const DRAFTS_Q = '*[_type == "chapter" && samhitaCode == $c && _id in path("drafts.**") && defined(pdfImport) && !(_id in $skip)]'

// Publishes as many drafts of one book as fit in ~15 s. The page calls this again until `remaining` is 0.
async function publishDrafts(env, slug, skip) {
  const t0 = Date.now()
  const code = await sanityQueryP(env, '*[_id == $id][0].code', {id: `pdfImportJob-${slug}`})
  if (!code) throw new Error('This book has no code yet, so its chapters cannot be found.')
  skip = Array.isArray(skip) ? skip.slice(0, 500) : []
  let published = 0
  const skipped = []
  for (let round = 0; round < 10 && Date.now() - t0 < 15000; round++) {
    const drafts = await sanityQueryP(env, DRAFTS_Q + '[0...3]', {c: code, skip})
    if (!drafts?.length) break
    const pubIds = drafts.map((d) => d._id.replace(/^drafts\./, ''))
    const existing = Object.fromEntries((await sanityQueryP(env, '*[_id in $ids]', {ids: pubIds}) || []).map((x) => [x._id, x]))
    const muts = []
    let bytes = 0
    for (const d of drafts) {
      const pid = d._id.replace(/^drafts\./, ''), st = d.pdfImport?.reviewStatus, ex = existing[pid]
      let why = ''
      if (st && st !== 'unreviewed') why = `review status is ${st}`
      else if (ex) {
        const vs = ex.verses || []
        if (!ex.pdfImport) why = 'a published chapter that is not from a PDF import already exists'
        else if (ex.pdfImport.reviewStatus !== 'unreviewed') why = `the published copy is ${ex.pdfImport.reviewStatus}`
        else if (vs.some((v) => v.sandhiviccheda || v.anvaya)) why = 'the published copy already has sandhi/anvaya added'
        else if (vs.some((v) => v.pdfMeta?.editedBy)) why = 'a reviewer edited the published copy'
      }
      if (why) { skip.push(d._id); skipped.push({id: d._id, why: `${d.samhitaCode} ch ${d.chapter}: ${why}`}); continue }
      const doc = {...d, _id: pid}
      delete doc._rev; delete doc._createdAt; delete doc._updatedAt
      const size = JSON.stringify(doc).length
      if (muts.length && bytes + size > 1500000) break                 // keep every transaction small; the rest comes in the next round
      bytes += size
      muts.push({createOrReplace: doc}, {delete: {id: d._id}})
      published++
    }
    if (muts.length) await sanityMutate(env, muts)
  }
  const remaining = await sanityQueryP(env, `count(${DRAFTS_Q})`, {c: code, skip})
  return {ok: true, code, published, skipped, remaining}
}

export async function onRequest({request, env, data}) {
  const url = new URL(request.url)
  const path = url.pathname.replace(/\/+$/, '')
  const bad = missing(env)
  if (bad) return json({error: bad}, 500)

  if (request.method === 'GET' && path === '/api/import/runs') {
    const wf = env.IMPORT_WORKFLOW || 'pdf-import.yml'
    const r = await fetch(`${GH}/repos/${env.GITHUB_REPO}/actions/workflows/${wf}/runs?per_page=8`, {headers: ghHeaders(env)})
    if (!r.ok) return json({error: `GitHub said ${r.status}`}, 502)
    const j = await r.json()
    return json({runs: (j.workflow_runs || []).map((x) => ({id: x.id, status: x.status, conclusion: x.conclusion, at: x.created_at, event: x.event, link: x.html_url}))})
  }

  if (request.method === 'GET' && path === '/api/import/jobs') {
    try { return json({jobs: await sanityQuery(env, JOBS_Q)}) } catch (e) { return json({error: String(e.message || e)}, 502) }
  }

  if (request.method === 'POST' && path === '/api/import/publish') {
    const b = await request.json().catch(() => ({}))
    const slug = clean(b.slug, 120).toLowerCase().replace(/[^a-z0-9-]/g, '')
    if (!slug) return json({error: 'Which book?'}, 400)
    try { return json(await publishDrafts(env, slug, b.skip)) } catch (e) { return json({error: String(e.message || e)}, 500) }
  }

  if (request.method === 'POST' && path === '/api/import/continue') {
    const b = await request.json().catch(() => ({}))
    const slug = clean(b.slug, 120).toLowerCase().replace(/[^a-z0-9-]/g, '')
    const attach = b.attach === true
    if (!slug) return json({error: 'Which book?'}, 400)
    try {
      await dispatch(env, {books: slug, ...(attach ? {attach: 'true'} : {})})
      await sanityMutate(env, [{patch: {id: `pdfImportJob-${slug}`, set: {status: 'queued', message: (attach ? 'Attaching the commentary, started by ' : 'Started again by ') + (data.reviewer || 'a reviewer'), updatedAt: new Date().toISOString()}}}]).catch(() => {})
      return json({ok: true})
    } catch (e) { return json({error: String(e.message || e)}, 500) }
  }

  if (request.method !== 'POST' || path !== '/api/import') return json({error: 'Not found'}, 404)

  const ctype = (request.headers.get('content-type') || '').toLowerCase()
  try {
    let bookUrl = '', name = '', language = '', code = '', mode = '', author = '', firstSthana = '', sthana = '', firstPage = '', lastPage = ''
    if (ctype.startsWith('application/pdf')) {
      name = clean(url.searchParams.get('name'), 120)
      language = clean(url.searchParams.get('language'), 40) || 'Hindi'
      code = clean(url.searchParams.get('code'), 40).toUpperCase().replace(/[^A-Z0-9_]/g, '')
      mode = url.searchParams.get('mode') === 'commentary' ? 'commentary' : ''
      author = clean(url.searchParams.get('author'), 120); firstSthana = clean(url.searchParams.get('firstSthana'), 2).replace(/[^1-6]/g, '')
      sthana = num(url.searchParams.get('sthana'), 6); firstPage = num(url.searchParams.get('firstPage'), 99999); lastPage = num(url.searchParams.get('lastPage'), 99999)
      if (!name) return json({error: 'Give the book a name first.'}, 400)
      const maxMb = Number(env.MAX_PDF_MB || 95)
      const len = Number(request.headers.get('content-length') || 0)
      if (len > maxMb * 1048576) return json({error: `This PDF is ${(len / 1048576).toFixed(0)} MB; the limit is ${maxMb} MB. Put it on Internet Archive or Google Drive and paste the link instead.`}, 413)
      const fname = clean(url.searchParams.get('filename'), 120).replace(/[^\w.\- ]/g, '_') || 'book.pdf'
      const up = await fetch(`https://${env.SANITY_PROJECT_ID}.api.sanity.io/v2024-01-01/assets/files/${env.SANITY_DATASET || 'production'}?filename=${encodeURIComponent(fname)}`, {
        method: 'POST', headers: {Authorization: `Bearer ${env.SANITY_TOKEN}`, 'Content-Type': 'application/pdf'},
        body: request.body, duplex: 'half',
      })
      if (!up.ok) return json({error: `Upload to Sanity failed (${up.status}): ${(await up.text()).slice(0, 200)}`}, 502)
      bookUrl = (await up.json()).document?.url
      if (!bookUrl) return json({error: 'Sanity gave no file link'}, 502)
    } else {
      const b = await request.json().catch(() => ({}))
      bookUrl = clean(b.url, 500); name = clean(b.name, 120); language = clean(b.language, 40) || 'Hindi'
      code = clean(b.code, 40).toUpperCase().replace(/[^A-Z0-9_]/g, '')
      mode = b.mode === 'commentary' ? 'commentary' : ''
      author = clean(b.author, 120); firstSthana = clean(String(b.firstSthana || ''), 2).replace(/[^1-6]/g, '')
      sthana = num(b.sthana, 6); firstPage = num(b.firstPage, 99999); lastPage = num(b.lastPage, 99999)
      if (!/^https?:\/\//i.test(bookUrl)) return json({error: 'The link must start with http:// or https://'}, 400)
      if (!name) return json({error: 'Give the book a name first.'}, 400)
    }
    if (firstPage && lastPage && Number(firstPage) > Number(lastPage)) return json({error: 'The first page is after the last page.'}, 400)
    if (mode === 'commentary' && !code) return json({error: 'Choose the book that already exists in Sanity (the one this commentary belongs to).'}, 400)
    const kind = ctype.startsWith('application/pdf') ? 'upload' : 'link'
    // the part-of-a-PDF inputs are sent only when given, so an older workflow file without them keeps working for normal imports
    await dispatch(env, {url: bookUrl, name, language, code, ...(mode ? {mode, author: author || name} : {}), ...(firstSthana ? {first_sthana: firstSthana} : {}),
      ...(sthana ? {sthana} : {}), ...(firstPage ? {first_page: firstPage} : {}), ...(lastPage ? {last_page: lastPage} : {})})
    await recordRequest(env, {name, language, code, url: bookUrl, kind, by: data.reviewer, mode, author: author || name, sthana, firstPage, lastPage}).catch(() => {})   // tracking never blocks the import
    return json({ok: true, started: name, by: data.reviewer || '', source: bookUrl})
  } catch (e) {
    return json({error: String(e.message || e)}, 500)
  }
}
