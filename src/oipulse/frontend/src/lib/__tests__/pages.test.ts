import { describe, expect, it } from 'vitest'
import { findCompanies, marketHeadline, plot, priceStory, profitStory, sectorSentence, timeTicks } from '../pages'
import type { Point } from '@/api/research'

const years = (...p: number[]) => p.map((profit, i) => ({ year: 2017 + i, profit }))

describe('page sentences', () => {
  it('describes the day', () => {
    expect(marketHeadline(-0.96, 25280.4)).toBe('NIFTY 50 slipped 1.0% to 25,280')
    expect(marketHeadline(2, 25000)).toContain('jumped 2.0%')
    expect(marketHeadline(0.04, 25000)).toContain('barely moved')
  })
  it('describes the sectors', () => {
    expect(sectorSentence([{ name: 'IT', move: -2 }, { name: 'Auto', move: -1 }])).toBe('All 2 sectors here fell, IT the most.')
    expect(sectorSentence([{ name: 'IT', move: -2 }, { name: 'Auto', move: 1 }])).toBe('1 of 2 sectors here fell. Auto did best and IT worst.')
    expect(sectorSentence([{ name: 'IT', move: 0 }, { name: 'Auto', move: 1 }])).toBe('None of the 2 sectors here fell. Auto did best.')
  })
  it('describes profit', () => {
    expect(profitStory(years(100, -5, -9, 80), 120)).toBe('Profit is higher than in any year since FY17, after losses in FY18 and FY19')
    expect(profitStory(years(1, -5, 9), 120)).toContain(', after a loss in FY18')
    expect(profitStory(years(100, 200, 150), null)).toBe('Profit is 25% below its FY18 high')
    expect(profitStory(years(100, 200), -3)).toBe('It is making a loss')
    expect(profitStory([], null)).toBe('')
  })
  it('describes the price', () => {
    expect(priceStory([['2005-01-31', 10], ['2026-12-24', 180]])).toBe('18 times its January 2005 price')
    expect(priceStory([['2025-11-18', 200], ['2026-12-24', 150]])).toBe('Down 25% since November 2025')
  })
})

describe('charts and search', () => {
  it('places points by date on a log scale', () => {
    const p = plot([['2020-01-01', 1], ['2020-01-02', 10], ['2020-01-11', 100]], 0, 0)
    expect(p.path).toBe('M0.00 100.00 L10.00 50.00 L100.00 0.00')
  })
  it('labels years or months', () => {
    const long: Point[] = [['2005-01-31', 1], ['2026-12-24', 2]]
    expect(timeTicks(long).map((t) => t.label)).toEqual(['2010', '2015', '2020', '2025'])
    expect(timeTicks([['2025-12-24', 1], ['2026-12-24', 2]]).map((t) => t.label)[0]).toBe('Jan 2026')
  })
  it('finds a company by symbol first, then by name', () => {
    const all: [string, string][] = [['TATASTEEL', 'Tata Steel'], ['TCS', 'Tata Consultancy Services'], ['STEELXIND', 'Steel Exchange India']]
    expect(findCompanies(all, 'tcs')[0][0]).toBe('TCS')
    expect(findCompanies(all, 'steel').map((c) => c[0])).toEqual(['STEELXIND', 'TATASTEEL'])
    expect(findCompanies(all, ' ')).toEqual([])
  })
})
