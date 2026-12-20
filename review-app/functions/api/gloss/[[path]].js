// Glossary draft review API (Cloudflare Pages Function). Lives next to api/[[path]].js, which hands /api/gloss/* to it.
// Sign-in is enforced by functions/_middleware.js (data.reviewer = signed-in name).
//
//   GET  /api/gloss/list?status=pending|approved|rejected|exported|all&q=<word start>&agent=ok|check|none
//        -> {items, counts}   (60 drafts, most used first; each item has `dups` = other drafts of the same word)
//   GET  /api/gloss/lookup?lemma=<word>      -> {lemma, glossary: [...], drafts: [...]}   what a "see <word>" points to
//   POST /api/gloss/decide  JSON {id, action: approve|reject|reopen, entry?: {pos, linga, translations}, crossRef?, reason?}
//   GET  /api/gloss/facets                   -> koshas that have visible drafts, with counts per status
//   GET  /api/gloss/list also takes kosha=<slug>|_none, kind=new|add, pos=<part of speech>, limit<=200, offset
//   POST /api/gloss/bulk    JSON {action: 'decide-ids', to: approve|reject|reopen, ids: [...]}  or  {action: 'decide-filter', to, filter: {kosha, kind, pos, agent, q}}
//   POST /api/gloss/bulk    JSON {action: 'approve-agent-ok', limit?}    approves the drafts the review agent found right (a human clicks once)
//   GET  /api/gloss/agent-stats              -> how often the agent and the human reviewers agreed
//
// The drafts are `glossaryDraft` documents in the KOSHALAYA Sanity project (written by job/glossary_ai_daily.py and
// job/kosha_pages.py; the `agent` field is written by job/review_agent.py). Variables (Cloudflare Pages > Settings > Variables and secrets):
//   KOSHALAYA_PROJECT_ID (Text), KOSHALAYA_TOKEN (Secret, an Editor token of the Koshalaya project), optional KOSHALAYA_DATASET,
//   optional GLOSS_AGENT_MIN (default 0.9: the confidence an "agent OK" draft needs for the bulk approve).
import {json} from '../../../lib/session.js'

const POS = ['noun', 'pronoun', 'adjective', 'numeral', 'verb', 'participle', 'indeclinable', 'upasarga', 'nipata', 'dhatu', 'compound', 'prefix', 'suffix', 'other']
const LINGA = ['masculine', 'feminine', 'neuter', 'any']
const LANG_RE = /^[a-z]{2,3}$/
const ID_RE = /^gdraft-[a-f0-9]{16}$/
const STATUSES = ['pending', 'approved', 'rejected', 'exported']
const NOMEAN = '(!defined(entry.translations.en) && !defined(entry.translations.hi) && !defined(entry.translations.mr) && !defined(entry.senses[0].translations))'
const NOGENDER = '(entry.pos == "noun" && (!defined(entry.linga) || entry.linga == ""))'
const guessLinga = (w) => {                                                // gender from the way the headword ends: only a hint
  const s = String(w || '').replace(/[^\u0900-\u097f]/g, '')
  if (/\u092e\u094d$/.test(s)) return 'neuter'
  if (/[\u093e\u0940\u0942]$/.test(s)) return 'feminine'
  if (/\u0903$/.test(s)) return 'masculine'
  return null
}
const FIELDS = '_id, _rev, status, kind, lemma, lemmaRoman, entryId, entry, timesUsed, contexts, source, kosha, rawText, reviewedBy, reviewedAt, editedBy, agent, crossRef, autoDecided, approvedVia, expert, lingaGuessed'

const base = (env) => `https://${env.KOSHALAYA_PROJECT_ID}.api.sanity.io/v2024-01-01/data`
const ds = (env) => env.KOSHALAYA_DATASET || 'production'
const auth = (env) => ({Authorization: `Bearer ${env.KOSHALAYA_TOKEN}`, 'Content-Type': 'application/json'})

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

