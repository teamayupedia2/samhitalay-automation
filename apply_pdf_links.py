#!/usr/bin/env python3
"""apply_pdf_links.py - adds the floating "My PDF links" button to the review app.

Put this file in the ROOT of the repo (the folder that contains review-app/) and run:
    python apply_pdf_links.py            # or: python apply_pdf_links.py /path/to/repo

It will:
  CREATE  review-app/src/LinkBox.jsx                      (floating button + side panel)
  CREATE  review-app/functions/api/links/[[path]].js      (list / save / delete API, stored in Sanity)
  EDIT    review-app/src/App.jsx                          (import + <LinkBox/>, version label v2026-12-13a)
  EDIT    review-app/functions/api/[[path]].js            (routes /api/links/* to the new API)
Every file it touches is first copied to .apply-backup/pdf-links-<time>/. Running it twice is safe.
"""
import shutil, sys, time
from pathlib import Path

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent
RA = ROOT / "review-app"
if not RA.is_dir():
    sys.exit(f"review-app/ not found in {ROOT}. Put this file in the repo root or pass the repo path.")
BK = ROOT / ".apply-backup" / ("pdf-links-" + time.strftime("%Y%m%d-%H%M%S"))

API_JS = r'''// "PDF links" notebook API (floating button in the review app). Sign-in is enforced by functions/_middleware.js.
//   GET  /api/links                 -> {links: [...]}   every saved link, newest first
//   POST /api/links/save   JSON {id?, subject, book, url, note, added}   create (no id) or update
//   POST /api/links/delete JSON {id}
// Stored as `pdfLink` documents in the same Sanity project as the chapters (SANITY_PROJECT_ID / SANITY_TOKEN).
import {json} from '../../../lib/session.js'

const ID_RE = /^pdflink-[a-f0-9]{16}$/
const base = (env) => `https://${env.SANITY_PROJECT_ID}.api.sanity.io/v2024-01-01/data`
const ds = (env) => env.SANITY_DATASET || 'production'
const auth = (env) => ({Authorization: `Bearer ${env.SANITY_TOKEN}`, 'Content-Type': 'application/json'})
const clean = (s, n) => String(s || '').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, ' ').trim().slice(0, n)

async function query(env, q, params = {}) {
  const r = await fetch(`${base(env)}/query/${ds(env)}`, {method: 'POST', headers: auth(env), body: JSON.stringify({query: q, params})})
  const j = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(j.error?.description || j.message || `Sanity ${r.status}`)
  return j.result
}
async function mutate(env, mutations) {
  const r = await fetch(`${base(env)}/mutate/${ds(env)}`, {method: 'POST', headers: auth(env), body: JSON.stringify({mutations})})
  const j = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(j.error?.description || j.message || `Sanity ${r.status}`)
}
const newId = () => 'pdflink-' + [...crypto.getRandomValues(new Uint8Array(8))].map((b) => b.toString(16).padStart(2, '0')).join('')

export async function onRequest({request, env, data}) {
  const need = ['SANITY_PROJECT_ID', 'SANITY_TOKEN'].filter((k) => !env[k])
  if (need.length) return json({error: `Setup problem: ${need.join(', ')} not set in Cloudflare Pages.`}, 500)
  const path = new URL(request.url).pathname.replace(/\/+$/, '')
  try {
    if (request.method === 'GET' && path === '/api/links') {
      const links = await query(env, `*[_type == "pdfLink"] | order(_createdAt desc)[0...2000]
        {"id": _id, subject, book, url, note, added, addedBy, editedBy, "at": _createdAt, "upd": _updatedAt}`)
      return json({links})
    }
    if (request.method === 'POST' && path === '/api/links/save') {
      const b = await request.json().catch(() => ({}))
      const url = clean(b.url, 1000)
      if (!/^https?:\/\/\S+$/i.test(url)) return json({error: 'The link must start with http:// or https://'}, 400)
      const f = {subject: clean(b.subject, 80) || 'Others', book: clean(b.book, 160), url, note: clean(b.note, 3000), added: !!b.added}
      if (!f.book) return json({error: 'Write the book name.'}, 400)
      if (b.id) {
        if (!ID_RE.test(b.id)) return json({error: 'Bad id'}, 400)
        await mutate(env, [{patch: {id: b.id, set: {...f, editedBy: data.reviewer}}}])
        return json({ok: true, id: b.id})
      }
      const id = newId()
      await mutate(env, [{create: {_id: id, _type: 'pdfLink', ...f, addedBy: data.reviewer}}])
      return json({ok: true, id})
    }
    if (request.method === 'POST' && path === '/api/links/delete') {
      const b = await request.json().catch(() => ({}))
      if (!ID_RE.test(b.id || '')) return json({error: 'Bad id'}, 400)
      await mutate(env, [{delete: {id: b.id}}])
      return json({ok: true})
    }
  } catch (err) {
    return json({error: String(err.message || err).slice(0, 300)}, 500)
  }
  return json({error: 'Not found'}, 404)
}
'''

