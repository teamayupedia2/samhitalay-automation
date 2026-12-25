#!/usr/bin/env python3
r"""
apply_publish_button.py  -  adds a "Publish drafts" button to the review site ("My imports" tab)

What you get
  * On every book card that has drafts in Sanity (e.g. "in Sanity: 0 live, 25 draft") a button  [Publish 25 drafts now]
  * At the top of the tab a button  [Publish all N drafts]  for all books at once
  * The button publishes the chapters directly in Sanity (no GitHub run needed): the draft copy (drafts.<id>) becomes the
    real document and the draft is removed, in one step.  Chapters a reviewer already approved / edited / enriched are NOT touched.
  * pdf-import/settings.env:  AUTO_PUSH=draft -> AUTO_PUSH=live   (new books are published right away from now on)

Files touched (all inside the samhitalay-automation folder)
  review-app/functions/api/import/[[path]].js     new  POST /api/import/publish
  review-app/src/MyImports.jsx                    the buttons
  pdf-import/settings.env                         AUTO_PUSH=live

USAGE  (open a terminal IN the samhitalay-automation folder)
  Preview only, nothing written:      python apply_publish_button.py --dry
  Apply:                              python apply_publish_button.py
  Undo the last apply:                python apply_publish_button.py --undo
  (or from anywhere:  python apply_publish_button.py --site C:\path\to\samhitalay-automation)

THEN: git add . ; git commit -m "Publish drafts button" ; git push   -> Cloudflare Pages rebuilds the site by itself.
Safe to run twice (already-applied edits are skipped). All-or-nothing: if any expected text is not found, nothing is written.
A backup of every touched file is kept in .pubbtn_backup/<timestamp>/ .
"""
import argparse, difflib, json, shutil, sys, time
from pathlib import Path

BACKUP_DIR = ".pubbtn_backup"

# ------------------------------------------------------------------------------------------------
# JavaScript for the Cloudflare function
# ------------------------------------------------------------------------------------------------
JS_FUNC = r'''// ---- publish drafts: drafts.<id> -> published <id> (used by the "Publish drafts" button in My imports) ----
async function sanityQueryP(env, query, params) {
  const r = await fetch(`${sanityBase(env)}/query/${ds(env)}`, {
    method: 'POST', headers: {Authorization: `Bearer ${env.SANITY_TOKEN}`, 'Content-Type': 'application/json'}, body: JSON.stringify({query, params: params || {}}),
  })
  if (!r.ok) throw new Error(`Sanity ${r.status}: ${(await r.text()).slice(0, 200)}`)
  return (await r.json()).result
}

const DRAFTS_Q = '*[_type == "chapter" && samhitaCode == $c && _id in path("drafts.**") && defined(pdfImport) && !(_id in $skip)]'

// Publishes as many drafts of one book as fit in ~15 s. The page calls this again until `remaining` is 0.
async function publishDrafts(env, slug, skip) {
  const t0 = Date.now()
  const code = await sanityQueryP(env, '*[_id == $id][0].code', {id: `pdfImportJob-${slug}`})
  if (!code) throw new Error('This book has no code yet, so its chapters cannot be found.')
  skip = Array.isArray(skip) ? skip.slice(0, 500) : []
  let published = 0
  const skipped = []
  for (let round = 0; round < 10 && Date.now() - t0 < 15000; round++) {
    const drafts = await sanityQueryP(env, DRAFTS_Q + '[0...3]', {c: code, skip})
    if (!drafts?.length) break
    const pubIds = drafts.map((d) => d._id.replace(/^drafts\./, ''))
    const existing = Object.fromEntries((await sanityQueryP(env, '*[_id in $ids]', {ids: pubIds}) || []).map((x) => [x._id, x]))
    const muts = []
    let bytes = 0
    for (const d of drafts) {
      const pid = d._id.replace(/^drafts\./, ''), st = d.pdfImport?.reviewStatus, ex = existing[pid]
      let why = ''
      if (st && st !== 'unreviewed') why = `review status is ${st}`
      else if (ex) {
        const vs = ex.verses || []
        if (!ex.pdfImport) why = 'a published chapter that is not from a PDF import already exists'
        else if (ex.pdfImport.reviewStatus !== 'unreviewed') why = `the published copy is ${ex.pdfImport.reviewStatus}`
        else if (vs.some((v) => v.sandhiviccheda || v.anvaya)) why = 'the published copy already has sandhi/anvaya added'
        else if (vs.some((v) => v.pdfMeta?.editedBy)) why = 'a reviewer edited the published copy'
      }
      if (why) { skip.push(d._id); skipped.push({id: d._id, why: `${d.samhitaCode} ch ${d.chapter}: ${why}`}); continue }
      const doc = {...d, _id: pid}
      delete doc._rev; delete doc._createdAt; delete doc._updatedAt
      const size = JSON.stringify(doc).length
      if (muts.length && bytes + size > 1500000) break                 // keep every transaction small; the rest comes in the next round
      bytes += size
      muts.push({createOrReplace: doc}, {delete: {id: d._id}})
      published++
    }
    if (muts.length) await sanityMutate(env, muts)
  }
  const remaining = await sanityQueryP(env, `count(${DRAFTS_Q})`, {c: code, skip})
  return {ok: true, code, published, skipped, remaining}
}

'''

