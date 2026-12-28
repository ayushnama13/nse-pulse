import { useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { App as AntApp } from 'antd'
import { GlassEmpty, GlassLoader } from '@/components/Glass'
import { rDelete, rPost, useLongTerm, useRMutation, useWatchlists, type Idea } from '@/api/research'
import { openCompany } from '@/lib/eq'
import { num, points, signedPct, logPath, stakePath, placeLabels, mapX, mapY, type Dot } from '@/lib/ideas'
import './long-term.css'

const WATCHLIST = 'Long-term ideas'
const FIRST_ROWS = 12
const KINDS: [string, string][] = [
  ['peak', 'Profit may be at a peak'],
  ['costly', 'Expensive'],
  ['oneq', 'One big quarter'],
  ['trend', 'Below trend'],
  ['debt', 'Higher debt'],
  ['promoter', 'Promoter stake fell'],
]
const BUYING = 0.5 // points of the company in the latest quarter; long_term.py uses the same
const OWNER_FILTERS: [string, string][] = [
  ['fii', 'FIIs buying'],
  ['dii', 'DIIs buying'],
  ['both', 'Both buying'],
  ['selling', 'Both selling'],
]
const OWNER_ROWS = [
  ['promoter', 'Promoters', 'var(--primary)'],
  ['fii', 'FII', 'var(--rest)'],
  ['dii', 'DII', 'var(--dii)'],
  ['public', 'Public', 'var(--third)'],
] as const
const flow = (i: Idea) => (i.fii_quarter == null || i.dii_quarter == null ? null : i.fii_quarter + i.dii_quarter)
const KIND_LABEL = Object.fromEntries(KINDS)
type SortKey = 'score' | 'pe' | 'quarter_growth' | 'year_change' | 'flow'
const sortValue = (i: Idea, key: SortKey) => (key === 'flow' ? flow(i) : i[key]) ?? -Infinity
const COLUMNS: [SortKey, string, string][] = [
  ['score', 'Score', 'left'],
  ['pe', 'P/E', ''],
  ['quarter_growth', 'Profit growth', 'wide'],
  ['year_change', '12-month price', 'wide'],
  ['flow', 'FII and DII, last quarter', 'wide'],
]

function Funnel({ checked, passed, shown }: { checked: number; passed: number; shown: number }) {
  return (
    <div className="lt-funnel">
      <b>{checked}</b><span className="full">NIFTY 500 companies checked</span>
      <b>{passed}</b><span><i style={{ width: `${(passed / checked) * 100}%`, background: 'var(--rest)' }} />passed every safety check</span>
      <b>{shown}</b><span><i style={{ width: `${(shown / checked) * 100}%`, background: 'var(--primary)' }} />ranked highest</span>
    </div>
  )
}

function IdeaMap({ ideas, selected, matches, onPick }: { ideas: Idea[]; selected: string; matches: (i: Idea) => boolean; onPick: (s: string) => void }) {
  const [hover, setHover] = useState<string | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState({ w: 720, h: 440 })
  useLayoutEffect(() => {
    const watch = new ResizeObserver(([e]) => setSize({ w: e.contentRect.width, h: e.contentRect.height }))
    watch.observe(box.current!)
    return () => watch.disconnect()
  }, [])
  const dots = useMemo(() => {
    const biggest = Math.max(...ideas.map((i) => i.market_cap ?? 0), 1)
    const scale = Math.min(1, 0.4 + size.w / 1200)
    return placeLabels(ideas.map((i): Dot => ({
      symbol: i.symbol, x: mapX(i.pe), y: mapY(i.quarter_growth ?? 0), size: (16 + Math.sqrt((i.market_cap ?? 0) / biggest) * 44) * scale,
    })), size.w, size.h)
  }, [ideas, size])
  const hot = hover ?? selected
  return (
    <div className="lt-map" ref={box}>
      <div className="lt-zone" />
      <b className="lt-zone-label">Cheap and growing fast</b>
      <span className="lt-far-label">Expensive, growing slowly</span>
      {[0, 25, 50, 100, 200].map((v) => <span key={v} className="lt-tick y" style={{ top: `${mapY(v)}%` }}>{v ? `+${v}%` : '0%'}</span>)}
      {[3, 5, 10, 20, 40, 80].map((v) => <span key={v} className="lt-tick x" style={{ left: `${mapX(v)}%` }}>{v}×</span>)}
      {ideas.map((idea, n) => {
        const d = dots[n]
        const on = idea.symbol === selected
        const isHot = idea.symbol === hot
        const shown = matches(idea)
        const style = { left: `${d.x}%`, top: `${d.y}%`, '--size': `${d.size}px` } as CSSProperties
        return (
          <span key={idea.symbol}>
            <button
              type="button" className={`lt-dot${on ? ' on' : ''}${idea.warnings.length ? ' warned' : ''}${shown ? '' : ' faded'}`} style={style}
              aria-pressed={on} aria-label={`${idea.name}, P/E ${num(idea.pe, 1)}, profit ${signedPct(idea.quarter_growth)}`}
              onClick={() => onPick(idea.symbol)} onMouseEnter={() => setHover(idea.symbol)} onMouseLeave={() => setHover(null)}
            />
            {(isHot || (d.side && shown)) && <span className={`lt-name ${d.side ?? 'top'}${isHot ? ' hot' : ''}${on ? ' on' : ''}`} style={style}>{idea.symbol}</span>}
          </span>
        )
      })}
    </div>
  )
}

function Owners({ idea }: { idea: Idea }) {
  const o = idea.owners
  if (!o) return null
  const last = o.quarters.length - 1
  const month = new Date(`${o.quarters[last]}T00:00:00`).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })
  const rows = OWNER_ROWS.filter(([k]) => o[k][last] != null)
  return (
    <div>
      <div className="lt-between"><b>Who owns it</b><span className="dim small">{month}</span></div>
      <div className="lt-owned" aria-hidden="true">{rows.map(([k, , colour]) => <i key={k} style={{ flexGrow: o[k][last]!, background: colour }} />)}</div>
      <table className="lt-owners">
        <thead><tr><th scope="col" className="left">Holder</th><th scope="col" className="left">3 years</th><th scope="col">Now</th><th scope="col">Quarter</th><th scope="col">Year</th></tr></thead>
        <tbody>{rows.map(([k, label, colour]) => (
          <tr key={k}>
            <th scope="row" className="left"><i style={{ background: colour }} />{label}</th>
            <td className="left"><svg viewBox="0 0 80 22" preserveAspectRatio="none" aria-hidden="true"><path d={stakePath(o[k], 80, 22)} fill="none" stroke="var(--primary)" strokeWidth={2} vectorEffect="non-scaling-stroke" /></svg></td>
            <td>{num(o[k][last], 1)}%</td>
            <td>{points(idea[`${k}_quarter`])}</td>
            <td>{points(idea[`${k}_year`])}</td>
          </tr>
        ))}</tbody>
      </table>
      <p className="dim small">Changes are in percentage points.{idea.owner_points > 0 && ` Score raised by ${idea.owner_points} because FIIs and DIIs both bought.`}{idea.owner_points < 0 && ` Score cut by ${-idea.owner_points} because the promoters' stake fell sharply.`}</p>
    </div>
  )
}

