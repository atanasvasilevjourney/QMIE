import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api/client'
import { resolveApiBases } from '../api/bases'
import type {
  RuleCatalogEntry,
  RuleFeedRow,
  RuleForwardStat,
  RuleScanProfile,
  RuleScreenerRow,
  RuleScreenerResponse,
} from '../types'
import { RuleTerminalChart } from './RuleTerminalChart'
import { Empty, PanelShell } from './RadarPanel'

type Props = {
  onChart?: (symbol: string, timeframe?: string) => void
}

export function RulesPanel({ onChart }: Props) {
  const [tf, setTf] = useState('4h')
  const [ruleFilter, setRuleFilter] = useState('')
  const [catalog, setCatalog] = useState<RuleCatalogEntry[]>([])
  const [data, setData] = useState<RuleScreenerResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [selected, setSelected] = useState<RuleScreenerRow | null>(null)
  const [feedPick, setFeedPick] = useState<RuleFeedRow | null>(null)
  const [feed, setFeed] = useState<RuleFeedRow[]>([])
  const [profile, setProfile] = useState<RuleScanProfile | null>(null)
  const [profileDraft, setProfileDraft] = useState<string[]>([])
  const [profileSaving, setProfileSaving] = useState(false)
  const [profileMsg, setProfileMsg] = useState<string | null>(null)
  const [stats, setStats] = useState<RuleForwardStat[]>([])

  useEffect(() => {
    api
      .rulesCatalog()
      .then((r) => setCatalog(r.rules))
      .catch(() => setCatalog([]))
  }, [])

  const loadProfile = useCallback(() => {
    api
      .rulesProfile()
      .then((p) => {
        setProfile(p)
        setProfileDraft(p.rules_enabled ?? [])
      })
      .catch(() => setProfile(null))
  }, [])

  useEffect(() => {
    loadProfile()
  }, [loadProfile])

  const refresh = useCallback(async () => {
    setLoading(true)
    setErr(null)
    try {
      const res = await api.rulesScreener(tf, ruleFilter || undefined, 48)
      setData(res)
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Failed to load rules screener')
      setData(null)
    } finally {
      setLoading(false)
    }
  }, [tf, ruleFilter])

  useEffect(() => {
    void refresh()
  }, [refresh])

  useEffect(() => {
    const loadFeed = () => {
      api
        .rulesFeed(40)
        .then((f) => setFeed(f.rows))
        .catch(() => setFeed([]))
    }
    const loadStats = () => {
      api.rulesStats().then((s) => setStats(s.rules)).catch(() => setStats([]))
    }
    loadFeed()
    loadStats()
    const id = window.setInterval(() => {
      loadFeed()
      loadStats()
    }, 30_000)
    let es: EventSource | null = null
    try {
      const base = (resolveApiBases(import.meta.env.VITE_QMIE_API)[0] || '').replace(/\/$/, '')
      es = new EventSource(`${base}/rules/stream`)
      es.onmessage = () => {
        loadFeed()
        loadStats()
      }
    } catch {
      es = null
    }
    return () => {
      window.clearInterval(id)
      es?.close()
    }
  }, [])

  const chartRow = useMemo((): RuleScreenerRow | null => {
    if (selected) return selected
    if (!feedPick) return null
    return {
      rule_id: feedPick.rule_id,
      symbol: feedPick.symbol,
      timeframe: feedPick.timeframe || tf,
      side: feedPick.side === 'SELL' ? 'SELL' : 'BUY',
      stage: feedPick.stage || 'triggered',
      bar_close_ts: 0,
      signal_price: feedPick.signal_price ?? 0,
      stop_loss: feedPick.stop_loss,
      take_profit: feedPick.take_profit,
    }
  }, [selected, feedPick, tf])

  const catalogById = useMemo(
    () => Object.fromEntries(catalog.map((c) => [c.rule_id, c])),
    [catalog],
  )

  const toggleRuleEnabled = (ruleId: string) => {
    setProfileDraft((prev) =>
      prev.includes(ruleId) ? prev.filter((x) => x !== ruleId) : [...prev, ruleId],
    )
  }

  const saveProfile = async () => {
    if (profileDraft.length === 0) {
      setProfileMsg('Enable at least one rule')
      return
    }
    setProfileSaving(true)
    setProfileMsg(null)
    try {
      const p = await api.rulesProfilePatch({ rules_enabled: profileDraft })
      setProfile(p)
      setProfileDraft(p.rules_enabled)
      setProfileMsg('Profile saved')
      void refresh()
    } catch (e) {
      setProfileMsg(e instanceof Error ? e.message : 'Save failed')
    } finally {
      setProfileSaving(false)
    }
  }

  const rows = data?.rows ?? []
  const profileNote = profile?.live_scan
    ? `Live bar-close scan · ${profile.rules_enabled.length} rules · up to ${profile.max_symbols_per_pass} symbols`
    : 'On-demand scan (RULE_ENGINE_LIVE_SCAN off)'

  return (
    <div className="space-y-4">
      {stats.length > 0 ? (
        <PanelShell title="Forward record" subtitle="Resolved SL/TP matches · not a historical backtest">
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {stats.map((s) => (
              <article key={s.rule_id} className="rounded-lg border border-border p-3 font-mono text-sm">
                <p className="text-ink">{s.rule_id}</p>
                <p className="mt-1 text-xs text-cyan">{s.rule_status}</p>
                <p className="mt-2 tabular text-muted">
                  W {s.wins} · L {s.losses} · open {s.open}
                  {s.win_rate != null ? ` · WR ${(s.win_rate * 100).toFixed(0)}%` : ''}
                </p>
              </article>
            ))}
          </div>
        </PanelShell>
      ) : null}

      {catalog.length > 0 && profile ? (
        <PanelShell title="Scan profile" subtitle="Enabled strategies persist on API · never orders">
          <div className="flex flex-wrap gap-2">
            {catalog.map((c) => {
              const on = profileDraft.includes(c.rule_id)
              return (
                <button
                  key={c.rule_id}
                  type="button"
                  className={`rounded-full border px-3 py-1 text-xs font-mono ${
                    on ? 'border-cyan bg-cyan/15 text-cyan' : 'border-border text-muted'
                  }`}
                  onClick={() => toggleRuleEnabled(c.rule_id)}
                >
                  {c.name}
                </button>
              )
            })}
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
            <button
              type="button"
              className="rounded bg-cyan/20 px-3 py-1 text-cyan hover:bg-cyan/30 disabled:opacity-50"
              disabled={profileSaving}
              onClick={() => void saveProfile()}
            >
              {profileSaving ? 'Saving…' : 'Save profile'}
            </button>
            {profileMsg ? <span className="text-muted">{profileMsg}</span> : null}
            {profile.persisted_override ? (
              <span className="text-xs text-lime">SQLite override active</span>
            ) : null}
          </div>
        </PanelShell>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-2">
        <RuleTerminalChart row={chartRow} />
        <PanelShell title="Live rooms" subtitle={profileNote}>
          {feed.length === 0 ? (
            <Empty>No fires yet — wait for bar-close scan on API.</Empty>
          ) : (
            <div className="grid gap-2 sm:grid-cols-2 max-h-[360px] overflow-y-auto pr-1">
              {feed.map((f) => (
                <FeedCard
                  key={f.id ?? `${f.rule_id}-${f.symbol}-${f.fired_at}`}
                  row={f}
                  catalog={catalogById[f.rule_id]}
                  active={feedPick?.id === f.id}
                  onPick={() => {
                    setFeedPick(f)
                    setSelected(null)
                  }}
                />
              ))}
            </div>
          )}
        </PanelShell>
      </div>

      {feedPick && catalogById[feedPick.rule_id] ? (
        <DetailRail feed={feedPick} catalog={catalogById[feedPick.rule_id]} />
      ) : null}

      <PanelShell
        title="Market scanner"
        subtitle="Last closed bar triggers only · manual entry"
        action={
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <select
              className="rounded border border-border bg-surface px-2 py-1"
              value={tf}
              onChange={(e) => setTf(e.target.value)}
            >
              <option value="4h">4h</option>
              <option value="1h">1h</option>
              <option value="5m">5m</option>
            </select>
            <select
              className="rounded border border-border bg-surface px-2 py-1"
              value={ruleFilter}
              onChange={(e) => setRuleFilter(e.target.value)}
            >
              <option value="">All rules</option>
              {catalog.map((c) => (
                <option key={c.rule_id} value={c.rule_id}>
                  {c.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="rounded bg-cyan/20 px-3 py-1 text-cyan hover:bg-cyan/30"
              onClick={() => void refresh()}
              disabled={loading}
            >
              {loading ? 'Scanning…' : 'Refresh'}
            </button>
          </div>
        }
      >
        {err ? (
          <Empty>{err}</Empty>
        ) : rows.length === 0 && !loading ? (
          <Empty>No triggers on last bar — widen universe or wait for next close.</Empty>
        ) : (
          <RuleHitsTable
            rows={rows}
            onChart={onChart}
            onSelect={(r) => {
              setSelected(r)
              setFeedPick(null)
            }}
            selected={selected}
            dataSource={data?.data_source}
            scanned={data?.symbols_scanned}
          />
        )}
      </PanelShell>

      {catalog.length > 0 ? (
        <PanelShell title="Rule catalogue" subtitle="Four questions per rule · params in YAML">
          <div className="grid gap-3 md:grid-cols-2">
            {catalog.map((c) => (
              <article key={c.rule_id} className="rounded-lg border border-border bg-surface/80 p-3 text-sm">
                <h3 className="font-semibold text-ink">{c.name}</h3>
                <p className="text-xs text-muted font-mono mt-1">
                  {c.rule_id} · {c.timeframes.join(', ')}
                </p>
                <dl className="mt-2 space-y-1 text-muted">
                  <div>
                    <dt className="text-ink inline">What: </dt>
                    <dd className="inline">{c.what}</dd>
                  </div>
                  <div>
                    <dt className="text-ink inline">When: </dt>
                    <dd className="inline">{c.when}</dd>
                  </div>
                </dl>
              </article>
            ))}
          </div>
        </PanelShell>
      ) : null}
    </div>
  )
}

function FeedCard({
  row,
  catalog,
  active,
  onPick,
}: {
  row: RuleFeedRow
  catalog?: RuleCatalogEntry
  active: boolean
  onPick: () => void
}) {
  const lane = row.room_state || 'LIVE'
  const laneTone =
    lane === 'CLOSED_WIN'
      ? 'border-lime/50 bg-lime/5'
      : lane === 'CLOSED_LOSS'
        ? 'border-magenta/50 bg-magenta/5'
        : lane === 'WAIT'
          ? 'border-amber/40 bg-amber/5'
          : 'border-cyan/40 bg-cyan/5'
  return (
    <button
      type="button"
      onClick={onPick}
      className={`rounded-lg border p-3 text-left transition ${laneTone} ${
        active ? 'ring-2 ring-cyan/60' : 'hover:border-cyan/60'
      }`}
    >
      <div className="flex items-center justify-between gap-2 text-xs font-mono">
        <span className="text-muted">{lane}</span>
        <span className="text-cyan">{row.rule_status}</span>
      </div>
      <p className="mt-1 font-display text-lg font-bold text-ink">
        {row.symbol?.replace('USDT', '')}
        <span className={`ml-2 text-sm font-mono ${row.side === 'BUY' ? 'text-lime' : 'text-magenta'}`}>
          {row.side}
        </span>
      </p>
      <p className="text-xs text-muted font-mono mt-1">
        {catalog?.name ?? row.rule_id} · {row.timeframe}
      </p>
      {row.outcome_status && row.outcome_status !== 'OPEN' ? (
        <p className="mt-2 text-xs font-mono text-muted">
          {row.outcome_status} · {row.exit_reason ?? '—'}
        </p>
      ) : (
        <p className="mt-2 text-xs font-mono tabular text-ink">
          @ {row.signal_price?.toFixed(4)} · SL {row.stop_loss?.toFixed(4) ?? '—'}
        </p>
      )}
    </button>
  )
}

function DetailRail({ feed, catalog }: { feed: RuleFeedRow; catalog: RuleCatalogEntry }) {
  return (
    <section className="rounded-xl border border-line bg-panel p-4" aria-label="Signal detail">
      <h3 className="font-display text-lg font-bold text-ink">
        {feed.symbol} · {catalog.name}
      </h3>
      <dl className="mt-3 grid gap-2 sm:grid-cols-2 text-sm">
        <div>
          <dt className="text-muted">What</dt>
          <dd className="text-ink">{catalog.what}</dd>
        </div>
        <div>
          <dt className="text-muted">Why</dt>
          <dd className="text-ink">{catalog.why}</dd>
        </div>
        <div>
          <dt className="text-muted">When</dt>
          <dd className="text-ink">{catalog.when}</dd>
        </div>
        <div>
          <dt className="text-muted">Exit</dt>
          <dd className="text-ink">{catalog.exit}</dd>
        </div>
      </dl>
      <p className="mt-3 font-mono text-sm tabular text-muted">
        Entry {feed.signal_price?.toFixed(4)} · SL {feed.stop_loss?.toFixed(4) ?? '—'} · TP{' '}
        {feed.take_profit?.toFixed(4) ?? '—'}
      </p>
    </section>
  )
}

function RuleHitsTable({
  rows,
  onChart,
  onSelect,
  selected,
  dataSource,
  scanned,
}: {
  rows: RuleScreenerResponse['rows']
  onChart?: (symbol: string, timeframe?: string) => void
  onSelect?: (row: RuleScreenerRow) => void
  selected?: RuleScreenerRow | null
  dataSource?: string
  scanned?: number
}) {
  return (
    <div className="overflow-x-auto">
      <p className="text-xs text-muted mb-2">
        {dataSource ? `Data: ${dataSource}` : ''}
        {scanned != null ? ` · ${scanned} symbols scanned` : ''}
      </p>
      <table className="w-full text-left text-sm">
        <thead className="text-muted border-b border-border">
          <tr>
            <th className="py-2 pr-2">Rule</th>
            <th className="py-2 pr-2">Symbol</th>
            <th className="py-2 pr-2">Stage</th>
            <th className="py-2 pr-2">Side</th>
            <th className="py-2 pr-2">Price</th>
            <th className="py-2 pr-2">Stop</th>
            <th className="py-2 pr-2">TP</th>
            <th className="py-2 pr-2">ADX</th>
            <th className="py-2">Chart</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={`${r.rule_id}-${r.symbol}-${r.bar_close_ts}`}
              className={`border-b border-border/60 font-mono tabular-nums cursor-pointer ${
                selected?.symbol === r.symbol && selected?.bar_close_ts === r.bar_close_ts
                  ? 'bg-cyan/10'
                  : 'hover:bg-surface/60'
              }`}
              onClick={() => onSelect?.(r)}
            >
              <td className="py-2 pr-2 text-xs text-muted">{r.rule_id}</td>
              <td className="py-2 pr-2 text-ink">{r.symbol.replace('USDT', '')}</td>
              <td className="py-2 pr-2 text-xs uppercase text-amber">{r.stage}</td>
              <td className={`py-2 pr-2 ${r.side === 'BUY' ? 'text-lime' : 'text-magenta'}`}>{r.side}</td>
              <td className="py-2 pr-2">{r.signal_price?.toFixed(4)}</td>
              <td className="py-2 pr-2">{r.stop_loss?.toFixed(4) ?? '—'}</td>
              <td className="py-2 pr-2">{r.take_profit?.toFixed(4) ?? '—'}</td>
              <td className="py-2 pr-2">{String(r.features?.adx ?? '—')}</td>
              <td className="py-2">
                {onChart ? (
                  <button
                    type="button"
                    className="text-cyan text-xs hover:underline"
                    onClick={(e) => {
                      e.stopPropagation()
                      onChart(r.symbol, r.timeframe)
                    }}
                  >
                    Open
                  </button>
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}