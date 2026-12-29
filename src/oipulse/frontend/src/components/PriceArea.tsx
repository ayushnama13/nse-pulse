import { useMemo, useState, type PointerEvent, type ReactNode } from 'react'
import { longDate, plot, timeTicks } from '@/lib/pages'
import { num } from '@/lib/ideas'
import type { Point } from '@/api/research'

export interface Note { point: Point; label: ReactNode; side: 'above' | 'below' }
// A label at 30% hangs 30% of its width to the left, so it never leaves the chart.
const shift = (x: number) => `translateX(-${x.toFixed(1)}%)`

/** The big line on the Home and Company pages. Equal steps up are equal percentage gains. */
export function PriceArea({ points, label, height = 300, notes = [], unit = '' }: { points: Point[]; label: string; height?: number; notes?: Note[]; unit?: string }) {
  const [hover, setHover] = useState<Point | null>(null)
  const p = useMemo(() => plot(points, notes.length ? 18 : 7, notes.length ? 17 : 7), [points, notes.length])
  const ticks = useMemo(() => timeTicks(points), [points])
  const track = (e: PointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect()
    const want = ((e.clientX - box.left) / box.width) * 100
    setHover(points.reduce((a, b) => (Math.abs(p.x(b[0]) - want) < Math.abs(p.x(a[0]) - want) ? b : a)))
  }
  return (
    <div className="pg-area" style={{ height }} onPointerMove={track} onPointerDown={track} onPointerLeave={() => setHover(null)}>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label={label}>
        <path d={`${p.path} L100 100 L0 100 Z`} fill="var(--background)" opacity={0.55} />
        <path d={p.path} fill="none" stroke="var(--primary)" strokeWidth={3} strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
      </svg>
      {!hover && notes.map((n) => {
        const x = p.x(n.point[0])
        return (
          <span key={n.point[0]} className={`pg-note ${n.side}`} style={{ left: `${x}%`, top: `${p.y(n.point[1])}%` }}>
            <i /><span style={{ transform: shift(x) }}><b>{num(n.point[1])}</b><br />{n.label}</span>
          </span>
        )
      })}
      {hover && (
        <>
          <span className="pg-cursor" style={{ left: `${p.x(hover[0])}%` }} />
          <span className="pg-point" style={{ left: `${p.x(hover[0])}%`, top: `${p.y(hover[1])}%` }} />
          <span className="pg-read" style={{ left: `${p.x(hover[0])}%`, transform: shift(p.x(hover[0])) }}><b>{unit}{num(hover[1], hover[1] < 1000 ? 1 : 0)}</b> {longDate(hover[0])}</span>
        </>
      )}
      {ticks.map((t) => <span key={t.date} className="pg-tick" style={{ left: `${p.x(t.date)}%`, transform: shift(p.x(t.date)) }}>{t.label}</span>)}
    </div>
  )
}
