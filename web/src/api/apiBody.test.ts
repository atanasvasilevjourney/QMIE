import { describe, expect, it } from 'vitest'
import { clipApiErrorBody, pickPreferredApiError } from './apiBody'

describe('clipApiErrorBody', () => {
  it('detects Vite HMR HTML', () => {
    const vite = 'import { injectIntoGlobalHook } from "/@react-refresh"'
    expect(clipApiErrorBody(vite)).toContain('Vite page')
  })

  it('explains FastAPI 404 JSON', () => {
    expect(clipApiErrorBody('{"detail":"Not Found"}')).toContain('redeploy')
  })
})

describe('pickPreferredApiError', () => {
  it('prefers API errors over SPA HTML noise', () => {
    const api = new Error('404 /platform/hub: route missing on API')
    const spa = new Error('200 /platform/hub: desk returned the Vite page')
    expect(pickPreferredApiError([spa, api]).message).toBe(api.message)
  })
})