LINKBOX_JSX = r'''import {useEffect, useMemo, useState} from 'react'

// Floating "PDF links" notebook: a round button on every tab that opens a side panel where you keep your collection of
// PDF links, grouped Subject -> Book, with a note per link. Saved in Sanity (pdfLink documents), so it is shared by all
// reviewers and survives page reloads.
const SUBJECTS = ['Bruhattrayi (बृहत्त्रयी)', 'Laghu Trayi (लघुत्रयी)', 'Nighantu (निघण्टु)', 'Rasa Śāstra (रसशास्त्र)', 'Vṛkṣāyurveda (वृक्षायुर्वेद)', 'Pūraka śāstra (पूरक शास्त्र)', 'Others (अन्य)']
const EMPTY = {id: '', subject: SUBJECTS[0], book: '', url: '', note: '', added: false}

const CSS = `
.lb-fab{position:fixed;right:18px;bottom:18px;z-index:50;width:58px;height:58px;border-radius:50%;background:#7a3b10;color:#fff;font-size:26px;box-shadow:0 3px 10px #0005;margin:0;padding:0;display:flex;align-items:center;justify-content:center}
.lb-fab small{position:absolute;top:-4px;right:-4px;background:#2e7d32;color:#fff;border-radius:10px;padding:1px 6px;font-size:11px;font-weight:700}
.lb-back{position:fixed;inset:0;background:#0004;z-index:60}
.lb-panel{position:fixed;top:0;right:0;bottom:0;width:min(560px,100vw);background:#f6f5f1;z-index:61;box-shadow:-3px 0 14px #0004;display:flex;flex-direction:column}
.lb-head{background:#7a3b10;color:#fff;padding:10px 14px;display:flex;align-items:center;gap:8px}.lb-head b{flex:1}.lb-head button{margin:0;padding:4px 12px}
.lb-body{overflow:auto;padding:12px;flex:1}
.lb-body input,.lb-body select,.lb-body textarea{display:block;width:100%;box-sizing:border-box;padding:8px;margin:0 0 6px;border:1px solid #c9b8a8;border-radius:6px;background:#fff;font:inherit}
.lb-row{display:flex;gap:6px}.lb-row>*{flex:1}
.lb-subj{font-weight:700;color:#7a3b10;margin:14px 0 4px;border-bottom:2px solid #ecdccb;padding-bottom:2px}
.lb-book{font-weight:600;margin:8px 0 2px 6px}
.lb-link{background:#fff;border-radius:8px;padding:8px 10px;margin:4px 0 4px 6px;box-shadow:0 1px 3px #0002;overflow-wrap:anywhere}
.lb-link a{color:#1a5fb4}.lb-note{white-space:pre-wrap;color:#444;font-size:14px;margin:4px 0}
.lb-link button{margin:4px 6px 0 0;padding:3px 10px;font-size:13px}.lb-done{background:#dcedc8;border-radius:10px;padding:1px 8px;font-size:11px;margin-left:6px}
`

export default function LinkBox({api, post}) {
  const [open, setOpen] = useState(false)
  const [links, setLinks] = useState(null)
  const [f, setF] = useState(EMPTY)
  const [q, setQ] = useState('')
  const [msg, setMsg] = useState(null)
  const [busy, setBusy] = useState(false)
  const load = () => api('/api/links').then((r) => setLinks(r.links)).catch((e) => setMsg({ok: false, text: e.message}))
  useEffect(() => { if (open && !links) load() }, [open])

  const subjects = useMemo(() => [...new Set([...SUBJECTS, ...(links || []).map((l) => l.subject).filter(Boolean)])], [links])
  const books = useMemo(() => [...new Set((links || []).map((l) => l.book).filter(Boolean))].sort(), [links])
  const tree = useMemo(() => {
    const t = q.trim().toLowerCase()
    const rows = (links || []).filter((l) => !t || `${l.subject} ${l.book} ${l.url} ${l.note}`.toLowerCase().includes(t))
    const out = {}
    for (const l of rows) ((out[l.subject || 'Others'] ||= {})[l.book || '—'] ||= []).push(l)
    return Object.entries(out).sort(([a], [b]) => subjects.indexOf(a) - subjects.indexOf(b)).map(([s, bk]) => [s, Object.entries(bk).sort(([a], [b]) => a.localeCompare(b))])
  }, [links, q, subjects])

  const save = async () => {
    setBusy(true); setMsg(null)
    try { await post('/api/links/save', f); setF({...EMPTY, subject: f.subject, book: f.book}); setMsg({ok: true, text: 'Saved.'}); await load() } catch (e) { setMsg({ok: false, text: e.message}) }
    setBusy(false)
  }
  const del = async (l) => {
    if (!window.confirm(`Delete this link?\n${l.book}\n${l.url}`)) return
    try { await post('/api/links/delete', {id: l.id}); if (f.id === l.id) setF(EMPTY); await load() } catch (e) { setMsg({ok: false, text: e.message}) }
  }
  const toggle = async (l) => { try { await post('/api/links/save', {...l, added: !l.added}); await load() } catch (e) { setMsg({ok: false, text: e.message}) } }
  const copyAll = (bk) => {
    const text = bk.map((l) => `${l.book} | ${l.url}`).join('\n')
    navigator.clipboard?.writeText(text).then(() => setMsg({ok: true, text: `${bk.length} line(s) copied in the format of pdf-import/links.txt`}), () => setMsg({ok: false, text: 'Copy not allowed by the browser.'}))
  }

  return (
    <>
      <style>{CSS}</style>
      <button className="lb-fab" title="My PDF links" onClick={() => setOpen(true)}>🔗{links ? <small>{links.length}</small> : null}</button>
      {open && <div className="lb-back" onClick={() => setOpen(false)} />}
      {open && (
        <aside className="lb-panel">
          <div className="lb-head"><b>My PDF links</b><button className="alt" onClick={load}>Refresh</button><button className="alt" onClick={() => setOpen(false)}>Close ✕</button></div>
          <div className="lb-body">
            <div className="card">
              <b>{f.id ? 'Edit link' : 'Add a link'}</b>
              <div className="lb-row" style={{marginTop: 6}}>
                <input list="lb-subjects" value={f.subject} onChange={(e) => setF({...f, subject: e.target.value})} placeholder="Subject" />
                <input list="lb-books" value={f.book} onChange={(e) => setF({...f, book: e.target.value})} placeholder="Book name" />
              </div>
              <datalist id="lb-subjects">{subjects.map((s) => <option key={s} value={s} />)}</datalist>
              <datalist id="lb-books">{books.map((s) => <option key={s} value={s} />)}</datalist>
              <input value={f.url} onChange={(e) => setF({...f, url: e.target.value})} placeholder="https://archive.org/details/… or a PDF / Google Drive link" />
              <textarea rows={3} value={f.note} onChange={(e) => setF({...f, note: e.target.value})} placeholder="Note: edition, publisher, which pages, quality of scan, language of commentary…" />
              <label style={{margin: '0 0 6px'}}><input type="checkbox" style={{display: 'inline', width: 'auto', marginRight: 6}} checked={f.added} onChange={(e) => setF({...f, added: e.target.checked})} />Already added to the importer</label>
              <button className="ok" disabled={busy || !f.book.trim() || !f.url.trim()} onClick={save}>{f.id ? 'Save changes' : 'Add link'}</button>
              {f.id && <button className="alt" onClick={() => setF(EMPTY)}>Cancel edit</button>}
              {msg && <p className={msg.ok ? 'muted' : 'tag-no'} style={{margin: '6px 0 0'}}>{msg.text}</p>}
            </div>
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search subject, book, link or note" />
            {!links && !msg && <p className="muted">Loading…</p>}
            {links && !tree.length && <p className="muted">No links yet.</p>}
            {tree.map(([s, bk]) => (
              <div key={s}>
                <div className="lb-subj">{s}</div>
                {bk.map(([book, ls]) => (
                  <div key={book}>
                    <div className="lb-book">{book} <small className="muted">({ls.length})</small> <button className="alt" style={{padding: '1px 8px', fontSize: 12}} onClick={() => copyAll(ls)}>Copy for links.txt</button></div>
                    {ls.map((l) => (
                      <div className="lb-link" key={l.id}>
                        <a href={l.url} target="_blank" rel="noopener noreferrer">{l.url}</a>{l.added && <span className="lb-done">in importer</span>}
                        {l.note && <div className="lb-note">{l.note}</div>}
                        <small className="muted">{l.addedBy ? `by ${l.addedBy}` : ''}{l.upd ? ` · ${new Date(l.upd).toLocaleDateString()}` : ''}</small><br />
                        <button className="alt" onClick={() => { setF({id: l.id, subject: l.subject || '', book: l.book || '', url: l.url, note: l.note || '', added: !!l.added}); setMsg(null) }}>Edit</button>
                        <button className="alt" onClick={() => toggle(l)}>{l.added ? 'Mark not added' : 'Mark added'}</button>
                        <button className="no" onClick={() => del(l)}>Delete</button>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            ))}
          </div>
        </aside>
      )}
    </>
  )
}
'''


