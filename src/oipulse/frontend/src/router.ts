/**
 * Lightweight typed hash router — keeps `#tab=…&sym=…` in the URL so refresh
 * and deep-links survive, matching the legacy app's hash-state behaviour.
 *
 * Deviation from the planned TanStack Router: this app is a single page of
 * tabs, so a full router (loaders, nested routes) is overkill. A hash sync
 * gives exact legacy compatibility with zero added dependency and no
 * version-churn risk. Routing is isolated here, so swapping to TanStack Router
 * later is a one-file change if richer routing is ever needed.
 */

import { useEffect } from 'react'
import { useShell } from './store'
import { useEq } from './lib/eq'
import { SYMBOLS } from './api/types'
import { NAV_GROUPS } from './nav'

export const TAB_ORDER = NAV_GROUPS.flatMap((g) => [...g.tabs]) as readonly string[]

export type TabKey = string

interface HashState {
  tab?: string
  sym?: string
  co?: string
}

export function readHash(): HashState {
  const h = window.location.hash.replace(/^#/, '')
  const out: HashState = {}
  for (const part of h.split('&')) {
    const [k, v] = part.split('=')
    if (k && v) out[k as keyof HashState] = decodeURIComponent(v)
  }
  return out
}

const COMPANY_TABS = ['fcompany', 'ticker']

function writeHash(tab: string, sym: string, co: string) {
  const next = `#tab=${tab}&sym=${sym}${COMPANY_TABS.includes(tab) ? `&co=${encodeURIComponent(co)}` : ''}`
  if (window.location.hash !== next) {
    history.replaceState(null, '', next)
  }
}

/** Two-way sync between the store (symbol/tab) and the URL hash. Mount once. */
export function useHashSync() {
  const tab = useShell((s) => s.tab)
  const symbol = useShell((s) => s.symbol)
  const company = useEq((s) => s.symbol)
  const setTab = useShell((s) => s.setTab)
  const setSymbol = useShell((s) => s.setSymbol)

  // hash → store (initial load + back/forward). Compare against current state
  // first — setSymbol resets snapshot + sparkline histories, so calling it with
  // an unchanged symbol (e.g. back-button tab change) must be a no-op.
  useEffect(() => {
    const apply = () => {
      const h = readHash()
      const cur = useShell.getState()
      if (h.tab && h.tab !== cur.tab && (TAB_ORDER as readonly string[]).includes(h.tab)) setTab(h.tab)
      if (h.co && h.co.toUpperCase() !== useEq.getState().symbol) useEq.getState().set(h.co)
      const sym = h.sym?.toUpperCase()
      if (sym && sym !== cur.symbol && (SYMBOLS as string[]).includes(sym)) setSymbol(sym)
    }
    apply()
    window.addEventListener('hashchange', apply)
    return () => window.removeEventListener('hashchange', apply)
  }, [setTab, setSymbol])

  // store → hash
  useEffect(() => {
    writeHash(tab, symbol, company)
  }, [tab, symbol, company])
}
