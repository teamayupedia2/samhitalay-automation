import {useEffect, useState} from 'react'

// "Book codes" tab: every book code (your Studio list + codes found in Sanity), edit the names, rename a code.
// Names are saved straight to the granth-<CODE> document. A code rename runs as a GitHub workflow (preview first, backup before it writes).
const CODE_RE = /^[A-Z0-9_]{2,40}$/

function Row({b, api, post, reload}) {
  const [en, setEn] = useState(b.titleEn), [sa, setSa] = useState(b.titleSa)
  const [nc, setNc] = useState('')
  const [note, setNote] = useState(null)
  const [busy, setBusy] = useState(false)
  const dirty = en !== b.titleEn || sa !== b.titleSa
  const run = async (fn) => { setBusy(true); setNote(null); try { setNote({ok: true, text: await fn()}) } catch (e) { setNote({ok: false, text: e.message}) } setBusy(false) }
  const saveNames = () => run(async () => { await post('/api/books/names', {code: b.code, titleEn: en, titleSa: sa}); reload(); return 'Names saved in Sanity.' })
  const rename = (apply) => run(async () => {
    const code = nc.trim().toUpperCase()
    if (!CODE_RE.test(code)) throw new Error('New code: capital letters, digits and _ only (2-40 characters).')
    if (apply && !window.confirm(`Rename ${b.code} to ${code} in Sanity now?\n\nAll ${b.chapters + b.drafts} chapter document(s) and the book entry are copied to the new code and the old ones removed. A backup is saved first (see the run's Artifacts on GitHub).\n\n${b.inCatalog ? 'This book is in your Studio list: afterwards change the code in structure.ts and review-app/lib/granth-catalog.json too, or the Studio will show it as unlisted.' : ''}`)) return 'Cancelled.'
    const r = await post('/api/books/rename', {old: b.code, new: code, apply})
    return `${apply ? 'Rename' : 'Preview'} started. Read the result in the GitHub run: ${r.runs}`
  })
  return (
    <div className="card">
      <b>{b.code}</b> <small className="muted">{b.inCatalog ? b.group : 'not in your Studio list'} · {b.chapters} chapters{b.drafts ? ` + ${b.drafts} drafts` : ''}{b.hasGranth ? '' : ' · no book entry yet'}{b.jobs.length ? ` · imports: ${b.jobs.join(', ')}` : ''}</small>
      <div style={{display: 'flex', gap: 8, flexWrap: 'wrap', margin: '6px 0'}}>
        <input style={{flex: '1 1 200px'}} value={en} onChange={(e) => setEn(e.target.value)} placeholder="English name" />
        <input style={{flex: '1 1 200px'}} value={sa} onChange={(e) => setSa(e.target.value)} placeholder="Sanskrit name" lang="sa" />
        <button disabled={!dirty || busy} onClick={saveNames}>Save names</button>
      </div>
      <div style={{display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center'}}>
        <input style={{width: 160}} value={nc} onChange={(e) => setNc(e.target.value.toUpperCase())} placeholder="New code" />
        <button className="alt" disabled={!nc.trim() || busy} onClick={() => rename(false)}>Preview rename</button>
        <button disabled={!nc.trim() || busy} onClick={() => rename(true)}>Rename in Sanity</button>
      </div>
      {note && <p className={note.ok ? 'muted' : 'tag-no'} style={{margin: '6px 0 0'}}>{note.text}</p>}
    </div>
  )
}

export default function BookCodes({api, post}) {
  const [books, setBooks] = useState(null)
  const [err, setErr] = useState('')
  const [q, setQ] = useState('')
  const load = () => api('/api/books').then((r) => { setBooks(r.books); setErr('') }).catch((e) => setErr(e.message))
  useEffect(() => { load() }, [])
  const shown = (books || []).filter((b) => !q.trim() || `${b.code} ${b.titleEn} ${b.titleSa}`.toLowerCase().includes(q.trim().toLowerCase()))
  return (
    <main>
      <div className="card">
        <b>Book codes</b> <button className="alt" onClick={load}>Refresh</button> <small className="muted">{books ? `${books.length} books` : ''}</small>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search code or name" style={{display: 'block', marginTop: 6}} />
        <small className="muted">Names are saved to Sanity immediately. Renaming a code copies every chapter to the new code; always press "Preview rename" first.</small>
        {err && <p className="tag-no">{err}</p>}
        {!books && !err && <p className="muted">Loading…</p>}
      </div>
      {shown.map((b) => <Row key={b.code} b={b} api={api} post={post} reload={load} />)}
    </main>
  )
}
