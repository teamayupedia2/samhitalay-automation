import {useEffect, useMemo, useState} from 'react'
import PdfReview from './PdfReview.jsx'
import AddBook from './AddBook.jsx'
import MyImports from './MyImports.jsx'
import BookCodes from './BookCodes.jsx'
import AddKosha from './AddKosha.jsx'
import GlossaryReview from './GlossaryReview.jsx'
import Documents from './Documents.jsx'
import LinkBox from './LinkBox.jsx'

const api = async (path, opts) => {
  const r = await fetch(path, opts)
  const j = await r.json().catch(() => ({}))
  if (r.status === 401 && !path.startsWith('/api/auth/')) { location.reload(); throw new Error('Signed out') }
  if (!r.ok) throw new Error(j.error || r.statusText)
  return j
}
const post = (path, body) =>
  api(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})})
const fmt = (iso) => (iso ? new Date(iso).toLocaleString([], {dateStyle: 'medium', timeStyle: 'short'}) : '')
const isAiTr = (t) => t.auto === true || String(t.author || '').startsWith('AI (')       // machine-written (new flag or old author text)
const rows = (t) => Math.max(2, Math.min(10, String(t || '').split('\n').length + 1))
const STATUS = {unreviewed: 'Unreviewed', approved: 'Approved', human: 'Original'}

/* ------------------------------------------------------------------ sign in */
function Login({onDone}) {
  const [f, setF] = useState({username: '', password: ''})
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const submit = async (e) => {
    e.preventDefault()
    setBusy(true); setErr('')
    try { const r = await post('/api/auth/login', f); onDone(r.user) } catch (x) { setErr(x.message) }
    setBusy(false)
  }
  return (
    <div className="login">
      <form className="card" onSubmit={submit}>
        <h2>Sign in</h2>
        <p className="muted">AyuPedia review</p>
        <label>Username
          <input value={f.username} autoFocus autoComplete="username" onChange={(e) => setF({...f, username: e.target.value})} />
        </label>
        <label>Password
          <span className="pw">
            <input type={show ? 'text' : 'password'} value={f.password} autoComplete="current-password"
              onChange={(e) => setF({...f, password: e.target.value})} />
            <button type="button" className="alt" onClick={() => setShow(!show)}>{show ? 'Hide' : 'Show'}</button>
          </span>
        </label>
        {err && <p className="err">{err}</p>}
        <button className="ok wide" disabled={busy || !f.username || !f.password}>{busy ? 'Signing in…' : 'Sign in'}</button>
      </form>
    </div>
  )
}

/* ------------------------------------------------------------------ small pieces */
const Score = ({label, v}) => (v == null ? null : (
  <span className={'score ' + (v >= 80 ? 'good' : v >= 60 ? 'mid' : 'low')}
    title={`${label} match ${v}%. Heuristic: how closely this output follows the original verse (80+ good, 60-79 check, under 60 look closely).`}>
    {label} {v}%
  </span>
))
const Flags = ({flags}) => flags.map((x) => <span className={'flag' + (x.startsWith('edited-by-') ? ' edited' : '')} key={x}>{x}</span>)

