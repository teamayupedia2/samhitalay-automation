// "PDF links" notebook API (floating button in the review app). Sign-in is enforced by functions/_middleware.js.
//   GET  /api/links                 -> {links: [...]}   every saved link, newest first
//   POST /api/links/save   JSON {id?, subject, book, url, note, added}   create (no id) or update
//   POST /api/links/delete JSON {id}
// Stored as `pdfLink` documents in the same Sanity project as the chapters (SANITY_PROJECT_ID / SANITY_TOKEN).
import {json} from '../../../lib/session.js'

const ID_RE = /^pdflink-[a-f0-9]{16}$/
const base = (env) => `https://${env.SANITY_PROJECT_ID}.api.sanity.io/v2024-01-01/data`
const ds = (env) => env.SANITY_DATASET || 'production'
const auth = (env) => ({Authorization: `Bearer ${env.SANITY_TOKEN}`, 'Content-Type': 'application/json'})
const clean = (s, n) => String(s || '').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, ' ').trim().slice(0, n)

async function query(env, q, params = {}) {
  const r = await fetch(`${base(env)}/query/${ds(env)}`, {method: 'POST', headers: auth(env), body: JSON.stringify({query: q, params})})
  const j = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(j.error?.description || j.message || `Sanity ${r.status}`)
  return j.result
}
async function mutate(env, mutations) {
  const r = await fetch(`${base(env)}/mutate/${ds(env)}`, {method: 'POST', headers: auth(env), body: JSON.stringify({mutations})})
  const j = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(j.error?.description || j.message || `Sanity ${r.status}`)
}
const newId = () => 'pdflink-' + [...crypto.getRandomValues(new Uint8Array(8))].map((b) => b.toString(16).padStart(2, '0')).join('')

export async function onRequest({request, env, data}) {
  const need = ['SANITY_PROJECT_ID', 'SANITY_TOKEN'].filter((k) => !env[k])
  if (need.length) return json({error: `Setup problem: ${need.join(', ')} not set in Cloudflare Pages.`}, 500)
  const path = new URL(request.url).pathname.replace(/\/+$/, '')
  try {
    if (request.method === 'GET' && path === '/api/links') {
      const links = await query(env, `*[_type == "pdfLink"] | order(_createdAt desc)[0...2000]
        {"id": _id, subject, book, url, note, added, addedBy, editedBy, "at": _createdAt, "upd": _updatedAt}`)
      return json({links})
    }
    if (request.method === 'POST' && path === '/api/links/save') {
      const b = await request.json().catch(() => ({}))
      const url = clean(b.url, 1000)
      if (!/^https?:\/\/\S+$/i.test(url)) return json({error: 'The link must start with http:// or https://'}, 400)
      const f = {subject: clean(b.subject, 80) || 'Others', book: clean(b.book, 160), url, note: clean(b.note, 3000), added: !!b.added}
      if (!f.book) return json({error: 'Write the book name.'}, 400)
      if (b.id) {
        if (!ID_RE.test(b.id)) return json({error: 'Bad id'}, 400)
        await mutate(env, [{patch: {id: b.id, set: {...f, editedBy: data.reviewer}}}])
        return json({ok: true, id: b.id})
      }
      const id = newId()
      await mutate(env, [{create: {_id: id, _type: 'pdfLink', ...f, addedBy: data.reviewer}}])
      return json({ok: true, id})
    }
    if (request.method === 'POST' && path === '/api/links/delete') {
      const b = await request.json().catch(() => ({}))
      if (!ID_RE.test(b.id || '')) return json({error: 'Bad id'}, 400)
      await mutate(env, [{delete: {id: b.id}}])
      return json({ok: true})
    }
  } catch (err) {
    return json({error: String(err.message || err).slice(0, 300)}, 500)
  }
  return json({error: 'Not found'}, 404)
}
