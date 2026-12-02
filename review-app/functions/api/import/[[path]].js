// "Add book" API (Cloudflare Pages Function). Sign-in is enforced by functions/_middleware.js.
//
//   POST /api/import?name=..&language=..&code=..&filename=..   body = the raw PDF file (Content-Type: application/pdf)
//        -> the PDF is stored as a file in Sanity assets, then the "PDF import" GitHub workflow is started with its link
//   POST /api/import      JSON {url, name, language, code}      -> the workflow is started with that link
//   GET  /api/import/runs                                       -> the last runs of the workflow (status + link to the log)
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

  if (request.method !== 'POST' || path !== '/api/import') return json({error: 'Not found'}, 404)

  const ctype = (request.headers.get('content-type') || '').toLowerCase()
  try {
    let bookUrl = '', name = '', language = '', code = ''
    if (ctype.startsWith('application/pdf')) {
      name = clean(url.searchParams.get('name'), 120)
      language = clean(url.searchParams.get('language'), 40) || 'Hindi'
      code = clean(url.searchParams.get('code'), 40).toUpperCase().replace(/[^A-Z0-9_]/g, '')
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
      if (!/^https?:\/\//i.test(bookUrl)) return json({error: 'The link must start with http:// or https://'}, 400)
      if (!name) return json({error: 'Give the book a name first.'}, 400)
    }
    await dispatch(env, {url: bookUrl, name, language, code})
    return json({ok: true, started: name, by: data.reviewer || '', source: bookUrl})
  } catch (e) {
    return json({error: String(e.message || e)}, 500)
  }
}
