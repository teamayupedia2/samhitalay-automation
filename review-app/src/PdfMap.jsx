import {useEffect, useMemo, useState} from 'react'

// "Map pages" screen: every page the importer has read (picture + all text blocks). When the automatic reading found no
// chapters, verses or commentary, or got them wrong, mark each block by hand. Pages saved here are used instead of the automatic read
// read in the next import run; nothing is read again and nothing that was scraped is lost.
const KINDS = [
  ['chapter_title', 'Chapter title (new adhyaya / prakarana)', '#7a3b10'],
  ['section_heading', 'Heading (name of a verse group / formula)', '#b8860b'],
  ['mula', 'Verse / root text', '#1f6f3d'],
  ['tika', 'Commentary / translation', '#1b5fa8'],
  ['colophon', 'Chapter end (iti ...)', '#8a4fa0'],
  ['footnote', 'Footnote at the bottom of the page (टिप्पणी)', '#c2410c'],
  ['reference', 'Source reference after a verse (र० रा० ...)', '#0f766e'],
  ['other', 'Ignore (not part of the text)', '#999'],
]
const COLOR = Object.fromEntries(KINDS.map(([k, , c]) => [k, c]))
const NUM_HINT = {
  chapter_title: 'Chapter no. (empty = automatic)', section_heading: '', mula: 'Verse no. (॥ N ॥)', tika: 'Verse no. it explains',
  colophon: 'Chapter no.', footnote: 'Footnote no. (१, २ ...)', reference: '', other: '',
}
const newKey = () => Math.random().toString(36).slice(2, 14)
const rowsFor = (t) => Math.max(2, Math.min(12, String(t || '').split('\n').length + 1, Math.ceil(String(t || '').length / 70) + 1))

