import {useEffect, useState} from 'react'
import CATALOG from '../lib/granth-catalog.json'

// "Add book" tab: paste a link or upload a PDF. The site starts the "PDF import" workflow on GitHub;
// the OCR then runs there (it can take hours for a big book and continues every 6 hours until every page is read).
const BOOKS = CATALOG.groups.flatMap((g) => g.books.map((b) => ({code: b.code, en: b.en, group: g.title})))
const NONE = 'No commentary'                       // pdf_import.py reads this value as "the book has only root text"
const LANGS = ['Hindi', 'Sanskrit', 'English', 'Marathi', 'Gujarati', 'Telugu', 'Kannada', 'Bengali', 'Tamil', 'Malayalam',
  'Odia', 'Punjabi', 'Assamese', 'Urdu', 'Nepali', 'Sinhala', 'Konkani', 'Maithili', 'Prakrit', 'Pali', 'Tibetan',
  'German', 'French', 'Russian', 'Japanese', 'Chinese']
const MAX_MB = 95
const STHANAS = [['', 'Find it from the printed titles'], ['1', '1: Sutrasthana'], ['2', '2: Sharirasthana'], ['3', '3: Nidanasthana'], ['4', '4: Chikitsasthana'], ['5', '5: Kalpasiddhisthana'], ['6', '6: Uttarasthana']]

function upload(path, file, onProgress) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest()
    x.open('POST', path)
    x.setRequestHeader('Content-Type', 'application/pdf')
    x.upload.onprogress = (e) => e.lengthComputable && onProgress(Math.round((e.loaded / e.total) * 100))
    x.onload = () => {
      let j = {}
      try { j = JSON.parse(x.responseText) } catch { /* not JSON */ }
      if (x.status === 401) { location.reload(); return reject(new Error('Signed out')) }
      x.status >= 200 && x.status < 300 ? resolve(j) : reject(new Error(j.error || `Upload failed (${x.status})`))
    }
    x.onerror = () => reject(new Error('Network error during upload'))
    x.send(file)
  })
}

// Type to search the list, or type any other language name and keep it.
function LanguageBox({value, options, onChange}) {
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState(false)        // until the user types, show the whole list
  const q = typed ? value.trim().toLowerCase() : ''
  const hits = options.filter((l) => l.toLowerCase().includes(q))
  const pick = (l) => { onChange(l); setOpen(false) }
  const finish = () => {                           // "hindi" -> "Hindi"; a new language gets a capital first letter
    const t = value.trim()
    onChange(options.find((l) => l.toLowerCase() === t.toLowerCase()) || t.charAt(0).toUpperCase() + t.slice(1))
    setOpen(false)
  }
  return (
    <div>
      <input value={value} maxLength={40} placeholder="Search or type a language (in English letters)" autoComplete="off"
        onFocus={(e) => { e.target.select(); setTyped(false); setOpen(true) }} onClick={() => setOpen(true)} onBlur={finish}
        onChange={(e) => { onChange(e.target.value); setTyped(true); setOpen(true) }}
        onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); hits.length && value.trim() ? pick(hits[0]) : finish() } if (e.key === 'Escape') setOpen(false) }} />
      {open && (
        <div style={{maxHeight: 180, overflowY: 'auto', border: '1px solid #ccc', borderRadius: 6, background: '#fff'}}>
          {hits.map((l) => <div key={l} onMouseDown={(e) => { e.preventDefault(); pick(l) }} style={{padding: '4px 10px', cursor: 'pointer', background: l === value ? '#f1e7d6' : 'transparent'}}>{l}</div>)}
          {!hits.length && <div className="muted" style={{padding: '4px 10px'}}>Not in the list: “{value.trim()}” will be used as typed.</div>}
        </div>
      )}
    </div>
  )
}

