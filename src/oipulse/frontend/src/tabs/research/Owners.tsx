import { num, points, stakePath } from '@/lib/ideas'
import type { OwnerInfo } from '@/api/research'

const OWNER_ROWS = [
  ['promoter', 'Promoters', 'var(--primary)'],
  ['fii', 'FII', 'var(--rest)'],
  ['dii', 'DII', 'var(--dii)'],
  ['public', 'Public', 'var(--third)'],
] as const

/** Who holds the shares now, the last three years, and the change in points. */
export function Owners({ idea }: { idea: OwnerInfo }) {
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
      <p className="dim small">Changes are in percentage points.{(idea.owner_points ?? 0) > 0 && ` Score raised by ${idea.owner_points} because FIIs and DIIs both bought.`}{(idea.owner_points ?? 0) < 0 && ` Score cut by ${-idea.owner_points!} because the promoters' stake fell sharply.`}</p>
    </div>
  )
}
