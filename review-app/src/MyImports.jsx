import {useEffect, useState} from 'react'

// "My imports" tab: every PDF / link you asked for, with its status, how much is read, and a link to open the PDF.
// Data: GET /api/import/jobs (the `pdfImportJob` documents the importer keeps up to date).
const STATUS = {
  queued: ['Queued', 'Waiting for the importer to start (usually under a minute).'],
  downloading: ['Downloading PDF', 'The importer is fetching the PDF from your link.'],
  reading: ['Reading pages', 'Pages are being read. Big books continue automatically every 6 hours.'],
  waiting: ['Paused (quota / errors)', 'Some pages failed or the daily quota is used up. The next run continues by itself.'],
  assembling: ['Building chapters', 'All pages are read; chapters are being built and checked.'],
  pushed: ['Done: chapters ready', 'Chapters are in Sanity. Review them in the "PDF review" tab.'],
  'needs-map': ['Needs your help', 'All pages were read but chapters could not be found automatically. Use PDF review > Map pages.'],
  ready: ['Ready to attach', 'Dry run finished. Nothing is written to Sanity until you press "Attach to Sanity".'],
  attached: ['Done: commentary attached', 'The commentary was added to the matching verses. Original verses are untouched.'],
  error: ['Problem', 'See the message below.'],
}
const COLOR = {queued: '#666', downloading: '#36c', reading: '#36c', waiting: '#b60', assembling: '#36c', pushed: '#1a7f37', attached: '#1a7f37', ready: '#b60', 'needs-map': '#b60', error: '#c0392b'}

const ago = (iso) => {
  if (!iso) return ''
  const m = Math.round((Date.now() - new Date(iso)) / 60000)
  if (m < 1) return 'just now'
  if (m < 60) return `${m} min ago`
  if (m < 1440) return `${Math.round(m / 60)} h ago`
  return new Date(iso).toLocaleDateString([], {dateStyle: 'medium'})
}

function Bar({done, total}) {
  const pct = total ? Math.min(100, Math.round((done / total) * 100)) : 0
  return (
    <div title={`${done} of ${total || '?'} pages read`} style={{background: '#e6e2db', borderRadius: 6, height: 14, overflow: 'hidden', margin: '6px 0 2px'}}>
      <div style={{width: pct + '%', height: '100%', background: pct === 100 ? '#1a7f37' : '#7a3b10', transition: 'width .4s'}} />
    </div>
  )
}

