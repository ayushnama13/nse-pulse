import { useMemo, useState } from 'react'
import { GlassEmpty, GlassLoader } from '@/components/Glass'
import { PriceArea, type Note } from '@/components/PriceArea'
import { useHome, useLongTerm, type HomeData, type Mover, type Point } from '@/api/research'
import { useShell } from '@/store'
import { openCompany } from '@/lib/eq'
import { num, signedPct } from '@/lib/ideas'
import { crore, dayMonth, longDate, marketHeadline, monthYear, sectorSentence } from '@/lib/pages'
import './research/long-term.css'
import './research/pages.css'

const tone = (v: number) => (v > 0 ? 'up' : v < 0 ? 'down' : '')
const EVENTS: [string, string][] = [['2009-02', 'after the 2008 crash'], ['2020-03', 'Covid']]

function notesFor(points: Point[], all: boolean): Note[] {
  const high = points.reduce((a, b) => (b[1] > a[1] ? b : a))
  if (!all) {
    const low = points.reduce((a, b) => (b[1] < a[1] ? b : a))
    return [{ point: low, label: `${dayMonth(low[0])}, the low`, side: 'below' }, { point: high, label: `${dayMonth(high[0])}, the high`, side: 'above' }]
  }
  const past = EVENTS.flatMap(([month, label]): Note[] => {
    const point = points.find(([d]) => d.startsWith(month))
    return point ? [{ point, label: `${monthYear(point[0]).replace(/^(\w{3})\w*/, '$1')}, ${label}`, side: 'below' }] : []
  })
  return [...past, { point: high, label: `${monthYear(high[0])}, highest month-end`, side: 'above' }]
}

function Movers({ title, rows, cls }: { title: string; rows: Mover[]; cls: string }) {
  return (
    <div>
      <b className={cls}>{title}</b>
      {rows.map((r) => (
        <button key={r.symbol} type="button" className="pg-row" onClick={() => openCompany(r.symbol)} title={r.name}>
          <span>{r.name}</span><b>{signedPct(r.move, 1)}</b>
        </button>
      ))}
      {!rows.length && <p className="dim">None</p>}
    </div>
  )
}

function Sectors({ rows }: { rows: HomeData['sectors'] }) {
  const lo = Math.min(0, ...rows.map((r) => r.move))
  const span = Math.max(0, ...rows.map((r) => r.move)) - lo || 1
  const zero = (-lo / span) * 100
  const onlyFell = zero === 100 // then bars read more easily from the left
  return (
    <div className="pg-sectors">
      {rows.map((r) => {
        const w = Math.max(0.6, (Math.abs(r.move) / span) * 100)
        return (
          <div key={r.name}>
            <span>{r.name}</span>
            <span className="bar"><i style={{ width: `${w}%`, ...(onlyFell ? { left: 0 } : r.move < 0 ? { right: `${100 - zero}%` } : { left: `${zero}%` }), background: r.move < 0 ? 'var(--loss)' : 'var(--profit)' }} /></span>
            <b>{signedPct(r.move, Math.abs(r.move) < 0.05 ? 2 : 1)}</b>
          </div>
        )
      })}
    </div>
  )
}

