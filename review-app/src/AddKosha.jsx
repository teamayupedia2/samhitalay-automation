import {useEffect, useState} from 'react'

// "Add kosha" tab: a scanned dictionary (kosha) on Internet Archive (or any direct PDF link). The Koshalaya jobs on GitHub read it page by page
// and write DRAFT glossary entries, which are reviewed in the "Glossary" tab. Progress is shown below.
// API: POST /api/kosha/add, POST /api/kosha/continue, GET /api/kosha/jobs, GET /api/kosha/runs   (functions/api/kosha/[[path]].js)
const STATUS = {queued: 'Waiting to start', reading: 'Reading pages', drafts_ready: 'Drafts ready to review', error: 'Problem', stopped: 'Stopped', paused: 'Paused'}
const when = (t) => (t ? new Date(t).toLocaleString() : '')
const leafLink = (url, n) => { const m = String(url || '').match(/archive\.org\/(?:details|download)\/([^/?#]+)/); return m ? `https://archive.org/details/${m[1]}/page/n${Number(n) - 1}/mode/1up` : '' }

export default function AddKosha({api, post}) {
  const [f, setF] = useState({name: '', url: '', first: '', last: '', workCode: '', layout: '', langAbbr: '', refAbbr: ''})
  const [more, setMore] = useState(false)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  const [jobs, setJobs] = useState([])
  const [runs, setRuns] = useState([])
  const [err, setErr] = useState('')
  const [ed, setEd] = useState(null)               // the book whose settings are being edited
  const [quota, setQuota] = useState(null)         // AI pages read today

  const load = () => {
    api('/api/kosha/jobs').then((r) => { setJobs(r.jobs || []); setErr('') }).catch((e) => setErr(e.message))
    api('/api/kosha/runs').then((r) => setRuns(r.runs || [])).catch(() => {})
    api('/api/kosha/quota').then(setQuota).catch(() => {})
  }
  useEffect(() => { load(); const t = setInterval(load, 30000); return () => clearInterval(t) }, [])

  const set = (k) => (e) => setF({...f, [k]: e.target.value})
  const ready = f.name.trim() && /^https?:\/\//i.test(f.url.trim()) && ((!f.first && !f.last) || (Number(f.first) > 0 && Number(f.last) >= Number(f.first)))

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true); setMsg(null)
    try {
      await post('/api/kosha/add', {...f, url: f.url.trim(), name: f.name.trim()})
      setMsg({ok: true, text: `Started: ${f.name.trim()}. The first pages are read within a few minutes; follow the progress on the right. When every page is read, the drafts appear in the “Glossary” tab.`})
      setF({name: '', url: '', first: '', last: '', workCode: '', layout: '', langAbbr: '', refAbbr: ''})
      setTimeout(load, 4000)
    } catch (x) { setMsg({ok: false, text: x.message}) }
    setBusy(false)
  }
  const stop = async (slug) => { if (!window.confirm('Stop reading this kosha? The progress and the drafts so far are kept, and you can Resume later.')) return; try { await post('/api/kosha/stop', {slug}); setTimeout(load, 2000) } catch (x) { setErr(x.message) } }
  const openEdit = (j) => setEd({slug: j.slug, workCode: j.workCode || '', layout: j.layout || '',
    langAbbr: (j.langAbbr || []).map((x) => `${x.label} = ${x.lang}`).join('\n'), refAbbr: (j.refAbbr || []).map((x) => `${x.label} = ${x.meaning}`).join('\n'), from: '', to: ''})
  const saveSettings = async () => {
    if (!ed) return
    if ((ed.from || ed.to) && !window.confirm(`Read pages ${ed.from}-${ed.to} again? Their drafts still in “To review” are replaced; approved and rejected drafts stay.`)) return
    try { await post('/api/kosha/settings', {slug: ed.slug, workCode: ed.workCode, layout: ed.layout, langAbbr: ed.langAbbr, refAbbr: ed.refAbbr, rereadFrom: ed.from, rereadTo: ed.to}); setEd(null); setTimeout(load, 3000) } catch (x) { setErr(x.message) }
  }
  const setPriority = async (slug, priority) => { try { await post('/api/kosha/priority', {slug, priority}); setTimeout(load, 1000) } catch (x) { setErr(x.message) } }
  const retry = async (slug) => { if (!window.confirm('Read the skipped pages again? Only those pages are read.')) return; try { await post('/api/kosha/retry-skipped', {slug}); setTimeout(load, 3000) } catch (x) { setErr(x.message) } }
  const pause = async (slug) => { try { await post('/api/kosha/pause', {slug}); setTimeout(load, 2000) } catch (x) { setErr(x.message) } }
  const hide = async (slug, hidden) => { try { await post('/api/kosha/hide', {slug, hidden}); setTimeout(load, 1500) } catch (x) { setErr(x.message) } }
  const remove = async (slug, name) => {
    if (!window.confirm(`Remove “${name}” completely?\nIts drafts that are not approved/exported and its saved page readings are deleted. This cannot be undone.`)) return
    try { await post('/api/kosha/remove', {slug}); setTimeout(load, 1500) } catch (x) { setErr(x.message) }
  }
  const again = async (slug) => { try { await post('/api/kosha/continue', {slug}); setTimeout(load, 3000) } catch (x) { setErr(x.message) } }

  return (
    <main style={{display: 'flex', gap: 16, flexWrap: 'wrap', alignItems: 'flex-start'}}>
      <form className="card" onSubmit={submit} style={{flex: '1 1 300px', maxWidth: 380}}>
        <h2>Add a kosha</h2>
        <p className="muted">A scanned dictionary (kosha). Its pages are read one by one; every headword becomes a draft glossary entry (a new term, or extra items for a term Koshalaya already has) for you to review.</p>
        <label>Kosha name
          <input value={f.name} onChange={set('name')} maxLength={120} placeholder="e.g. Ashtanga Hridaya Kosha (K. M. Vaidya, 1936)" />
        </label>
        <label>Link (Internet Archive page or a direct .pdf link)
          <input value={f.url} onChange={set('url')} placeholder="https://archive.org/details/..." />
        </label>
        <div style={{display: 'flex', gap: 8}}>
          <label style={{flex: 1}}>First page (optional)
            <input type="number" min="1" value={f.first} onChange={set('first')} />
          </label>
          <label style={{flex: 1}}>Last page (optional)
            <input type="number" min="1" value={f.last} onChange={set('last')} />
          </label>
        </div>
        <small className="muted">Leave both empty: the whole book is read, and the AI skips the title page, preface, abbreviation list and index by itself. Fill them only to read a part, e.g. 5 pages as a test (PDF page numbers as in the viewer: “Page 62 (81/683)” means 81).</small>
        <div style={{margin: '8px 0'}}><a href="#" onClick={(e) => { e.preventDefault(); setMore(!more) }}>{more ? 'Hide' : 'Show'} optional details (they make the reading better)</a></div>
        {more && (
          <>
            <label>How one entry looks
              <textarea rows={3} value={f.layout} onChange={set('layout')} placeholder="e.g. bold headword, then a reference like सू. ६, then a Sanskrit explanation in quotes, then meanings in Marathi, Gujarati, Hindi, English." />
            </label>
            <label>Language abbreviations used in the book (one per line: abbreviation = language code)
              <textarea rows={4} value={f.langAbbr} onChange={set('langAbbr')} placeholder={'मरा. = mr\nगुज. = gu\nहि. = hi\nइं. = en'} />
            </label>
            <label>Reference abbreviations (abbreviation = meaning)
              <textarea rows={3} value={f.refAbbr} onChange={set('refAbbr')} placeholder={'सू. = Sutrasthana\nचि. = Chikitsasthana'} />
            </label>
            <label>Code of the base text the references point to (optional)
              <input value={f.workCode} onChange={set('workCode')} maxLength={20} placeholder="AH" />
            </label>
          </>
        )}
        <button className="primary" disabled={!ready || busy}>{busy ? 'Starting…' : 'Start import'}</button>
        {msg && <p className={msg.ok ? 'muted' : 'err'}>{msg.text}</p>}
        <small className="muted">Check that the book may be used (public domain or with permission) before you publish what comes out of it.</small>
      </form>

      <div className="card" style={{flex: '2 1 380px'}}>
        <b>My koshas</b>{quota && <small className="muted"> · AI pages read today (UTC): {quota.pages}</small>} <button type="button" className="alt" onClick={load}>Refresh</button>
        {err && <p className="err">{err}</p>}
        {!jobs.length && !err && <p className="muted">Nothing yet.</p>}
        {jobs.map((j) => (
          <div key={j._id} style={{borderTop: '1px solid #eee', padding: '8px 0'}}>
            <b>{j.name}</b> <small className="muted">{j.pdfFirst ? `pages ${j.pdfFirst}–${j.pdfLast}` : 'whole book'} · {STATUS[j.status] || j.status}</small><br />
            {j.pagesTotal > 0 && <progress value={j.pagesRead || 0} max={j.pagesTotal} style={{width: '100%', height: 8}} />}
            <small>
              {j.pagesTotal ? `${j.pagesRead || 0} of ${j.pagesTotal} pages read` : ''}
              {j.pending || j.approved || j.exported ? ` · drafts: ${j.pending} to review, ${j.approved} approved, ${j.exported} exported` : ''}
            </small><br />
            {j.message && <small className="muted">{j.message}</small>}<br />
            {j.quotaHitAt && Date.now() - new Date(j.quotaHitAt).getTime() < 864e5 && <><small className="muted">The AI quota was used up {when(j.quotaHitAt)}. The daily run (10:00 UTC) or “Resume” tries again.</small><br /></>}
            {(j.skippedPages || []).length > 0 && <><small className="muted">Pages the AI could not read: {(j.skippedPages || []).map((n, i) => <span key={n}>{i ? ', ' : ''}{leafLink(j.url, n) ? <a href={leafLink(j.url, n)} target="_blank" rel="noreferrer">{n}</a> : n}</span>)}</small><br /></>}
            <small className="muted">{when(j.updatedAt)}{j.requestedBy ? ` · ${j.requestedBy}` : ''}</small>{' '}
            {j.lastRunUrl && <small><a href={j.lastRunUrl} target="_blank" rel="noreferrer">log</a></small>}{' '}
            {j.url && <small><a href={j.url} target="_blank" rel="noreferrer">open the book</a></small>}{' '}
            <label style={{display: 'inline-flex', alignItems: 'center', gap: 4, margin: '0 6px', cursor: 'pointer'}} title="Hidden drafts are not shown in the Glossary tab and are not exported. Nothing is deleted; switch off to get them back.">
              <input type="checkbox" style={{width: 'auto', margin: 0}} checked={!!j.hidden} onChange={(e) => hide(j.slug, e.target.checked)} /><small>Hide drafts</small>
            </label>{j.hidden && <small className="muted"> drafts hidden: not in Glossary, not exported </small>}
            <select value={j.priority || 0} onChange={(e) => setPriority(j.slug, Number(e.target.value))} title="Which book the importer reads first when several are waiting" style={{width: 'auto'}}>
              <option value={1}>High priority</option><option value={0}>Normal</option><option value={-1}>Low priority</option>
            </select>{' '}
            {(j.status === 'reading' || j.status === 'queued') && <button type="button" className="alt" onClick={() => again(j.slug)}>Read more now</button>}{' '}
            {(j.status === 'paused' || j.status === 'stopped') && <button type="button" onClick={() => again(j.slug)}>▶ Resume</button>}
            {j.status === 'error' && <button type="button" className="alt" onClick={() => again(j.slug)}>Try again</button>}{' '}
            {(j.status === 'reading' || j.status === 'queued') && <button type="button" className="alt" onClick={() => pause(j.slug)}>⏸ Pause</button>}{' '}
            {(j.status === 'reading' || j.status === 'queued' || j.status === 'paused') && <button type="button" className="alt" onClick={() => stop(j.slug)}>⏹ Stop</button>}
            {(j.status === 'paused' || j.status === 'stopped' || j.status === 'error' || j.status === 'drafts_ready') && <button type="button" className="alt" onClick={() => remove(j.slug, j.name)}>Remove book</button>}{' '}
            {(j.skippedPages || []).length > 0 && ['drafts_ready', 'paused', 'stopped', 'error'].includes(j.status) && <button type="button" className="alt" onClick={() => retry(j.slug)}>Re-read {(j.skippedPages || []).length} skipped pages</button>}{' '}
            {['paused', 'stopped', 'drafts_ready', 'error'].includes(j.status) && <button type="button" className="alt" onClick={() => openEdit(j)}>⚙ Settings</button>}
            {ed && ed.slug === j.slug && (
              <div style={{background: '#faf6ee', padding: 8, borderRadius: 6, marginTop: 6}}>
                <small>How one entry looks</small>
                <textarea rows={3} value={ed.layout} onChange={(e) => setEd({...ed, layout: e.target.value})} />
                <small>Work code</small> <input value={ed.workCode} onChange={(e) => setEd({...ed, workCode: e.target.value})} style={{width: 90}} />
                <br /><small>Language abbreviations (one per line: abbreviation = language code)</small>
                <textarea rows={3} value={ed.langAbbr} onChange={(e) => setEd({...ed, langAbbr: e.target.value})} />
                <small>Reference abbreviations (abbreviation = meaning)</small>
                <textarea rows={3} value={ed.refAbbr} onChange={(e) => setEd({...ed, refAbbr: e.target.value})} />
                <small>Read pages again with these settings (PDF page numbers; leave empty to only save):</small>{' '}
                <input value={ed.from} onChange={(e) => setEd({...ed, from: e.target.value})} placeholder="from" style={{width: 70}} /> – <input value={ed.to} onChange={(e) => setEd({...ed, to: e.target.value})} placeholder="to" style={{width: 70}} />
                <br /><button type="button" onClick={saveSettings}>Save</button>{' '}<button type="button" className="alt" onClick={() => setEd(null)}>Cancel</button>
              </div>
            )}
          </div>
        ))}
        <p style={{marginTop: 12}}><b>Recent runs</b></p>
        {runs.map((r) => <div key={r.id}><a href={r.url} target="_blank" rel="noreferrer">{when(r.at)}</a> <small className="muted">{r.event} · {r.conclusion || r.status}</small></div>)}
      </div>
    </main>
  )
}
