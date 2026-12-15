import {useEffect, useState} from 'react'
import {findRefs, mergeTranslations} from './glossLib.js'

// "Glossary" tab: drafts for Koshalaya written by the daily glossary job and the kosha import.
// A reviewer checks the meanings, can change part of speech / gender / meanings, then Approve or Reject.
// Approved drafts are exported (Actions > "Glossary drafts" > mode export) as a patch for sanskrit_glossary.py.
//
// New here:
//  - "see कलोड्यम्" in an explanation: the word is a link; it shows what that entry has (glossary + drafts) with a button that copies its meanings.
//  - the same word drafted twice (two scans of one kosha): shown, with a one-click "Reject this one (duplicate)".
//  - a word search (finds the target of a "see" in any status).
//  - the review agent (job/review_agent.py in the Koshalaya repo): its verdict on every draft, "Use the agent's fix",
//    filters, and one click to approve everything it found right. Its agreement with the reviewers is shown on top.
// Data: /api/gloss/*  (functions/api/gloss/[[path]].js)
const POS = ['noun', 'pronoun', 'adjective', 'numeral', 'verb', 'participle', 'indeclinable', 'upasarga', 'nipata', 'dhatu', 'compound', 'prefix', 'suffix', 'other']
const LINGA = ['', 'masculine', 'feminine', 'neuter', 'any']
const LANG = {en: 'English', hi: 'Hindi', mr: 'Marathi', gu: 'Gujarati', ta: 'Tamil', te: 'Telugu', kn: 'Kannada', ml: 'Malayalam', bn: 'Bengali', la: 'Latin', sa: 'Sanskrit'}
const TABS = [['pending', 'To review'], ['approved', 'Approved'], ['rejected', 'Rejected'], ['exported', 'Exported']]
const AGENT_TABS = [['', 'All'], ['ok', 'Agent: looks right'], ['check', 'Agent: please check'], ['none', 'Not checked yet']]
const VERDICT = {ok: ['✔', 'Agent: looks right', '#e6f4ea'], check: ['⚠', 'Agent: please check', '#fff4d6'], fix: ['✎', 'Agent suggests a fix', '#e8f0fe'], reject: ['✖', 'Agent: probably not usable', '#fde7e7']}

const join = (a) => (Array.isArray(a) ? a.join(', ') : '')
const split = (s) => String(s || '').split(/[,;]/).map((x) => x.trim()).filter(Boolean)

// what a "see <word>" points to, asked once per word (the cache is cleared by "refresh")
const lookups = new Map()
const lookup = (api, lemma, fresh) => {
  if (fresh) lookups.delete(lemma)
  if (!lookups.has(lemma)) lookups.set(lemma, api(`/api/gloss/lookup?lemma=${encodeURIComponent(lemma)}`).catch((e) => { lookups.delete(lemma); throw e }))
  return lookups.get(lemma)
}

const meaningLine = (tr) => Object.entries(tr || {}).map(([k, v]) => `${LANG[k] || k}: ${join(v)}`).join(' | ')

function Target({target, api, canCopy, onCopy, onFind}) {
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  const load = (fresh) => { setData(null); setErr(''); lookup(api, target, fresh).then(setData).catch((x) => setErr(x.message)) }
  useEffect(() => { load(false) }, [target])
  if (err) return <div className="tag-no"><small>{err}</small></div>
  if (!data) return <div><small>Looking up {target}…</small></div>
  const rows = [
    ...data.glossary.map((g) => ({label: 'In your glossary', pos: g.pos, linga: g.linga, translations: g.translations})),
    ...data.drafts.map((x) => ({label: `Draft (${x.status})${x.source ? ' · ' + x.source : ''}`, pos: x.pos, linga: x.linga, translations: x.translations})),
  ]
  return (
    <div style={{background: '#faf6ee', padding: '6px 10px', margin: '6px 0', borderRadius: 6}}>
      {!rows.length && <div><small>“{target}” is not in your glossary and no draft has it yet. It may be spelled differently in the kosha.{' '}
        <a href="#" onClick={(x) => { x.preventDefault(); onFind(target) }}>Search the list for it</a></small></div>}
      {rows.map((r, i) => {
        const has = Object.keys(r.translations || {}).length > 0
        return (
          <div key={i} style={{margin: '4px 0'}}>
            <small><b>{target}</b> · {r.label}{r.pos ? ` · ${r.pos}` : ''}{r.linga ? ` · ${r.linga}` : ''}<br />{has ? meaningLine(r.translations) : 'no meanings yet (approve that draft first)'}</small>{' '}
            {canCopy && has && <button className="alt" onClick={() => onCopy(r, target)}>Copy these meanings here</button>}
          </div>
        )
      })}
      <small><a href="#" onClick={(x) => { x.preventDefault(); load(true) }}>refresh</a></small>
    </div>
  )
}

