// "Add kosha" API (Cloudflare Pages Function). Sign-in is enforced by functions/_middleware.js (data.reviewer = signed-in name).
// A kosha = a scanned dictionary PDF (e.g. on archive.org) that the Koshalaya jobs read page by page into glossary DRAFTS
// (review them in the "Glossary" tab). The jobs live in the koshalaya-automation GitHub repo.
//
//   POST /api/kosha/add       JSON {url, name, first?, last?, workCode?, layout?, langAbbr?: "label = code" lines, refAbbr?: "label = meaning" lines}
//                             -> a `koshaJob-<slug>` document in Koshalaya, then the "Kosha import" workflow is started for it
//   POST /api/kosha/continue  JSON {slug}  -> read the next pages now
//   GET  /api/kosha/jobs      -> every kosha with pages read / drafts waiting / approved
//   GET  /api/kosha/runs      -> the last runs of the workflow (status + link to the log)
//
// Variables (Cloudflare Pages > Settings > Variables and secrets), besides the ones the other tabs use:
//   KOSHALAYA_PROJECT_ID (Text), KOSHALAYA_TOKEN (Secret, Editor token of the Koshalaya project), optional KOSHALAYA_DATASET
//   KOSHA_REPO (Text)  owner/name of the koshalaya-automation repo
//   GITHUB_TOKEN (Secret) must be allowed to run Actions in THAT repo too (fine-grained token: add the repo, "Actions: Read and write")
//   optional: KOSHA_WORKFLOW (default kosha-import.yml), GITHUB_REF (default main)
import {json} from '../../../lib/session.js'
import {slugify} from '../import/[[path]].js'

const GH = 'https://api.github.com'
const kb = (env) => `https://${env.KOSHALAYA_PROJECT_ID}.api.sanity.io/v2024-01-01/data`
const ds = (env) => env.KOSHALAYA_DATASET || 'production'
const clean = (s, n) => String(s || '').replace(/[\u0000-\u001f]/g, ' ').trim().slice(0, n)
const gh = (env) => ({Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'samhita-review'})
const LANG_RE = /^[a-z]{2,3}$/

async function query(env, q, params = {}) {
  const r = await fetch(`${kb(env)}/query/${ds(env)}`, {method: 'POST', headers: {Authorization: `Bearer ${env.KOSHALAYA_TOKEN}`, 'Content-Type': 'application/json'}, body: JSON.stringify({query: q, params})})
  const j = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(j.error?.description || j.message || `Sanity ${r.status}`)
  return j.result
}
async function mutate(env, mutations) {
  const r = await fetch(`${kb(env)}/mutate/${ds(env)}`, {method: 'POST', headers: {Authorization: `Bearer ${env.KOSHALAYA_TOKEN}`, 'Content-Type': 'application/json'}, body: JSON.stringify({mutations})})
  const j = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(j.error?.description || j.message || `Sanity ${r.status}`)
}

async function dispatch(env, inputs) {
  const wf = env.KOSHA_WORKFLOW || 'kosha-import.yml'
  const r = await fetch(`${GH}/repos/${env.KOSHA_REPO}/actions/workflows/${wf}/dispatches`, {method: 'POST', headers: gh(env), body: JSON.stringify({ref: env.GITHUB_REF || 'main', inputs})})
  if (r.status !== 204) throw new Error(`GitHub said ${r.status}: ${(await r.text()).slice(0, 200)} (does GITHUB_TOKEN include the ${env.KOSHA_REPO} repo with "Actions: Read and write"?)`)
}

// "label = code" lines -> [{label, lang}] ; "label = meaning" lines -> [{label, meaning}]
const pairs = (text, key) => String(text || '').split('\n').map((l) => l.split('=')).filter((p) => p.length >= 2)
  .map((p) => ({label: clean(p[0], 30), [key]: clean(p.slice(1).join('='), 60)})).filter((x) => x.label && x[key]).slice(0, 40)