def backup(p: Path):
    if p.exists():
        d = BK / p.relative_to(ROOT)
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, d)


def create(rel: str, text: str):
    p = RA / rel
    backup(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    print(f"created/updated  review-app/{rel}")


def edit(rel: str, steps):
    p = RA / rel
    if not p.exists():
        sys.exit(f"missing: review-app/{rel}")
    s = p.read_text(encoding="utf-8")
    orig = s
    for done_marker, old, new, label in steps:
        if done_marker in s:
            print(f"already done     {label}")
            continue
        if old not in s:
            sys.exit(f"cannot find the place to edit in review-app/{rel} ({label}). Nothing more was changed; send me that file.")
        s = s.replace(old, new, 1)
        print(f"edited           review-app/{rel}: {label}")
    if s != orig:
        backup(p)
        p.write_text(s, encoding="utf-8")


create("functions/api/links/[[path]].js", API_JS)
create("src/LinkBox.jsx", LINKBOX_JSX)

edit("src/App.jsx", [
    ("import LinkBox from", "import GlossaryReview from './GlossaryReview.jsx'\n",
     "import GlossaryReview from './GlossaryReview.jsx'\nimport LinkBox from './LinkBox.jsx'\n", "import LinkBox"),
    ("<LinkBox ", "      {tab === 'history' && <History />}\n",
     "      {tab === 'history' && <History />}\n      <LinkBox api={api} post={post} />\n", "render <LinkBox/>"),
    ("v2026-12-13a", "v2026-12-12b", "v2026-12-13a", "version label"),
])

edit("functions/api/[[path]].js", [
    ("linksApi", "import {onRequest as glossApi} from './gloss/[[path]].js'\n",
     "import {onRequest as glossApi} from './gloss/[[path]].js'\nimport {onRequest as linksApi} from './links/[[path]].js'\n", "import linksApi"),
    ("/api/links", "  if (pth === '/api/gloss' ||",
     "  if (pth === '/api/links' || pth.startsWith('/api/links/')) return linksApi(ctx)\n  if (pth === '/api/gloss' ||", "route /api/links"),
])

print("\nDone. Now commit and push (Cloudflare Pages redeploys). The version label in the top bar should read v2026-12-13a.")
if BK.exists():
    print(f"Backups of changed files: {BK}")