function Job({j, onContinue, busy, onAttach, onPublish}) {
  const [label, hint] = STATUS[j.status] || [j.status || 'Unknown', '']
  const total = j.pagesTotal || 0, done = j.pagesRead || 0
  const complete = total > 0 && done >= total
  const pct = total ? Math.round((done / total) * 100) : null
  const stuck = ['queued', 'downloading'].includes(j.status) && Date.now() - new Date(j.updatedAt || j.requestedAt) > 15 * 60000
  const canContinue = ['waiting', 'reading', 'error', 'needs-map', 'queued', 'ready', 'pushed'].includes(j.status)      // ready: run the dry run again
  const cmt = j.kind === 'commentary'
  return (
    <div className="card">
      <div style={{display: 'flex', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap'}}>
        <b>{j.book || j.name}</b>
        <span style={{color: COLOR[j.status] || '#666', fontWeight: 600}} title={hint}>{label}</span>
      </div>
      <small className="muted">
        {j.language || ''}{j.code ? ` · code ${j.code}` : ''}{cmt ? ` · commentary on ${j.commentaryTarget || j.code}` : j.inCatalog === false ? ' · not in your Studio list' : ''}
        {j.sthana ? ` · ${j.sthana}. sthana` : ''}{j.firstPage || j.lastPage ? ` · PDF pages ${j.firstPage || 1}–${j.lastPage || 'end'}` : ''}
        {j.requestedBy ? ` · requested by ${j.requestedBy}` : ''}{j.requestedAt ? ` · ${ago(j.requestedAt)}` : ''}
      </small>

      <Bar done={done} total={total} />
      <small>
        {total ? <>Pages read: <b>{done}/{total}</b> ({pct}%) · {complete ? 'complete ✔' : `${total - done} left`}</> : 'Page count not known yet (the importer has not opened the PDF).'}
        {j.updatedAt ? <span className="muted"> · updated {ago(j.updatedAt)}</span> : null}
      </small>

      {cmt && j.matched != null && (
        <div style={{margin: '6px 0 0'}}>
          <small>
            <b>{j.matched}</b> verses matched{j.alreadyAttached ? ` (${j.alreadyAttached} already had it)` : ''} · <b>{j.skippedCount || 0}</b> could not be matched
            {j.commentaryAuthor ? ` · shown as “${j.commentaryAuthor}”` : ''}
            {j.byOrder ? ` · ${j.byOrder} of the matches were placed by their order in the chapter (the printed number or text alone was not enough): check a few in Studio` : ''}
          </small>
          {(j.unmatched?.length > 0 || j.missingChapters?.length > 0) && (
            <details><summary><small>Why some verses were skipped</small></summary>
              <small className="muted">
                {j.missingChapters?.map((x) => <div key={x}>{x}: no such chapter in Sanity</div>)}
                {j.unmatched?.map((x) => <div key={x}>{x}</div>)}
                {j.skippedCount > j.unmatched?.length ? <div>… and more (see the run log)</div> : null}
              </small>
            </details>
          )}
        </div>
      )}

      {!cmt && (j.chapters != null || j.chLive > 0 || j.chDraft > 0) && (
        <p style={{margin: '6px 0 0'}}>
          <small>
            Chapters built: <b>{j.chapters ?? j.chLive}</b>{j.verses != null ? ` · ${j.verses} verses` : ''}
            {j.flaggedVerses != null ? ` · ${j.flaggedVerses} flagged for checking` : ''}
            {(j.chLive + j.chDraft) > 0 && <> · in Sanity: {j.chLive} live{j.chDraft ? `, ${j.chDraft} draft` : ''} · review: {j.chApproved} approved, {j.chUnreviewed} waiting</>}
          </small>
        </p>
      )}

      {j.message && <p className={j.status === 'error' || j.status === 'needs-map' ? 'tag-no' : 'muted'} style={{margin: '6px 0 0'}}>{j.message}</p>}
      {stuck && <p className="tag-no" style={{margin: '6px 0 0'}}>No progress for over 15 minutes. Open the run log; if the run failed, press "Run again".</p>}

      <p style={{margin: '8px 0 0', display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center'}}>
        {j.sourceUrl && <a href={j.sourceUrl} target="_blank" rel="noreferrer"><button type="button" className="alt">📄 Open the PDF</button></a>}
        {j.lastRunUrl && <a href={j.lastRunUrl} target="_blank" rel="noreferrer"><button type="button" className="alt">Run log</button></a>}
        {cmt && j.status === 'ready' && j.matched > 0 && <button type="button" disabled={busy === j.slug} onClick={() => onAttach(j.slug)}>{busy === j.slug ? 'Starting…' : 'Attach to Sanity'}</button>}
        {canContinue && <button type="button" className="alt" disabled={busy === j.slug} onClick={() => onContinue(j.slug)}>{busy === j.slug ? 'Starting…' : j.status === 'ready' ? 'Check the matches again' : j.status === 'pushed' ? 'Rebuild chapters' : 'Run again / continue'}</button>}
        {!cmt && j.chDraft > 0 && j.code && <button type="button" disabled={busy === j.slug} onClick={() => onPublish(j.slug)}>{busy === j.slug ? 'Publishing…' : `Publish ${j.chDraft} draft${j.chDraft === 1 ? '' : 's'} now`}</button>}
        {j.sourceKind === 'upload' && <small className="muted">uploaded file</small>}
      </p>
    </div>
  )
}

export default function MyImports({api, post}) {
  const [jobs, setJobs] = useState(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState('')
  const [note, setNote] = useState('')

  const load = () => api('/api/import/jobs').then((r) => { setJobs(r.jobs || []); setErr('') }).catch((e) => setErr(e.message))
  useEffect(() => {
    load()
    const t = setInterval(load, 30000)               // keeps itself fresh while the tab is open
    return () => clearInterval(t)
  }, [])

  const cont = async (slug, attach = false) => {
    if (attach && !window.confirm('Add this commentary to the matching verses in Sanity now? Existing verses and commentaries are not changed; it can be removed again.')) return
    setBusy(slug); setNote('')
    try { await post('/api/import/continue', {slug, attach}); setNote('Started. Progress appears here in a few minutes.'); setTimeout(load, 4000) } catch (e) { setNote(e.message) }
    setBusy('')
  }

  // publishes the drafts of one book (or of all books). The server does a few chapters per call; we call again until none are left.
  const publishBook = async (slug, quiet = false) => {
    const j = jobs?.find((x) => x.slug === slug)
    if (!quiet && !window.confirm(`Publish ${j?.chDraft || 'all'} draft chapter(s) of "${j?.book || j?.name || slug}" now? They go live in Sanity and the draft copies are removed. Chapters already approved or edited are not touched.`)) return
    setBusy(slug); if (!quiet) setNote('')
    let skip = [], pub = 0, clean = 0, left = 1, guard = 0
    const why = []
    try {
      while (left > 0 && guard++ < 300) {
        const r = await post('/api/import/publish', {slug, skip})
        pub += r.published || 0; clean += r.cleaned || 0
        for (const s of r.skipped || []) { skip.push(s.id); why.push(s.why) }
        left = r.remaining || 0
        setNote(`${j?.book || slug}: ${pub} published${left ? `, ${left} to go…` : ''}`)
        if (!r.published && !r.cleaned && !(r.skipped || []).length) break      // no progress: stop instead of looping
      }
      setNote(`${j?.book || slug}: ${pub} chapter(s) published${clean ? `, ${clean} old/empty draft(s) removed` : ''}.${why.length ? ` Skipped ${why.length}: ${why.slice(0, 3).join('; ')}${why.length > 3 ? '…' : ''}` : ''}`)
    } catch (e) { setNote(`${j?.book || slug}: ${e.message}`) }
    setBusy(''); load()
    return pub
  }
  const publishAll = async () => {
    const list = (jobs || []).filter((j) => j.kind !== 'commentary' && j.chDraft > 0 && j.code)
    if (!window.confirm(`Publish the drafts of ${list.length} book(s) (${list.reduce((a, j) => a + j.chDraft, 0)} chapters) now?`)) return
    let total = 0
    for (const j of list) total += (await publishBook(j.slug, true)) || 0
    setNote(`Done: ${total} chapter(s) published in ${list.length} book(s).`)
  }
  const draftTotal = (jobs || []).filter((j) => j.kind !== 'commentary' && j.code).reduce((a, j) => a + (j.chDraft || 0), 0)

  // publishes the drafts of one book (or of all books). The server does a few chapters per call; we call again until none are left.
  const publishBook = async (slug, quiet = false) => {
    const j = jobs?.find((x) => x.slug === slug)
    if (!quiet && !window.confirm(`Publish ${j?.chDraft || 'all'} draft chapter(s) of "${j?.book || j?.name || slug}" now? They go live in Sanity and the draft copies are removed. Chapters already approved or edited are not touched.`)) return
    setBusy(slug); if (!quiet) setNote('')
    let skip = [], pub = 0, left = 1, guard = 0
    const why = []
    try {
      while (left > 0 && guard++ < 300) {
        const r = await post('/api/import/publish', {slug, skip})
        pub += r.published || 0
        for (const s of r.skipped || []) { skip.push(s.id); why.push(s.why) }
        left = r.remaining || 0
        setNote(`${j?.book || slug}: ${pub} published${left ? `, ${left} to go…` : ''}`)
        if (!r.published && !(r.skipped || []).length) break      // no progress: stop instead of looping
      }
      setNote(`${j?.book || slug}: ${pub} chapter(s) published.${why.length ? ` Skipped ${why.length}: ${why.slice(0, 3).join('; ')}${why.length > 3 ? '…' : ''}` : ''}`)
    } catch (e) { setNote(`${j?.book || slug}: ${e.message}`) }
    setBusy(''); load()
    return pub
  }
  const publishAll = async () => {
    const list = (jobs || []).filter((j) => j.kind !== 'commentary' && j.chDraft > 0 && j.code)
    if (!window.confirm(`Publish the drafts of ${list.length} book(s) (${list.reduce((a, j) => a + j.chDraft, 0)} chapters) now?`)) return
    let total = 0
    for (const j of list) total += (await publishBook(j.slug, true)) || 0
    setNote(`Done: ${total} chapter(s) published in ${list.length} book(s).`)
  }
  const draftTotal = (jobs || []).filter((j) => j.kind !== 'commentary' && j.code).reduce((a, j) => a + (j.chDraft || 0), 0)

  const total = jobs?.length || 0
  const finished = jobs?.filter((j) => ['pushed', 'attached'].includes(j.status)).length || 0
  return (
    <main>
      <div className="card">
        <b>My imports</b> <button className="alt" onClick={load}>Refresh</button>
        {draftTotal > 0 && <button type="button" disabled={!!busy} onClick={publishAll} style={{marginLeft: 8}}>Publish all {draftTotal} drafts</button>}
        {jobs && <small className="muted"> {total} book{total === 1 ? '' : 's'} · {finished} finished</small>}
        {err && <p className="tag-no">{err}</p>}
        {note && <p className="muted">{note}</p>}
        {jobs && !total && !err && <p className="muted">Nothing yet. Add a link or PDF in the "Add book" tab. Books started before this tab existed appear here after their next importer run.</p>}
        {!jobs && !err && <p className="muted">Loading…</p>}
      </div>
      {jobs?.map((j) => <Job key={j._id} j={j} onContinue={cont} onAttach={(slug) => cont(slug, true)} onPublish={publishBook} busy={busy} />)}
    </main>
  )
}