function AgentBox({d, editable, onUseFix}) {
  const a = d.agent
  if (!a || !VERDICT[a.verdict]) return null
  const [icon, label, bg] = VERDICT[a.verdict]
  const pct = typeof a.confidence === 'number' ? ` (${Math.round(a.confidence * 100)}%)` : ''
  return (
    <div style={{background: bg, padding: '6px 10px', margin: '6px 0', borderRadius: 6}}>
      <small><b>{icon} {label}</b>{pct}{d.autoDecided ? ' · decided by the agent' : ''}{a.audit ? ' · kept for a human spot check' : ''}
        {(a.reasons || []).length > 0 && <><br />{a.reasons.join(' · ')}</>}
        {a.model ? <><br /><i>{a.model}{a.at ? ` · ${String(a.at).slice(0, 10)}` : ''}</i></> : null}</small>
      {editable && a.fixed && <div style={{marginTop: 4}}><button className="alt" onClick={() => onUseFix(a.fixed)}>Use the agent’s fix</button></div>}
    </div>
  )
}

function Draft({d, status, onDone, api, post, onFind}) {
  const st = status === 'all' ? d.status : status
  const e = d.entry || {}
  const [pos, setPos] = useState(e.pos || 'noun')
  const [linga, setLinga] = useState(e.linga || '')
  const [tr, setTr] = useState(Object.fromEntries([...new Set([...Object.keys(e.translations || {}), 'en', 'hi', 'mr'])].map((k) => [k, join((e.translations || {})[k])])))
  const langs = [...new Set(['en', 'hi', 'mr', ...Object.keys(tr)])]
  const [crossRef, setCrossRef] = useState('')
  const [open, setOpen] = useState('')
  const [info, setInfo] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [raw, setRaw] = useState(false)
  const refs = findRefs(d)
  const editable = st === 'pending'
  const decide = async (action, extra = {}) => {
    setBusy(true); setErr('')
    try {
      const entry = action === 'approve' && editable
        ? {pos, linga, translations: Object.fromEntries(Object.entries(tr).map(([k, v]) => [k, split(v)]).filter(([, v]) => v.length))} : undefined
      await post('/api/gloss/decide', {id: d._id, action, entry, crossRef: action === 'approve' ? crossRef : undefined, ...extra})
      onDone(d._id)
    } catch (x) { setErr(x.message); setBusy(false) }
  }
  const copyFrom = (row, target) => {
    setTr((t) => mergeTranslations(t, row.translations))
    if (!linga && row.linga) setLinga(row.linga)
    setCrossRef(target)
    setInfo(`Meanings copied from ${target} (${row.label}). Check them, then approve.`)
  }
  const useFix = (f) => {
    if (f.pos && POS.includes(f.pos)) setPos(f.pos)
    if (f.linga !== undefined && LINGA.includes(f.linga)) setLinga(f.linga)
    setTr((t) => mergeTranslations(Object.fromEntries(Object.keys(t).map((k) => [k, ''])), f.translations))
    setInfo('The agent’s fix is in the boxes. Check it, then approve.')
  }
  const dups = d.dups || []
  return (
    <div className="card">
      <div><b style={{fontSize: '1.3em'}}>{d.lemma}</b> <small>{d.lemmaRoman}</small>{' '}
        <small>{d.kind === 'add' ? '· adds to an existing term' : '· new term'}{d.timesUsed ? ` · used ${d.timesUsed}×` : ''}{d.source && d.source !== 'auto-draft' ? ` · ${d.source}` : ''}
          {status === 'all' ? ` · ${d.status}` : ''}{d.crossRef ? ` · meanings from ${d.crossRef}` : ''}</small></div>
      {dups.length > 0 && (
        <div className="tag-no"><small>The same word is also drafted from: {dups.map((x) => `${x.source || 'another import'} (${x.status})`).join('; ')}.{' '}
          <a href="#" onClick={(x) => { x.preventDefault(); onFind(d.lemma) }}>Show them together</a>
          {editable && <> · <button className="alt" disabled={busy} onClick={() => decide('reject', {reason: 'duplicate'})}>Reject this one (duplicate)</button></>}</small></div>
      )}
      <AgentBox d={d} editable={editable} onUseFix={useFix} />
      {(d.contexts || []).map((c, i) => <div key={i}><small>{c.cite}: {c.text}</small></div>)}
      <div style={{margin: '8px 0'}}>
        {editable ? (
          <>
            <select value={pos} onChange={(x) => setPos(x.target.value)}>{POS.map((p) => <option key={p}>{p}</option>)}</select>{' '}
            <select value={linga} onChange={(x) => setLinga(x.target.value)}>{LINGA.map((l) => <option key={l} value={l}>{l || '(no gender)'}</option>)}</select>
          </>
        ) : <small>{e.pos || ''} {e.linga || ''}</small>}
      </div>
      {(e.senses || []).map((s, i) => (
        <div key={i}><small><b>Sense {i + 1}</b> {s.artha || ''} {s.domain ? `(${s.domain})` : ''} {s.source ? `· ${s.source}` : ''} {meaningLine(s.translations)}</small></div>
      ))}
      {(e.dhatu || []).length > 0 && <div><small><b>Dhatu</b> {e.dhatu.map((x) => `${x.root}${x.gana ? ` (${x.gana})` : ''}`).join(', ')}</small></div>}
      {e.vyutpatti && <div><small><b>Vyutpatti</b> {e.vyutpatti}</small></div>}
      {(e.vyakhya || []).map((v, i) => <div key={i}><small><b>Explanation</b> {v.text}</small></div>)}
      {refs.length > 0 && (
        <div>
          <small><b>This entry points to:</b> {refs.map((r, i) => (
            <span key={r.target}>{i ? ', ' : ''}
              <a href="#" style={{fontSize: '1.15em', fontWeight: 600}} onClick={(x) => { x.preventDefault(); setOpen(open === r.target ? '' : r.target) }}>{r.target}</a></span>
          ))} <i>(click a word to see its meanings{editable ? ' and copy them' : ''})</i></small>
          {open && <Target target={open} api={api} canCopy={editable} onCopy={copyFrom} onFind={onFind} />}
        </div>
      )}
      {(e.synonyms || []).length > 0 && <div><small><b>Synonyms</b> {e.synonyms.map((s) => s.word).join(', ')}</small></div>}
      {(e.references || []).length > 0 && <div><small><b>References</b> {e.references.map((r) => `${r.work || ''} ${r.citation || ''}`).join('; ')}</small></div>}
      {e.note && <div><small><i>{e.note}</i></small></div>}
      {(d.rawText || []).length > 0 && (
        <div><small><a href="#" onClick={(x) => { x.preventDefault(); setRaw(!raw) }}>{raw ? 'Hide' : 'Show'} the printed text read from the book</a></small>
          {raw && d.rawText.map((r, i) => <div key={i}><small>p. {r.page}: {r.text}</small></div>)}</div>
      )}
      <div style={{margin: '8px 0'}}>
        {editable && langs.map((k) => (
          <div key={k}><small>{LANG[k] || k}</small>{' '}
            <input style={{width: '70%'}} value={tr[k] ?? ''} onChange={(x) => setTr({...tr, [k]: x.target.value})} placeholder="meanings, comma separated" /></div>
        ))}
      </div>
      {info && <div><small>{info}</small></div>}
      {err && <div className="tag-no">{err}</div>}
      <div>
        {st === 'pending' && <><button disabled={busy} onClick={() => decide('approve')}>✔ Approve</button>{' '}<button className="alt" disabled={busy} onClick={() => decide('reject')}>✖ Reject</button></>}
        {(st === 'approved' || st === 'rejected') && <button className="alt" disabled={busy} onClick={() => decide('reopen')}>Back to “To review”</button>}
        {d.reviewedBy && <small> {d.reviewedBy}{d.editedBy ? ' (edited)' : ''}{d.autoDecided ? ' · automatic' : ''}{d.approvedVia === 'agent-ok-bulk' ? ' · approved with the agent’s OK' : ''}</small>}
      </div>
    </div>
  )
}

