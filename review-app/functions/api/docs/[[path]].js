// Documents tab: count Koshalaya documents and free some. Sign-in: functions/_middleware.js
import {json} from '../../../lib/session.js'

const DONE = '_type == "glossaryDraft" && status in ["rejected", "exported"]'
const OLD = '_type == "glossaryPage" && !defined(group)'          // pages of the old letter layout
const TYPES = ['glossaryPage', 'chapterWords', 'glossaryDraft', 'koshaPageChunk', 'koshaPage', 'koshaJob', 'draftArchive']

export async function onRequest({request, env, data}) {
  const root = `https://${env.KOSHALAYA_PROJECT_ID}.api.sanity.io/v2024-01-01/data`
  const ds = env.KOSHALAYA_DATASET || 'production'
  const call = async (kind, body) => {
    const r = await fetch(`${root}/${kind}/${ds}`, {method: 'POST', body: JSON.stringify(body),
      headers: {Authorization: `Bearer ${env.KOSHALAYA_TOKEN}`, 'Content-Type': 'application/json'}})
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(j.error?.description || j.message || `Sanity ${r.status}`)
    return j.result
  }
  const q = (query) => call('query', {query})
  const path = new URL(request.url).pathname.replace(/\/+$/, '')
  try {
    if (request.method === 'GET' && path === '/api/docs/count') {
      const parts = TYPES.map((t) => `"${t}": count(*[_type == "${t}"])`)
      parts.push('"total": count(*[!(_id in path("_.**")) && !(_type match "system.*")])')
      for (const s of ['pending', 'approved', 'rejected', 'exported']) parts.push(`"draft_${s}": count(*[_type == "glossaryDraft" && status == "${s}"])`)
      parts.push(`"oldPages": count(*[${OLD}])`, '"newPages": count(*[_type == "glossaryPage" && defined(group)])')
      return json(await q(`{${parts.join(',')}}`))
    }
    if (request.method === 'POST' && path === '/api/docs/archive') {          // 100 drafts -> 1 document
      let rows = await q(`*[${DONE}] | order(_id asc)[0...100]`)
      let text = JSON.stringify(rows)
      while (text.length > 700000 && rows.length > 1) { rows = rows.slice(0, rows.length >> 1); text = JSON.stringify(rows) }
      if (rows.length < 2) return json({done: 0, remaining: 0})
      await call('mutate', {mutations: [                                       // one transaction: all or nothing
        ...rows.map((r) => ({delete: {id: r._id}})),
        {create: {_type: 'draftArchive', at: new Date().toISOString(), by: data.reviewer, count: rows.length,
          ids: rows.map((r) => r._id), lemmas: rows.map((r) => r.lemma || ''), data: text}},
      ]})
      return json({done: rows.length, remaining: await q(`count(*[${DONE}])`)})
    }
    if (path === '/api/docs/old-pages') {
      if (request.method === 'GET') return json({rows: await q(`*[${OLD}] | order(_id asc)[0...100]`)})
      if (!(await q('count(*[_type == "glossaryPage" && defined(group)])'))) return json({error: 'No new grouped pages yet, so the old ones are kept.'}, 409)
      const b = await request.json().catch(() => ({}))
      const ids = (Array.isArray(b.ids) ? b.ids : []).slice(0, 100)
      const ok = (await q(`*[${OLD}]._id`)).filter((i) => ids.includes(i))
      if (ok.length) await call('mutate', {mutations: ok.map((id) => ({delete: {id}}))})
      return json({done: ok.length})
    }
  } catch (err) {
    return json({error: String(err.message || err).slice(0, 300)}, 500)
  }
  return json({error: 'Not found'}, 404)
}
