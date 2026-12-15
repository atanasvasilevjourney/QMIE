import { describe, expect, it } from 'vitest'
import { formatPct, formatPrice, riskReward } from './formatPrice'

describe('formatPrice', () => {
  it('formats null as em dash', () => {
    expect(formatPrice(null)).toBe('—')
  })

  it('uses two decimals for large prices', () => {
    expect(formatPrice(50123.4)).toMatch(/50,?123\.4/)
  })

  it('uses more precision for sub-dollar', () => {
    const s = formatPrice(0.004882)
    expect(s).toContain('0.004')
  })
})

describe('formatPct', () => {
  it('adds sign for positive', () => {
    expect(formatPct(1.84)).toBe('+1.8%')
  })
})

describe('riskReward', () => {
  it('computes long R', () => {
    const r = riskReward('BUY', 100, 95, 110)
    expect(r.rr).toBeCloseTo(2)
    expect(r.riskPct).toBeCloseTo(5)
  })

  it('returns null when SL wrong side', () => {
    expect(riskReward('BUY', 100, 105, 110).rr).toBeNull()
  })
})