function Unit({u, chapterId, onChange, bare, showAll}) {
  const [editing, setEditing] = useState(false)
  const [f, setF] = useState({})
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const start = () => {
    const tr = {}
    ;(u.translations || []).filter(isAiTr).forEach((t) => { tr[t._key] = t.text })
    setF({sandhiviccheda: u.sandhiviccheda || '', anvaya: u.anvaya || '', tr})
    setErr(''); setEditing(true)
  }
  const save = async () => {
    setBusy(true); setErr('')
    try {
      const r = await post(`/api/chapters/${encodeURIComponent(chapterId)}/units/${u.kind}/${u._key}/edit`,
        {sandhiviccheda: f.sandhiviccheda, anvaya: f.anvaya, translations: f.tr})
      if (r.changed) {
        onChange({
          ...u,
          sandhiviccheda: r.values.sandhiviccheda ?? u.sandhiviccheda,
          anvaya: r.values.anvaya ?? u.anvaya,
          translations: (u.translations || []).map((t) => (r.values[t._key] !== undefined ? {...t, text: r.values[t._key]} : t)),
          flags: r.flags || u.flags,
          sandhiScore: r.sandhiScore,
          anvayaScore: r.anvayaScore,
        })
      }
      setEditing(false)
    } catch (e) { setErr(e.message) }
    setBusy(false)
  }
  const shownTr = (u.translations || []).filter((t) => showAll || isAiTr(t))
  const aiTr = (u.translations || []).filter(isAiTr)
  return (
    <div className={bare ? 'bare' : 'card'}>
      {!bare && (
        <div className="vhead2">
          <b>{u.citation || `Verse ${u.verseNumber ?? ''}`}</b>
          <Flags flags={u.flags} />
          <span className="scores"><Score label="Sandhi" v={u.sandhiScore} /> <Score label="Anvaya" v={u.anvayaScore} /></span>
        </div>
      )}
      <small>Mula</small>
      <pre>{u.mula}</pre>
      {!editing ? (
        <>
          <small>Sandhi-viccheda</small><pre>{u.sandhiviccheda}</pre>
          <small>Anvaya</small><pre>{u.anvaya}</pre>
          {shownTr.map((t) => <div key={t._key}><small>{t.language} ({isAiTr(t) ? 'draft' : t.author || 'other'})</small><pre>{t.text}</pre></div>)}
          <button className="alt" onClick={start}>✎ Edit</button>
        </>
      ) : (
        <>
          <small>Sandhi-viccheda</small>
          <textarea rows={rows(f.sandhiviccheda)} value={f.sandhiviccheda} onChange={(e) => setF({...f, sandhiviccheda: e.target.value})} />
          <small>Anvaya</small>
          <textarea rows={rows(f.anvaya)} value={f.anvaya} onChange={(e) => setF({...f, anvaya: e.target.value})} />
          {aiTr.map((t) => (
            <div key={t._key}>
              <small>{t.language} (draft)</small>
              <textarea rows={rows(f.tr[t._key])} value={f.tr[t._key] ?? ''} onChange={(e) => setF({...f, tr: {...f.tr, [t._key]: e.target.value}})} />
            </div>
          ))}
          {err && <p className="err">{err}</p>}
          <button className="ok" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Save'}</button>
          <button className="alt" disabled={busy} onClick={() => setEditing(false)}>Cancel</button>
        </>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ screen 1: sample */
function Sample({me}) {
  const [list, setList] = useState([])
  const [cur, setCur] = useState(new URLSearchParams(location.search).get('chapter'))
  const [data, setData] = useState(null)
  const [msg, setMsg] = useState('')
  const loadList = () => api('/api/chapters').then(setList).catch((e) => setMsg(e.message))
  const loadSample = (id) => {
    setData(null)
    api(`/api/chapters/${encodeURIComponent(id)}/sample`).then(setData).catch((e) => setMsg(e.message))
  }
  useEffect(() => { loadList() }, [])
  useEffect(() => { if (cur) loadSample(cur) }, [cur])
  const decide = async (action) => {
    if (action === 'reject' && !confirm('Clear the draft text of this chapter so it is regenerated?')) return
    try {
      await post(`/api/chapters/${encodeURIComponent(cur)}/${action}`)
      setMsg(action === 'approve' ? `Approved ✔ (recorded as ${me})` : 'Rejected – it will be regenerated by the next run')
      setCur(null); setData(null); loadList()
    } catch (e) { setMsg(e.message) }
  }
  const replaceUnit = (nu) => setData((d) => ({...d, sample: d.sample.map((x) => (x._key === nu._key ? nu : x))}))
  return (
    <main>
      <div>
        <div className="card"><b>Chapters to review</b><br /><small>{list.length} waiting</small></div>
        {list.map((c) => (
          <div key={c._id} className={'card item' + (c._id === cur ? ' on' : '')} onClick={() => { setMsg(''); setCur(c._id) }}>
            {c.book && <div className="book">{c.book}{c.bookSa ? ` · ${c.bookSa}` : ''}</div>}
            {c.title}<br />
            <small>{c.sthanaLabel ? `${c.sthanaLabel} · ` : ''}{c.units} units · {c.flagged} flagged</small>
          </div>
        ))}
      </div>
      <div>
        {msg && <div className="card">{msg}</div>}
        {!cur && !msg && <div className="card">Pick a chapter on the left.</div>}
        {cur && !data && !msg && <div className="card">Loading…</div>}
        {data && (
          <>
            <div className="card">
              {data.book && <div className="book">{data.book}{data.bookSa ? ` · ${data.bookSa}` : ''}</div>}
              <b>{data.title}</b> <small>showing {data.sample.length} of {data.total} unreviewed units</small>
            </div>
            {data.sample.map((u) => <Unit key={u._key} u={u} chapterId={cur} onChange={replaceUnit} />)}
            <button className="ok" onClick={() => decide('approve')}>Approve chapter</button>
            <button className="alt" onClick={() => loadSample(cur)}>Show another sample</button>
            <button className="no" onClick={() => decide('reject')}>Reject &amp; redo</button>
          </>
        )}
      </div>
    </main>
  )
}

/* ------------------------------------------------------------------ screen 2: all verses, by book */
const minScore = (u) => Math.min(u.sandhiScore ?? 101, u.anvayaScore ?? 101)

function Browse({me}) {
  const [groups, setGroups] = useState(null)
  const [open, setOpen] = useState({})
  const [q, setQ] = useState('')
  const [curId, setCurId] = useState(null)
  const [ch, setCh] = useState(null)
  const [err, setErr] = useState('')
  const [filter, setFilter] = useState('all')
  const [sort, setSort] = useState('order')
  const [vq, setVq] = useState('')
  const [limit, setLimit] = useState(40)
  const [expanded, setExpanded] = useState({})

  const loadBooks = () => api('/api/books').then(setGroups).catch((e) => setErr(e.message))
  const loadCh = (id) => api(`/api/chapters/${encodeURIComponent(id)}/units`).then(setCh).catch((e) => setErr(e.message))
  useEffect(() => { loadBooks() }, [])
  const pick = (id) => { setCurId(id); setCh(null); setErr(''); setFilter('all'); setSort('order'); setVq(''); setLimit(40); setExpanded({}); loadCh(id) }

  const decide = async (action) => {
    if (action === 'reject' && !confirm('Clear the draft text of this chapter so it is regenerated?')) return
    try { await post(`/api/chapters/${encodeURIComponent(curId)}/${action}`); loadBooks(); loadCh(curId) } catch (e) { setErr(e.message) }
  }
  const replaceUnit = (nu) => setCh((c) => ({...c, units: c.units.map((x) => (x._key === nu._key ? nu : x))}))

  const counts = useMemo(() => {
    const u = ch ? ch.units : []
    return {
      all: u.length,
      flagged: u.filter((x) => x.flags.length).length,
      low: u.filter((x) => minScore(x) < 60).length,
      unreviewed: u.filter((x) => x.status === 'unreviewed').length,
      approved: u.filter((x) => x.status === 'approved').length,
    }
  }, [ch])
  const shown = useMemo(() => {
    if (!ch) return []
    const needle = vq.trim()
    let a = ch.units.filter((u) => {
      if (filter === 'flagged' && !u.flags.length) return false
      if (filter === 'low' && !(minScore(u) < 60)) return false
      if ((filter === 'unreviewed' || filter === 'approved') && u.status !== filter) return false
      if (needle && !`${u.citation} ${u.mula}`.includes(needle)) return false
      return true
    })
    if (sort === 'low') a = [...a].sort((x, y) => minScore(x) - minScore(y))
    if (sort === 'flags') a = [...a].sort((x, y) => y.flags.length - x.flags.length)
    return a
  }, [ch, filter, sort, vq])

  const needle = q.trim().toLowerCase()
  const isOpen = (key, dflt = false) => (needle ? true : open[key] ?? dflt)
  const toggle = (key, dflt = false) => setOpen({...open, [key]: !isOpen(key, dflt)})
  const sum = (books, f) => books.reduce((n, b) => n + f(b), 0)
  const visibleGroups = (groups || [])
    .map((g) => ({...g, books: g.books
      .map((b) => ({...b, chapters: b.chapters.filter((c) => !needle || `${g.title} ${b.en} ${b.sa} ${c.title}`.toLowerCase().includes(needle))}))
      .filter((b) => b.chapters.length)}))
    .filter((g) => g.books.length)

  return (
    <main>
      <div>
        <div className="card">
          <b>Books</b> <small>in your Studio order</small>
          <input className="search" placeholder="Search book or chapter" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        {!groups && !err && <div className="card">Loading…</div>}
        {visibleGroups.map((g, gi) => (
          <div className="card" key={g.title}>
            <div className="bookhead" onClick={() => toggle('g:' + g.title, gi === 0)}>
              <span className="caret">{isOpen('g:' + g.title, gi === 0) ? '▾' : '▸'}</span> <b>{g.title}</b><br />
              <small>{g.books.length} books · {sum(g.books, (b) => b.units)} units · {sum(g.books, (b) => b.flagged)} flagged{sum(g.books, (b) => b.unreviewed) ? ` · ${sum(g.books, (b) => b.unreviewed)} to review` : ''}</small>
            </div>
            {isOpen('g:' + g.title, gi === 0) && g.books.map((b) => (
              <div className="bookbox" key={b.code}>
                <div className="bookhead" onClick={() => toggle('b:' + b.code)}>
                  <span className="caret">{isOpen('b:' + b.code) ? '▾' : '▸'}</span> <b>{b.en}</b> <small>{b.sa}</small><br />
                  <small>{b.chapters.length} chapters · {b.units} units · {b.flagged} flagged{b.unreviewed ? ` · ${b.unreviewed} to review` : ''}</small>
                </div>
                {isOpen('b:' + b.code) && b.chapters.map((c, i) => (
                  <div key={c._id}>
                    {c.sthanaLabel && c.sthanaLabel !== b.chapters[i - 1]?.sthanaLabel && <div className="sthana">{c.sthanaLabel}</div>}
                    <div className={'chitem' + (c._id === curId ? ' on' : '')} onClick={() => pick(c._id)}>
                      <span className={'dot ' + c.status} title={STATUS[c.status] || c.status} /> {c.title}
                      <small> · {c.units} · {c.flagged} flagged</small>
                    </div>
                  </div>
                ))}
              </div>
            ))}
          </div>
        ))}
      </div>
      <div>
        {err && <div className="card">{err}</div>}
        {!curId && !err && <div className="card">Open a book on the left, then pick a chapter to see all its verses.</div>}
        {curId && !ch && !err && <div className="card">Loading…</div>}
        {ch && (
          <>
            <div className="card">
              {ch.book && <div className="book">{ch.book}{ch.bookSa ? ` · ${ch.bookSa}` : ''}</div>}
              <b>{ch.title}</b>
              <div className="statusline">
                {ch.status === 'unreviewed' && <>Awaiting review <button className="ok" onClick={() => decide('approve')}>Approve chapter</button> <button className="no" onClick={() => decide('reject')}>Reject &amp; redo</button></>}
                {ch.status === 'approved' && <span className="tag-ok">✔ Approved by {ch.by || 'unknown'} · {fmt(ch.at)}</span>}
                {ch.status === 'rejected' && <span className="tag-no">✖ Rejected by {ch.by || 'unknown'} · {fmt(ch.at)} – will be regenerated</span>}
              </div>
              <div className="chips">
                {[['all', 'All'], ['flagged', 'Flagged'], ['low', 'Low match'], ['unreviewed', 'Unreviewed'], ['approved', 'Approved']].map(([k, label]) => (
                  <button key={k} className={'chip' + (filter === k ? ' on' : '')} onClick={() => { setFilter(k); setLimit(40) }}>{label} ({counts[k]})</button>
                ))}
              </div>
              <div className="tools">
                <input className="search" placeholder="Find in verses (Devanagari or citation)" value={vq} onChange={(e) => { setVq(e.target.value); setLimit(40) }} />
                <select value={sort} onChange={(e) => setSort(e.target.value)}>
                  <option value="order">Chapter order</option>
                  <option value="low">Lowest match first</option>
                  <option value="flags">Most flags first</option>
                </select>
              </div>
              <small>Showing {Math.min(limit, shown.length)} of {shown.length} verses. Match % = how closely the draft follows the original verse (80+ good, 60-79 check, under 60 look closely) – a pointer, not a verdict.</small>
            </div>
            {shown.slice(0, limit).map((u) => {
              const isOpen = !!expanded[u._key]
              return (
                <div className="card" key={u._key}>
                  <div className="vhead2 click" onClick={() => setExpanded({...expanded, [u._key]: !isOpen})}>
                    <span className="caret">{isOpen ? '▾' : '▸'}</span> <b>{u.citation || `Verse ${u.verseNumber ?? ''}`}</b>
                    <span className={'pill ' + u.status}>{STATUS[u.status]}</span>
                    <Flags flags={u.flags} />
                    <span className="scores"><Score label="Sandhi" v={u.sandhiScore} /> <Score label="Anvaya" v={u.anvayaScore} /></span>
                  </div>
                  {!isOpen && <div className="snip">{u.mula}</div>}
                  {isOpen && <Unit u={u} chapterId={ch._id} onChange={replaceUnit} bare showAll />}
                </div>
              )
            })}
            {shown.length > limit && <button className="alt" onClick={() => setLimit(limit + 60)}>Show 60 more</button>}
          </>
        )}
      </div>
    </main>
  )
}

/* ------------------------------------------------------------------ screen: translations (teekas and extra languages) */
const trId = (i) => `${i.kind}|${i.unitKey}|${i.teekaKey}|${i.trKey}`
const shuffle = (a) => { const x = [...a]; for (let i = x.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [x[i], x[j]] = [x[j], x[i]] } return x }

function TrItem({it, chapterId, onSaved}) {
  const [text, setText] = useState(it.text)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const changed = text.trim() !== it.text.trim()
  const save = async () => {
    setBusy(true); setNote('')
    try {
      const r = await post(`/api/tr/chapters/${encodeURIComponent(chapterId)}/edit`,
        {kind: it.kind, unitKey: it.unitKey, teekaKey: it.teekaKey, trKey: it.trKey, text})
      onSaved(it, r.text); setNote('Saved ✓')
    } catch (e) { setNote(e.message) }
    setBusy(false)
  }
  return (
    <div className="card">
      <div className="vhead2">
        <b>{it.citation}</b> <span className="pill unreviewed">{it.label}</span> <span className="flag">{it.language}</span>
        {it.editedBy && <span className="flag edited">edited-by-{it.editedBy}</span>}
      </div>
      <details><summary><small>Sanskrit original</small></summary><pre>{it.src}</pre></details>
      <textarea rows={Math.max(4, Math.min(16, Math.ceil(text.length / 90)))} value={text} onChange={(e) => { setText(e.target.value); setNote('') }} />
      <button className="ok" disabled={busy || !changed} onClick={save}>{busy ? 'Saving…' : 'Save edit'}</button> <small>{note}</small>
    </div>
  )
}

function Translations({me}) {
  const [list, setList] = useState(null)
  const [cur, setCur] = useState(null)
  const [data, setData] = useState(null)
  const [shown, setShown] = useState([])
  const [all, setAll] = useState(false)
  const [msg, setMsg] = useState('')
  const loadList = () => api('/api/tr/chapters').then(setList).catch((e) => setMsg(e.message))
  useEffect(() => { loadList() }, [])
  const open = (id) => {
    setCur(id); setData(null); setMsg(''); setAll(false)
    api(`/api/tr/chapters/${encodeURIComponent(id)}`).then((d) => { setData(d); setShown(shuffle(d.items).slice(0, 5).map(trId)) }).catch((e) => setMsg(e.message))
  }
  const decide = async (action) => {
    if (action === 'reject' && !confirm('Delete these draft translations so they are generated again?')) return
    try {
      await post(`/api/tr/chapters/${encodeURIComponent(cur)}/${action}`)
      setMsg(action === 'approve' ? `Approved ✔ (recorded as ${me})` : 'Deleted – the next translation run will redo them')
      setCur(null); setData(null); loadList()
    } catch (e) { setMsg(e.message) }
  }
  const saved = (it, text) => setData((d) => ({...d, items: d.items.map((x) => (trId(x) === trId(it) ? {...x, text, editedBy: me} : x))}))
  const items = data ? (all ? data.items : data.items.filter((i) => shown.includes(trId(i)))) : []
  return (
    <main>
      <div>
        <div className="card"><b>Translations to review</b><br /><small>Teekas and extra languages ({list ? list.length : '…'} chapters)</small></div>
        {list && !list.length && <div className="card">Nothing is waiting. Run the translation workflow on GitHub (Actions).</div>}
        {(list || []).map((c) => (
          <div key={c._id} className={'card item' + (c._id === cur ? ' on' : '')} onClick={() => open(c._id)}>
            {c.book && <div className="book">{c.book}{c.bookSa ? ` · ${c.bookSa}` : ''}</div>}
            {c.title}<br /><small>{c.sthanaLabel}</small>
          </div>
        ))}
      </div>
      <div>
        {msg && <div className="card">{msg}</div>}
        {!cur && !msg && <div className="card">Pick a chapter on the left.</div>}
        {cur && !data && !msg && <div className="card">Loading…</div>}
        {data && (
          <>
            <div className="card">
              {data.book && <div className="book">{data.book}{data.bookSa ? ` · ${data.bookSa}` : ''}</div>}
              <b>{data.title}</b> <small>{data.items.length} draft translations waiting · showing {items.length}</small>
            </div>
            {items.map((it) => <TrItem key={trId(it)} it={it} chapterId={cur} onSaved={saved} />)}
            <button className="ok" onClick={() => decide('approve')}>Approve all {data.items.length} in this chapter</button>
            <button className="alt" onClick={() => { setAll(false); setShown(shuffle(data.items).slice(0, 5).map(trId)) }}>Show another sample</button>
            <button className="alt" onClick={() => setAll(true)}>Show all</button>
            <button className="no" onClick={() => decide('reject')}>Delete &amp; redo</button>
          </>
        )}
      </div>
    </main>
  )
}

/* ------------------------------------------------------------------ screen 3: history */
function History() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  useEffect(() => { api('/api/history').then(setData).catch((e) => setErr(e.message)) }, [])
  return (
    <main className="one">
      {err && <div className="card">{err}</div>}
      {!data && !err && <div className="card">Loading…</div>}
      {data && !data.length && <div className="card">Nothing approved or rejected yet.</div>}
      {data && data.length > 0 && <div className="card"><b>Review history</b> <small>latest 100 decisions</small></div>}
      {data && data.map((h) => (
        <div className="card" key={h._id}>
          <b>{h.book ? `${h.book} · ` : ''}{h.title}</b><br />
          <span className={h.status === 'approved' ? 'tag-ok' : 'tag-no'}>{h.status === 'approved' ? '✔ Approved' : '✖ Rejected'}</span>
          {' '}by <b>{h.by || 'unknown'}</b> <small>{fmt(h.at)} · {h.units} units</small>
        </div>
      ))}
    </main>
  )
}

/* ------------------------------------------------------------------ app shell */
export default function App() {
  const [me, setMe] = useState(undefined)         // undefined = checking, '' = signed out
  const [tab, setTab] = useState(() => new URLSearchParams(location.search).get('tab') || 'sample')
  useEffect(() => { api('/api/auth/me').then((r) => setMe(r.user)).catch(() => setMe('')) }, [])
  const logout = () => post('/api/auth/logout').then(() => { setMe(''); setTab('sample') })

  if (me === undefined) return <div className="login"><div className="card">Loading…</div></div>
  if (!me) return <Login onDone={setMe} />
  return (
    <>
      <nav className="nav">
        <span>
          {[['sample', 'Sample review'], ['all', 'All verses'], ['tr', 'Translations'], ['pdf', 'PDF review'], ['add', 'Add book'], ['imports', 'My imports'], ['kosha', 'Add kosha'], ['gloss', 'Glossary'], ['codes', 'Book codes'], ['docs', 'Documents'], ['history', 'History']].map(([k, label]) => (
            <button key={k} className={'tab' + (tab === k ? ' on' : '')} onClick={() => setTab(k)}>{label}</button>
          ))}
        </span>
        <span className="who"><small title="If this is not the newest version number, the latest files are not deployed yet">v2026-12-13a</small> {me} <button className="alt" onClick={logout}>Sign out</button></span>
      </nav>
      {tab === 'sample' && <Sample me={me} />}
      {tab === 'all' && <Browse me={me} />}
      {tab === 'tr' && <Translations me={me} />}
      {tab === 'pdf' && <PdfReview me={me} api={api} post={post} />}
      {tab === 'add' && <AddBook api={api} post={post} />}
      {tab === 'codes' && <BookCodes api={api} post={post} />}
      {tab === 'imports' && <MyImports api={api} post={post} />}
      {tab === 'kosha' && <AddKosha api={api} post={post} />}
      {tab === 'gloss' && <GlossaryReview api={api} post={post} />}
      {tab === 'docs' && <Documents api={api} post={post} />}
      {tab === 'history' && <History />}
      <LinkBox api={api} post={post} />
    </>
  )
}
