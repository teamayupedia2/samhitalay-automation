import {useEffect, useRef, useState} from 'react'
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
// gender guessed from the way the headword ends: only a hint, the reviewer checks it
const guessLinga = (w) => {
  const s = String(w || '').replace(/[^\u0900-\u097f]/g, '')
  if (/\u092e\u094d$/.test(s)) return ['neuter', 'ends in -म्']
  if (/[\u093e\u0940\u0942]$/.test(s)) return ['feminine', 'ends in -ा / -ी / -ू']
  if (/\u0903$/.test(s)) return ['masculine', 'ends in -ः; words like -तिः are feminine']
  return null
}
const leafLink = (url, n) => { const m = String(url || '').match(/archive\.org\/(?:details|download)\/([^/?#]+)/); return m && Number(n) > 0 ? `https://archive.org/details/${m[1]}/page/n${Number(n) - 1}/mode/1up` : '' }
let koshaUrls = null                                  // kosha slug -> link of the scanned book, asked once
const loadKoshaUrls = (api) => koshaUrls || (koshaUrls = api('/api/kosha/jobs').then((r) => Object.fromEntries((r.jobs || []).map((j) => [j.slug, j.url]))).catch(() => { koshaUrls = null; return {} }))
const PRESET_KEY = 'glossPresets', UNDO_KEY = 'glossUndo'
const SESS_KEY = 'glossSession'
const blankSess = () => ({day: new Date().toISOString().slice(0, 10), start: 0, approved: 0, rejected: 0, bulk: 0, expert: 0})
const readSess = () => { try { const v = JSON.parse(localStorage.getItem(SESS_KEY) || 'null'); if (v && v.day === blankSess().day) return v } catch (e) { /* storage off */ } return blankSess() }
const csvCell = (v) => `"${String(v == null ? '' : v).replace(/"/g, '""')}"`
const readPresets = () => { try { return JSON.parse(localStorage.getItem(PRESET_KEY) || '[]') } catch (e) { return [] } }
const writePresets = (p) => { try { localStorage.setItem(PRESET_KEY, JSON.stringify(p)) } catch (e) { /* storage off */ } }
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

// Amazon-style two-handle bar: keep only drafts whose agent confidence lies between lo% and hi% (0-100 = no filter)
function ConfidenceBar({lo, hi, setLo, setHi, hist}) {
  const [a, setA] = useState(lo), [b, setB] = useState(hi)               // follow the handles live, apply when let go
  useEffect(() => { setA(lo); setB(hi) }, [lo, hi])
  const commit = () => { setLo(Math.min(a, b)); setHi(Math.max(a, b)) }
  const L = Math.min(a, b), H = Math.max(a, b)
  const thumb = {position: 'absolute', left: 0, width: '100%', top: 0, height: 22, margin: 0, background: 'none', pointerEvents: 'none', WebkitAppearance: 'none', appearance: 'none'}
  return (
    <div style={{marginTop: 8}}>
      <style>{`.cbar input[type=range]::-webkit-slider-thumb{pointer-events:auto;cursor:pointer}.cbar input[type=range]::-moz-range-thumb{pointer-events:auto;cursor:pointer}`}</style>
      <small><b>Agent confidence</b> {L}% – {H}%{L === 0 && H === 100 ? ' (all, including drafts the agent has not checked)' : ' (only drafts the agent has scored)'}</small>
      {hist && hist.length === 10 && (() => {
        const mx = Math.max(1, ...hist)
        return (
          <div style={{display: 'flex', alignItems: 'flex-end', gap: 2, height: 36, maxWidth: 420, marginTop: 4}}>
            {hist.map((n, i) => <div key={i} title={`${i * 10}–${i === 9 ? 100 : (i + 1) * 10}%: ${n} drafts (click to filter)`} onClick={() => { setLo(i * 10); setHi(i === 9 ? 100 : (i + 1) * 10) }}
              style={{flex: 1, cursor: 'pointer', borderRadius: '2px 2px 0 0', height: Math.max(2, Math.round(34 * n / mx)), background: i * 10 >= L && i * 10 < Math.max(H, L + 1) ? '#e47911' : '#d5d9d9'}} />)}
          </div>
        )
      })()}
      <div className="cbar" style={{position: 'relative', height: 22, maxWidth: 420, marginTop: 4}}>
        <div style={{position: 'absolute', top: 9, left: 0, right: 0, height: 4, background: '#d5d9d9', borderRadius: 2}} />
        <div style={{position: 'absolute', top: 9, height: 4, background: '#e47911', borderRadius: 2, left: L + '%', width: (H - L) + '%'}} />
        <input type="range" min="0" max="100" step="5" value={a} aria-label="Lowest confidence %" style={thumb}
          onChange={(x) => setA(Number(x.target.value))} onMouseUp={commit} onTouchEnd={commit} onKeyUp={commit} />
        <input type="range" min="0" max="100" step="5" value={b} aria-label="Highest confidence %" style={thumb}
          onChange={(x) => setB(Number(x.target.value))} onMouseUp={commit} onTouchEnd={commit} onKeyUp={commit} />
      </div>
      <div style={{maxWidth: 420, display: 'flex', justifyContent: 'space-between'}}><small>0%</small><small>50%</small><small>100%</small></div>
      <small>Quick: </small>
      {[['Under 70%', 0, 70], ['70–89%', 70, 89], ['90–100%', 90, 100]].map(([t, x, y]) => <button key={t} className="alt" onClick={() => { setLo(x); setHi(y) }}>{t}</button>)}{' '}
      {(lo > 0 || hi < 100) && <button className="alt" onClick={() => { setLo(0); setHi(100) }}>Reset</button>}
    </div>
  )
}

// ---- v2 filters: URL memory, option lists, range bar ----
const urlGet = (k, d) => { try { const v = new URLSearchParams(location.search).get('g_' + k); return v === null ? d : v } catch (e) { return d } }
const X0 = {sort: '', verdicts: [], missing: [], tmin: 0, tmax: '', by: '', from: '', to: ''}
const VERDICT_OPTS = [['ok', 'Looks right'], ['check', 'Please check'], ['fix', 'Suggests a fix'], ['reject', 'Probably not usable'], ['none', 'Not checked yet']]
const MISSING_OPTS = [['en', 'No English'], ['hi', 'No Hindi'], ['mr', 'No Marathi'], ['refs', 'No references'], ['gender', 'No gender'], ['fix', 'Agent fix ready']]
const SORT_OPTS = [['', 'Most used first'], ['conf_hi', 'Confidence: high → low'], ['conf_lo', 'Confidence: low → high'], ['alpha', 'A → Z'], ['recent', 'Recently reviewed']]

// two-handle bar for a count (times used). hi === '' means "no upper limit"
function RangeBar({label, unit, max, lo, hi, setLo, setHi}) {
  const h0 = hi === '' ? max : Math.min(Number(hi), max)
  const [a, setA] = useState(lo), [b, setB] = useState(h0)
  useEffect(() => { setA(lo); setB(hi === '' ? max : Math.min(Number(hi), max)) }, [lo, hi, max])
  const commit = () => { const x = Math.min(a, b), y = Math.max(a, b); setLo(x); setHi(y >= max ? '' : y) }
  const L = Math.min(a, b), H = Math.max(a, b)
  const pct = (v) => (max ? (v / max) * 100 : 0)
  const thumb = {position: 'absolute', left: 0, width: '100%', top: 0, height: 22, margin: 0, background: 'none', pointerEvents: 'none', WebkitAppearance: 'none', appearance: 'none'}
  return (
    <div style={{marginTop: 8}}>
      <style>{`.rbar input[type=range]::-webkit-slider-thumb{pointer-events:auto;cursor:pointer}.rbar input[type=range]::-moz-range-thumb{pointer-events:auto;cursor:pointer}`}</style>
      <small><b>{label}</b> {L}{unit} – {H >= max ? 'any' : H + unit}</small>
      <div className="rbar" style={{position: 'relative', height: 22, maxWidth: 420, marginTop: 4}}>
        <div style={{position: 'absolute', top: 9, left: 0, right: 0, height: 4, background: '#d5d9d9', borderRadius: 2}} />
        <div style={{position: 'absolute', top: 9, height: 4, background: '#e47911', borderRadius: 2, left: pct(L) + '%', width: (pct(H) - pct(L)) + '%'}} />
        <input type="range" min="0" max={max} step="1" value={a} aria-label={label + ' lowest'} style={thumb}
          onChange={(x) => setA(Number(x.target.value))} onMouseUp={commit} onTouchEnd={commit} onKeyUp={commit} />
        <input type="range" min="0" max={max} step="1" value={b} aria-label={label + ' highest'} style={thumb}
          onChange={(x) => setB(Number(x.target.value))} onMouseUp={commit} onTouchEnd={commit} onKeyUp={commit} />
      </div>
      <div style={{maxWidth: 420, display: 'flex', justifyContent: 'space-between'}}><small>0</small><small>{max}</small></div>
    </div>
  )
}

function Draft({d, status, onDone, api, post, onFind, picked, onPick, focused, onExpert}) {
  const st = status === 'all' ? d.status : status
  const e = d.entry || {}
  const [pos, setPos] = useState(e.pos || 'noun')
  const guess = !e.linga && (e.pos || 'noun') === 'noun' ? guessLinga(d.lemma) : null
  const [linga, setLingaRaw] = useState(e.linga || (guess ? guess[0] : ''))
  const [guessed, setGuessed] = useState(!!guess)              // true until the reviewer touches the gender box
  const setLinga = (v) => { setGuessed(false); setLingaRaw(v) }
  const lingaRef = useRef(null)
  const cardRef = useRef(null)
  const [bookUrl, setBookUrl] = useState('')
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
    if (action === 'approve' && editable && pos === 'noun' && !linga && !window.confirm('This noun has no gender. Approve it anyway?')) return
    setBusy(true); setErr('')
    try {
      const entry = action === 'approve' && editable
        ? {pos, linga, translations: Object.fromEntries(Object.entries(tr).map(([k, v]) => [k, split(v)]).filter(([, v]) => v.length))} : undefined
      await post('/api/gloss/decide', {id: d._id, action, entry, crossRef: action === 'approve' ? crossRef : undefined, ...extra})
      onDone(d._id, action)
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
  const [marked, setMarked] = useState(!!d.expert)
  const [lemmaShown, setLemmaShown] = useState(d.lemma)
  const [lgDone, setLgDone] = useState(false)
  const genderOk = async () => { try { await post('/api/gloss/decide', {id: d._id, action: 'gender-ok'}); setLgDone(true) } catch (x) { setErr(x.message) } }
  const renameWord = async () => {
    const w = window.prompt('Correct the word (Devanagari). Only new terms can be changed.', lemmaShown)
    if (!w || w.trim() === lemmaShown) return
    try { const r = await post('/api/gloss/decide', {id: d._id, action: 'rename', lemma: w.trim()}); setLemmaShown(r.lemma || lemmaShown); setInfo('Word changed. The agent’s earlier check was for the old spelling.') } catch (x) { setErr(x.message) }
  }
  const flagExpert = async () => { try { await post('/api/gloss/decide', {id: d._id, action: marked ? 'unexpert' : 'expert'}); setMarked(!marked); if (onExpert) onExpert(!marked) } catch (x) { setErr(x.message) } }
  useEffect(() => { if (d.kosha) loadKoshaUrls(api).then((m) => setBookUrl(m[d.kosha] || '')) }, [])
  useEffect(() => {                                           // keyboard: A approve, R reject, G gender, E needs-expert (J / K are handled by the list)
    if (!focused) return undefined
    if (cardRef.current) cardRef.current.scrollIntoView({block: 'center', behavior: 'smooth'})
    const onKey = (ev) => {
      if (ev.ctrlKey || ev.metaKey || ev.altKey) return
      const t = ev.target && ev.target.tagName
      if (t === 'INPUT' || t === 'TEXTAREA' || t === 'SELECT') return
      const k = String(ev.key).toLowerCase()
      if (!editable || busy) return
      if (k === 'a') { ev.preventDefault(); decide('approve') }
      else if (k === 'r') { ev.preventDefault(); decide('reject') }
      else if (k === 'g' && lingaRef.current) { ev.preventDefault(); lingaRef.current.focus() }
      else if (k === 'e') { ev.preventDefault(); flagExpert() }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })
  return (
    <div className="card" ref={cardRef} style={focused ? {outline: '2px solid #7a3b12'} : undefined}>
      <div>{editable && onPick && <input type="checkbox" style={{width: 'auto', margin: '0 8px 0 0', transform: 'scale(1.3)'}} checked={!!picked} onChange={() => onPick(d._id)} title="Select" />}<b style={{fontSize: '1.3em'}}>{lemmaShown}</b>{editable && d.kind !== 'add' && <> <a href="#" onClick={(x) => { x.preventDefault(); renameWord() }}>✎ edit word</a></>} <small>{d.lemmaRoman}</small>{' '}{marked && <small style={{background: '#e8f0fe', padding: '1px 6px', borderRadius: 4}}>🔎 needs expert</small>}{' '}
        <small>{d.kind === 'add' ? '· adds to an existing term' : '· new term'}{d.timesUsed ? ` · used ${d.timesUsed}×` : ''}{d.source && d.source !== 'auto-draft' ? ` · ${d.source}` : ''}
          {status === 'all' ? ` · ${d.status}` : ''}{d.crossRef ? ` · meanings from ${d.crossRef}` : ''}</small></div>
      {dups.length > 0 && (
        <div className="tag-no"><small>The same word is also drafted from: {dups.map((x) => `${x.source || 'another import'} (${x.status})`).join('; ')}.{' '}
          <a href="#" onClick={(x) => { x.preventDefault(); onFind(d.lemma) }}>Show them together</a> · <a href="#" onClick={(x) => { x.preventDefault(); setOpen(open === d.lemma ? '' : d.lemma) }}>Compare meanings here</a>
          {editable && <> · <button className="alt" disabled={busy} onClick={() => decide('reject', {reason: 'duplicate'})}>Reject this one (duplicate)</button></>}</small></div>
      )}
      {open === d.lemma && <Target target={d.lemma} api={api} canCopy={editable} onFind={onFind} onCopy={(r) => { setTr((t) => mergeTranslations(t, r.translations)); setInfo('Meanings copied from the other version. Check them, then approve.') }} />}
      <AgentBox d={d} editable={editable} onUseFix={useFix} />
      {(d.contexts || []).map((c, i) => <div key={i}><small>{c.cite}: {c.text}</small></div>)}
      <div style={{margin: '8px 0'}}>
        {editable ? (
          <>
            <select value={pos} onChange={(x) => setPos(x.target.value)}>{POS.map((p) => <option key={p}>{p}</option>)}</select>{' '}
            <select ref={lingaRef} value={linga} onChange={(x) => setLinga(x.target.value)}>{LINGA.map((l) => <option key={l} value={l}>{l || '(no gender)'}</option>)}</select>
            {guessed && guess && pos === 'noun' && linga && <small style={{background: '#fff4d6', padding: '1px 6px', borderRadius: 4, marginLeft: 6}}>gender guessed ({guess[1]}): check</small>}
            {d.lingaGuessed && !lgDone && <small style={{background: '#fff4d6', padding: '1px 6px', borderRadius: 4, marginLeft: 6}}>gender was filled in from the ending <a href="#" onClick={(x) => { x.preventDefault(); genderOk() }}>✓ it is right</a></small>}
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
        <div><small><a href="#" onClick={(x) => { x.preventDefault(); setRaw(!raw) }}>{raw ? 'Hide' : 'Show'} the printed text read from the book</a>{leafLink(bookUrl, d.rawText[0].page) && <> · <a href={leafLink(bookUrl, d.rawText[0].page)} target="_blank" rel="noreferrer">Open the scanned page {d.rawText[0].page}</a></>}</small>
          {raw && d.rawText.map((r, i) => <div key={i}><small>p. {leafLink(bookUrl, r.page) ? <a href={leafLink(bookUrl, r.page)} target="_blank" rel="noreferrer">{r.page}</a> : r.page}: {r.text}</small></div>)}</div>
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
        {st === 'pending' && <><button disabled={busy} onClick={() => decide('approve')}>✔ Approve</button>{' '}<button className="alt" disabled={busy} onClick={() => decide('reject')}>✖ Reject</button>{' '}<button className="alt" disabled={busy} onClick={flagExpert}>{marked ? '↩ Not for the expert' : '🔎 Needs expert'}</button></>}
        {(st === 'approved' || st === 'rejected') && <button className="alt" disabled={busy} onClick={() => decide('reopen')}>Back to “To review”</button>}
        {d.reviewedBy && <small> {d.reviewedBy}{d.editedBy ? ' (edited)' : ''}{d.autoDecided ? ' · automatic' : ''}{d.approvedVia === 'agent-ok-bulk' ? ' · approved with the agent’s OK' : ''}</small>}
      </div>
    </div>
  )
}

export default function GlossaryReview({api, post}) {
  const [status, setStatus] = useState(() => urlGet('status', 'pending'))
  const [agent, setAgent] = useState(() => urlGet('agent', ''))
  const [q, setQ] = useState('')           // the word being searched (applies to every status)
  const [qInput, setQInput] = useState('')
  const [data, setData] = useState(null)
  const [stats, setStats] = useState(null)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const [kosha, setKosha] = useState(() => urlGet('kosha', ''))
  const [kind, setKind] = useState(() => urlGet('kind', ''))
  const [pos, setPos] = useState(() => urlGet('pos', ''))
  const [linga, setLinga] = useState(() => urlGet('linga', ''))   // '' any | 'none' no gender set | masculine / feminine / neuter / any
  const [quality, setQuality] = useState(() => urlGet('quality', ''))   // '' | nomeaning | unusable | expert
  const [cmin, setCmin] = useState(() => Math.min(Math.max(Number(urlGet('cmin', 0)) || 0, 0), 100))          // agent confidence filter, % (0-100 = off)
  const [cmax, setCmax] = useState(() => { const v = urlGet('cmax', ''); return v === '' ? 100 : Math.min(Math.max(Number(v) || 0, 0), 100) })
  const [xf, setXf] = useState(() => ({...X0, sort: urlGet('sort', ''), verdicts: urlGet('verdicts', '').split(',').filter(Boolean), missing: urlGet('missing', '').split(',').filter(Boolean), tmin: Number(urlGet('tmin', 0)) || 0, tmax: urlGet('tmax', ''), by: urlGet('by', ''), from: urlGet('from', ''), to: urlGet('to', '')}))
  const setX = (p) => setXf((o) => ({...o, ...p}))
  const [reviewers, setReviewers] = useState([])
  const [maxUsed, setMaxUsed] = useState(10)
  const [hist, setHist] = useState(null)
  const [vc, setVc] = useState(null)
  const [skipNl, setSkipNl] = useState(true)   // bulk approve leaves nouns without gender alone
  const [cur, setCur] = useState(0)            // the card the keys J / K / A / R / G / E act on
  const [spot, setSpot] = useState(false)      // spot check of random approved drafts
  const [presets, setPresets] = useState(readPresets)
  const [pre, setPre] = useState(null)         // "check before export"
  const [prog, setProg] = useState(null)
  const [agentOff, setAgentOff] = useState(false)
  const [dailyOff, setDailyOff] = useState(false)   // the daily glossary job is paused
  const [sess, setSess] = useState(readSess)        // today's review session (kept in this browser)
  const [showSess, setShowSess] = useState(false)   // the review agent is paused       // progress
  const [undoIds, setUndoIds] = useState(() => { try { return JSON.parse(localStorage.getItem(UNDO_KEY) || 'null') } catch (e) { return null } })
  const [limit, setLimit] = useState(60)
  const [facets, setFacets] = useState([])
  const [sel, setSel] = useState(() => new Set())
  const shown = q ? 'all' : status
  const filterQs = `${kosha ? `&kosha=${encodeURIComponent(kosha)}` : ''}${kind ? `&kind=${kind}` : ''}${pos ? `&pos=${pos}` : ''}${linga ? `&linga=${linga}` : ''}${quality ? `&quality=${quality}` : ''}${cmin > 0 ? `&cmin=${cmin}` : ''}${cmax < 100 ? `&cmax=${cmax}` : ''}`
  const xQs = `${xf.sort ? `&sort=${xf.sort}` : ''}${xf.verdicts.length ? `&verdicts=${xf.verdicts.join(',')}` : ''}${xf.missing.length ? `&missing=${xf.missing.join(',')}` : ''}${xf.tmin > 0 ? `&tmin=${xf.tmin}` : ''}${xf.tmax !== '' ? `&tmax=${xf.tmax}` : ''}${xf.by ? `&by=${encodeURIComponent(xf.by)}` : ''}${xf.from ? `&from=${xf.from}` : ''}${xf.to ? `&to=${xf.to}` : ''}`
  const VLAB = Object.fromEntries(VERDICT_OPTS), MLAB = Object.fromEntries(MISSING_OPTS)
  const chips = [                                              // every active filter as a removable chip
    kosha && {label: 'Book: ' + ((facets.find((f) => f.kosha === kosha) || {}).source || kosha), clear: () => setKosha('')},
    kind && {label: kind === 'new' ? 'New terms only' : 'Additions only', clear: () => setKind('')},
    pos && {label: 'Part of speech: ' + pos, clear: () => setPos('')},
    linga && {label: 'Gender: ' + (linga === 'none' ? 'none yet' : linga), clear: () => setLinga('')},
    quality && {label: 'Quality: ' + quality, clear: () => setQuality('')},
    (cmin > 0 || cmax < 100) && {label: `Confidence ${cmin}–${cmax}%`, clear: () => { setCmin(0); setCmax(100) }},
    ...xf.verdicts.map((v) => ({label: 'Agent: ' + VLAB[v], clear: () => setX({verdicts: xf.verdicts.filter((y) => y !== v)})})),
    ...xf.missing.map((m) => ({label: MLAB[m], clear: () => setX({missing: xf.missing.filter((y) => y !== m)})})),
    (xf.tmin > 0 || xf.tmax !== '') && {label: `Used ${xf.tmin}–${xf.tmax === '' ? 'any' : xf.tmax}×`, clear: () => setX({tmin: 0, tmax: ''})},
    xf.by && {label: 'Reviewer: ' + xf.by, clear: () => setX({by: ''})},
    (xf.from || xf.to) && {label: `Reviewed ${xf.from || '…'} → ${xf.to || '…'}`, clear: () => setX({from: '', to: ''})},
  ].filter(Boolean)
  const copyLink = () => { try { navigator.clipboard.writeText(location.href); setMsg('Link to these filters copied.') } catch (e) { setMsg('Copy the address bar instead.') } }
  const load = () => {
    setData(null); setErr('')
    setSel(new Set())
    api(spot ? '/api/gloss/spotcheck?n=20' : `/api/gloss/list?status=${shown}&limit=${limit}${q ? `&q=${encodeURIComponent(q)}` : ''}${!q && status === 'pending' && agent ? `&agent=${agent}` : ''}${filterQs}${xQs}`).then((r) => { setData(r); setCur(0); if (r && r.maxUsed !== undefined) { setMaxUsed(r.maxUsed || 10); setHist(r.confHist || null); setVc(r.verdictCounts || null) } }).catch((x) => setErr(x.message))
  }
  useEffect(load, [status, agent, q, kosha, kind, pos, linga, quality, cmin, cmax, xf, spot, limit])
  useEffect(() => {                                           // keep the filters in the address bar: refresh-safe, bookmarkable, shareable
    const keys = ['status', 'agent', 'kosha', 'kind', 'pos', 'linga', 'quality', 'cmin', 'cmax', 'sort', 'verdicts', 'missing', 'tmin', 'tmax', 'by', 'from', 'to']
    const vals = {status: status === 'pending' ? '' : status, agent, kosha, kind, pos, linga, quality, cmin: cmin > 0 ? cmin : '', cmax: cmax < 100 ? cmax : '', sort: xf.sort, verdicts: xf.verdicts.join(','), missing: xf.missing.join(','), tmin: xf.tmin > 0 ? xf.tmin : '', tmax: xf.tmax, by: xf.by, from: xf.from, to: xf.to}
    try {
      const p = new URLSearchParams(location.search)
      keys.forEach((k) => p.delete('g_' + k))
      keys.forEach((k) => { if (vals[k] !== '' && vals[k] !== undefined && vals[k] !== null) p.set('g_' + k, String(vals[k])) })
      p.set('tab', 'gloss')
      history.replaceState(null, '', location.pathname + '?' + p.toString() + location.hash)
    } catch (e) { /* address bar not available */ }
  }, [status, agent, kosha, kind, pos, linga, quality, cmin, cmax, xf])
  useEffect(() => () => {                                     // leaving the Glossary tab: clean the address bar
    try {
      const p = new URLSearchParams(location.search)
      Array.from(p.keys()).filter((k) => k.startsWith('g_') || k === 'tab').forEach((k) => p.delete(k))
      history.replaceState(null, '', location.pathname + (p.toString() ? '?' + p.toString() : '') + location.hash)
    } catch (e) { /* ignore */ }
  }, [])
  useEffect(() => { api('/api/gloss/facets').then((r) => { setFacets(r.koshas || []); setReviewers(r.reviewers || []) }).catch(() => {}) }, [])
  useEffect(() => {                                           // keyboard: J / K move between the cards
    const onKey = (ev) => {
      if (ev.ctrlKey || ev.metaKey || ev.altKey) return
      const t = ev.target && ev.target.tagName
      if (t === 'INPUT' || t === 'TEXTAREA' || t === 'SELECT') return
      const n = (data && data.items ? data.items.length : 1) - 1
      if (ev.key === 'j') setCur((c) => Math.min(c + 1, Math.max(n, 0)))
      else if (ev.key === 'k') setCur((c) => Math.max(c - 1, 0))
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })
  const pick = (id) => setSel((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n })
  const items = data ? data.items : []
  const pendingView = shown === 'pending'
  const allIds = items.map((x) => x._id)
  const koshaName = (k) => (facets.find((f) => f.kosha === k) || {}).source || k
  const bulkIds = async (to) => {
    const ids = [...sel]
    if (!ids.length) return
    if (!window.confirm(`${to === 'approve' ? 'Approve' : 'Reject'} ${ids.length} selected drafts?\nThey are taken as shown (meanings you typed in a box but did not approve are not saved). “Back to To review” undoes each.`)) return
    setBusy(true); setMsg('')
    try { const r = await post('/api/gloss/bulk', {action: 'decide-ids', to, ids, skipNoGender: skipNl}); remember(to, r.ids); setMsg(`${r.done} ${to === 'approve' ? 'approved' : 'rejected'}.${r.skipped ? ` ${r.skipped} skipped (nouns without gender).` : ''}`); load() } catch (x) { setMsg(x.message) }
    setBusy(false)
  }
  const bulkFilter = async (to) => {
    const n = data?.total || 0
    if (!window.confirm(`${to === 'approve' ? 'Approve' : 'Reject'} ALL ${n} drafts of this list (every page, not only the ones shown)?\nFilters now: ${chips.map((x) => x.label).filter(Boolean).join(', ') || 'none'}.`)) return
    setBusy(true); setMsg('')
    try {
      let total = 0, left = 1, all = []
      while (left > 0) {
        const r = await post('/api/gloss/bulk', {action: 'decide-filter', to, filter: {kosha, kind, pos, linga, quality, cmin, cmax, ...xf, skipnl: to === 'approve' && skipNl, agent, q}}); total += r.done; all.push(...(r.ids || [])); left = r.done ? r.remaining : 0
        setMsg(`${total} ${to === 'approve' ? 'approved' : 'rejected'}${left ? `, ${left} to go…` : '.'}`)
      }
      remember(to, all)
      load()
    } catch (x) { setMsg(x.message) }
    setBusy(false)
  }
  const applyFixes = async () => {
    if (!window.confirm('Write the agent’s suggested fix into every draft of this list that has one (every page)?\nThe drafts STAY in To review, so you still check and approve them. Only the part of speech, gender and meanings the agent proposed are changed (the old values are kept inside the draft as “fixPrev”).')) return
    setBusy(true); setMsg('')
    try {
      let total = 0, left = 1
      while (left > 0) {
        const r = await post('/api/gloss/bulk', {action: 'apply-fix-filter', filter: {kosha, kind, pos, linga, quality, cmin, cmax, ...xf, agent, q}})
        total += r.done; left = r.done ? r.remaining : 0
        setMsg(`${total} fixes written${left ? `, ${left} to go…` : '.'}`)
      }
      load()
    } catch (x) { setMsg(x.message) }
    setBusy(false)
  }
  const remember = (to, ids) => {                             // the last bulk action can be undone (kept in this browser)
    if (!ids || !ids.length) return
    const v = {to, ids, at: new Date().toISOString()}
    addSess({[to === 'approve' ? 'approved' : 'rejected']: ids.length, bulk: ids.length})
    setUndoIds(v)
    try { localStorage.setItem(UNDO_KEY, JSON.stringify(v)) } catch (e) { /* storage off */ }
  }
  const undo = async () => {
    if (!undoIds || !window.confirm(`Undo the last bulk ${undoIds.to === 'approve' ? 'approve' : 'reject'} of ${undoIds.ids.length} drafts? They go back to “To review”.`)) return
    setBusy(true); setMsg('')
    try {
      for (let i = 0; i < undoIds.ids.length; i += 200) await post('/api/gloss/bulk', {action: 'decide-ids', to: 'reopen', ids: undoIds.ids.slice(i, i + 200)})
      addSess({[undoIds.to === 'approve' ? 'approved' : 'rejected']: -undoIds.ids.length, bulk: -undoIds.ids.length})
      setUndoIds(null)
      try { localStorage.removeItem(UNDO_KEY) } catch (e) { /* storage off */ }
      setMsg('Undone.'); load()
    } catch (x) { setMsg(x.message) }
    setBusy(false)
  }
  useEffect(() => { api('/api/gloss/agent-stats').then(setStats).catch(() => {}) }, [])
  const done = (id, action) => { bump(action); setSel((s) => { const n = new Set(s); n.delete(id); return n }); if (q) load(); else setData((d) => d && {...d, items: d.items.filter((x) => x._id !== id), total: Math.max((d.total || 1) - 1, 0)}) }
  const find = (word) => { setQInput(word); setQ(word); window.scrollTo({top: 0}) }
  const bulk = async () => {
    const n = data?.counts?.agentOk || 0
    if (!window.confirm(`Approve up to 50 of the ${n} drafts the agent found right?\nThey are only approved (not exported); “Back to To review” undoes each.`)) return
    setBusy(true); setMsg('')
    try { const r = await post('/api/gloss/bulk', {action: 'approve-agent-ok', limit: 50}); remember('approve', r.ids); setMsg(`${r.approved} approved.`); load() } catch (x) { setMsg(x.message) }
    setBusy(false)
  }
  const applyPreset = (i) => {
    const p = presets[Number(i)]
    if (!p) return
    setQ(''); setQInput(''); setSpot(false)
    setStatus(p.status || 'pending'); setAgent(p.agent || ''); setKosha(p.kosha || ''); setKind(p.kind || ''); setPos(p.pos || ''); setLinga(p.linga || ''); setQuality(p.quality || ''); setCmin(p.cmin || 0); setCmax(p.cmax === undefined ? 100 : p.cmax); setXf({...X0, ...(p.xf || {})})
  }
  const savePreset = () => {
    const name = window.prompt('Name for the filters now set (book, new/additions, part of speech, gender, quality, agent):')
    if (!name || !name.trim()) return
    const next = [...presets.filter((p) => p.name !== name.trim()), {name: name.trim(), status, agent, kosha, kind, pos, linga, quality, cmin, cmax, xf}]
    setPresets(next); writePresets(next)
  }
  const removePreset = () => {
    const name = window.prompt('Delete which preset? Type its name:\n' + presets.map((p) => p.name).join('\n'))
    if (!name) return
    const next = presets.filter((p) => p.name !== name.trim())
    setPresets(next); writePresets(next)
  }
  const checkExport = () => { setPre({loading: true}); api('/api/gloss/preexport').then(setPre).catch((x) => setPre({error: x.message})) }
  useEffect(() => {
    api('/api/gloss/agent-switch').then((r) => setAgentOff(!!r.paused)).catch(() => {})
    api('/api/gloss/agent-switch?which=daily').then((r) => setDailyOff(!!r.paused)).catch(() => {})
  }, [])
  const toggleAgent = async () => {
    const next = !agentOff
    if (next && !window.confirm('Pause the review agent? It will not check new drafts until you resume it.')) return
    try { await post('/api/gloss/agent-switch', {paused: next}); setAgentOff(next) } catch (x) { setMsg(x.message) }
  }
  const addSess = (p) => setSess((s) => {
    const n = {...s, start: s.start || Date.now()}
    for (const k of Object.keys(p)) n[k] = (n[k] || 0) + p[k]
    try { localStorage.setItem(SESS_KEY, JSON.stringify(n)) } catch (e) { /* storage off */ }
    return n
  })
  const bump = (action) => { if (action === 'approve') addSess({approved: 1}); else if (action === 'reject') addSess({rejected: 1}) }
  const toggleDaily = async () => {
    const next = !dailyOff
    if (next && !window.confirm('Pause the daily glossary job? It will not write new draft entries until you resume it.')) return
    try { await post('/api/gloss/agent-switch?which=daily', {paused: next}); setDailyOff(next) } catch (x) { setMsg(x.message) }
  }
  const exportExpert = async () => {
    try {
      const r = await api('/api/gloss/expert-list')
      if (!r.rows || !r.rows.length) { setMsg('Nothing is marked “needs expert”.'); return }
      const head = ['Word', 'Status', 'Kind', 'Book', 'Page', 'Part of speech', 'Gender', 'English', 'Hindi', 'Marathi', 'Printed text', 'Marked by']
      const lines = [head.map(csvCell).join(',')].concat(r.rows.map((x) => [x.lemma, x.status, x.kind, x.source, x.page, x.pos, x.linga, x.en, x.hi, x.mr, x.printed, x.by].map(csvCell).join(',')))
      const blob = new Blob(['\ufeff' + lines.join('\r\n')], {type: 'text/csv;charset=utf-8'})
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = `needs-expert-${new Date().toISOString().slice(0, 10)}.csv`
      document.body.appendChild(a); a.click(); a.remove()
      setMsg(`${r.rows.length} words saved to a CSV file (it opens in Excel).`)
    } catch (x) { setMsg(x.message) }
  }
  const backfillGender = async () => {
    if (!window.confirm('Fill the gender of every APPROVED noun that has none, from the way the word ends? They are marked “Gender guessed, to check” so you can look at them. Words whose ending says nothing stay empty.')) return
    setBusy(true); setMsg('')
    try {
      let total = 0, after = '', fin = false
      while (!fin) { const r = await post('/api/gloss/backfill-gender', {status: 'approved', after}); total += r.done; after = r.after; fin = r.finished; setMsg(`${total} filled…`) }
      setMsg(`${total} approved nouns got a guessed gender. Use the filter “Gender guessed, to check” on the Approved tab to look at them.`); load()
    } catch (x) { setMsg(x.message) }
    setBusy(false)
  }
  const showProgress = () => { setProg({loading: true}); api('/api/gloss/progress').then(setProg).catch((x) => setProg({error: x.message})) }
  const showApproved = (p, l, qy) => { setSpot(false); setQ(''); setQInput(''); setStatus('approved'); setAgent(''); setPos(p); setLinga(l); setQuality(qy) }
  const c = data?.counts
  return (
    <main className="one">
      <div className="card"><b>Glossary drafts for Koshalaya</b><br />
        <small>Written automatically from the words your verses use and from scanned koshas. Check the meanings, then approve. Approved drafts become a patch file for the glossary (Actions &gt; “Glossary drafts” &gt; export).</small><br />
        {TABS.map(([k, label]) => <button key={k} className={'tab' + (!q && status === k ? ' on' : '')} onClick={() => { setSpot(false); setQ(''); setQInput(''); setStatus(k) }}>{label}{c ? ` (${c[k]})` : ''}</button>)}
        <div style={{marginTop: 8}}>
          <input value={qInput} onChange={(x) => setQInput(x.target.value)} onKeyDown={(x) => { if (x.key === 'Enter') setQ(qInput.trim()) }} placeholder="Find a word (Devanagari, any status)" style={{width: '55%'}} />{' '}
          <button className="alt" onClick={() => setQ(qInput.trim())}>Find</button>
          {q && <> <button className="alt" onClick={() => { setQ(''); setQInput('') }}>Clear “{q}”</button></>}
        </div>
        <div style={{marginTop: 8}}>
          <small>Book</small>{' '}
          <select value={kosha} onChange={(x) => setKosha(x.target.value)}>
            <option value="">All books</option>
            {facets.map((f) => <option key={f.kosha} value={f.kosha}>{f.source || f.kosha} ({f.pending} to review)</option>)}
          </select>{' '}
          <select value={kind} onChange={(x) => setKind(x.target.value)}><option value="">New + additions</option><option value="new">New terms only</option><option value="add">Additions to existing terms only</option></select>{' '}
          <select value={pos} onChange={(x) => setPos(x.target.value)}><option value="">Any part of speech</option>{POS.map((p) => <option key={p}>{p}</option>)}</select>{' '}
          <select value={linga} onChange={(x) => setLinga(x.target.value)}><option value="">Any gender</option><option value="none">No gender yet</option>{LINGA.filter(Boolean).map((l) => <option key={l} value={l}>{l}</option>)}</select>{' '}
          <select value={quality} onChange={(x) => setQuality(x.target.value)}><option value="">Any quality</option><option value="nomeaning">No meanings yet</option><option value="unusable">Agent: probably not usable</option><option value="expert">Marked “needs expert”</option><option value="guessed">Gender guessed, to check</option></select>{' '}
          <select value={limit} onChange={(x) => setLimit(Number(x.target.value))}>{[60, 100, 200].map((n) => <option key={n} value={n}>{n} per page</option>)}</select>
          {chips.length > 0 && <> <button className="alt" onClick={() => { setKosha(''); setKind(''); setPos(''); setLinga(''); setQuality(''); setCmin(0); setCmax(100); setXf(X0) }}>Clear filters</button></>}
        </div>
        <ConfidenceBar lo={cmin} hi={cmax} setLo={setCmin} setHi={setCmax} hist={hist} />
        <RangeBar label="Used in verses" unit="×" max={Math.max(10, maxUsed)} lo={xf.tmin} hi={xf.tmax} setLo={(v) => setX({tmin: v})} setHi={(v) => setX({tmax: v})} />
        <div style={{marginTop: 8}}>
          <small><b>Agent says</b></small>{' '}
          {VERDICT_OPTS.map(([k, t]) => (
            <label key={k} style={{display: 'inline-flex', alignItems: 'center', gap: 4, cursor: 'pointer', marginRight: 12}}>
              <input type="checkbox" style={{width: 'auto', margin: 0}} checked={xf.verdicts.includes(k)} onChange={() => setX({verdicts: xf.verdicts.includes(k) ? xf.verdicts.filter((y) => y !== k) : [...xf.verdicts, k]})} />
              <small>{t}{vc ? ` (${vc[k] || 0})` : ''}</small>
            </label>
          ))}
        </div>
        <div style={{marginTop: 6}}>
          <small><b>Missing</b></small>{' '}
          {MISSING_OPTS.map(([k, t]) => (
            <label key={k} style={{display: 'inline-flex', alignItems: 'center', gap: 4, cursor: 'pointer', marginRight: 12}}>
              <input type="checkbox" style={{width: 'auto', margin: 0}} checked={xf.missing.includes(k)} onChange={() => setX({missing: xf.missing.includes(k) ? xf.missing.filter((y) => y !== k) : [...xf.missing, k]})} />
              <small>{t}</small>
            </label>
          ))}
        </div>
        <div style={{marginTop: 6}}>
          <small><b>Sort</b></small>{' '}
          <select value={xf.sort} onChange={(x) => setX({sort: x.target.value})}>{SORT_OPTS.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select>
          {shown !== 'pending' && <>
            {' '}<small>Reviewer</small>{' '}
            <select value={xf.by} onChange={(x) => setX({by: x.target.value})}><option value="">Anyone</option>{reviewers.map((r) => <option key={r} value={r}>{r}</option>)}</select>
            {' '}<small>Reviewed from</small>{' '}<input type="date" style={{width: 'auto'}} value={xf.from} onChange={(x) => setX({from: x.target.value})} />
            {' '}<small>to</small>{' '}<input type="date" style={{width: 'auto'}} value={xf.to} onChange={(x) => setX({to: x.target.value})} />
          </>}
        </div>
        {chips.length > 0 && (
          <div style={{marginTop: 8}}>
            {chips.map((x, i) => <span key={i} style={{display: 'inline-block', background: '#eef1f5', border: '1px solid #cfd6df', borderRadius: 12, padding: '1px 8px', margin: '2px 4px 2px 0', fontSize: 12}}>{x.label} <b role="button" title="Remove this filter" style={{cursor: 'pointer', marginLeft: 4}} onClick={x.clear}>×</b></span>)}
            <button className="alt" onClick={copyLink}>Copy link to these filters</button>
          </div>
        )}
        <div style={{marginTop: 6}}>
          <small>Presets</small>{' '}
          <select value="" onChange={(x) => applyPreset(x.target.value)}><option value="">Choose…</option>{presets.map((p, i) => <option key={i} value={i}>{p.name}</option>)}</select>{' '}
          <button className="alt" onClick={savePreset}>Save these filters</button>{' '}
          {presets.length > 0 && <button className="alt" onClick={removePreset}>Delete a preset</button>}
          <span style={{marginLeft: 14}} />
          <button className="alt" onClick={checkExport}>Check before export</button>{' '}
          <button className="alt" onClick={() => { if (!spot) setStatus('approved'); setSpot(!spot) }}>{spot ? 'Leave the spot check' : 'Spot-check 20 approved'}</button>{' '}
          <button className="alt" onClick={showProgress}>Progress</button>{' '}
          <button className="alt" onClick={toggleAgent}>{agentOff ? '▶ Resume the review agent' : '⏸ Pause the review agent'}</button>{agentOff && <small className="muted"> the agent is paused</small>}{' '}
          <button className="alt" onClick={toggleDaily}>{dailyOff ? '▶ Resume the daily glossary job' : '⏸ Pause the daily glossary job'}</button>
          <br /><button className="alt" onClick={() => setShowSess(!showSess)}>Session summary</button>{' '}
          <button className="alt" onClick={exportExpert}>Export “needs expert” list (CSV)</button>{' '}
          <button className="alt" disabled={busy} onClick={backfillGender}>Fill gender in approved nouns</button>
          {undoIds && <> <button className="alt" disabled={busy} onClick={undo}>↶ Undo last bulk ({undoIds.ids.length})</button></>}
          <br /><small className="muted">Keys: J / K next or previous card · A approve · R reject · G gender box · E needs expert</small>
        </div>
        {pre && (
          <div style={{marginTop: 8, padding: '6px 8px', background: '#faf6ee', borderRadius: 6}}>
            {pre.loading ? <small>Checking…</small> : pre.error ? <small>{pre.error}</small> : (
              <small><b>Approved drafts waiting for export ({pre.total})</b><br />
                {pre.noMeaning} without any meaning {pre.noMeaning > 0 && <a href="#" onClick={(x) => { x.preventDefault(); showApproved('', '', 'nomeaning') }}>show</a>}<br />
                {pre.nounNoGender} nouns without gender {pre.nounNoGender > 0 && <a href="#" onClick={(x) => { x.preventDefault(); showApproved('noun', 'none', '') }}>show</a>}<br />
                {pre.expert} still marked “needs expert” {pre.expert > 0 && <a href="#" onClick={(x) => { x.preventDefault(); showApproved('', '', 'expert') }}>show</a>}<br />
                {pre.guessed} genders filled in automatically, not checked yet {pre.guessed > 0 && <a href="#" onClick={(x) => { x.preventDefault(); showApproved('', '', 'guessed') }}>show</a>}</small>
            )}{' '}<button className="alt" onClick={() => setPre(null)}>Close</button>
          </div>
        )}
        {showSess && (
          <div style={{marginTop: 8, padding: '6px 8px', background: '#faf6ee', borderRadius: 6}}>
            <small><b>Today’s review session</b><br />
              {sess.approved} approved ({sess.bulk} of them in bulk) · {sess.rejected} rejected · {Math.max(sess.expert, 0)} marked “needs expert”<br />
              {sess.start ? `first decision at ${new Date(sess.start).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})}` : 'no decisions yet today'}{c ? ` · ${c.pending} still to review` : ''}</small>{' '}
            <button className="alt" onClick={() => { const z = blankSess(); setSess(z); try { localStorage.setItem(SESS_KEY, JSON.stringify(z)) } catch (e) { /* storage off */ } }}>Start a new session</button>{' '}
            <button className="alt" onClick={() => setShowSess(false)}>Close</button>
          </div>
        )}
        {prog && (
          <div style={{marginTop: 8, padding: '6px 8px', background: '#faf6ee', borderRadius: 6}}>
            {prog.loading ? <small>Counting…</small> : prog.error ? <small>{prog.error}</small> : (
              <small><b>Decisions by people, last 14 days</b><br />
                {prog.days.length ? prog.days.map((x) => `${x.day.slice(5)}: ${x.approved + x.rejected}`).join(' · ') : 'none yet'}<br />
                {prog.pending} drafts left to review{prog.perDay ? ` · about ${prog.perDay} per working day lately, so roughly ${prog.etaDays} working days to go` : ''}</small>
            )}{' '}<button className="alt" onClick={() => setProg(null)}>Close</button>
          </div>
        )}
        {pendingView && data && items.length > 0 && (
          <div style={{marginTop: 8, padding: '6px 8px', background: '#faf6ee', borderRadius: 6}}>
            <label style={{display: 'inline-flex', alignItems: 'center', gap: 4, cursor: 'pointer'}}>
              <input type="checkbox" style={{width: 'auto', margin: 0}} checked={sel.size > 0 && sel.size === allIds.length} onChange={(x) => setSel(x.target.checked ? new Set(allIds) : new Set())} /> <small>Select all {allIds.length} shown</small>
            </label>{' '}
            <button disabled={busy || !sel.size} onClick={() => bulkIds('approve')}>✔ Approve selected ({sel.size})</button>{' '}
            <button className="alt" disabled={busy || !sel.size} onClick={() => bulkIds('reject')}>✖ Reject selected ({sel.size})</button>{' '}
            <button className="alt" disabled={busy} onClick={() => bulkFilter('approve')}>Approve all {data.total} in this list</button>{' '}
            <button className="alt" disabled={busy} onClick={() => bulkFilter('reject')}>Reject all {data.total} in this list</button>{' '}
            <button className="alt" disabled={busy} onClick={applyFixes}>✎ Apply agent fix to all in this list</button>{' '}
            <label style={{display: 'inline-flex', alignItems: 'center', gap: 4, cursor: 'pointer'}}><input type="checkbox" style={{width: 'auto', margin: 0}} checked={skipNl} onChange={(x) => setSkipNl(x.target.checked)} /> <small>when approving in bulk, skip nouns without gender</small></label>
            {msg && <small> {msg}</small>}
          </div>
        )}
        {!q && status === 'pending' && c && (c.agentOk + c.agentCheck) > 0 && (
          <div style={{marginTop: 8}}>
            {AGENT_TABS.map(([k, label]) => {
              const n = k === 'ok' ? c.agentOk : k === 'check' ? c.agentCheck : k === 'none' ? c.agentNone : c.pending
              return <button key={k} className={'tab' + (agent === k ? ' on' : '')} onClick={() => setAgent(k)}>{label} ({n})</button>
            })}
            {c.agentOk > 0 && <> <button disabled={busy} onClick={bulk}>✔ Approve the agent-OK ones (up to 50)</button></>}
            {!pendingView || !items.length ? msg && <small> {msg}</small> : null}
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
      {data && items.map((d) => <Draft key={d._id + d._rev} d={d} status={shown} onDone={done} api={api} post={post} onFind={find} picked={sel.has(d._id)} onPick={pick} onExpert={(on) => addSess({expert: on ? 1 : -1})} focused={pendingView && !!items[cur] && items[cur]._id === d._id} />)}
      {data && data.total > data.offset + items.length && <div className="card"><small>Showing the first {items.length} of {data.total}. Approve or reject some, or choose “200 per page”; the list refills as you go.</small></div>}
    </main>
  )
}
