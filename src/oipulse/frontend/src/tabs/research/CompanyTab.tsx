import { useState, type FormEvent, type ReactNode } from 'react'
import { App as AntApp } from 'antd'
import { GlassLoader } from '@/components/Glass'
import { PriceArea } from '@/components/PriceArea'
import { useCompany, useCompanyNames, useSavedIdeas, type CompanyData } from '@/api/research'
import { useShell } from '@/store'
import { openCompany, openTicker, useEq } from '@/lib/eq'
import { num, signedPct } from '@/lib/ideas'
import { changeWord, dayMonth, findCompanies, longDate, lossYears, priceStory, profitStory } from '@/lib/pages'
import { CompanyNumbers } from './FundamentalsTabs'
import { Owners } from './Owners'
import './long-term.css'
import './pages.css'

const FAILED: Record<string, string> = {
  'profitable four years': 'It did not make a profit in each of the last four years.',
  'return on equity': 'Return on equity averaged less than 12% over three years.',
  'profit turns into cash': 'Less than 70% of its profit arrived as cash.',
  debt: 'It owes more than its shareholders’ money (equity).',
  'yearly profit rose': 'Last year’s profit was not higher than the year before.',
  'latest results rose': 'Recent sales or profit did not grow.',
  'pledged shares': 'The promoters have pledged more than 10% of their shares.',
}
const TODO: Record<string, string> = {
  peak: 'Work out why profit is so high right now',
  costly: 'Decide if its growth can justify the price',
  oneq: 'Look for a one-off gain in the biggest quarter',
  trend: 'Find out why the price has been falling',
  debt: 'Check how it will repay its debt',
  promoter: 'Find out why the promoters’ stake fell',
}
const ordinal = (n: number) => `${n}${n % 100 > 10 && n % 100 < 14 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] ?? 'th'}`

function Finder() {
  const names = useCompanyNames().data?.companies ?? []
  const [text, setText] = useState('')
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const found = findCompanies(names, text)
  const go = (s?: string) => { if (s) { openCompany(s); setText(''); setOpen(false) } }
  const submit = (e: FormEvent) => { e.preventDefault(); go(found[active]?.[0] ?? (text.trim() || undefined)) }
  return (
    <form className="pg-find" role="search" onSubmit={submit} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false) }}>
      <input type="search" role="combobox" aria-expanded={open && !!found.length} aria-controls="pg-found" aria-label="Find a company" autoComplete="off"
        aria-activedescendant={open && found.length ? `pg-found-${active}` : undefined}
        placeholder="Find a company" value={text} onFocus={() => setOpen(true)}
        onChange={(e) => { setText(e.target.value); setOpen(true); setActive(0) }}
        onKeyDown={(e) => {
          if (e.key === 'Escape') setOpen(false)
          else if (e.key === 'ArrowDown') { e.preventDefault(); setActive((a) => Math.min(a + 1, found.length - 1)) }
          else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)) }
        }} />
      {open && !!found.length && (
        <div id="pg-found" role="listbox">
          {found.map(([s, n], i) => <button key={s} id={`pg-found-${i}`} type="button" role="option" aria-selected={i === active} onMouseEnter={() => setActive(i)} onClick={() => go(s)}><span>{n}</span><span className="dim small">{s}</span></button>)}
        </div>
      )}
    </form>
  )
}

/** On a phone the bars scroll sideways: start at the latest. */
const toLatest = (el: HTMLDivElement | null) => { if (el) el.scrollLeft = el.scrollWidth }

