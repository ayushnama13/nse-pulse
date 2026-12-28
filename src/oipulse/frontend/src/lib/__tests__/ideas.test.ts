import { describe, expect, it } from 'vitest'
import { logPath, mapX, mapY, num, placeLabels, points, signedPct, stakePath } from '../ideas'

describe('ideas helpers', () => {
  it('formats numbers the Indian way with a real minus sign', () => {
    expect(num(170572)).toBe('1,70,572')
    expect(num(null)).toBe('n/a')
    expect(signedPct(42.4)).toBe('+42%')
    expect(signedPct(-7.7)).toBe('−8%')
    expect(signedPct(0)).toBe('0%')
  })
  it('draws a doubling as the same height wherever it happens', () => {
    const y = logPath([1, 2, 4], 100, 100, 0).match(/ (\d+\.\d)/g)!.map(Number)
    expect(y[0] - y[1]).toBeCloseTo(y[1] - y[2])
    expect(logPath([5], 100, 50)).toBe('M0 25 L100 25')
  })
  it('shows holding changes in points, without a minus zero', () => {
    expect([points(1.8), points(-0.4), points(-0.04), points(null)]).toEqual(['+1.8', '−0.4', '0.0', 'n/a'])
  })
  it('keeps a steady stake flat and skips missing quarters', () => {
    expect(stakePath([null, 50, 50], 100, 20)).toBe('M50.0 10.0 L100.0 10.0')
    expect(stakePath([20, 30], 100, 20, 6, 0)).toBe('M0.0 20.0 L100.0 0.0')
    expect(stakePath([20], 100, 20)).toBe('')
  })
  it('keeps extreme companies inside the map', () => {
    for (const pe of [0.5, 3, 500, null]) expect(mapX(pe)).toBeGreaterThanOrEqual(4)
    expect(mapX(500)).toBeLessThanOrEqual(96.01)
    expect(mapY(-50)).toBe(94)
    expect(mapY(900)).toBe(6)
  })
  it('leaves a name off when every side is taken', () => {
    const same = Array.from({ length: 12 }, (_, i) => ({ symbol: `CO${i}`, x: 50, y: 50, size: 30 }))
    const placed = placeLabels(same)
    expect(placed[0].side).toBe('right')
    expect(placed.filter((d) => d.side).length).toBeLessThanOrEqual(4)
  })
})
