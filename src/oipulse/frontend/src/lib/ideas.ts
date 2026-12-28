/** Number formats, the price line and the map layout used by the Long-term ideas page. */
export const num = (v: number | null | undefined, digits = 0) =>
  v == null ? 'n/a' : v.toLocaleString('en-IN', { maximumFractionDigits: digits, minimumFractionDigits: digits }).replace('-', '−')

export const signedPct = (v: number | null | undefined, digits = 0) =>
  v == null ? 'n/a' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${num(Math.abs(v), digits)}%`

/** A change in percentage points: "+1.8", "−0.4", "0.0". */
export const points = (v: number | null | undefined) => {
  if (v == null) return 'n/a'
  const size = Math.abs(v).toFixed(1)
  return size === '0.0' ? size : `${v > 0 ? '+' : '−'}${size}`
}

/** SVG path of a holding over time. A stake that barely moved stays flat: the scale spans at least `span` points. */
export function stakePath(values: (number | null)[], w: number, h: number, span = 6, pad = 2): string {
  const known = values.filter((v): v is number => v != null)
  if (known.length < 2) return ''
  const mid = (Math.min(...known) + Math.max(...known)) / 2
  const range = Math.max(span, Math.max(...known) - Math.min(...known))
  let pen = 'M'
  return values.map((v, i) => {
    if (v == null) return ''
    const at = `${pen}${((i / (values.length - 1)) * w).toFixed(1)} ${(h / 2 - ((v - mid) / range) * (h - 2 * pad)).toFixed(1)}`
    pen = 'L'
    return at
  }).filter(Boolean).join(' ')
}

/** SVG path on a log scale: equal steps up are equal percentage gains. */
export function logPath(values: number[], w: number, h: number, pad = 3): string {
  const v = values.filter((x) => x > 0).map(Math.log)
  if (v.length < 2) return `M0 ${h / 2} L${w} ${h / 2}`
  const lo = Math.min(...v)
  const span = Math.max(...v) - lo || 1
  return v.map((y, i) => `${i ? 'L' : 'M'}${((i / (v.length - 1)) * w).toFixed(1)} ${(h - pad - ((y - lo) / span) * (h - 2 * pad)).toFixed(1)}`).join(' ')
}

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v))
/** P/E of 2.7 to 95 across the map (log scale), in percent. */
export const mapX = (pe: number | null) => 4 + (Math.log(clamp(pe ?? 95, 2.7, 95)) - Math.log(2.7)) / (Math.log(95) - Math.log(2.7)) * 92
/** Growth of 0 to 225% up the map (square-root scale), in percent from the top. */
export const mapY = (growth: number) => 94 - Math.sqrt(clamp(growth, 0, 225) / 225) * 88

export interface Dot { symbol: string; x: number; y: number; size: number; side?: 'right' | 'left' | 'top' | 'bottom' }

type Box = [number, number, number, number]
const touch = (a: Box, b: Box) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]

/** Gives each dot a side for its name, in order, leaving it off where it would touch another name or dot. */
export function placeLabels(dots: Dot[], w = 720, h = 440): Dot[] {
  const taken: Box[] = [[0, 0, 190, 27], [w - 190, h - 28, w, h]]
  const balls = dots.map((d): Box => {
    const [cx, cy, r] = [(d.x / 100) * w, (d.y / 100) * h, d.size / 2]
    return [cx - r, cy - r, cx + r, cy + r]
  })
  return dots.map((d) => {
    const [cx, cy, r, tw] = [(d.x / 100) * w, (d.y / 100) * h, d.size / 2, d.symbol.length * 8.8 + 8]
    for (const side of ['right', 'left', 'top', 'bottom'] as const) {
      const left = side === 'right' ? cx + r + 2 : side === 'left' ? cx - r - 2 - tw : cx - tw / 2
      const top = side === 'bottom' ? cy + r + 2 : side === 'top' ? cy - r - 18 : cy - 8
      const box: Box = [left, top, left + tw, top + 16]
      if (left > 2 && box[2] < w && top > 2 && box[3] < h && ![...taken, ...balls].some((b) => touch(b, box))) {
        taken.push(box)
        return { ...d, side }
      }
    }
    return d
  })
}
