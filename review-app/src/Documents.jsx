import {useEffect, useState} from 'react'

export default function Documents({api, post}) {
  const [c, setC] = useState(null)
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const load = () => api('/api/docs/count').then(setC).catch((e) => setMsg(e.message))
  useEffect(() => { load() }, [])
  const run = async (fn) => { setBusy(true); try { await fn() } catch (e) { setMsg(e.message) } setBusy(false); load() }

  const archive = () => confirm('Pack rejected and exported drafts, 100 into 1 document? They cannot be reopened from the Glossary tab afterwards.') && run(async () => {
    let total = 0
    for (;;) {
      const r = await post('/api/docs/archive')
      total += r.done; setMsg(`Archived ${total}, ${r.remaining} left`)
      if (!r.done || r.remaining < 2) break
    }
  })
  const removeOld = () => confirm('Download a backup, then delete old-layout glossary pages?') && run(async () => {
    let total = 0
    for (;;) {
      const {rows} = await api('/api/docs/old-pages')
      if (!rows.length) break
      const a = document.createElement('a')
      a.href = URL.createObjectURL(new Blob([JSON.stringify(rows)], {type: 'application/json'}))
      a.download = `old-pages-${total}.json`; a.click()
      const r = await post('/api/docs/old-pages', {ids: rows.map((x) => x._id)})
      if (!r.done) break
      total += r.done; setMsg(`Deleted ${total}`)
    }
  })

  if (!c) return <main><div className="card">{msg || 'Counting…'}</div></main>
  return (
    <main>
      <div className="card">
        <b>{c.total} of 10,000 documents</b>
        <table><tbody>
          {Object.entries(c).filter(([k]) => !['total', 'newPages', 'oldPages'].includes(k)).map(([k, v]) => <tr key={k}><td>{k}</td><td>{v}</td></tr>)}
        </tbody></table>
        <button disabled={busy || c.draft_rejected + c.draft_exported < 2} onClick={archive}>Archive {c.draft_rejected + c.draft_exported} finished drafts</button>{' '}
        <button className="alt" disabled={busy || !c.oldPages || !c.newPages} onClick={removeOld}>Delete {c.oldPages} old pages</button>
        <p>{msg}</p>
      </div>
    </main>
  )
}
