import {useEffect, useRef, useState} from 'react'

// "PDF review" tab: chapters imported from a PDF, the page picture next to the OCR text, book info for the public page,
// and a history of who reviewed what. `api` and `post` come from App.jsx (same sign-in handling as the other screens).
const shuffle = (a) => { const x = [...a]; for (let i = x.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [x[i], x[j]] = [x[j], x[i]] } return x }
const grow = (t, min = 3, max = 14) => Math.max(min, Math.min(max, String(t || '').split('\n').length + 1, Math.ceil(String(t || '').length / 70)))
const isEdit = (f) => f.startsWith('edited-by-')
const real = (u) => u.flags.filter((f) => !isEdit(f) && f !== 'prose')
const HINT = {
  'sequence-gap': 'A verse number is missing before this one, or the order jumps. Check that the verse before is not lost.',
  'sequence-duplicate/backwards': 'This number is not higher than the one before. One verse may be read twice.',
  'missing-tika': 'No commentary was found for this verse on the page.',
  'no-verse-number': 'No closing number (॥ N ॥) was found, so the verse number is unknown.',
  'stray-latin': 'Latin letters or digits inside the Sanskrit. Probably a misread letter.',
  'odd-akshara': 'An impossible letter combination (for example two vowel signs in a row). Probably a misread letter.',
  'no-end-danda': 'The verse does not end with । or ॥. The end may be cut off.',
  prose: 'A prose passage: no verse number is expected.',
}
const hint = (f) => {
  const m = /^meter-(\d+)-of-(\d+)$/.exec(f)
  return m ? `The verse has ${m[1]} syllables; the usual meter has ${m[2]}. A letter was probably lost or misread.` : HINT[f] || ''
}
const KEYS = ['ऽ', '।', '॥', 'ँ', 'ं', 'ः', '्', 'ऋ', 'ज्ञ', 'क्ष', 'त्र', 'श्र', 'द्ध', 'ट्ट']

// word-level difference between the OCR read and the corrected text
function wordDiff(a, b) {
  const x = a.split(/\s+/).filter(Boolean), y = b.split(/\s+/).filter(Boolean)
  if (x.length * y.length > 40000) return [{k: 'eq', t: b}]
  const L = Array.from({length: x.length + 1}, () => new Array(y.length + 1).fill(0))
  for (let i = x.length - 1; i >= 0; i--) for (let j = y.length - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1])
  const out = []
  let i = 0, j = 0
  while (i < x.length && j < y.length) {
    if (x[i] === y[j]) { out.push({k: 'eq', t: x[i]}); i++; j++ }
    else if (L[i + 1][j] >= L[i][j + 1]) out.push({k: 'del', t: x[i++]})
    else out.push({k: 'ins', t: y[j++]})
  }
  while (i < x.length) out.push({k: 'del', t: x[i++]})
  while (j < y.length) out.push({k: 'ins', t: y[j++]})
  return out
}

function PageViewer({pages, shown, setShown, urls, sourceUrl, boxes}) {
  const [zoom, setZoom] = useState(false)
  const [hl, setHl] = useState(true)
  const url = urls[shown]
  const mine = (boxes || []).filter((b) => b.page === shown)
  return (
    <div>
      <div className="pdfnav">
        <button className="alt" onClick={() => setShown(shown - 1)} disabled={shown <= 1}>‹</button>
        <b>PDF page {shown}</b>
        <button className="alt" onClick={() => setShown(shown + 1)}>›</button>
        {pages.length > 1 && <small>verse continues on {pages.filter((p) => p !== shown).map((p) => `p${p}`).join(', ')}</small>}
        {url && <a href={url} target="_blank" rel="noreferrer"><small>open full size</small></a>}
        {mine.length > 0 && <label><small><input type="checkbox" checked={hl} onChange={(e) => setHl(e.target.checked)} /> highlight (approximate)</small></label>}
      </div>
      {url
        ? <div className={'pdfimg' + (zoom ? ' zoom' : '')}>
            <div className="pdfwrap">
              <img src={url} alt={`PDF page ${shown}`} loading="lazy" onClick={() => setZoom(!zoom)} />
              {hl && mine.map((b, i) => (
                <div key={i} className="pdfbox" style={{top: `${b.box[0] / 10}%`, left: `${b.box[1] / 10}%`, height: `${(b.box[2] - b.box[0]) / 10}%`, width: `${(b.box[3] - b.box[1]) / 10}%`}} />
              ))}
            </div>
          </div>
        : <div className="pdfimg empty"><small>No picture for this page (the import ran with PDF_VIEWER=off, or the page was not a plain image).
          {sourceUrl && <> <a href={sourceUrl} target="_blank" rel="noreferrer">Open the source</a> and go to page {shown}.</>}</small></div>}
      <small>Click the picture to zoom.</small>
    </div>
  )
}