const meanings = (v) => (Array.isArray(v) ? v : []).map((x) => String(x).replace(/\s+/g, ' ').trim().slice(0, 90)).filter(Boolean).slice(0, 8)
const dev = (s) => (String(s || '').match(/[\u0900-\u0963]/g) || []).join('')            // the stored lemmas hold these letters only
const variants = (l) => { const x = dev(l); const out = x ? [x] : []; if (x.endsWith('\u094d') && x.length > 2) out.push(x.slice(0, -1)); return out }
const list = (v) => (Array.isArray(v) ? v.map(String) : typeof v === 'string' ? v.split(/[,;]/).map((s) => s.trim()) : []).filter(Boolean)

// meanings of an entry or a draft whichever shape it has: translations, else the senses' translations
function meaningsOf(x) {
  const out = {}
  const add = (tr) => { for (const [k, v] of Object.entries(tr || {})) if (LANG_RE.test(k)) { const l = list(v); if (l.length) out[k] = [...new Set([...(out[k] || []), ...l])].slice(0, 12) } }
  add(x?.translations)
  for (const s of x?.senses || []) add(s?.translations)
  return out
}

// the filters of the list, shared by the list and by "approve/reject everything that matches"
function filterConds(sp, status, q) {
  const conds = ['_type == "glossaryDraft"', 'hidden != true']          // drafts of a kosha with "Hide drafts" ticked never show here
  const params = {}
  if (status !== 'all') { conds.push('status == $s'); params.s = status }
  if (q) { conds.push('lemma >= $a && lemma < $b'); params.a = q; params.b = q + '\uffff' }
  const agent = sp.get('agent')
  if (agent === 'ok') conds.push('agent.verdict == "ok"')
  else if (agent === 'check') conds.push('agent.verdict in ["check", "fix", "reject"]')
  else if (agent === 'none') conds.push('!defined(agent.verdict)')
  const cmin = Math.min(Math.max(parseInt(sp.get('cmin'), 10) || 0, 0), 100)           // agent confidence range in % (0-100 = no filter)
  const cmax = Math.min(Math.max(sp.get('cmax') === null || sp.get('cmax') === '' ? 100 : (parseInt(sp.get('cmax'), 10) || 0), 0), 100)
  if (cmin > 0 || cmax < 100) {
    conds.push('defined(agent.confidence) && agent.confidence >= $cmin && agent.confidence <= $cmax')
    params.cmin = cmin / 100; params.cmax = cmax / 100 + 0.00001
  }
  const kosha = String(sp.get('kosha') || '').slice(0, 120)
  if (kosha === '_none') conds.push('!defined(kosha)')
  else if (kosha) { conds.push('kosha == $k'); params.k = kosha }
  const kind = sp.get('kind')
  if (kind === 'new' || kind === 'add') { conds.push(kind === 'add' ? 'kind == "add"' : 'kind != "add"') }
  const pos = sp.get('pos')
  if (pos && POS.includes(pos)) { conds.push('entry.pos == $pos'); params.pos = pos }
  const linga = sp.get('linga')                                          // 'none' = no gender set yet
  if (linga === 'none') conds.push('(!defined(entry.linga) || entry.linga == "")')
  else if (linga && LINGA.includes(linga)) { conds.push('entry.linga == $linga'); params.linga = linga }
  const quality = sp.get('quality')
  if (quality === 'nomeaning') conds.push(NOMEAN)
  else if (quality === 'unusable') conds.push('agent.verdict == "reject"')
  else if (quality === 'expert') conds.push('expert == true')
  else if (quality === 'guessed') conds.push('lingaGuessed == true')
  const verdicts = String(sp.get('verdicts') || '').split(',').filter((v) => ['ok', 'check', 'fix', 'reject', 'none'].includes(v))
  if (verdicts.length) {
    const vc = []
    const named = verdicts.filter((v) => v !== 'none')
    if (named.length) { vc.push('agent.verdict in $vds'); params.vds = named }
    if (verdicts.includes('none')) vc.push('!defined(agent.verdict)')
    conds.push('(' + vc.join(' || ') + ')')
  }
  for (const m of String(sp.get('missing') || '').split(',')) {
    if (m === 'en' || m === 'hi' || m === 'mr') conds.push(`((!defined(entry.translations.${m}) || count(entry.translations.${m}) == 0) && !defined(entry.senses[defined(translations.${m}) && count(translations.${m}) > 0][0]))`)
    else if (m === 'refs') conds.push('!defined(entry.references[0])')
    else if (m === 'gender') conds.push('(!defined(entry.linga) || entry.linga == "")')
    else if (m === 'fix') conds.push('(defined(agent.fixed) && fixApplied != true)')
  }
  const tmin = parseInt(sp.get('tmin'), 10)
  if (tmin > 0) { conds.push('coalesce(timesUsed, 0) >= $tmin'); params.tmin = tmin }
  const tmaxRaw = sp.get('tmax')
  if (tmaxRaw !== null && tmaxRaw !== '' && parseInt(tmaxRaw, 10) >= 0) { conds.push('coalesce(timesUsed, 0) <= $tmax'); params.tmax = parseInt(tmaxRaw, 10) }
  const by = String(sp.get('by') || '').slice(0, 120)
  if (by) { conds.push('reviewedBy == $by'); params.by = by }
  const DATE_RE = /^\d{4}-\d{2}-\d{2}$/
  const dFrom = sp.get('from'), dTo = sp.get('to')
  if (dFrom && DATE_RE.test(dFrom)) { conds.push('reviewedAt >= $df'); params.df = dFrom }
  if (dTo && DATE_RE.test(dTo)) {
    const t = Date.parse(dTo + 'T00:00:00Z')
    if (!isNaN(t)) { conds.push('reviewedAt < $dt'); params.dt = new Date(t + 86400000).toISOString().slice(0, 10) }
  }
  if (sp.get('skipnl') === '1') conds.push('!' + NOGENDER)               // bulk approve leaves nouns without gender alone
  return {conds, params}
}
const chunk = (a, n) => { const o = []; for (let i = 0; i < a.length; i += n) o.push(a.slice(i, i + n)); return o }
const decideSet = (to, who, now, reason) => to === 'approved' ? {status: 'approved', reviewedBy: who, reviewedAt: now, approvedVia: 'bulk-select'}
  : to === 'rejected' ? {status: 'rejected', reviewedBy: who, reviewedAt: now, ...(reason ? {rejectReason: String(reason).slice(0, 80)} : {})}
  : {status: 'pending', reviewedBy: who, reviewedAt: now, autoDecided: false}