export default function GlossaryReview({api, post}) {
  const [status, setStatus] = useState('pending')
  const [agent, setAgent] = useState('')
  const [q, setQ] = useState('')           // the word being searched (applies to every status)
  const [qInput, setQInput] = useState('')
  const [data, setData] = useState(null)
  const [stats, setStats] = useState(null)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const shown = q ? 'all' : status
  const load = () => {
    setData(null); setErr('')
    api(`/api/gloss/list?status=${shown}${q ? `&q=${encodeURIComponent(q)}` : ''}${!q && status === 'pending' && agent ? `&agent=${agent}` : ''}`).then(setData).catch((x) => setErr(x.message))
  }
  useEffect(load, [status, agent, q])
  useEffect(() => { api('/api/gloss/agent-stats').then(setStats).catch(() => {}) }, [])
  const done = (id) => { if (q) load(); else setData((d) => d && {items: d.items.filter((x) => x._id !== id), counts: d.counts}) }
  const find = (word) => { setQInput(word); setQ(word); window.scrollTo({top: 0}) }
  const bulk = async () => {
    const n = data?.counts?.agentOk || 0
    if (!window.confirm(`Approve up to 50 of the ${n} drafts the agent found right?\nThey are only approved (not exported); “Back to To review” undoes each.`)) return
    setBusy(true); setMsg('')
    try { const r = await post('/api/gloss/bulk', {action: 'approve-agent-ok', limit: 50}); setMsg(`${r.approved} approved.`); load() } catch (x) { setMsg(x.message) }
    setBusy(false)
  }
  const c = data?.counts
  return (
    <main className="one">
      <div className="card"><b>Glossary drafts for Koshalaya</b><br />
        <small>Written automatically from the words your verses use and from scanned koshas. Check the meanings, then approve. Approved drafts become a patch file for the glossary (Actions &gt; “Glossary drafts” &gt; export).</small><br />
        {TABS.map(([k, label]) => <button key={k} className={'tab' + (!q && status === k ? ' on' : '')} onClick={() => { setQ(''); setQInput(''); setStatus(k) }}>{label}{c ? ` (${c[k]})` : ''}</button>)}
        <div style={{marginTop: 8}}>
          <input value={qInput} onChange={(x) => setQInput(x.target.value)} onKeyDown={(x) => { if (x.key === 'Enter') setQ(qInput.trim()) }} placeholder="Find a word (Devanagari, any status)" style={{width: '55%'}} />{' '}
          <button className="alt" onClick={() => setQ(qInput.trim())}>Find</button>
          {q && <> <button className="alt" onClick={() => { setQ(''); setQInput('') }}>Clear “{q}”</button></>}
        </div>
        {!q && status === 'pending' && c && (c.agentOk + c.agentCheck) > 0 && (
          <div style={{marginTop: 8}}>
            {AGENT_TABS.map(([k, label]) => {
              const n = k === 'ok' ? c.agentOk : k === 'check' ? c.agentCheck : k === 'none' ? c.agentNone : c.pending
              return <button key={k} className={'tab' + (agent === k ? ' on' : '')} onClick={() => setAgent(k)}>{label} ({n})</button>
            })}
            {c.agentOk > 0 && <> <button disabled={busy} onClick={bulk}>✔ Approve the agent-OK ones (up to 50)</button></>}
            {msg && <small> {msg}</small>}
          </div>
        )}
        {stats && stats.checked > 0 && (
          <div style={{marginTop: 6}}><small>Review agent: {stats.checked} checked · {stats.ok} looked right
            {stats.humanDecided > 0 ? ` · agreed with the reviewers on ${stats.agree} of ${stats.humanDecided} decisions (${stats.pct}%)` : ' · not enough reviewer decisions yet to measure agreement'}
            {stats.autoApproved + stats.autoRejected > 0 ? ` · decided by itself: ${stats.autoApproved} approved, ${stats.autoRejected} rejected` : ''}
            {stats.auditPending > 0 ? ` · ${stats.auditPending} kept for your spot check` : ''}</small></div>
        )}
      </div>
      {err && <div className="card">{err}</div>}
      {!data && !err && <div className="card">Loading…</div>}
      {data && !data.items.length && <div className="card">{q ? `No draft starts with “${q}”.` : 'Nothing here.'}</div>}
      {data && data.items.map((d) => <Draft key={d._id + d._rev} d={d} status={shown} onDone={done} api={api} post={post} onFind={find} />)}
    </main>
  )
}