function Verse({u, chapterId, data, onSaved}) {
  const [mula, setMula] = useState(u.mula)
  const [tika, setTika] = useState(u.tika)
  const [shown, setShown] = useState(u.page || (u.pages || [])[0] || 1)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const last = useRef('mula'), mulaRef = useRef(null), tikaRef = useRef(null)
  const changed = mula.trim() !== u.mula.trim() || tika.trim() !== u.tika.trim()
  const differs = u.ocrMula.trim() !== mula.trim() || u.ocrTika.trim() !== tika.trim()
  const save = async () => {
    if (busy || !changed) return
    setBusy(true); setNote('')
    try {
      const r = await onSaved.post(`/api/pdf/chapters/${encodeURIComponent(chapterId)}/units/${u._key}/edit`, {mula, tika})
      onSaved.update(u._key, {mula: r.mula ?? mula, tika: r.tika ?? tika, hasTika: true, flags: r.flags || u.flags, editedBy: r.flags ? onSaved.me : u.editedBy})
      setNote('Saved ✓')
    } catch (e) { setNote(e.message) }
    setBusy(false)
  }
  const ins = (ch) => {
    const which = last.current, el = which === 'tika' ? tikaRef.current : mulaRef.current
    const val = which === 'tika' ? tika : mula, set = which === 'tika' ? setTika : setMula
    const a = el.selectionStart ?? val.length, b = el.selectionEnd ?? a
    set(val.slice(0, a) + ch + val.slice(b)); setNote('')
    setTimeout(() => { el.focus(); el.setSelectionRange(a + ch.length, a + ch.length) }, 0)
  }
  const keys = (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save() }
    else if (e.altKey && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
      const all = [...document.querySelectorAll('textarea[data-m]')]
      const n = all[all.indexOf(mulaRef.current) + (e.key === 'ArrowDown' ? 1 : -1)]
      if (n) { e.preventDefault(); n.focus(); n.closest('.card').scrollIntoView({block: 'start', behavior: 'smooth'}) }
    }
  }
  const diff = wordDiff(u.ocrMula, mula)
  return (
    <div className="card" onKeyDown={keys}>
      <div className="vhead2">
        <b>{u.citation}</b>
        {u.flags.map((f) => <span key={f} className={'flag' + (isEdit(f) ? ' edited' : '')} title={hint(f)}>{f}</span>)}
      </div>
      <div className="pdfgrid">
        <PageViewer pages={u.pages} shown={shown} setShown={setShown} urls={data.pages} sourceUrl={data.sourceUrl} boxes={u.boxes} />
        <div className="pdftxt">
          <small>Sanskrit (read from the page)</small>
          <textarea data-m="1" ref={mulaRef} rows={grow(mula, 4)} value={mula} onFocus={() => { last.current = 'mula' }} onChange={(e) => { setMula(e.target.value); setNote('') }} />
          <small>{u.language || 'Commentary'} commentary {u.hasTika ? '' : '(none found)'}</small>
          <textarea ref={tikaRef} rows={grow(tika, 3, 18)} value={tika} onFocus={() => { last.current = 'tika' }} onChange={(e) => { setTika(e.target.value); setNote('') }} />
          <div className="helper">{KEYS.map((k) => <button key={k} className="alt" onMouseDown={(e) => { e.preventDefault(); ins(k) }}>{k}</button>)}</div>
          <button className="ok" disabled={busy || !changed} onClick={save}>{busy ? 'Saving…' : 'Save edit'}</button> <small>{note || 'Ctrl+S saves, Alt+↑/↓ moves between verses'}</small>
          {differs && (
            <details>
              <summary><small>What changed from the OCR read</small></summary>
              <p lang="sa" className="diff">{diff.map((s, i) => (s.k === 'eq' ? <span key={i}>{s.t} </span> : s.k === 'del' ? <del key={i}>{s.t} </del> : <ins key={i}>{s.t} </ins>))}</p>
              <button className="alt" onClick={() => { setMula(u.ocrMula); setTika(u.ocrTika); setNote('') }}>Restore the OCR read</button>
            </details>
          )}
        </div>
      </div>
    </div>
  )
}

