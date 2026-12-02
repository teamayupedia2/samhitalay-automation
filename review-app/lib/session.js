// Login for the review site: users come from the REVIEW_USERS variable ("alice:pass1,bob:pass2").
// A signed cookie keeps people signed in for 7 days. No database needed.
const enc = new TextEncoder()
export const COOKIE = 'sr_session'
const MAX_AGE = 7 * 24 * 3600

export const json = (body, status = 200, headers = {}) =>
  new Response(JSON.stringify(body), {status, headers: {'Content-Type': 'application/json', ...headers}})

export function parseUsers(env) {
  const users = Object.create(null)
  for (const pair of String(env.REVIEW_USERS || '').split(',')) {
    const i = pair.indexOf(':')
    if (i > 0) users[pair.slice(0, i).trim()] = pair.slice(i + 1).trim()
  }
  return users
}

const b64u = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
const unb64u = (s) => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0))
const same = (a, b) => {
  if (a.length !== b.length) return false
  let d = 0
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i)
  return d === 0
}

async function sign(env, text) {
  const secret = env.SESSION_SECRET || env.SANITY_TOKEN || ''
  const key = await crypto.subtle.importKey('raw', enc.encode('samhita-session|' + secret), {name: 'HMAC', hash: 'SHA-256'}, false, ['sign'])
  return b64u(await crypto.subtle.sign('HMAC', key, enc.encode(text)))
}

async function makeToken(env, user, password) {
  const body = `${b64u(enc.encode(user))}.${Math.floor(Date.now() / 1000) + MAX_AGE}`
  return `${body}.${await sign(env, `${body}|${password}`)}`      // signature covers the password: changing it signs everyone out
}

// -> username, or null. Also null when the user was removed from REVIEW_USERS or their password changed.
export async function readSession(request, env) {
  const m = (request.headers.get('Cookie') || '').match(new RegExp(`(?:^|; )${COOKIE}=([^;]+)`))
  const [u64, exp, sig] = (m ? m[1] : '').split('.')
  if (!u64 || !exp || !sig || Number(exp) < Date.now() / 1000) return null
  let user
  try { user = new TextDecoder().decode(unb64u(u64)) } catch { return null }
  const password = parseUsers(env)[user]
  if (password === undefined) return null
  return same(sig, await sign(env, `${u64}.${exp}|${password}`)) ? user : null
}

const setCookie = (token, age) => `${COOKIE}=${token}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${age}`

export async function handleAuth(request, env, path) {
  const route = path.replace('/api/auth/', '')
  if (route === 'me' && request.method === 'GET') {
    const user = await readSession(request, env)
    return user ? json({user}) : json({error: 'Not signed in'}, 401)
  }
  if (route === 'logout' && request.method === 'POST') return json({ok: true}, 200, {'Set-Cookie': setCookie('', 0)})
  if (route === 'login' && request.method === 'POST') {
    const users = parseUsers(env)
    if (!Object.keys(users).length) return json({error: 'Setup problem: REVIEW_USERS is not set in Cloudflare Pages settings (then redeploy).'}, 500)
    const b = await request.json().catch(() => ({}))
    const user = String(b.username || '').trim(), password = String(b.password || '')
    if (user in users && same(users[user], password)) {
      return json({user}, 200, {'Set-Cookie': setCookie(await makeToken(env, user, users[user]), MAX_AGE)})
    }
    await new Promise((r) => setTimeout(r, 600))                    // slows down password guessing
    return json({error: 'Wrong username or password'}, 401)
  }
  return json({error: 'Not found'}, 404)
}