function Detail({ idea, saved, onSave, saving }: { idea: Idea; saved: boolean; onSave: () => void; saving: boolean }) {
  const top = Math.max(...idea.yearly_profit.map((v) => v ?? 0), 1)
  const path = logPath(idea.line.points, 400, 84)
  const parts: [string, number][] = [['Cheapness', idea.value], ['Profit growth', idea.growth], ['Price trend', idea.trend]]
  const facts: [string, string][] = [
    ['Market value', `₹${num(idea.market_cap)} cr`], ['P/E', num(idea.pe, 1)], ['Sales growth', signedPct(idea.sales_growth)],
    ['ROE, 3-year', `${num(idea.roe)}%`], ['Debt to equity', idea.debt == null ? 'Not used' : num(idea.debt, 2)], ['12-month price', signedPct(idea.year_change)],
  ]
  return (
    <section className="lt-panel lt-detail" aria-live="polite" aria-label={idea.name}>
      <div className="lt-head">
        <div><h2>{idea.name}</h2><p className="dim">{idea.symbol} · {idea.industry}</p></div>
        <div className="lt-score"><strong>{num(idea.score)}</strong><span className="dim">out of 100</span></div>
      </div>
      <div className="lt-parts">
        {parts.map(([label, v]) => <div key={label}><span>{label}</span><span className="track"><i style={{ width: `${v}%` }} /></span><b>{num(v)}</b></div>)}
      </div>
      {idea.warnings.length ? (
        <div className="lt-warn"><b>Check first</b>{idea.warnings.map((w) => <p key={w.kind}>{w.text}</p>)}</div>
      ) : (
        <p className="up lt-clean">✓ No automatic warnings. Still read the latest results.</p>
      )}
      <div>
        <div className="lt-between"><b>Share price since {idea.line.since}</b><b>₹{num(idea.price, 2)}</b></div>
        <svg className="lt-line" viewBox="0 0 400 84" preserveAspectRatio="none" role="img" aria-label={`Share price of ${idea.name} since ${idea.line.since}`}>
          <path d={`${path} L400 84 L0 84 Z`} fill="var(--muted)" />
          <path d={path} fill="none" stroke="var(--primary)" strokeWidth={2.4} vectorEffect="non-scaling-stroke" />
        </svg>
        <p className="dim small">
          {idea.line.times >= 1.05 && `${num(idea.line.times, idea.line.times < 10 ? 1 : 0)} times its ${idea.line.since} price. `}
          Dividends are counted. Equal steps up are equal percentage gains.
        </p>
      </div>
      <div>
        <b>Yearly profit, ₹ crore</b>
        <div className="lt-bars">
          {idea.yearly_profit.map((v, i) => {
            const last = i === idea.yearly_profit.length - 1
            return (
              <div key={i}>
                <span>{num(v)}</span>
                <i style={{ height: Math.max(2, (Math.abs(v ?? 0) / top) * 60), background: (v ?? 0) < 0 ? 'var(--loss)' : last ? 'var(--primary)' : 'var(--rest)' }} />
                <span className="dim">{last ? '12 mo.' : `FY${String(idea.first_year + i).slice(2)}`}</span>
              </div>
            )
          })}
        </div>
      </div>
      <Owners idea={idea} />
      <dl className="lt-facts">{facts.map(([l, v]) => <div key={l}><dt>{l}</dt><dd>{v}</dd></div>)}</dl>
      <div className="lt-actions">
        <button type="button" className="lt-btn" onClick={() => openCompany(idea.symbol)}>Open company page</button>
        <button type="button" className="lt-btn alt" disabled={saving} aria-pressed={saved} onClick={onSave}>{saved ? 'Saved ✓' : 'Save'}</button>
      </div>
    </section>
  )
}

