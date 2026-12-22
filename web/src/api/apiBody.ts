/** Normalize error snippets from failed API fetches (never show Vite HMR in the UI). */

export function clipApiErrorBody(text: string): string {
  const raw = text || ''
  if (
    /injectIntoGlobalHook|@react-refresh|\/@vite\/client|<!DOCTYPE/i.test(raw) ||
    raw.trimStart().startsWith('<')
  ) {
    return 'desk returned the Vite page, not FastAPI — use /qmie on :5173 or open :8080'
  }
  const plain = raw.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
  if (/NOT_FOUND|The page could not be found/i.test(plain)) {
    return 'this host is the Vercel SPA, not FastAPI'
  }
  if (/"detail"\s*:\s*"Not Found"/i.test(plain) || plain === 'Not Found') {
    return 'route missing on API (redeploy FastAPI from latest master)'
  }
  return plain.slice(0, 140)
}

export function pickPreferredApiError(errors: Error[]): Error {
  if (errors.length === 0) return new Error('desk API unreachable')
  const spa = errors.find((e) => /Vite page|react-refresh|SPA, not FastAPI/i.test(e.message))
  const api = errors.filter((e) => e !== spa && !/injectIntoGlobalHook/.test(e.message))
  if (api.length > 0) return api[api.length - 1]!
  return errors[errors.length - 1]!
}