export default function AddBook({api, post}) {
  const [mode, setMode] = useState('link')
  const [f, setF] = useState({name: '', language: 'Hindi', url: ''})
  const [cm, setCm] = useState({on: false, target: '', author: '', first: ''})   // commentary on a book that already exists in Sanity
  const [file, setFile] = useState(null)
  const [busy, setBusy] = useState(false)
  const [pct, setPct] = useState(0)
  const [msg, setMsg] = useState(null)               // {ok, text}
  const [runs, setRuns] = useState([])
  const [runErr, setRunErr] = useState('')

  const loadRuns = () => api('/api/import/runs').then((r) => { setRuns(r.runs || []); setRunErr('') }).catch((e) => setRunErr(e.message))
  useEffect(() => { loadRuns() }, [])

  const known = BOOKS.find((b) => b.en.toLowerCase() === f.name.trim().toLowerCase())
  const code = cm.on ? cm.target : (known?.code || '')
  const ready = f.name.trim() && f.language.trim() && (!cm.on || cm.target) && (mode === 'link' ? /^https?:\/\//i.test(f.url.trim()) : file)

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true); setMsg(null); setPct(0)
    try {
      if (mode === 'link') {
        await post('/api/import', {url: f.url.trim(), name: f.name.trim(), language: f.language.trim(), code, ...(cm.on ? {mode: 'commentary', author: cm.author.trim() || f.name.trim(), firstSthana: cm.first} : {})})
      } else {
        if (file.size > MAX_MB * 1048576) throw new Error(`This file is ${(file.size / 1048576).toFixed(0)} MB (limit ${MAX_MB} MB). Put it on Internet Archive or Google Drive and use the link instead.`)
        const q = new URLSearchParams({name: f.name.trim(), language: f.language.trim(), code, filename: file.name, ...(cm.on ? {mode: 'commentary', author: cm.author.trim() || f.name.trim(), firstSthana: cm.first} : {})})
        await upload('/api/import?' + q, file, setPct)
      }
      setMsg({ok: true, text: `Started: ${f.name.trim()}. The first pages appear in a few minutes; follow progress in the "My imports" tab. ${cm.on ? 'When every page is read, "My imports" shows what would be attached; nothing is written until you press "Attach to Sanity".' : 'The chapters show in "PDF review" when every page is read.'}`})
      setF({name: '', language: f.language, url: ''}); setFile(null); setCm({on: false, target: '', author: '', first: ''})
      setTimeout(loadRuns, 4000)
    } catch (x) { setMsg({ok: false, text: x.message}) }
    setBusy(false)
  }

  return (
    <main>
      <form className="card" onSubmit={submit}>
        <h2>Add a book</h2>
        <p className="muted">Scanned or digital PDF. The text is read page by page, split into verses and commentary, and saved as chapters to review.</p>
        <div>
          <button type="button" className={'tab' + (mode === 'link' ? ' on' : '')} onClick={() => setMode('link')}>Paste a link</button>
          <button type="button" className={'tab' + (mode === 'file' ? ' on' : '')} onClick={() => setMode('file')}>Upload a PDF</button>
        </div>
        <label style={{display: 'flex', gap: 8, alignItems: 'center'}}>
          <input type="checkbox" checked={cm.on} onChange={(e) => { setCm({...cm, on: e.target.checked}); if (e.target.checked) setF({...f, language: 'Sanskrit'}) }} style={{width: 'auto'}} />
          This PDF is a commentary on a book that is already in Sanity
        </label>
        {cm.on && (
          <div className="card" style={{background: '#faf6ee'}}>
            <small className="muted">The existing verses and commentaries are never changed. Only one new commentary entry is added to each verse that matches (same sthana, chapter and verse number, and the same printed text).</small>
            <label>Book it belongs to
              <select value={cm.target} onChange={(e) => setCm({...cm, target: e.target.value})}>
                <option value="">Choose…</option>
                {BOOKS.map((b) => <option key={b.code} value={b.code}>{b.en} ({b.code})</option>)}
              </select>
            </label>
            <label>Name shown for this commentary
              <input value={cm.author} onChange={(e) => setCm({...cm, author: e.target.value})} placeholder="e.g. Hridayabodhika (Shridasa Pandita)" />
            </label>
            <label>This PDF starts in
              <select value={cm.first} onChange={(e) => setCm({...cm, first: e.target.value})}>{STHANAS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
            </label>
            <small className="muted">Big books are often split into parts. Add each part separately with its own link. Choose the sthana only if the first part of that PDF does not print it.</small>
          </div>
        )}
        <label>{cm.on ? 'Name of this commentary book' : 'Book name'}
          <input list="granth-names" value={f.name} onChange={(e) => setF({...f, name: e.target.value})} placeholder="e.g. Rasendra Chintamani" />
        </label>
        <datalist id="granth-names">{BOOKS.map((b) => <option key={b.code} value={b.en} />)}</datalist>
        <small className="muted">{cm.on ? '' : known ? `In your Studio list (${known.group}); code ${known.code}.` : f.name.trim() ? 'Not in your Studio list: a new code is made from the name. Add the book to structure.ts afterwards.' : ''}</small>
        <div>
          <div>Language of the commentary in this book</div>
          <LanguageBox value={f.language} options={cm.on ? LANGS : [NONE, ...LANGS]} onChange={(language) => setF((x) => ({...x, language}))} />
          {f.language === NONE && <small className="muted">Only the root text (verses, prose) is read; no commentary or translation is expected.</small>}
        </div>
        {mode === 'link'
          ? <label>Link (Internet Archive page, public Google Drive file, or a direct .pdf link)
              <input value={f.url} onChange={(e) => setF({...f, url: e.target.value})} placeholder="https://archive.org/details/..." />
            </label>
          : <label>PDF file (up to {MAX_MB} MB)
              <input type="file" accept="application/pdf,.pdf" onChange={(e) => setFile(e.target.files?.[0] || null)} />
            </label>}
        {mode === 'file' && <small className="muted">The file is stored in your Sanity project so the importer can fetch it; anyone who has its link can open it. Only upload books you may keep online.</small>}
        <p>
          <button disabled={!ready || busy}>{busy ? (mode === 'file' && pct < 100 ? `Uploading ${pct}%…` : 'Starting…') : 'Start import'}</button>
        </p>
        {msg && <p className={msg.ok ? 'tag-ok' : 'tag-no'}>{msg.text}</p>}
      </form>

      <div className="card">
        <b>Recent import runs</b> <button className="alt" onClick={loadRuns}>Refresh</button>
        {runErr && <p className="tag-no">{runErr}</p>}
        {!runErr && !runs.length && <p className="muted">No runs yet.</p>}
        {runs.map((r) => (
          <div key={r.id}>
            <a href={r.link} target="_blank" rel="noreferrer">{new Date(r.at).toLocaleString([], {dateStyle: 'medium', timeStyle: 'short'})}</a>
            {' '}<small>{r.event} · {r.status === 'completed' ? (r.conclusion || 'done') : r.status}</small>
          </div>
        ))}
      </div>
    </main>
  )
}