function Track({ rows }: { rows: { start: string; rule: number; pool: number }[] }) {
  const won = rows.filter((r) => r.rule > r.pool).length
  const zero = 200
  const bar = (v: number, colour: string, left: string) => (
    <i style={{ left, background: colour, height: Math.max(1.5, Math.abs(v) * 1.45), top: v >= 0 ? zero - v * 1.45 : zero + 1 }} />
  )
  return (
    <section className="lt-band soft">
      <h2>The rule beat its pool in {won} of {rows.length} past starts, and lagged in {rows.length - won}</h2>
      <p className="lt-lead"><b className="violet">Violet bars</b> are the rule's top 20. <b className="dim">Mauve bars</b> are the average of the most-traded stocks it chose from. Each pair is the return over the next 12 months.</p>
      <div className="lt-scroll"><div className="lt-track" style={{ gridTemplateColumns: `repeat(${rows.length}, minmax(62px, 1fr))` }}>
        {rows.map((r) => (
          <div key={r.start}>
            <div className="plot">
              <hr />{bar(r.rule, 'var(--primary)', '12%')}{bar(r.pool, 'var(--rest)', '52%')}
              <b style={{ top: r.rule >= 0 ? zero - r.rule * 1.45 - 19 : zero + 3 - r.rule * 1.45 }}>{signedPct(r.rule)}</b>
            </div>
            <strong>{r.rule > r.pool ? 'Won' : 'Lagged'}</strong><span className="dim">{r.start}</span>
          </div>
        ))}
      </div></div>
      <p className="dim lt-note">These returns are flattering. They use the NIFTY 500 members of December 2026, the periods overlap and trading costs are left out. The test used annual results only, without the pledge and latest-quarter checks.</p>
    </section>
  )
}

