/** Sentences, chart lines and search used by the Home and Company pages. */
import { num, signedPct } from './ideas'
import type { Point } from '@/api/research'

const at = (d: string) => new Date(`${d}T00:00:00`)
export const longDate = (d: string) => at(d).toLocaleDateString('en-IN', { day: 'numeric', month: 'long', year: 'numeric' })
export const dayMonth = (d: string) => at(d).toLocaleDateString('en-IN', { day: 'numeric', month: 'long' })
export const monthYear = (d: string) => at(d).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })
export const crore = (v: number) => `${v > 0 ? '+' : v < 0 ? '−' : ''}₹${num(Math.abs(v))} cr`

export function marketHeadline(move: number, close: number): string {
  const level = num(Math.round(close))
  if (Math.abs(move) < 0.1) return `NIFTY 50 barely moved, at ${level}`
  const word = Math.abs(move) >= 1.5 ? (move > 0 ? 'jumped' : 'dropped') : move > 0 ? 'rose' : 'slipped'
  return `NIFTY 50 ${word} ${num(Math.abs(move), 1)}% to ${level}`
}

export function sectorSentence(sectors: { name: string; move: number }[]): string {
  if (!sectors.length) return ''
  const sorted = [...sectors].sort((a, b) => a.move - b.move)
  const [worst, best] = [sorted[0], sorted[sorted.length - 1]]
  const fell = sectors.filter((s) => s.move < 0).length
  if (fell === sectors.length) return `All ${fell} sectors here fell, ${worst.name} the most.`
  if (!fell) return `None of the ${sectors.length} sectors here fell. ${best.name} did best.`
  return `${fell} of ${sectors.length} sectors here fell. ${best.name} did best and ${worst.name} worst.`
}

export function priceStory(line: Point[], price = line[line.length - 1]?.[1]): string {
  if (line.length < 2) return ''
  const times = price / line[0][1]
  const since = monthYear(line[0][0])
  if (times >= 2) return `${num(times, times < 10 ? 1 : 0)} times its ${since} price`
  const pct = Math.round((times - 1) * 100)
  return pct === 0 ? `About the same as in ${since}` : `${pct > 0 ? 'Up' : 'Down'} ${Math.abs(pct)}% since ${since}`
}

const fy = (year: number) => `FY${String(year).slice(2)}`
const listed = (items: string[]) => items.length < 2 ? items.join('') : `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`

/** Loss-making years, as "FY18 and FY19", or a count when there are many. */
export function lossYears(years: { year: number; profit: number }[]): string {
  const lost = years.filter((y) => y.profit < 0).map((y) => fy(y.year))
  return lost.length > 3 ? `${lost.length} of these years` : listed(lost)
}

/** One line on where profit stands. `ttm` is the last 12 months when newer than the last year. */
export function profitStory(years: { year: number; profit: number }[], ttm: number | null): string {
  const now = ttm ?? years[years.length - 1]?.profit
  if (now == null) return ''
  const before = ttm == null ? years.slice(0, -1) : years
  if (now < 0) return 'It is making a loss'
  if (!before.length) return `Profit of ₹${num(now)} crore`
  const best = before.reduce((a, b) => (b.profit > a.profit ? b : a))
  if (now >= best.profit) {
    const lost = before.filter((y) => y.profit < 0).length
    return `Profit is higher than in any year since ${fy(before[0].year)}${lost ? `, after ${lost > 1 ? 'losses' : 'a loss'} in ${lossYears(before)}` : ''}`
  }
  const below = Math.round((1 - now / best.profit) * 100)
  return below < 1 ? `Profit is close to its ${fy(best.year)} high` : `Profit is ${below}% below its ${fy(best.year)} high`
}

export interface Plot { path: string; x: (d: string) => number; y: (v: number) => number }
/** A line drawn by date, 0 to 100 on both axes, on a log scale. `top` and `bottom` leave room for labels. */
export function plot(points: Point[], top = 6, bottom = 6): Plot {
  const t = (d: string) => at(d).getTime()
  const [from, to] = [t(points[0][0]), t(points[points.length - 1][0])]
  const logs = points.map(([, v]) => Math.log(v))
  const [lo, hi] = [Math.min(...logs), Math.max(...logs)]
  const x = (d: string) => ((t(d) - from) / (to - from || 1)) * 100
  const y = (v: number) => 100 - bottom - ((Math.log(v) - lo) / (hi - lo || 1)) * (100 - top - bottom)
  return { path: points.map(([d, v], i) => `${i ? 'L' : 'M'}${x(d).toFixed(2)} ${y(v).toFixed(2)}`).join(' '), x, y }
}

/** Dates to label along the bottom: years for long lines, months for lines up to 18 months. */
export function timeTicks(points: Point[], most = 6): { date: string; label: string }[] {
  const [from, to] = [points[0][0], points[points.length - 1][0]]
  const months = (Number(to.slice(0, 4)) - Number(from.slice(0, 4))) * 12 + Number(to.slice(5, 7)) - Number(from.slice(5, 7))
  const out: { date: string; label: string }[] = []
  if (months <= 18) {
    const step = Math.max(1, Math.ceil(months / 4)) // four fit on a phone
    for (let i = 1; i <= months; i += step) {
      const m = Number(from.slice(5, 7)) - 1 + i
      const date = `${Number(from.slice(0, 4)) + Math.floor(m / 12)}-${String((m % 12) + 1).padStart(2, '0')}-01`
      out.push({ date, label: at(date).toLocaleDateString('en-IN', { month: 'short' }) + (m % 12 === 0 || !out.length ? ` ${date.slice(0, 4)}` : '') })
    }
    return out
  }
  const step = [1, 2, 5, 10].find((s) => months / 12 / s <= most) ?? 10
  for (let y = Math.ceil((Number(from.slice(0, 4)) + 0.1) / step) * step; y <= Number(to.slice(0, 4)); y += step) out.push({ date: `${y}-01-01`, label: String(y) })
  return out
}

/** Companies matching what was typed, best first: symbol, then start of name, then anywhere in the name. */
export function findCompanies(all: [string, string][], text: string, most = 8): [string, string][] {
  const q = text.trim().toLowerCase()
  if (!q) return []
  const rank = ([s, n]: [string, string]) => {
    const [sym, name] = [s.toLowerCase(), n.toLowerCase()]
    return sym === q ? 0 : sym.startsWith(q) ? 1 : name.startsWith(q) ? 2 : name.includes(` ${q}`) ? 3 : name.includes(q) || sym.includes(q) ? 4 : 9
  }
  return all.map((c) => [rank(c), c] as const).filter(([r]) => r < 9).sort((a, b) => a[0] - b[0]).slice(0, most).map(([, c]) => c)
}

export const changeWord = (v: number | null) => (v == null ? '' : `${v >= 0 ? '▲' : '▼'} ${signedPct(Math.abs(v)).replace('+', '')}`)
