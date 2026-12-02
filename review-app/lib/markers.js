// How the app recognises machine-written text. Understands the old markers ("ai-gemini", author "AI (gemini)")
// and the new neutral ones ("auto-draft", translation flag auto: true) so old and new data both work.
export const isMachineSource = (s) => /^(ai-|auto)/.test(String(s || ''))
export const isMachineMeta = (m) => isMachineSource(m?.source)
export const isDraftMeta = (m) => isMachineMeta(m) && m.reviewStatus === 'unreviewed'
export const isMachineTranslation = (t) => t?.auto === true || String(t?.author || '').startsWith('AI (')
export const wasEdited = (flags) => (flags || []).some((f) => String(f).startsWith('edited-by-'))
