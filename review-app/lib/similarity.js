// Heuristic "does the AI output still match the verse?" scores, 0-100. They flag verses worth a look; they are not a verdict.
const DEV = /[\u0900-\u0963]/g          // Devanagari letters, vowel signs, virama ... (not danda, not digits, not spaces/hyphens)
const norm = (s) => (String(s || '').match(DEV) || []).join('')
const words = (s) => String(s || '').split(/[^\u0900-\u0963]+/).filter(Boolean)

function grams(parts) {                  // multiset of letter pairs (single letters count as themselves)
  const m = new Map()
  for (const p of parts) {
    if (p.length === 1) { m.set(p, (m.get(p) || 0) + 1); continue }
    for (let i = 0; i < p.length - 1; i++) { const g = p.slice(i, i + 2); m.set(g, (m.get(g) || 0) + 1) }
  }
  return m
}
function dice(a, b) {
  let inter = 0, ta = 0, tb = 0
  for (const v of a.values()) ta += v
  for (const v of b.values()) tb += v
  for (const [k, v] of a) inter += Math.min(v, b.get(k) || 0)
  return ta + tb ? Math.round((200 * inter) / (ta + tb)) : null
}

// Sandhi-viccheda only splits/loosens the verse, so its letters should still line up with the original (order matters).
export const sandhiScore = (mula, sandhi) => (norm(mula) && norm(sandhi) ? dice(grams([norm(mula)]), grams([norm(sandhi)])) : null)
// Anvaya reorders the words and may add a few, so compare word by word, ignoring order.
export const anvayaScore = (mula, anvaya) => (words(mula).length && words(anvaya).length ? dice(grams(words(mula)), grams(words(anvaya))) : null)
export const scoresOf = (u) => ({sandhiScore: sandhiScore(u.mula, u.sandhiviccheda), anvayaScore: anvayaScore(u.mula, u.anvaya)})