export async function onRequest({request, env, data}) {
  const need = ['KOSHALAYA_PROJECT_ID', 'KOSHALAYA_TOKEN', 'GITHUB_TOKEN', 'KOSHA_REPO'].filter((k) => !env[k])
  if (need.length) return json({error: `Setup problem: ${need.join(', ')} not set in Cloudflare Pages (see KOSHA-IN-REVIEW-APP.md).`}, 500)
  const path = new URL(request.url).pathname.replace(/\/+$/, '')
  try {
    if (request.method === 'GET' && path === '/api/kosha/jobs') {
      const jobs = await query(env, `*[_type == "koshaJob"] | order(requestedAt desc)[0...50]{
        _id, name, slug, url, status, hidden, message, pagesRead, pagesTotal, skippedPages, pdfFirst, pdfLast, draftsNew, draftsAdd, headwords, requestedBy, requestedAt, updatedAt, lastRunUrl, quotaHitAt, priority, workCode, layout, "langAbbr": langAbbr[]{label, lang}, "refAbbr": refAbbr[]{label, meaning},
        "pending": count(*[_type == "glossaryDraft" && kosha == ^.slug && status == "pending"]),
        "approved": count(*[_type == "glossaryDraft" && kosha == ^.slug && status == "approved"]),
        "exported": count(*[_type == "glossaryDraft" && kosha == ^.slug && status == "exported"])}`)
      return json({jobs})
    }
    if (request.method === 'GET' && path === '/api/kosha/quota') {          // pages the importer sent to the AI today (UTC)
      const r = await query(env, '*[_id == "koshaQuotaDay"][0]{day, pages}')
      const today = new Date().toISOString().slice(0, 10)
      return json({day: today, pages: r && r.day === today ? r.pages : 0})
    }
    if (request.method === 'GET' && path === '/api/kosha/runs') {
      const wf = env.KOSHA_WORKFLOW || 'kosha-import.yml'
      const r = await fetch(`${GH}/repos/${env.KOSHA_REPO}/actions/workflows/${wf}/runs?per_page=8`, {headers: gh(env)})
      if (!r.ok) return json({error: `GitHub said ${r.status}`}, 502)
      const j = await r.json()
      return json({runs: (j.workflow_runs || []).map((x) => ({id: x.id, at: x.created_at, event: x.event, status: x.status, conclusion: x.conclusion, url: x.html_url}))})
    }
    if (request.method !== 'POST') return json({error: 'Not found'}, 404)
    const b = await request.json().catch(() => ({}))
    if (path === '/api/kosha/add') {
      const name = clean(b.name, 120), url = clean(b.url, 500)
      const first = parseInt(b.first, 10) || 0, last = parseInt(b.last, 10) || 0
      if (!name) return json({error: 'Give the kosha a name.'}, 400)
      if (!/^https?:\/\//i.test(url)) return json({error: 'Paste a link (an Internet Archive page, or a direct .pdf link).'}, 400)
      if ((first || last) && (!(first > 0) || !(last >= first) || last - first > 2000)) return json({error: 'Give both first and last page as PDF page numbers (the number in the viewer: "Page 62 (81/683)" means 81), first <= last, or leave both empty to read the whole book.'}, 400)
      const slug = (await slugify(name)).slice(0, 60)
      const id = `koshaJob-${slug}`
      const now = new Date().toISOString()
      const set = {name, slug, url, ...(first ? {pdfFirst: first, pdfLast: last} : {}), status: 'queued', message: 'Waiting for the importer to start', requestedBy: data.reviewer || '', requestedAt: now, updatedAt: now,
        workCode: clean(b.workCode, 20).toUpperCase(), layout: clean(b.layout, 600), langAbbr: pairs(b.langAbbr, 'lang').filter((x) => LANG_RE.test(x.lang)), refAbbr: pairs(b.refAbbr, 'meaning')}
      await mutate(env, [{createIfNotExists: {_id: id, _type: 'koshaJob', slug}}, {patch: {id, unset: ['pagesRead', 'pagesTotal', 'draftsNew', 'draftsAdd', 'headwords', 'lastRunUrl', 'pdfFirst', 'pdfLast']}}, {patch: {id, set}}])
      await dispatch(env, {job: slug})
      return json({ok: true, slug})
    }
    if (path === '/api/kosha/stop') {
      const slug = clean(b.slug, 80)
      const d = await query(env, '*[_type == "koshaJob" && slug == $s][0]{_id}', {s: slug})
      if (!d) return json({error: 'Kosha not found'}, 404)
      await mutate(env, [{patch: {id: d._id, set: {status: 'stopped', message: `Stopped by ${data.reviewer || 'a reviewer'}. Press "Resume" to continue.`, updatedAt: new Date().toISOString()}}}])
      return json({ok: true})
    }
    if (path === '/api/kosha/settings') {                                  // change how a book is read; optionally read some pages again
      const slug = clean(b.slug, 80)
      const d = await query(env, '*[_type == "koshaJob" && slug == $s][0]{_id, status, pdfFirst, pdfLast}', {s: slug})
      if (!d) return json({error: 'Kosha not found'}, 404)
      if (d.status === 'reading' || d.status === 'queued') return json({error: 'Pause the book first, then change its settings.'}, 409)
      const set = {workCode: clean(b.workCode, 20).toUpperCase(), layout: clean(b.layout, 600),
                   langAbbr: pairs(b.langAbbr, 'lang').filter((x) => LANG_RE.test(x.lang)), refAbbr: pairs(b.refAbbr, 'meaning'), updatedAt: new Date().toISOString()}
      const from = parseInt(b.rereadFrom, 10) || 0, to = parseInt(b.rereadTo, 10) || 0
      if (from || to) {
        if (!(from > 0 && to >= from) || to - from > 2000) return json({error: 'To read pages again give both a first and a last page (PDF page numbers, first <= last), or leave both empty.'}, 400)
        if (d.pdfFirst && (from < d.pdfFirst || (d.pdfLast && to > d.pdfLast))) return json({error: `This book is read from page ${d.pdfFirst} to ${d.pdfLast}.`}, 400)
        Object.assign(set, {rereadFrom: from, rereadTo: to, status: 'queued', message: `Waiting to read pages ${from}-${to} again`})
      }
      await mutate(env, [{patch: {id: d._id, set}}])
      if (from) await dispatch(env, {job: slug})
      return json({ok: true})
    }
    if (path === '/api/kosha/priority') {                                  // which book the importer reads first (1 high, 0 normal, -1 low)
      const slug = clean(b.slug, 80), pr = [-1, 0, 1].includes(Number(b.priority)) ? Number(b.priority) : 0
      const d = await query(env, '*[_type == "koshaJob" && slug == $s][0]{_id}', {s: slug})
      if (!d) return json({error: 'Kosha not found'}, 404)
      await mutate(env, [{patch: {id: d._id, set: {priority: pr}}}])
      return json({ok: true})
    }
    if (path === '/api/kosha/retry-skipped') {                             // read again only the pages the AI could not read
      const slug = clean(b.slug, 80)
      const d = await query(env, '*[_type == "koshaJob" && slug == $s][0]{_id, status, skippedPages}', {s: slug})
      if (!d) return json({error: 'Kosha not found'}, 404)
      if (d.status === 'reading' || d.status === 'queued') return json({error: 'Pause the book first (or wait until it is idle), then re-read the skipped pages.'}, 409)
      if (!(d.skippedPages || []).length) return json({error: 'This book has no skipped pages.'}, 400)
      await mutate(env, [{patch: {id: d._id, set: {retryPages: d.skippedPages, status: 'queued', message: `Waiting to re-read ${d.skippedPages.length} skipped pages`, updatedAt: new Date().toISOString()}}}])
      await dispatch(env, {job: slug})
      return json({ok: true})
    }
    if (path === '/api/kosha/pause') {                                     // like Stop, but the book is only put on hold: press Resume to go on
      const slug = clean(b.slug, 80)
      const d = await query(env, '*[_type == "koshaJob" && slug == $s][0]{_id, status}', {s: slug})
      if (!d) return json({error: 'Kosha not found'}, 404)
      if (d.status !== 'reading' && d.status !== 'queued') return json({error: 'Only a book that is reading or waiting can be paused.'}, 409)
      await mutate(env, [{patch: {id: d._id, set: {status: 'paused', message: `Paused by ${data.reviewer || 'a reviewer'}. Press "Resume" to continue.`, updatedAt: new Date().toISOString()}}}])
      return json({ok: true})
    }
    if (path === '/api/kosha/hide') {
      const slug = clean(b.slug, 80), hide = b.hidden !== false
      const d = await query(env, '*[_type == "koshaJob" && slug == $s][0]{_id}', {s: slug})
      if (!d) return json({error: 'Kosha not found'}, 404)
      const op = hide ? {set: {hidden: true, hiddenBy: data.reviewer || '', hiddenAt: new Date().toISOString()}} : {unset: ['hidden', 'hiddenBy', 'hiddenAt']}
      await mutate(env, [{patch: {id: d._id, ...op}}, {patch: {query: '*[_type == "glossaryDraft" && kosha == $k && status != "exported"]', params: {k: slug}, ...op}}])
      return json({ok: true})
    }
    if (path === '/api/kosha/remove') {
      const slug = clean(b.slug, 80)
      const d = await query(env, '*[_type == "koshaJob" && slug == $s][0]{_id, status}', {s: slug})
      if (!d) return json({error: 'Kosha not found'}, 404)
      if (d.status === 'reading' || d.status === 'queued') return json({error: 'Press Stop first, wait until it shows Stopped, then remove it.'}, 409)
      const kept = await query(env, 'count(*[_type == "glossaryDraft" && kosha == $k && status in ["approved", "exported"]])', {k: slug})
      if (kept > 0) return json({error: `${kept} drafts of this book are approved or exported, so it is not removed. Reject or reopen them first.`}, 409)
      await mutate(env, [
        {delete: {query: '*[_type == "glossaryDraft" && kosha == $k && status != "exported"]', params: {k: slug}}},
        {delete: {query: '*[_type == "koshaPage" && kosha == $k]', params: {k: slug}}},
        {delete: {id: d._id}},
      ])
      return json({ok: true})
    }
    if (path === '/api/kosha/continue') {
      const slug = clean(b.slug, 80)
      const d = await query(env, '*[_type == "koshaJob" && slug == $s][0]{_id, status}', {s: slug})
      if (!d) return json({error: 'Kosha not found'}, 404)
      await mutate(env, [{patch: {id: d._id, set: {status: 'queued', message: 'Waiting for the importer to start', updatedAt: new Date().toISOString()}}}])
      await dispatch(env, {job: slug})
      return json({ok: true})
    }
    return json({error: 'Not found'}, 404)
  } catch (e) { return json({error: String(e.message || e).slice(0, 300)}, 500) }
}