export function DashboardTab() {
  const { data, isLoading, error } = useHome()
  const ideas = useLongTerm().data
  const setTab = useShell((s) => s.setTab)
  const snap = useShell((s) => s.snap)
  const live = useShell((s) => s.live)
  const fresh = !!snap && Math.abs(Date.now() - new Date(snap.timestamp).getTime()) < 10 * 60_000
  const [all, setAll] = useState(true)
  const points = all ? data?.month : data?.year
  const notes = useMemo(() => (points?.length ? notesFor(points, all) : []), [points, all])

  if (isLoading) return <GlassLoader pad={72} />
  if (error) return <GlassEmpty description="Could not load the market. Check that the server is running, then reload." />
  if (!data?.as_of || !points) return <GlassEmpty description="No market data yet. It is loaded by the daily update." />

  const { up, down, flat } = data.breadth
  const other = (d: string) => (d === data.as_of ? '' : `, ${dayMonth(d)}`)
  const clean = ideas?.ideas.filter((i) => !i.warnings.length).length ?? 0

  return (
    <div className="lt pg">
      <section className="lt-band field">
        <div className="lt-top">
          <div>
            <h1>{marketHeadline(data.move, data.close)}</h1>
            <p>Market close, {longDate(data.as_of)}. {sectorSentence(data.sectors)}</p>
            {live === 'live' && fresh && snap?.spot != null && <p><b>Live now:</b> {snap.symbol} {num(snap.spot, 2)}</p>}
          </div>
          <div className="lt-chips">
            {([[true, 'Since 2005'], [false, '1 year']] as const).map(([k, l]) => <button key={l} type="button" aria-pressed={all === k} onClick={() => setAll(k)}>{l}</button>)}
          </div>
        </div>
        <PriceArea points={points} notes={notes} height={320} label={`NIFTY 50 from ${num(points[0][1])} in ${monthYear(points[0][0])} to ${num(data.close)}`} />
      </section>

      <section className="lt-band">
        <div className="pg-four">
          <div>
            <h3>{down > up ? 'More fell than rose' : up > down ? 'More rose than fell' : 'As many rose as fell'}</h3>
            <div className="pg-split" role="img" aria-label={`${up} rose, ${flat} unchanged, ${down} fell`}>
              <i style={{ flexGrow: up, background: 'var(--profit)' }} /><i style={{ flexGrow: flat, background: 'var(--rest)' }} /><i style={{ flexGrow: down, background: 'var(--loss)' }} />
            </div>
            <div className="lt-between"><b className="up">▲ {num(up)}</b><b className="down">▼ {num(down)}</b></div>
          </div>
          {data.fii && <div><h3>Funds from abroad {data.fii.net < 0 ? 'sold' : 'bought'}</h3><div className={`pg-big ${tone(data.fii.net)}`}>{crore(data.fii.net)}</div><p className="dim">Net, foreign funds (FII){other(data.fii.date)}</p></div>}
          {data.dii && <div><h3>Indian funds {data.dii.net < 0 ? 'sold' : 'bought'}</h3><div className={`pg-big ${tone(data.dii.net)}`}>{crore(data.dii.net)}</div><p className="dim">Net, local funds (DII){other(data.dii.date)}</p></div>}
          {data.vix && <div><h3>Fear gauge {(data.vix.move ?? 0) < 0 ? 'fell' : 'rose'}</h3><div className="pg-big">{num(data.vix.close, 2)}</div><p className="dim">India VIX, {signedPct(data.vix.move, 1)} on the day{other(data.vix.date)}</p></div>}
        </div>

        <div className="pg-two">
          <div><h2>Sectors on the day</h2><Sectors rows={data.sectors} /></div>
          <div className="pg-stack">
            <div>
              <h2>Biggest moves in the NIFTY 500</h2>
              <div className="pg-moves"><Movers title="▲ Rose" rows={data.up} cls="up" /><Movers title="▼ Fell" rows={data.down} cls="down" /></div>
            </div>
            {!!ideas?.ideas.length && (
              <div className="pg-soft">
                <div className="lt-between">
                  <div><h3>{ideas.shown} long-term ideas are ready</h3><p className="dim">{clean} of them carry no warnings.</p></div>
                  <button type="button" className="lt-btn" onClick={() => setTab('longterm')}>See the ideas</button>
                </div>
                {ideas.ideas.slice(0, 4).map((i) => (
                  <button key={i.symbol} type="button" className="pg-idea" onClick={() => openCompany(i.symbol)}>
                    <span>{i.name}</span><span className="track"><i style={{ width: `${i.score}%` }} /></span><b>{num(i.score)}</b>
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>

        {!!data.news.length && (
          <div>
            <h2>Latest news</h2>
            <div className="pg-news">
              {data.news.map((n) => <a key={n.link} href={n.link} target="_blank" rel="noreferrer"><span>{n.title}</span><span className="dim small">{n.source.split('_')[0]}, {dayMonth(n.date)}</span></a>)}
            </div>
          </div>
        )}
      </section>
    </div>
  )
}
