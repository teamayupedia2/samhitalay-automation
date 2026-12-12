// "Book codes" API. Sign-in is enforced by functions/_middleware.js.
//   GET  /api/books                      every code: Studio list + codes found in Sanity, with counts and titles
//   POST /api/books/names  {code, titleEn, titleSa}   save the book's names on its granth-<CODE> document
//   POST /api/books/rename {old, new, apply}          start the "Rename a book code" workflow (apply=false = preview)
import {json} from '../../../lib/session.js'
import CATALOG from '../../../lib/granth-catalog.json'

const CODE_RE = /^[A-Z0-9_]{2,40}$/
const base = (env) => `https://${env.SANITY_PROJECT_ID}.api.sanity.io/v2024-01-01/data`
const ds = (env) => env.SANITY_DATASET || 'production'
const clean = (s, n) => String(s || '').replace(/[\u0000-\u001f]/g, ' ').trim().slice(0, n)

async function query(env, q) {
  const r = await fetch(`${base(env)}/query/${ds(env)}?${new URLSearchParams({query: q})}`, {headers: {Authorization: `Bearer ${env.SANITY_TOKEN}`}})
  if (!r.ok) throw new Error(`Sanity ${r.status}: ${(await r.text()).slice(0, 200)}`)
  return (await r.json()).result
}
async function mutate(env, mutations) {
  const r = await fetch(`${base(env)}/mutate/${ds(env)}`, {method: 'POST', headers: {Authorization: `Bearer ${env.SANITY_TOKEN}`, 'Content-Type': 'application/json'}, body: JSON.stringify({mutations})})
  if (!r.ok) throw new Error(`Sanity ${r.status}: ${(await r.text()).slice(0, 200)}`)
}

export async function onRequest({request, env, data}) {
  const path = new URL(request.url).pathname.replace(/\/+$/, '')
  const need = ['SANITY_PROJECT_ID', 'SANITY_TOKEN'].filter((k) => !env[k])
  if (need.length) return json({error: `Setup problem: ${need.join(', ')} not set in Cloudflare Pages.`}, 500)
  try {
    if (request.method === 'GET' && path === '/api/books') {
      const [chs, granths, jobs] = await Promise.all([
        query(env, '*[_type == "chapter"]{"code": samhitaCode, "draft": _id in path("drafts.**")}'),
        query(env, '*[_type == "granth"]{_id, code, titleEn, titleSa}'),
        query(env, '*[_type == "pdfImportJob"]{code, book}'),
      ])
      const rows = new Map()
      const row = (code) => { if (!rows.has(code)) rows.set(code, {code, titleEn: '', titleSa: '', inCatalog: false, chapters: 0, drafts: 0, hasGranth: false, jobs: []}); return rows.get(code) }
      for (const g of CATALOG.groups) for (const b of g.books) Object.assign(row(b.code), {titleEn: b.en, titleSa: b.sa, inCatalog: true, group: g.title})
      for (const c of chs) if (c.code) c.draft ? row(c.code).drafts++ : row(c.code).chapters++
      for (const g of granths) if (g.code) Object.assign(row(g.code), {hasGranth: true, ...(g.titleEn ? {titleEn: g.titleEn} : {}), ...(g.titleSa ? {titleSa: g.titleSa} : {})})
      for (const j of jobs) if (j.code && j.book) row(j.code).jobs.push(j.book)
      return json({books: [...rows.values()]})
    }
    if (request.method !== 'POST') return json({error: 'Not found'}, 404)
    const b = await request.json().catch(() => ({}))
    if (path === '/api/books/names') {
      const code = clean(b.code, 40).toUpperCase()
      if (!CODE_RE.test(code)) return json({error: 'Bad code'}, 400)
      const id = `granth-${code}`
      await mutate(env, [{createIfNotExists: {_id: id, _type: 'granth', code}}, {patch: {id, set: {titleEn: clean(b.titleEn, 200), titleSa: clean(b.titleSa, 200)}}}])
      return json({ok: true})
    }
    if (path === '/api/books/rename') {
      const old = clean(b.old, 40).toUpperCase(), nw = clean(b.new, 40).toUpperCase()
      if (!CODE_RE.test(old) || !CODE_RE.test(nw) || old === nw) return json({error: 'Codes: capital letters, digits and _ only (2-40 characters), and different from each other.'}, 400)
      const used = await query(env, `count(*[_type == "chapter" && samhitaCode == "${nw}"]) + count(*[_type == "granth" && code == "${nw}"])`)
      if (used) return json({error: `${nw} is already used by another book in Sanity.`}, 409)
      const need2 = ['GITHUB_TOKEN', 'GITHUB_REPO'].filter((k) => !env[k])
      if (need2.length) return json({error: `Setup problem: ${need2.join(', ')} not set in Cloudflare Pages.`}, 500)
      const r = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/rename-code.yml/dispatches`, {
        method: 'POST',
        headers: {Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'samhita-review'},
        body: JSON.stringify({ref: env.GITHUB_REF || 'main', inputs: {old, new: nw, apply: b.apply === true ? 'true' : 'false'}}),
      })
      if (r.status !== 204) return json({error: `GitHub said ${r.status}: ${(await r.text()).slice(0, 200)}`}, 502)
      return json({ok: true, by: data.reviewer || '', runs: `https://github.com/${env.GITHUB_REPO}/actions/workflows/rename-code.yml`})
    }
    return json({error: 'Not found'}, 404)
  } catch (e) { return json({error: String(e.message || e)}, 500) }
}
