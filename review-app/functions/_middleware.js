// Pages/JS/CSS are public (they hold no data). Every data call under /api/ needs a signed-in user.
import {json, readSession} from '../lib/session.js'

export async function onRequest({request, env, next, data}) {
  const url = new URL(request.url)
  if (request.method !== 'GET' && request.method !== 'HEAD') {   // block cross-site writes
    const origin = request.headers.get('Origin')
    if (origin && origin !== url.origin) return new Response('Bad origin', {status: 403})
  }
  if (url.pathname.startsWith('/api/') && !url.pathname.startsWith('/api/auth/')) {
    const user = await readSession(request, env)
    if (!user) return json({error: 'Please sign in'}, 401)
    data.reviewer = user
  }
  return next()
}