function ReviewTab({me, api, post}) {
  const [list, setList] = useState(null)
  const [cur, setCur] = useState(null)
  const [data, setData] = useState(null)
  const [shown, setShown] = useState([])
  const [mode, setMode] = useState('sample')   // sample | flagged | all
  const [msg, setMsg] = useState('')
  const loadList = () => api('/api/pdf/chapters').then(setList).catch((e) => setMsg(e.message))
  useEffect(() => { loadList() }, [])
  const sampleOf = (d) => {
    const flagged = d.units.filter((u) => real(u).length)
    const rest = shuffle(d.units.filter((u) => !flagged.includes(u)))
    return [...flagged, ...rest].slice(0, d.sample).map((u) => u._key)
  }
  const open = (id) => {
    setCur(id); setData(null); setMsg(''); setMode('sample')
    api(`/api/pdf/chapters/${encodeURIComponent(id)}`).then((d) => { setData(d); setShown(sampleOf(d)) }).catch((e) => setMsg(e.message))
  }
  const decide = async (action) => {
    if (action === 'reject' && !confirm('Mark this chapter as badly read? The importer will read its pages again and send it back to this list.')) return
    try {
      const r = await post(`/api/pdf/chapters/${encodeURIComponent(cur)}/${action}`)
      const extra = action === 'approve' ? (r.daily === 'started' ? ' The daily AI job has been started.' : r.daily ? ` (AI job: ${r.daily})` : ' The daily AI job picks it up on its next run.') : ' It will be read again automatically.'
      setMsg(`${action === 'approve' ? 'Approved ✔' : 'Sent back for a new read'} (recorded as ${me}).${extra}`)
      setCur(null); setData(null); loadList()
    } catch (e) { setMsg(e.message) }
  }
  const update = (key, patch) => setData((d) => ({...d, units: d.units.map((u) => (u._key === key ? {...u, ...patch} : u))}))
  const flaggedN = data ? data.units.filter((u) => real(u).length).length : 0
  const units = !data ? [] : mode === 'all' ? data.units : mode === 'flagged' ? data.units.filter((u) => real(u).length) : data.units.filter((u) => shown.includes(u._key))
  return (
    <>
      <div>
        <div className="card"><b>PDF imports to review</b><br /><small>{list ? list.length : '…'} chapters waiting</small></div>
        {list && !list.length && <div className="card">Nothing is waiting. Imported chapters appear here after you publish the Studio drafts (or after a live import).</div>}
        {(list || []).map((c) => (
          <div key={c._id} className={'card item' + (c._id === cur ? ' on' : '')} onClick={() => open(c._id)}>
            <div className="book">{c.samhita}{c.samhitaSanskrit ? ` · ${c.samhitaSanskrit}` : ''}</div>
            {c.title}{c.chapterName ? ` - ${c.chapterName}` : ''}<br /><small>{c.units} verses · {c.flagged} flagged</small>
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
              <div className="book">{data.book}{data.bookSa ? ` · ${data.bookSa}` : ''}</div>
              <b>{data.title}{data.chapterName ? ` - ${data.chapterName}` : ''}</b>{' '}
              <small>{data.units.length} verses · {flaggedN} flagged · showing {units.length}</small>
              <div className="chips">
                <button className={'chip' + (mode === 'sample' ? ' on' : '')} onClick={() => { setMode('sample'); setShown(sampleOf(data)) }}>Sample ({Math.min(data.sample, data.units.length)})</button>
                <button className={'chip' + (mode === 'flagged' ? ' on' : '')} onClick={() => setMode('flagged')}>Flagged only ({flaggedN})</button>
                <button className={'chip' + (mode === 'all' ? ' on' : '')} onClick={() => setMode('all')}>All verses ({data.units.length})</button>
              </div>
            </div>
            {!units.length && <div className="card">Nothing to show in this view.</div>}
            {units.map((u) => <Verse key={u._key} u={u} chapterId={cur} data={data} onSaved={{post, me, update}} />)}
            <button className="ok" onClick={() => decide('approve')}>Approve chapter ({data.units.length} verses)</button>
            <button className="alt" onClick={() => { setMode('sample'); setShown(sampleOf(data)) }}>Another sample</button>
            <button className="no" onClick={() => decide('reject')}>Bad OCR - read again</button>
          </>
        )}
      </div>
    </>
  )
}

const FIELDS = [
  ['titleSa', 'Title (Sanskrit)'], ['titleEn', 'Title (English)'], ['subtitle', 'Subtitle'],
  ['authors', 'Author(s) of the original work', 'list'], ['commentators', 'Commentator(s)', 'list'], ['commentaryName', 'Name of the commentary'],
  ['translators', 'Translator(s)', 'list'], ['editors', 'Editor(s)', 'list'], ['period', "Original author's period"],
  ['publisher', 'Publisher'], ['printer', 'Printer'], ['publicationPlace', 'Place of publication'], ['publicationYear', 'Year (CE)', 'year'],
  ['publicationYearLabel', 'Year as printed (e.g. Samvat 1981)'], ['edition', 'Edition'], ['languages', 'Languages', 'list'],
  ['subject', 'Subject (one line)'], ['summary', 'Summary for the public page', 'area'],
]
const toForm = (d) => Object.fromEntries(FIELDS.map(([k, , kind]) => [k, kind === 'list' ? (d[k] || []).join(', ') : d[k] ?? '']))

function InfoTab({me, api, post}) {
  const [list, setList] = useState(null)
  const [code, setCode] = useState(null)
  const [doc, setDoc] = useState(null)
  const [f, setF] = useState({})
  const [msg, setMsg] = useState('')
  const loadList = () => api('/api/pdf/info').then(setList).catch((e) => setMsg(e.message))
  useEffect(() => { loadList() }, [])
  const open = (c) => {
    setCode(c); setDoc(null); setMsg('')
    api(`/api/pdf/info/${c}`).then((d) => { setDoc(d); setF(toForm(d)) }).catch((e) => setMsg(e.message))
  }
  const dirty = doc && FIELDS.some(([k]) => String(f[k] ?? '') !== String(toForm(doc)[k] ?? ''))
  const save = async () => {
    try { await post(`/api/pdf/info/${code}/save`, f); setMsg('Saved ✓ (needs approval again)'); open(code); loadList() } catch (e) { setMsg(e.message) }
  }
  const approve = async () => {
    try { await post(`/api/pdf/info/${code}/approve`); setMsg(`Approved ✔ (recorded as ${me}). The public page can show it.`); open(code); loadList() } catch (e) { setMsg(e.message) }
  }
  return (
    <>
      <div>
        <div className="card"><b>Book information</b><br /><small>for the public page of each granth</small></div>
        {list && !list.length && <div className="card">No book information yet. It is created by the PDF import when a book is finished.</div>}
        {(list || []).map((b) => (
          <div key={b.samhitaCode} className={'card item' + (b.samhitaCode === code ? ' on' : '')} onClick={() => open(b.samhitaCode)}>
            <div className="book">{b.titleSa}</div>{b.titleEn}<br />
            <small>{b.chapters} chapters · {b.verses} verses · {b.reviewStatus === 'approved' ? 'approved ✔' : 'needs review'}</small>
          </div>
        ))}
      </div>
      <div>
        {msg && <div className="card">{msg}</div>}
        {!code && !msg && <div className="card">Pick a book on the left.</div>}
        {code && !doc && !msg && <div className="card">Loading…</div>}
        {doc && (
          <>
            <div className="card">
              <div className="pdfgrid">
                <div>{doc.cover ? <img src={doc.cover} alt="cover" style={{maxWidth: '100%', maxHeight: 320, border: '1px solid #c9b8a8', borderRadius: 6}} /> : <small>No cover picture.</small>}</div>
                <div>
                  <b>{doc.titleEn}</b> <span className={'flag' + (doc.reviewStatus === 'approved' ? ' edited' : '')}>{doc.reviewStatus}</span><br />
                  <small>{doc.stats?.chapters} chapters · {doc.stats?.verses} verses · {doc.stats?.versesWithCommentary} with commentary · {doc.stats?.pdfPages} PDF pages</small><br />
                  {doc.source?.archivePage && <a href={doc.source.archivePage} target="_blank" rel="noreferrer"><small>archive.org record</small></a>}
                  {(doc.source?.rights || doc.source?.license) && <><br /><small>Rights noted by archive.org: {doc.source.rights || doc.source.license}</small></>}
                  {doc.reviewedBy && <><br /><small>Approved by {doc.reviewedBy}</small></>}
                  {doc.editedBy && <><br /><small>Last edited by {doc.editedBy}</small></>}
                </div>
              </div>
              {(doc.notes || []).length > 0 && <div><b>Please check</b><ul>{doc.notes.map((n, i) => <li key={i}><small>{n}</small></li>)}</ul></div>}
            </div>
            <div className="card pdftxt">
              {FIELDS.map(([k, label, kind]) => (
                <div key={k}>
                  <small>{label}{kind === 'list' ? ' (separate with commas)' : ''}</small>
                  {kind === 'area'
                    ? <textarea rows={5} value={f[k] ?? ''} onChange={(e) => setF({...f, [k]: e.target.value})} />
                    : <input type={kind === 'year' ? 'number' : 'text'} style={{width: '100%', boxSizing: 'border-box', marginBottom: 8}} value={f[k] ?? ''} onChange={(e) => setF({...f, [k]: e.target.value})} />}
                </div>
              ))}
              <button className="alt" disabled={!dirty} onClick={save}>Save changes</button>
              <button className="ok" disabled={dirty || doc.reviewStatus === 'approved'} onClick={approve}>Approve for the public page</button>
              {dirty && <small> Save first, then approve.</small>}
            </div>
            {(doc.structure || []).length > 0 && (
              <details className="card"><summary><b>Chapters ({doc.structure.length})</b> <small>counted from the imported text</small></summary>
                {doc.structure.map((c) => <div key={c.number}><small>{c.number}. {c.title} · {c.verses} verses</small></div>)}
              </details>
            )}
            {(doc.contents || []).length > 0 && (
              <details className="card"><summary><b>Contents as printed in the book</b></summary>
                {doc.contents.map((c, i) => <div key={i}><small>{c.number ?? ''} {c.title}</small></div>)}
              </details>
            )}
          </>
        )}
      </div>
    </>
  )
}

function HistoryTab({api}) {
  const [h, setH] = useState(null)
  const [err, setErr] = useState('')
  useEffect(() => { api('/api/pdf/history').then(setH).catch((e) => setErr(e.message)) }, [])
  const when = (iso) => (iso ? new Date(iso).toLocaleString([], {dateStyle: 'medium', timeStyle: 'short'}) : '')
  return (
    <>
      <div>
        <div className="card"><b>Reviewers</b></div>
        {err && <div className="card">{err}</div>}
        {(h?.people || []).map((p) => (
          <div key={p.name} className="card"><b>{p.name}</b><br /><small>{p.approved} approved · {p.rejected} sent back · {p.edited} verses corrected</small></div>
        ))}
      </div>
      <div>
        <div className="card"><b>Reviewed chapters</b> <small>latest first</small></div>
        {h && !h.rows.length && <div className="card">Nothing reviewed yet.</div>}
        {(h?.rows || []).map((r) => (
          <div key={r._id + r.at} className="card">
            <b>{r.samhita} {r.title}</b> <span className={'flag' + (r.status === 'approved' ? ' edited' : '')}>{r.status}{r.redo ? ' · waiting for re-read' : ''}</span><br />
            <small>{r.by} · {when(r.at)} · {r.verses} verses, {r.edited} corrected</small>
          </div>
        ))}
      </div>
    </>
  )
}

export default function PdfReview({me, api, post}) {
  const [sub, setSub] = useState('review')
  return (
    <main className="wide">
      <div style={{gridColumn: '1 / -1'}}>
        <div className="chips">
          {[['review', 'Chapters'], ['info', 'Book info'], ['history', 'History']].map(([k, l]) => (
            <button key={k} className={'chip' + (sub === k ? ' on' : '')} onClick={() => setSub(k)}>{l}</button>
          ))}
        </div>
      </div>
      {sub === 'review' && <ReviewTab me={me} api={api} post={post} />}
      {sub === 'info' && <InfoTab me={me} api={api} post={post} />}
      {sub === 'history' && <HistoryTab api={api} />}
    </main>
  )
}
