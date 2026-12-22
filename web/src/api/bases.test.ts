import { describe, expect, it } from 'vitest'
import { resolveApiBases } from './bases'

describe('resolveApiBases', () => {
  it('does not use same-origin on localhost (Vite serves HTML for /screens)', () => {
    const bases = resolveApiBases('', 'localhost')
    expect(bases).not.toContain('')
    expect(bases[0]).toBe('/qmie')
  })
})