function Results({ d }: { d: CompanyData }) {
  const [byQuarter, setByQuarter] = useState(false)
  const r = d.results
  const ttm = r.ttm_is_newer ? r.ttm_profit : null
  const bars = byQuarter
    ? r.quarters.map((q, i) => ({ v: q.profit, label: new Date(`${q.end}T00:00:00`).toLocaleDateString('en-IN', { month: 'short', year: '2-digit' }), last: i === r.quarters.length - 1 }))
    : [...r.years.map((y, i) => ({ v: y.profit, label: `FY${String(y.year).slice(2)}`, last: ttm == null && i === r.years.length - 1 })), ...(ttm == null ? [] : [{ v: ttm, label: '12 mo.', last: true }])]
  const hi = Math.max(0, ...bars.map((b) => b.v))
  const span = hi - Math.min(0, ...bars.map((b) => b.v)) || 1
  const H = 210
  const zero = (hi / span) * H
  return (
    <div>
      <h2>{profitStory(r.years, ttm)}</h2>
      <div className="lt-between pg-gap">
        <p className="dim">{byQuarter ? 'Quarterly' : 'Yearly'} profit, ₹ crore</p>
        <div className="lt-chips">{([[false, 'Yearly'], [true, 'Quarterly']] as const).map(([k, l]) => <button key={l} type="button" aria-pressed={byQuarter === k} onClick={() => setByQuarter(k)}>{l}</button>)}</div>
      </div>
      <div className="lt-scroll" ref={toLatest}><div className="pg-bars" style={{ gridTemplateColumns: `repeat(${bars.length}, minmax(44px, 1fr))` }}>
        {bars.map((b) => {
          const h = Math.max(2, (Math.abs(b.v) / span) * H)
          const top = 22 + (b.v < 0 ? zero : zero - h)
          return (
            <div key={b.label} style={{ height: H + 66 }}>
              <b style={{ top: b.v < 0 ? top + h + 2 : top - 20 }}>{num(b.v)}</b>
              <i style={{ top, height: h, background: b.v < 0 ? 'var(--loss)' : b.last ? 'var(--primary)' : 'var(--rest)' }} />
              <span className="dim">{b.label}</span>
            </div>
          )
        })}
      </div></div>
    </div>
  )
}

const STORE = 'nsepulse:before-you-decide'
function readDone(): Record<string, string[]> {
  try { return JSON.parse(localStorage.getItem(STORE) ?? '{}') } catch { return {} }
}
function Todo({ symbol, items }: { symbol: string; items: string[] }) {
  const [done, setDone] = useState<string[]>(() => readDone()[symbol] ?? [])
  const flip = (item: string) => {
    const next = done.includes(item) ? done.filter((d) => d !== item) : [...done, item]
    setDone(next)
    try { localStorage.setItem(STORE, JSON.stringify({ ...readDone(), [symbol]: next })) } catch { /* unavailable: ticks last until reload */ }
  }
  return (
    <div>
      <h3>Before you decide</h3>
      {items.map((t) => <label key={t} className="pg-todo"><input type="checkbox" checked={done.includes(t)} onChange={() => flip(t)} /><span>{t}</span></label>)}
    </div>
  )
}

function Verdict({ d }: { d: CompanyData }) {
  const c = d.check
  if (c?.score != null) {
    const parts: [string, number][] = [['Cheapness', c.value ?? 0], ['Profit growth', c.growth ?? 0], ['Price trend', c.trend ?? 0]]
    return (
      <div>
        <h2>Scores {num(c.score)} of 100</h2>
        <p className="dim">{ordinal(c.rank!)} of {c.of} companies that passed our safety checks</p>
        <div className="lt-parts pg-gap">{parts.map(([l, v]) => <div key={l}><span>{l}</span><span className="track"><i style={{ width: `${v}%` }} /></span><b>{num(v)}</b></div>)}</div>
        {!!c.owner_points && <p className="dim small pg-gap">{c.owner_points > 0 ? `Includes ${c.owner_points} points because FIIs and DIIs both bought.` : `Cut by ${-c.owner_points} points because the promoters’ stake fell sharply.`}</p>}
      </div>
    )
  }
  if (c?.failed?.length) {
    return (
      <div>
        <h2>Did not pass {c.failed.length === 1 ? 'one safety check' : `${c.failed.length} safety checks`}</h2>
        <ul className="pg-list">{c.failed.map((f) => <li key={f}>{FAILED[f] ?? f}</li>)}</ul>
        <p className="dim small">So it is not ranked. A check also fails when the figures it needs are missing.</p>
      </div>
    )
  }
  return <div><h2>Not scored</h2><p className="dim">{c ? 'It passed the checks, but there is not enough history to score it.' : 'We score NIFTY 500 companies that trade at least ₹5 crore on a typical day.'}</p></div>
}