JS_ROUTE = r'''  if (request.method === 'POST' && path === '/api/import/publish') {
    const b = await request.json().catch(() => ({}))
    const slug = clean(b.slug, 120).toLowerCase().replace(/[^a-z0-9-]/g, '')
    if (!slug) return json({error: 'Which book?'}, 400)
    try { return json(await publishDrafts(env, slug, b.skip)) } catch (e) { return json({error: String(e.message || e)}, 500) }
  }

'''

# ------------------------------------------------------------------------------------------------
# React (MyImports.jsx)
# ------------------------------------------------------------------------------------------------
JSX_PUBLISH_FN = r'''  // publishes the drafts of one book (or of all books). The server does a few chapters per call; we call again until none are left.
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

'''

JSX_CARD_BUTTON = r'''{!cmt && j.chDraft > 0 && j.code && <button type="button" disabled={busy === j.slug} onClick={() => onPublish(j.slug)}>{busy === j.slug ? 'Publishing…' : `Publish ${j.chDraft} draft${j.chDraft === 1 ? '' : 's'} now`}</button>}
        '''

# ------------------------------------------------------------------------------------------------
# Edits: file -> list of (old, new). `old` must occur exactly once. An edit whose `new` is already in the file is "already applied".
# ------------------------------------------------------------------------------------------------
FN_ANCHOR = "export async function onRequest({request, env, data}) {"
ROUTE_ANCHOR = "  if (request.method === 'POST' && path === '/api/import/continue') {"
CARD_ANCHOR = "{j.sourceKind === 'upload' && <small className=\"muted\">uploaded file</small>}"
JOB_SIG = "function Job({j, onContinue, busy, onAttach}) {"
TOTAL_ANCHOR = "  const total = jobs?.length || 0\n  const finished ="
JOB_USE = "<Job key={j._id} j={j} onContinue={cont} onAttach={(slug) => cont(slug, true)} busy={busy} />"
HEADER = "<b>My imports</b> <button className=\"alt\" onClick={load}>Refresh</button>"