function Blocks({blocks, setBlocks}) {
  const upd = (i, patch) => setBlocks(blocks.map((b, j) => (j === i ? {...b, ...patch} : b)))
  const move = (i, d) => {
    const j = i + d
    if (j < 0 || j >= blocks.length) return
    const x = [...blocks]; [x[i], x[j]] = [x[j], x[i]]; setBlocks(x)
  }
  const del = (i) => setBlocks(blocks.filter((_, j) => j !== i))
  const add = (i) => setBlocks([...blocks.slice(0, i + 1), {_key: newKey(), kind: 'mula', text: '', number: null}, ...blocks.slice(i + 1)])
  const merge = (i) => {
    if (i >= blocks.length - 1) return
    const a = blocks[i], b = blocks[i + 1]
    setBlocks([...blocks.slice(0, i), {...a, text: `${a.text} ${b.text}`.trim(), number: b.number ?? a.number, end: a.end || b.end}, ...blocks.slice(i + 2)])
  }
  return (
    <div>
      {!blocks.length && <p className="muted">No text blocks on this page. Use “Add a block” to type what the page shows.</p>}
      {blocks.map((b, i) => (
        <div key={b._key} style={{borderLeft: `5px solid ${COLOR[b.kind] || '#999'}`, background: b.kind === 'other' ? '#f3f3f3' : '#fff', padding: '6px 8px', margin: '0 0 8px', borderRadius: 4, boxShadow: '0 1px 2px #0002'}}>
          <div style={{display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center'}}>
            <small>{i + 1}.</small>
            <select value={b.kind} onChange={(e) => upd(i, {kind: e.target.value})} style={{margin: 0}}>
              {KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
            {NUM_HINT[b.kind] !== '' && (
              <input type="number" min="0" value={b.number ?? ''} placeholder={NUM_HINT[b.kind]} title={NUM_HINT[b.kind]}
                onChange={(e) => upd(i, {number: e.target.value === '' ? null : Number(e.target.value)})} style={{width: 150, margin: 0, padding: 4}} />
            )}
            {b.kind === 'mula' && (
              <label title="Tick when this block is the last one of a verse / formula that has no closing number">
                <small><input type="checkbox" checked={!!b.end} onChange={(e) => upd(i, {end: e.target.checked})} /> unit ends here</small>
              </label>
            )}
            <span style={{marginLeft: 'auto', display: 'flex', gap: 4}}>
              <button type="button" className="alt" onClick={() => move(i, -1)} disabled={i === 0} title="Move up" style={{margin: 0, padding: '2px 8px'}}>↑</button>
              <button type="button" className="alt" onClick={() => move(i, 1)} disabled={i === blocks.length - 1} title="Move down" style={{margin: 0, padding: '2px 8px'}}>↓</button>
              <button type="button" className="alt" onClick={() => merge(i)} disabled={i === blocks.length - 1} title="Join with the next block" style={{margin: 0, padding: '2px 8px'}}>⤓ join</button>
              <button type="button" className="alt" onClick={() => add(i)} title="Add a block below" style={{margin: 0, padding: '2px 8px'}}>＋</button>
              <button type="button" className="alt" onClick={() => del(i)} title="Remove this block" style={{margin: 0, padding: '2px 8px'}}>✕</button>
            </span>
          </div>
          <textarea rows={rowsFor(b.text)} value={b.text} onChange={(e) => upd(i, {text: e.target.value})} style={{marginTop: 6, marginBottom: 0}} />
        </div>
      ))}
      <button type="button" className="alt" onClick={() => setBlocks([...blocks, {_key: newKey(), kind: 'mula', text: '', number: null}])}>＋ Add a block</button>
    </div>
  )
}

function BookMap({book, api, post, back}) {
  const [pages, setPages] = useState([])
  const [filter, setFilter] = useState('all')
  const [n, setN] = useState(1)
  const [jump, setJump] = useState('')
  const [pg, setPg] = useState(null)               // loaded page: {page, rev, manual, img, blocks, orig}
  const [blocks, setBlocks] = useState([])
  const [dirty, setDirty] = useState(false)
  const [zoom, setZoom] = useState(false)
  const [msg, setMsg] = useState(null)
  const [busy, setBusy] = useState(false)

  const loadList = () => api(`/api/pdf/map/${book.code}/pages`).then(setPages).catch((e) => setMsg({ok: false, text: e.message}))
  useEffect(() => { loadList() }, [book.code])
  useEffect(() => {
    setPg(null); setMsg(null)
    api(`/api/pdf/map/${book.code}/page/${n}`).then((d) => { setPg(d); setBlocks(d.blocks || []); setDirty(false) })
      .catch((e) => setMsg({ok: false, text: e.message}))
  }, [book.code, n])

  const shown = useMemo(() => pages.filter((p) => filter === 'all' || (filter === 'titles' && p.t > 0) || (filter === 'edited' && p.manual) || (filter === 'empty' && p.m === 0 && p.t === 0)), [pages, filter])
  const go = (to) => {
    if (dirty && !confirm('This page has changes that are not saved. Leave without saving?')) return
    setN(to)
  }
  const idx = pages.findIndex((p) => p.page === n)
  const step = (d) => {
    const list = filter === 'all' ? pages : shown
    const at = list.findIndex((p) => p.page === n)
    const next = at >= 0 ? list[at + d] : list.find((p) => (d > 0 ? p.page > n : p.page < n))
    if (next) go(next.page)
  }
  const update = (b) => { setBlocks(b); setDirty(true) }

  const save = async (andNext) => {
    setBusy(true); setMsg(null)
    try {
      const r = await post(`/api/pdf/map/${book.code}/page/${n}`, {rev: pg.rev, blocks})
      setPg({...pg, rev: r.rev, manual: true}); setBlocks(r.blocks); setDirty(false)
      setMsg({ok: true, text: 'Saved. It is used in the next import run.'})
      loadList()
      if (andNext) step(1)
    } catch (e) { setMsg({ok: false, text: e.message}) }
    setBusy(false)
  }
  const rebuild = async () => {
    if (!confirm('Start the importer now? It builds the chapters from your pages (about 5 to 15 minutes). Chapters you already reviewed or edited are not overwritten.')) return
    try { await post(`/api/pdf/map/${book.code}/rebuild`); setMsg({ok: true, text: 'Started on GitHub. New chapters appear in the Chapters list when it finishes.'}) }
    catch (e) { setMsg({ok: false, text: e.message}) }
  }

  return (
    <div style={{gridColumn: '1 / -1'}}>
      <div className="card">
        <button className="alt" onClick={back}>‹ Books</button>{' '}
        <b>{book.title}</b> <small className="muted">· {pages.length} pages kept · {pages.filter((p) => p.manual).length} corrected by hand · {book.chapters} chapters in Sanity</small>
        <p className="muted" style={{margin: '6px 0'}}>
          Colour bars: <span style={{color: '#7a3b10'}}>■ chapter title</span> <span style={{color: '#b8860b'}}>■ heading</span> <span style={{color: '#1f6f3d'}}>■ verse</span> <span style={{color: '#1b5fa8'}}>■ commentary</span> <span style={{color: '#8a4fa0'}}>■ chapter end</span> ■ ignored.
          Verses end with their number; for text without numbers tick “unit ends here” on the last block of each unit. A chapter title without a number is numbered automatically in reading order.
        </p>
        <button onClick={rebuild}>Build chapters from my pages now</button>{' '}
        <small className="muted">or wait: the daily run does it by itself.</small>
      </div>

      <div className="chips">
        {[['all', 'All pages'], ['titles', 'With a chapter title'], ['empty', 'No verse or title found'], ['edited', 'Corrected by hand']].map(([k, l]) => (
          <button key={k} className={'chip' + (filter === k ? ' on' : '')} onClick={() => setFilter(k)}>{l}{k !== 'all' ? ` (${pages.filter((p) => (k === 'titles' ? p.t > 0 : k === 'edited' ? p.manual : p.m === 0 && p.t === 0)).length})` : ''}</button>
        ))}
      </div>

      <div className="pdfnav">
        <button className="alt" onClick={() => step(-1)}>‹ Previous</button>
        <b>PDF page {n}</b>{pg?.manual && <small className="tag-ok">corrected by hand{pg.editedBy ? ` (${pg.editedBy})` : ''}</small>}
        <button className="alt" onClick={() => step(1)}>Next ›</button>
        <input value={jump} onChange={(e) => setJump(e.target.value.replace(/\D/g, ''))} placeholder="go to page" style={{width: 90, margin: 0}}
          onKeyDown={(e) => { if (e.key === 'Enter' && jump) { go(Number(jump)); setJump('') } }} />
        <small className="muted">{filter !== 'all' ? `${shown.length} pages in this filter` : idx >= 0 ? `${idx + 1} of ${pages.length}` : ''}</small>
      </div>

      <div style={{display: 'grid', gridTemplateColumns: 'minmax(280px, 1fr) minmax(320px, 1.2fr)', gap: 12, alignItems: 'start'}}>
        <div>
          {pg?.img
            ? <div className={'pdfimg' + (zoom ? ' zoom' : '')}><div className="pdfwrap"><img src={pg.img} alt={`page ${n}`} onClick={() => setZoom(!zoom)} /></div></div>
            : <div className="pdfimg empty"><span className="muted">{pg ? 'No picture was stored for this page.' : 'Loading...'}</span></div>}
        </div>
        <div>
          {pg && <Blocks blocks={blocks} setBlocks={update} />}
          {pg && (
            <p style={{position: 'sticky', bottom: 0, background: '#f5f1ec', padding: '8px 0'}}>
              <button disabled={busy || !dirty} onClick={() => save(false)}>Save page</button>{' '}
              <button disabled={busy} onClick={() => save(true)}>Save and next ›</button>{' '}
              <button className="alt" disabled={busy} onClick={() => { setBlocks(pg.orig || []); setDirty(true) }} title="Put back what the importer read on this page (then press Save)">Restore automatic read</button>
              {msg && <span className={msg.ok ? 'tag-ok' : 'tag-no'}> {msg.text}</span>}
            </p>
          )}
          {!pg && msg && <p className="tag-no">{msg.text}</p>}
        </div>
      </div>
    </div>
  )
}

export default function PdfMap({api, post}) {
  const [books, setBooks] = useState(null)
  const [book, setBook] = useState(null)
  const [err, setErr] = useState('')
  const [info, setInfo] = useState('')
  const load = () => api('/api/pdf/map/books').then((r) => { setBooks(r); setErr('') }).catch((e) => setErr(e.message))
  useEffect(() => { load() }, [])
  if (book) return <BookMap book={book} api={api} post={post} back={() => { setBook(null); load() }} />
  const send = async (b) => {
    try { await post(`/api/pdf/map/${b.code}/send`); setInfo(`Started on GitHub for ${b.title}. The pages appear here in a few minutes (press Refresh).`) }
    catch (e) { setInfo(e.message) }
  }
  return (
    <div style={{gridColumn: '1 / -1'}}>
      <div className="card">
        <b>Map pages</b> <button className="alt" onClick={load}>Refresh</button>
        <p className="muted">When a book has no chapters, or the verses and commentary were not found correctly, mark them here page by page. Everything the importer read is kept; your marks are used in the next run and the importer never re-reads those pages.</p>
        {err && <p className="tag-no">{err}</p>}
        {info && <p className="tag-ok">{info}</p>}
        {books && !books.length && <p className="muted">No books yet.</p>}
        {(books || []).map((b) => (
          <div key={b.code} style={{padding: '6px 0', borderTop: '1px solid #eee'}}>
            <b>{b.title}</b> <small className="muted">{b.code} · {b.chapters} chapters · {b.pages ? `${b.pages} pages kept, ${b.edited} corrected by hand` : 'pages not sent to this tool yet'}</small>{' '}
            {b.pages ? <button onClick={() => setBook(b)}>Open</button> : <button className="alt" onClick={() => send(b)}>Send pages for mapping</button>}
          </div>
        ))}
      </div>
    </div>
  )
}