// ---- filter helpers (v2) ----
const SORTS = {
  used: 'timesUsed desc, lemma asc',
  conf_hi: 'coalesce(agent.confidence, -1) desc, timesUsed desc, lemma asc',
  conf_lo: 'coalesce(agent.confidence, 2) asc, timesUsed desc, lemma asc',
  alpha: 'lemma asc',
  recent: 'coalesce(reviewedAt, "") desc, lemma asc',
}
// the extra filters sent inside a bulk "filter" object -> query-string form that filterConds reads
const addExtra = (sp, f) => {
  for (const k of ['verdicts', 'missing', 'tmin', 'tmax', 'by', 'from', 'to']) {
    const v = f[k]
    if (v === undefined || v === null || v === '' || (Array.isArray(v) && !v.length)) continue
    sp.set(k, Array.isArray(v) ? v.join(',') : String(v))
  }
  return sp
}

export async function onRequest({request, env, data}) {
  const miss = ['KOSHALAYA_PROJECT_ID', 'KOSHALAYA_TOKEN'].filter((k) => !env[k])
  if (miss.length) return json({error: `Setup problem: ${miss.join(', ')} not set in Cloudflare Pages (see GLOSSARY-AI.md).`}, 500)
  const url = new URL(request.url)
  const path = url.pathname.replace(/\/+$/, '')
  const minConf = Number(env.GLOSS_AGENT_MIN) > 0 ? Number(env.GLOSS_AGENT_MIN) : 0.9
  try {
    if (request.method === 'GET' && path === '/api/gloss/list') {
      const s = url.searchParams.get('status')
      const status = s === 'all' || STATUSES.includes(s) ? s : 'pending'
      const q = dev(url.searchParams.get('q'))
      const agent = url.searchParams.get('agent')
      const {conds, params} = filterConds(url.searchParams, status, q)
      const limit = Math.min(Math.max(parseInt(url.searchParams.get('limit'), 10) || 60, 20), 200)
      const offset = Math.max(parseInt(url.searchParams.get('offset'), 10) || 0, 0)
      const total = await query(env, `count(*[${conds.join(' && ')}])`, params)
      const items = await query(env, `*[${conds.join(' && ')}] | order(${SORTS[url.searchParams.get('sort')] || SORTS.used})[${offset}...${offset + limit}]{${FIELDS}}`, params)
      const lemmas = [...new Set(items.map((x) => x.lemma).filter(Boolean))]
      const same = lemmas.length ? await query(env, '*[_type == "glossaryDraft" && hidden != true && lemma in $l]{_id, lemma, status, source}', {l: lemmas}) : []
      for (const it of items) it.dups = same.filter((x) => x.lemma === it.lemma && x._id !== it._id)
      const H = '_type == "glossaryDraft" && hidden != true'
      const P = `${H} && status == "pending"`
      const counts = await query(env, `{"pending": count(*[${P}]), "approved": count(*[${H} && status == "approved"]),
        "rejected": count(*[${H} && status == "rejected"]), "exported": count(*[${H} && status == "exported"]),
        "agentOk": count(*[${P} && agent.verdict == "ok"]), "agentCheck": count(*[${P} && agent.verdict in ["check", "fix", "reject"]]),
        "agentNone": count(*[${P} && !defined(agent.verdict)])}`)
      const sp2 = new URLSearchParams(url.searchParams); sp2.delete('verdicts')                 // counts for the "Agent says" boxes: every other filter applies
      const f2 = filterConds(sp2, status, q)
      const sp3 = new URLSearchParams(url.searchParams); sp3.delete('cmin'); sp3.delete('cmax')   // histogram: every filter except the confidence range
      const f3 = filterConds(sp3, status, q)
      const bins = Array.from({length: 10}, (_, i) => `"b${i}": count(*[${f3.conds.join(' && ')} && agent.confidence >= ${(i / 10).toFixed(1)} && agent.confidence ${i === 9 ? '<=' : '<'} ${((i + 1) / 10).toFixed(1)}])`)
      const W2 = f2.conds.join(' && ')
      const [verdictCounts, hr, mu] = await Promise.all([
        query(env, `{"ok": count(*[${W2} && agent.verdict == "ok"]), "check": count(*[${W2} && agent.verdict == "check"]), "fix": count(*[${W2} && agent.verdict == "fix"]), "reject": count(*[${W2} && agent.verdict == "reject"]), "none": count(*[${W2} && !defined(agent.verdict)])}`, f2.params),
        query(env, `{${bins.join(', ')}}`, f3.params),
        query(env, 'math::max(*[_type == "glossaryDraft" && hidden != true].timesUsed)'),
      ])
      const confHist = Array.from({length: 10}, (_, i) => (hr && hr['b' + i]) || 0)
      const maxUsed = mu || 0
      return json({items, counts, total, offset, limit, verdictCounts, confHist, maxUsed})
    }

    if (request.method === 'GET' && path === '/api/gloss/lookup') {
      const lemma = dev(url.searchParams.get('lemma'))
      if (!lemma) return json({error: 'No word'}, 400)
      const v = variants(lemma)
      const pages = await query(env, `*[_type == "glossaryPage" && !(_id in path("drafts.**"))]{"e": entries[lemma in $l]{entryId, lemma, pos, grammar, linga, translations, "senses": senses[]{translations}}}`, {l: v}).catch(() => [])
      const glossary = []
      for (const p of pages || []) for (const e of p.e || []) glossary.push({entryId: e.entryId, lemma: e.lemma, pos: e.pos || '', linga: e.linga || e.grammar?.linga || '', translations: meaningsOf(e)})
      const drafts = (await query(env, '*[_type == "glossaryDraft" && hidden != true && lemma in $l]{_id, status, kind, source, lemma, entry}', {l: v})).map((d) => ({
        _id: d._id, status: d.status, kind: d.kind, source: d.source || '', lemma: d.lemma, pos: d.entry?.pos || '', linga: d.entry?.linga || '', translations: meaningsOf(d.entry),
      }))
      return json({lemma, glossary, drafts})
    }

    if (request.method === 'POST' && path === '/api/gloss/decide') {
      const b = await request.json().catch(() => ({}))
      if (!ID_RE.test(b.id || '')) return json({error: 'Bad id'}, 400)
      if (b.action === 'gender-ok') {                                            // the reviewer looked at a guessed gender and it is right
        const x = await query(env, '*[_id == $id][0]{_id}', {id: b.id})
        if (!x) return json({error: 'Draft not found'}, 404)
        await mutate(env, [{patch: {id: x._id, unset: ['lingaGuessed']}}])
        return json({ok: true})
      }
      if (b.action === 'rename') {                                               // correct the headword of a draft that is still in To review
        const x = await query(env, '*[_id == $id][0]{_id, _rev, status, kind, lemma, lemmaEdited}', {id: b.id})
        if (!x) return json({error: 'Draft not found'}, 404)
        if (x.status !== 'pending') return json({error: 'Only a draft in To review can get a new word.'}, 409)
        if (x.kind === 'add') return json({error: 'This draft adds to an existing term; its word cannot be changed here.'}, 409)
        const w = dev(b.lemma)
        if (!w || w.length > 60) return json({error: 'Type the word in Devanagari.'}, 400)
        if (w === x.lemma) return json({ok: true, lemma: w})
        await mutate(env, [{patch: {id: x._id, ifRevisionID: x._rev, set: {lemma: w, lemmaEdited: x.lemmaEdited || x.lemma, editedBy: data.reviewer}, unset: ['lemmaRoman']}}])
        return json({ok: true, lemma: w})
      }
      if (b.action === 'expert' || b.action === 'unexpert') {                  // "needs expert": the draft stays in To review, only flagged
        const x = await query(env, '*[_id == $id][0]{_id, _rev, status}', {id: b.id})
        if (!x) return json({error: 'Draft not found'}, 404)
        if (x.status === 'exported') return json({error: 'Already exported; it cannot be changed here.'}, 409)
        await mutate(env, [{patch: {id: x._id, ifRevisionID: x._rev, ...(b.action === 'expert' ? {set: {expert: true, expertBy: data.reviewer}} : {unset: ['expert', 'expertBy']})}}])
        return json({ok: true})
      }
      const status = {approve: 'approved', reject: 'rejected', reopen: 'pending'}[b.action]
      if (!status) return json({error: 'Bad action'}, 400)
      const d = await query(env, '*[_id == $id][0]{_id, _rev, status, entry}', {id: b.id})
      if (!d) return json({error: 'Draft not found'}, 404)
      if (d.status === 'exported') return json({error: 'Already exported; it cannot be changed here.'}, 409)
      const set = {status, reviewedBy: data.reviewer, reviewedAt: new Date().toISOString()}
      const unset = []
      if (status === 'pending') { set.autoDecided = false; unset.push('approvedVia', 'rejectReason') }
      if (status === 'approved') unset.push('lingaGuessed')    // back to the queue: whoever decided before, a human decides now
      if (status === 'rejected' && b.reason) set.rejectReason = String(b.reason).slice(0, 80)
      const e = b.entry
      if (e && typeof e === 'object' && status === 'approved') {
        let changed = false
        if (e.pos !== undefined && POS.includes(e.pos) && e.pos !== d.entry?.pos) { set['entry.pos'] = e.pos; changed = true }
        if (e.linga !== undefined && (e.linga === '' || LINGA.includes(e.linga)) && (e.linga || '') !== (d.entry?.linga || '')) { set['entry.linga'] = e.linga; changed = true }
        if (e.translations && typeof e.translations === 'object') {
          const tr = {}
          for (const [k, v] of Object.entries(e.translations)) if (LANG_RE.test(k)) { const m = meanings(v); if (m.length) tr[k] = m }
          if (JSON.stringify(tr) !== JSON.stringify(d.entry?.translations || {})) { set['entry.translations'] = tr; changed = true }
        }
        if (changed) set.editedBy = data.reviewer
      }
      const cr = dev(b.crossRef)                                                                           // "the meanings were copied from this entry"
      if (cr && cr.length <= 40 && status === 'approved') set.crossRef = cr
      const patch = {id: d._id, ifRevisionID: d._rev, set}
      if (unset.length) patch.unset = unset
      await mutate(env, [{patch}])
      return json({ok: true})
    }

    if (request.method === 'GET' && path === '/api/gloss/facets') {          // which koshas / sources have visible drafts (hidden ones are left out)
      const rows = await query(env, '*[_type == "glossaryDraft" && hidden != true]{kosha, source, status}')
      const m = new Map()
      for (const r of rows) {
        const key = r.kosha || '_none'
        const o = m.get(key) || {kosha: key, source: r.source || '', pending: 0, approved: 0, rejected: 0, exported: 0}
        if (r.status in o) o[r.status]++
        m.set(key, o)
      }
      return json({koshas: [...m.values()].sort((a, b) => b.pending - a.pending), reviewers: ((await query(env, 'array::unique(*[_type == "glossaryDraft" && defined(reviewedBy)].reviewedBy)')) || []).filter(Boolean).sort()})
    }

    if (request.method === 'POST' && path === '/api/gloss/bulk') {
      const b = await request.json().catch(() => ({}))
      const to = {approve: 'approved', reject: 'rejected', reopen: 'pending'}[b.to]
      if (b.action === 'decide-ids' && to) {                                   // the ticked cards
        const ids = (Array.isArray(b.ids) ? b.ids : []).filter((x) => ID_RE.test(x || '')).slice(0, 200)
        const skip = to === 'approved' && b.skipNoGender ? ' && !' + NOGENDER : ''
        const rows = ids.length ? await query(env, '*[_id in $ids && _type == "glossaryDraft" && status != "exported"' + skip + ']{_id, _rev}', {ids}) : []
        const now = new Date().toISOString()
        for (const part of chunk(rows, 100)) await mutate(env, part.map((r) => ({patch: {id: r._id, ifRevisionID: r._rev, set: decideSet(to, data.reviewer, now, b.reason || 'bulk'), ...(to === 'pending' ? {unset: ['approvedVia', 'rejectReason']} : {})}})))
        return json({ok: true, done: rows.length, skipped: ids.length - rows.length, ids: rows.map((r) => r._id)})
      }
      if (b.action === 'apply-fix-filter') {                  // write the agent's suggested fix into every matching draft (they stay in To review), 100 per call
        const f = b.filter || {}
        const sp = addExtra(new URLSearchParams({kosha: f.kosha || '', kind: f.kind || '', pos: f.pos || '', agent: f.agent || '', linga: f.linga || '', quality: f.quality || '', cmin: String(f.cmin || 0), cmax: String(f.cmax === undefined ? 100 : f.cmax)}), f)
        const {conds, params} = filterConds(sp, 'pending', dev(f.q))
        conds.push('defined(agent.fixed)', 'fixApplied != true')
        const rows = await query(env, `*[${conds.join(' && ')}][0...100]{_id, _rev, entry, "fx": agent.fixed}`, params)
        const now = new Date().toISOString()
        const muts = []
        for (const r of rows) {
          const fx = r.fx || {}
          const set = {fixApplied: true, fixAppliedAt: now, editedBy: data.reviewer, fixPrev: {pos: r.entry?.pos || null, linga: r.entry?.linga || null, translations: r.entry?.translations || {}}}
          const unset = []
          if (fx.pos && POS.includes(fx.pos)) set['entry.pos'] = fx.pos
          if (fx.linga !== undefined && (fx.linga === '' || LINGA.includes(fx.linga))) { set['entry.linga'] = fx.linga; if (fx.linga) unset.push('lingaGuessed') }
          if (fx.translations && typeof fx.translations === 'object') {
            const tr = {}
            for (const [k, v] of Object.entries(fx.translations)) if (LANG_RE.test(k)) { const m = meanings(list(v)); if (m.length) tr[k] = m }
            if (Object.keys(tr).length) set['entry.translations'] = tr
          }
          muts.push({patch: {id: r._id, ifRevisionID: r._rev, set, ...(unset.length ? {unset} : {})}})
        }
        for (const part of chunk(muts, 100)) await mutate(env, part)
        const remaining = await query(env, `count(*[${conds.join(' && ')}])`, params)
        return json({ok: true, done: rows.length, remaining})
      }
      if (b.action === 'decide-filter' && (to === 'approved' || to === 'rejected')) {   // everything the filters match (To review only), 200 per call
        const f = b.filter || {}
        const sp = new URLSearchParams({kosha: f.kosha || '', kind: f.kind || '', pos: f.pos || '', agent: f.agent || '', linga: f.linga || '', quality: f.quality || '', cmin: String(f.cmin || 0), cmax: String(f.cmax === undefined ? 100 : f.cmax), skipnl: f.skipnl ? '1' : ''})
        addExtra(sp, f)
        const {conds, params} = filterConds(sp, 'pending', dev(f.q))
        const rows = await query(env, `*[${conds.join(' && ')}][0...200]{_id, _rev}`, params)
        const now = new Date().toISOString()
        for (const part of chunk(rows, 100)) await mutate(env, part.map((r) => ({patch: {id: r._id, ifRevisionID: r._rev, set: decideSet(to, data.reviewer, now, 'bulk')}})))
        const remaining = await query(env, `count(*[${conds.join(' && ')}])`, params)
        return json({ok: true, done: rows.length, remaining, ids: rows.map((r) => r._id)})
      }
      if (b.action !== 'approve-agent-ok') return json({error: 'Bad action'}, 400)
      const limit = Math.min(Math.max(parseInt(b.limit, 10) || 25, 1), 50)
      const rows = await query(env, `*[_type == "glossaryDraft" && status == "pending" && agent.verdict == "ok" && agent.confidence >= $c && agent.audit != true && !${NOGENDER}][0...${limit}]{_id, _rev}`, {c: minConf})
      const now = new Date().toISOString()
      if (rows.length) await mutate(env, rows.map((r) => ({patch: {id: r._id, ifRevisionID: r._rev, set: {status: 'approved', reviewedBy: data.reviewer, reviewedAt: now, approvedVia: 'agent-ok-bulk'}}})))
      return json({ok: true, approved: rows.length, ids: rows.map((r) => r._id)})
    }

    if (request.method === 'GET' && path === '/api/gloss/expert-list') {      // everything marked "needs expert", for a CSV file
      const rows = (await query(env, '*[_type == "glossaryDraft" && hidden != true && expert == true && status != "exported"] | order(lemma asc)[0...2000]{lemma, status, kind, source, "page": rawText[0].page, "pos": entry.pos, "linga": entry.linga, "tr": entry.translations, "printed": rawText[0].text, "by": expertBy}')) || []
      const j = (v) => (Array.isArray(v) ? v.join('; ') : String(v || ''))
      return json({rows: rows.map((x) => ({lemma: x.lemma, status: x.status, kind: x.kind, source: x.source, page: x.page, pos: x.pos, linga: x.linga, en: j(x.tr && x.tr.en), hi: j(x.tr && x.tr.hi), mr: j(x.tr && x.tr.mr), printed: x.printed, by: x.by}))})
    }
    if (request.method === 'POST' && path === '/api/gloss/backfill-gender') {  // gender for nouns that have none, from the ending; marked "guessed"; 300 per call
      const b = await request.json().catch(() => ({}))
      const st = b.status === 'pending' ? 'pending' : 'approved'
      const rows = (await query(env, `*[_type == "glossaryDraft" && hidden != true && status == $st && ${NOGENDER} && _id > $after] | order(_id asc)[0...300]{_id, _rev, lemma}`, {st, after: String(b.after || '')})) || []
      const todo = []
      for (const r of rows) { const g = guessLinga(r.lemma); if (g) todo.push({id: r._id, rev: r._rev, linga: g}) }
      for (const part of chunk(todo, 100)) await mutate(env, part.map((r) => ({patch: {id: r.id, ifRevisionID: r.rev, set: {'entry.linga': r.linga, lingaGuessed: true}}})))
      return json({ok: true, done: todo.length, after: rows.length ? rows[rows.length - 1]._id : '', finished: rows.length < 300})
    }
    if (path === '/api/gloss/agent-switch') {
      const swId = url.searchParams.get('which') === 'daily' ? 'glossDailySwitch' : 'glossAgentSwitch'                                  // pause / resume the review agent (the agent reads this document)
      if (request.method === 'POST') {
        const b = await request.json().catch(() => ({}))
        await mutate(env, [{createOrReplace: {_id: swId, _type: swId, paused: !!b.paused, by: data.reviewer || '', at: new Date().toISOString()}}])
        return json({ok: true, paused: !!b.paused})
      }
      const r = await query(env, '*[_id == $i][0]{paused, by, at}', {i: swId})
      return json({paused: !!(r && r.paused), by: (r && r.by) || '', at: (r && r.at) || ''})
    }
    if (request.method === 'GET' && path === '/api/gloss/preexport') {        // what is still wrong in the approved drafts
      const A = '_type == "glossaryDraft" && hidden != true && status == "approved"'
      const out = await query(env, `{"total": count(*[${A}]), "noMeaning": count(*[${A} && ${NOMEAN}]),
        "nounNoGender": count(*[${A} && ${NOGENDER}]), "expert": count(*[${A} && expert == true]), "guessed": count(*[${A} && lingaGuessed == true])}`)
      return json(out)
    }
    if (request.method === 'GET' && path === '/api/gloss/spotcheck') {         // random approved drafts, to see whether bulk approving let mistakes through
      const n = Math.min(Math.max(parseInt(url.searchParams.get('n'), 10) || 20, 5), 50)
      const H = '_type == "glossaryDraft" && hidden != true'
      const ids = (await query(env, `*[${H} && status == "approved"]._id`)) || []
      const pool = [...ids], pick = []
      while (pick.length < n && pool.length) pick.push(pool.splice(Math.floor(Math.random() * pool.length), 1)[0])
      const items = pick.length ? await query(env, `*[_id in $ids]{${FIELDS}}`, {ids: pick}) : []
      for (const it of items) it.dups = []
      const counts = await query(env, `{"pending": count(*[${H} && status == "pending"]), "approved": count(*[${H} && status == "approved"]),
        "rejected": count(*[${H} && status == "rejected"]), "exported": count(*[${H} && status == "exported"])}`)
      return json({items, counts, total: ids.length, offset: 0, limit: n, spot: true})
    }
    if (request.method === 'GET' && path === '/api/gloss/progress') {          // how fast the reviewers work (decisions by people, last 14 days)
      const since = new Date(Date.now() - 14 * 864e5).toISOString()
      const rows = (await query(env, '*[_type == "glossaryDraft" && hidden != true && status in ["approved", "rejected", "exported"] && reviewedAt > $s && autoDecided != true]{status, reviewedAt}', {s: since})) || []
      const byDay = {}
      for (const r of rows) {
        const k = String(r.reviewedAt).slice(0, 10)
        const o = byDay[k] || (byDay[k] = {approved: 0, rejected: 0})
        if (r.status === 'rejected') o.rejected++; else o.approved++
      }
      const days = Object.entries(byDay).sort().map(([day, v]) => ({day, ...v}))
      const pending = await query(env, 'count(*[_type == "glossaryDraft" && hidden != true && status == "pending"])')
      const last = days.slice(-7)
      const perDay = last.length ? Math.round(last.reduce((s, x) => s + x.approved + x.rejected, 0) / last.length) : 0
      return json({days, pending, perDay, etaDays: perDay ? Math.ceil(pending / perDay) : null})
    }
    if (request.method === 'GET' && path === '/api/gloss/agent-stats') {
      const rows = await query(env, '*[_type == "glossaryDraft" && defined(agent.verdict)]{status, "v": agent.verdict, "auto": autoDecided, "audit": agent.audit}')
      const st = {checked: rows.length, ok: 0, check: 0, humanDecided: 0, agree: 0, autoApproved: 0, autoRejected: 0, auditPending: 0}
      for (const r of rows) {
        if (r.v === 'ok') st.ok++; else st.check++
        if (r.auto && r.status === 'approved') st.autoApproved++
        if (r.auto && r.status === 'rejected') st.autoRejected++
        if (r.audit && r.status === 'pending') st.auditPending++
        const human = ['approved', 'rejected', 'exported'].includes(r.status) && !r.auto
        if (!human || !['ok', 'reject'].includes(r.v)) continue            // "check" and "fix" make no promise to compare with
        st.humanDecided++
        if ((r.v === 'ok') === (r.status !== 'rejected')) st.agree++
      }
      st.pct = st.humanDecided ? Math.round((100 * st.agree) / st.humanDecided) : null
      return json(st)
    }
  } catch (err) {
    return json({error: String(err.message || err).slice(0, 300)}, 500)
  }
  return json({error: 'Not found'}, 404)
}