function Peers({ d }: { d: CompanyData }) {
  if (!d.peers.length) return null
  const rows = [...d.peers, { symbol: d.symbol, name: d.name, market_cap: d.market_cap ?? 0, pe: d.pe, roe: d.roe, quarter_growth: d.results.quarter_growth, year_change: d.year_change }].sort((a, b) => b.market_cap - a.market_cap)
  return (
    <div>
      <h2>Next to others its size</h2>
      <p className="dim">The NIFTY 500 companies closest to it in market value, in {d.industry}</p>
      <table className="pg-gap">
        <thead><tr><th scope="col" className="left">Company</th><th scope="col">Value, ₹ cr</th><th scope="col">P/E</th><th scope="col" className="wide">Return on equity</th><th scope="col" className="wide">Profit growth</th><th scope="col">12-month price</th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.symbol} className={r.symbol === d.symbol ? 'on' : ''}>
            <th scope="row" className="left">{r.symbol === d.symbol ? <b className="pg-self">{r.name}</b> : <button type="button" onClick={() => openCompany(r.symbol)}>{r.name}</button>}</th>
            <td>{num(r.market_cap)}</td><td>{num(r.pe, 1)}</td><td className="wide">{r.roe == null ? 'n/a' : `${num(r.roe)}%`}</td><td className="wide">{signedPct(r.quarter_growth)}</td>
            <td className={(r.year_change ?? 0) < 0 ? 'down' : 'up'}>{signedPct(r.year_change)}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  )
}