export function LongTermTab() {
  const { data, isLoading, error } = useLongTerm()
  const lists = useWatchlists().data?.watchlists as Record<string, string[]> | undefined
  const saved = useMemo(() => new Set(lists?.[WATCHLIST] ?? []), [lists])
  const { message } = AntApp.useApp()
  const [picked, setPicked] = useState<string | null>(null)
  const [filter, setFilter] = useState('all')
  const [find, setFind] = useState('')
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: 'score', desc: true })
  const [all, setAll] = useState(false)
  const save = useRMutation((s: string) => saved.has(s)
    ? rDelete(`/watchlists/${encodeURIComponent(WATCHLIST)}/${encodeURIComponent(s)}`)
    : rPost('/watchlists', { name: WATCHLIST, symbol: s }))

  if (isLoading) return <GlassLoader pad={72} />
  if (error) return <GlassEmpty description="Could not load the ideas. Check that the server is running, then reload." />
  if (!data?.ideas.length) return <GlassEmpty description="No list yet. It is worked out by the daily update." />

  const ideas = data.ideas
  const idea = ideas.find((i) => i.symbol === picked) ?? ideas[0]
  const inFilter = (i: Idea, k: string) =>
    k === 'all' || (k === 'saved' ? saved.has(i.symbol) : k === 'clean' ? !i.warnings.length
      : k === 'fii' ? (i.fii_quarter ?? 0) >= BUYING : k === 'dii' ? (i.dii_quarter ?? 0) >= BUYING : k === 'both' ? i.both_buying
      : k === 'selling' ? (i.fii_quarter ?? 0) <= -BUYING && (i.dii_quarter ?? 0) <= -BUYING : i.warnings.some((w) => w.kind === k))
  const query = find.trim().toLowerCase()
  const matches = (i: Idea) => inFilter(i, filter) && (!query || `${i.name} ${i.symbol}`.toLowerCase().includes(query))
  const list = ideas.filter(matches).sort((a, b) => (sortValue(b, sort.key) - sortValue(a, sort.key)) * (sort.desc ? 1 : -1))
  const narrowed = filter !== 'all' || !!query
  const day = new Date(`${data.as_of}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'long', year: 'numeric' })

  return (
    <div className="lt">
      <section className="lt-band field">
        <div className="lt-top">
          <div>
            <h1>{data.shown} companies worth researching</h1>
            <p>Cheap for what they earn, growing, and rising in price. A starting point for your own reading, not advice to buy. Prices from {day}.</p>
          </div>
          <Funnel checked={data.checked} passed={data.passed} shown={data.shown} />
        </div>
        <div className="lt-main">
          <section className="lt-panel lt-map-panel">
            <div className="lt-between"><h3>What you pay against how fast profit is growing</h3><span className="dim">Bigger dot, bigger company. <mark>Marigold</mark> has a warning.</span></div>
            <IdeaMap ideas={ideas} selected={idea.symbol} matches={matches} onPick={setPicked} />
            <p className="dim small">Across: price as a multiple of yearly profit (P/E). Up: profit in the latest quarter against the same quarter a year before.</p>
          </section>
          <Detail idea={idea} saved={saved.has(idea.symbol)} saving={save.isPending} onSave={() => save.mutate(idea.symbol, { onError: () => message.error('Could not save. Please try again.') })} />
        </div>
      </section>

      <section className="lt-band">
        <div className="lt-between">
          <h2>{narrowed ? `${list.length} ${list.length === 1 ? 'company matches' : 'companies match'}` : 'The full ranking'}</h2>
          <input type="search" aria-label="Find a company" placeholder="Find a company" value={find} onChange={(e) => setFind(e.target.value)} />
        </div>
        <div className="lt-chips">
          {[['all', 'All'], ['clean', 'No warnings'], ...KINDS, ...OWNER_FILTERS, ['saved', 'Saved']].map(([k, label]) => (
            <button key={k} type="button" aria-pressed={filter === k} onClick={() => { setFilter(k); setAll(false) }}>{label} {ideas.filter((i) => inFilter(i, k)).length}</button>
          ))}
        </div>
        <table>
          <thead><tr>
            <th scope="col" className="left">Company</th>
            {COLUMNS.map(([key, label, cls]) => (
              <th key={key} scope="col" className={cls} aria-sort={sort.key === key ? (sort.desc ? 'descending' : 'ascending') : 'none'}>
                <button type="button" onClick={() => setSort((s) => ({ key, desc: s.key === key ? !s.desc : key !== 'pe' }))}>{label}{sort.key === key && (sort.desc ? ' ↓' : ' ↑')}</button>
              </th>
            ))}
            <th scope="col" className="left wide">Check first</th>
          </tr></thead>
          <tbody>
            {(all ? list : list.slice(0, FIRST_ROWS)).map((i) => (
              <tr key={i.symbol} className={i.symbol === idea.symbol ? 'on' : ''}>
                <th scope="row" className="left"><button type="button" onClick={() => setPicked(i.symbol)}><b>{i.name}</b><span className="dim">{i.symbol}{saved.has(i.symbol) && ' · saved'}</span></button></th>
                <td className="left"><div className="lt-mix"><b>{num(i.score)}</b><span role="img" aria-label={`Cheapness ${num(i.value)}, profit growth ${num(i.growth)}, price trend ${num(i.trend)}`}>
                  <i style={{ width: `${i.value / 3}%`, background: 'var(--primary)' }} /><i style={{ width: `${i.growth / 3}%`, background: 'var(--rest)' }} /><i style={{ width: `${i.trend / 3}%`, background: 'var(--third)' }} />
                </span></div></td>
                <td>{num(i.pe, 1)}</td>
                <td className="wide">{signedPct(i.quarter_growth)}</td>
                <td className={`wide ${(i.year_change ?? 0) < 0 ? 'down' : 'up'}`}>{signedPct(i.year_change)}</td>
                <td className="wide lt-flow"><span>FII <b>{points(i.fii_quarter)}</b></span><span>DII <b>{points(i.dii_quarter)}</b></span></td>
                <td className="left wide"><div className="lt-tags">{i.warnings.map((w) => <span key={w.kind}>{KIND_LABEL[w.kind] ?? w.kind}</span>)}</div></td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="dim lt-note">FII and DII figures are the change in their share of the company last quarter, in percentage points. In our test of NIFTY 500 companies from 2023 to 2026, FIIs mostly bought what had already risen, and their buying alone did not predict the next six months. So it moves the score only a little: up 3 when both bought, down 5 after a promoter stake falls 5 points or more in one quarter.</p>
        {!list.length && <p className="dim">Nothing matches. Try another filter or clear the search.</p>}
        <div className="lt-key">
          <span>Score bar:</span>
          {[['cheapness', 'var(--primary)'], ['profit growth', 'var(--rest)'], ['price trend', 'var(--third)']].map(([l, c]) => <span key={l}><i style={{ background: c }} />{l}</span>)}
          {list.length > FIRST_ROWS && <button type="button" className="lt-btn alt" onClick={() => setAll(!all)}>{all ? `Show the first ${FIRST_ROWS}` : `Show all ${list.length}`}</button>}
        </div>
      </section>
      <Track rows={data.track} />
    </div>
  )
}