EDITS = {
    "review-app/functions/api/import/[[path]].js": [
        (FN_ANCHOR, JS_FUNC + FN_ANCHOR),
        (ROUTE_ANCHOR, JS_ROUTE + ROUTE_ANCHOR),
    ],
    "review-app/src/MyImports.jsx": [
        (JOB_SIG, "function Job({j, onContinue, busy, onAttach, onPublish}) {"),
        (CARD_ANCHOR, JSX_CARD_BUTTON + CARD_ANCHOR),
        (TOTAL_ANCHOR, JSX_PUBLISH_FN + TOTAL_ANCHOR),
        (JOB_USE, "<Job key={j._id} j={j} onContinue={cont} onAttach={(slug) => cont(slug, true)} onPublish={publishBook} busy={busy} />"),
        (HEADER, HEADER + "\n        {draftTotal > 0 && <button type=\"button\" disabled={!!busy} onClick={publishAll} style={{marginLeft: 8}}>Publish all {draftTotal} drafts</button>}"),
    ],
    "pdf-import/settings.env": [
        ("AUTO_PUSH=draft", "AUTO_PUSH=live"),
    ],
}


def plan(site: Path):
    results, problems = [], []
    for rel, edits in EDITS.items():
        p = site / rel
        if not p.is_file():
            problems.append(f"missing file: {rel}")
            continue
        raw = p.read_bytes().decode("utf-8")
        crlf = "\r\n" in raw
        text = raw.replace("\r\n", "\n")
        new_text, applied, todo = text, 0, 0
        for old, new in edits:
            if new in new_text:
                applied += 1
                continue
            n = new_text.count(old)
            if n != 1:
                problems.append(f"{rel}: expected text found {n} times (need exactly 1): {old[:70]!r}")
                continue
            new_text = new_text.replace(old, new)
            todo += 1
        out = new_text.replace("\n", "\r\n") if crlf else new_text
        results.append((rel, raw, out, todo, applied))
    return results, problems


def do_apply(site: Path, dry: bool):
    results, problems = plan(site)
    if problems:
        print("NOTHING WRITTEN. Problems:")
        for x in problems:
            print("  -", x)
        print("\n(Probably the file was changed by another patch. Send me the file and I will adjust.)")
        return 1
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bdir = site / BACKUP_DIR / stamp
    manifest, changed = {"files": []}, False
    for rel, raw, out, todo, applied in results:
        if not todo:
            print(f"[skip]  {rel}: already applied")
            continue
        changed = True
        print(f"[{'dry' if dry else 'write'}] {rel}: {todo} edit(s)" + (f", {applied} already there" if applied else ""))
        if dry:
            d = list(difflib.unified_diff(raw.replace('\r\n', '\n').splitlines(), out.replace('\r\n', '\n').splitlines(), "before", "after", lineterm="", n=0))
            print(f"        ({len(d)} diff lines)")
            continue
        (bdir / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(site / rel, bdir / rel)
        manifest["files"].append(rel)
        (site / rel).write_bytes(out.encode("utf-8"))
    if dry:
        print("\nDry run only, nothing written.")
    elif changed:
        (bdir / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        print(f"\nDone. Backup: {bdir}")
        print("Next:  git add . && git commit -m \"Publish drafts button\" && git push")
    else:
        print("\nNothing to do.")
    return 0


def do_undo(site: Path, dry: bool):
    root = site / BACKUP_DIR
    runs = sorted(d for d in root.glob("*") if (d / "manifest.json").is_file()) if root.is_dir() else []
    if not runs:
        print("No backup found, nothing to undo.")
        return 1
    last = runs[-1]
    for rel in json.loads((last / "manifest.json").read_text(encoding="utf-8"))["files"]:
        print(f"[{'dry' if dry else 'restore'}] {rel}")
        if not dry:
            shutil.copy2(last / rel, site / rel)
    if not dry:
        shutil.move(str(last), str(last) + ".undone")
        print(f"\nUndone. Backup kept as {last}.undone")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--site", default=".", help="the samhitalay-automation folder (default: current folder)")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--undo", action="store_true")
    a = ap.parse_args()
    site = Path(a.site).resolve()
    if not (site / "review-app" / "src" / "MyImports.jsx").is_file():
        sys.exit(f"{site} is not the samhitalay-automation folder (review-app/src/MyImports.jsx not found). Open the terminal in that folder or use --site.")
    sys.exit(do_undo(site, a.dry) if a.undo else do_apply(site, a.dry))


if __name__ == "__main__":
    main()