function Page({ d }: { d: CompanyData }) {
  const setTab = useShell((s) => s.setTab)
  const { message } = AntApp.useApp()
  const { saved, toggle } = useSavedIdeas()
  const [all, setAll] = useState(true)
  const [numbers, setNumbers] = useState(false)
  const r = d.results
  const full = d.line.first ? [d.line.first, ...d.line.month.filter(([x]) => x > d.line.first![0])] : d.line.month
  const short = d.line.week.length > 1 && full[0][0] < d.line.week[0][0]
  const points = all || !short ? (full.length > 24 || d.line.week.length < 2 ? full : [full[0], ...d.line.week.filter(([x]) => x > full[0][0])]) : d.line.week
  const warnings = d.check?.warnings ?? []
  const lost = lossYears(r.years)
  const hasAccounts = r.years.length > 0
  const paid = d.dividends.reduce((a, b) => a + b.amount, 0)
  const todo = ['Read the latest quarterly results', ...warnings.map((w) => TODO[w.kind]).filter(Boolean), ...(lost ? [`See what went wrong in ${lost}`] : []), 'Decide the price at which you would sell']
  const facts = ([
    [d.pe == null ? null : num(d.pe, 1), 'Price to yearly profit (P/E)'],
    [r.quarter_growth == null ? null : signedPct(r.quarter_growth), 'Profit, latest quarter on a year before'],
    [r.sales_growth == null ? null : signedPct(r.sales_growth), 'Sales growth, 12 months'],
    [d.roe == null ? null : `${num(d.roe)}%`, 'Return on equity, 3-year'],
    [d.debt == null ? null : num(d.debt, 2), 'Debt to equity'],
    [d.shareholders == null ? null : num(d.shareholders), 'Shareholders'],
  ] as [string | null, ReactNode][]).filter(([v]) => v != null)
  const stale = d.last_traded !== d.as_of

  return (
    <div className="lt pg">
      <section className="lt-band field">
        <div className="lt-between">
          <button type="button" className="pg-back" onClick={() => setTab('longterm')}>← Long-term ideas</button>
          <Finder />
        </div>
        <div className="lt-top">
          <div><h1>{d.name}</h1><p>{[d.symbol, d.industry, d.market_cap && `Worth ₹${num(d.market_cap)} crore`].filter(Boolean).join(' · ')}</p></div>
          <div className="pg-price"><strong>{d.price == null ? 'n/a' : `₹${num(d.price, 2)}`}</strong><p>{stale ? `Last traded on ${longDate(d.last_traded)}` : d.year_change == null ? 'Listed less than a year ago' : <><b>{changeWord(d.year_change)}</b> over 12 months</>}</p></div>
        </div>
        {points.length > 1 && (
          <>
            <div className="lt-between">
              <h3>{priceStory(points)}</h3>
              {short && <div className="lt-chips">{([[true, `Since ${full[0][0].slice(0, 4)}`], [false, '5 years']] as const).map(([k, l]) => <button key={l} type="button" aria-pressed={all === k} onClick={() => setAll(k)}>{l}</button>)}</div>}
            </div>
            <PriceArea points={points} height={270} unit="₹" label={`Share price of ${d.name}: ${priceStory(points)}`} />
          </>
        )}
        <div className="lt-between">
          <p className="small">Prices to {longDate(d.last_traded)}. Older prices are lowered for dividends, splits and bonuses paid since. Equal steps up are equal percentage gains.</p>
          <div className="pg-actions">
            <button type="button" className="lt-btn alt" onClick={() => openTicker(d.symbol)}>Candle chart</button>
            <button type="button" className="lt-btn" aria-pressed={saved.has(d.symbol)} disabled={toggle.isPending} onClick={() => toggle.mutate(d.symbol, { onError: () => { message.error('Could not save. Please try again.') } })}>{saved.has(d.symbol) ? 'Saved ✓' : 'Save'}</button>
          </div>
        </div>
      </section>

      <section className="lt-band pg-body">
        <div className="pg-two">
          {hasAccounts ? <Results d={d} /> : <div><h2>No accounts loaded</h2><p className="dim">Profit, ownership and ratios are loaded for NIFTY 500 companies only. Prices and dividends are here for every company.</p></div>}
          <div className="pg-stack">
            {!!warnings.length && <div className="lt-warn"><h3>Check first</h3>{warnings.map((w) => <p key={w.kind}>{w.text}</p>)}</div>}
            {!!d.coming_up.length && <div><h3>Coming up</h3>{d.coming_up.map((c) => <div key={c.date + c.what} className="pg-row"><span>{c.what}</span><b>{dayMonth(c.date)}</b></div>)}</div>}
            <Todo key={d.symbol} symbol={d.symbol} items={todo} />
          </div>
        </div>

        <div className="pg-three">
          <Verdict d={d} />
          <div>
            <h2>{d.dividends.length ? `Paid ₹${num(paid, 2)} a share in 12 months` : 'No dividend in 12 months'}</h2>
            {!!d.dividends.length && <p className="dim">{d.dividends.length === 1 ? 'One dividend' : `${d.dividends.length} dividends`}, {num(d.dividend_yield, 1)}% of today’s price</p>}
            {d.dividends.slice(0, 6).map((v) => <div key={v.date + v.amount} className="pg-row"><span>{dayMonth(v.date)}</span><b>₹{num(v.amount, 2)}</b></div>)}
          </div>
          {d.owners && <div className="pg-owners"><Owners idea={d} /></div>}
        </div>

        {!!facts.length && <div className="pg-facts">{facts.map(([v, l]) => <div key={String(l)}><div className="pg-big">{v}</div><p className="dim">{l}</p></div>)}</div>}
        <Peers d={d} />
        {!!d.news.length && <div><h2>News</h2><div className="pg-news">{d.news.map((n) => <a key={n.link} href={n.link} target="_blank" rel="noreferrer"><span>{n.title}</span><span className="dim small">{n.source.split('_')[0]}, {dayMonth(n.date)}</span></a>)}</div></div>}
        {hasAccounts && (
          <div className="pg-stack">
            <button type="button" className="lt-btn alt pg-more" aria-expanded={numbers} onClick={() => setNumbers(!numbers)}>{numbers ? 'Hide all the numbers' : 'Show all the numbers'}</button>
            {numbers && <CompanyNumbers symbol={d.symbol} />}
          </div>
        )}
        <p className="dim small">A starting point for your own reading, not advice to buy.</p>
      </section>
    </div>
  )
}

export function CompanyTab() {
  const symbol = useEq((s) => s.symbol)
  const { data, isLoading, error } = useCompany(symbol)
  if (isLoading) return <GlassLoader pad={72} />
  if (data) return <Page key={data.symbol} d={data} />
  const unknown = String((error as Error | null)?.message ?? '').includes('404') || String((error as Error | null)?.message ?? '').includes('no prices')
  return (
    <div className="lt pg"><section className="lt-band">
      <h2>{unknown ? `No prices found for ${symbol}` : 'Could not load this company'}</h2>
      <p className="dim">{unknown ? 'Check the spelling, or search by name.' : 'Check that the server is running, then reload.'}</p>
      <Finder />
    </section></div>
  )
}
