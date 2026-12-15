// Pure helpers of the Glossary review screen (no React): kept apart so `node test_gloss.mjs` can test them.

// "see कलोड्यम् ॥", "देखें कलोड्यम्", "द्र. कलोड्यम्" ...: the word that follows is the entry this one points to.
// Devanagari letters and signs only: the danda, digits and Latin letters end the word.
const DEV = '[\\u0900-\\u0963\\u0971-\\u097F]'
const SEE_RE = new RegExp(
  `(?:^|[\\s(\\[;,.:])(?:see|vide|cf\\.?|देखें|देखो|देखिए|देखिये|दे\\.|द्र\\.|द्रष्टव्यम्|द्रष्टव्य)\\s*[:\\-–—]?\\s*(${DEV}{2,}(?:[\\u200c\\u200d]${DEV}+)*)`, 'gi')

export const devOnly = (s) => (String(s || '').match(/[\u0900-\u0963]/g) || []).join('')

// The entries a draft points to: [{target, text}] (the draft's own word is never a target)
export function findRefs(d) {
  const e = (d && d.entry) || {}
  const texts = [...(e.vyakhya || []).map((v) => v && v.text), e.note, ...(e.senses || []).map((s) => s && s.artha)].filter(Boolean)
  const self = devOnly(d && d.lemma)
  const out = []
  for (const t of texts) {
    for (const m of String(t).matchAll(SEE_RE)) {
      const target = m[1].replace(/[\u200c\u200d]+$/, '')
      if (devOnly(target) && devOnly(target) !== self && !out.some((o) => o.target === target)) out.push({target, text: String(t).slice(0, 160)})
    }
  }
  return out
}

// A value from Sanity or from a form -> a clean list of strings
export const asList = (v) => {
  if (Array.isArray(v)) return v.map((x) => String(x == null ? '' : x).replace(/\s+/g, ' ').trim()).filter(Boolean)
  if (typeof v === 'string') return v.split(/[,;]/).map((x) => x.trim()).filter(Boolean)
  return []
}

// {lang: 'a, b'} (what the form holds) + {lang: ['c', 'a']} (what a target has) -> {lang: 'a, b, c'}; nothing already typed is lost
export function mergeTranslations(current, incoming) {
  const out = {...current}
  for (const [lang, v] of Object.entries(incoming || {})) {
    const have = asList(out[lang])
    const seen = new Set(have.map((x) => x.toLowerCase()))
    for (const x of asList(v)) if (!seen.has(x.toLowerCase())) { have.push(x); seen.add(x.toLowerCase()) }
    if (have.length) out[lang] = have.join(', ')
  }
  return out
}

// meanings of a glossary entry or a draft, whichever shape it has: entry.translations, else the senses' translations
export function meaningsOf(x) {
  const out = {}
  const add = (tr) => { for (const [k, v] of Object.entries(tr || {})) { const l = asList(v); if (l.length) out[k] = asList([...(out[k] || []), ...l].filter((y, i, a) => a.findIndex((z) => z.toLowerCase() === y.toLowerCase()) === i)) } }
  add(x && x.translations)
  for (const s of (x && x.senses) || []) add(s && s.translations)
  return out
}
