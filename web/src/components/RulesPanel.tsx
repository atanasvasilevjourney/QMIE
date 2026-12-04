import { useCallback, useEffect, useState } from 'react'
import { api } from '../api/client'
import type { RuleCatalogEntry, RuleFeedRow, RuleScreenerRow, RuleScreenerResponse } from '../types'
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
  const [feed, setFeed] = useState<RuleFeedRow[]>([])
  const [profileNote, setProfileNote] = useState<string | null>(null)

  useEffect(() => {
    api
      .rulesCatalog()
      .then((r) => setCatalog(r.rules))
      .catch(() => setCatalog([]))
  }, [])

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
    api.rulesProfile().then((p) => {
      setProfileNote(
        p.live_scan
          ? `Live bar-close scan · up to ${p.max_symbols_per_pass} symbols`
          : 'On-demand scan only (enable RULE_ENGINE_LIVE_SCAN on API)',
      )
    }).catch(() => setProfileNote(null))
    const loadFeed = () => {
      api.rulesFeed(30).then((f) => setFeed(f.rows)).catch(() => setFeed([]))
    }
    loadFeed()
    const id = window.setInterval(loadFeed, 30_000)
    return () => window.clearInterval(id)
  }, [])

  const rows = data?.rows ?? []

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <RuleTerminalChart row={selected} />
        <PanelShell title="Live signal feed" subtitle={profileNote || 'Persisted rule fires · tickdeck-style badges'}>
          {feed.length === 0 ? (
            <Empty>No live fires yet — wait for bar-close scan on Render API.</Empty>
          ) : (
            <ul className="space-y-2 text-sm font-mono max-h-[320px] overflow-y-auto">
              {feed.map((f) => (
                <li key={f.id ?? `${f.rule_id}-${f.symbol}-${f.fired_at}`} className="border-b border-border/50 pb-2">
                  <span className="text-cyan text-xs">{f.rule_status}</span>{' '}
                  <span className="text-ink">{f.symbol?.replace('USDT', '')}</span>{' '}
                  <span className="text-muted">{f.rule_id}</span>{' '}
                  <span className={f.side === 'BUY' ? 'text-lime' : 'text-magenta'}>{f.side}</span>
                </li>
              ))}
            </ul>
          )}
        </PanelShell>
      </div>
      <PanelShell
        title="Market scanner"
        subtitle="Pick strategy + TF · scans universe on closed bars · not orders"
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
          <Empty>No triggers on last closed bar — widen universe or wait for next close.</Empty>
        ) : (
          <RuleHitsTable
            rows={rows}
            onChart={onChart}
            onSelect={setSelected}
            selected={selected}
            dataSource={data?.data_source}
            scanned={data?.symbols_scanned}
          />
        )}
      </PanelShell>

      {catalog.length > 0 ? (
        <PanelShell title="Rule catalogue" subtitle="Tickdeck-style copy · edit YAML to tune params">
          <div className="grid gap-3 md:grid-cols-2">
            {catalog.map((c) => (
              <article key={c.rule_id} className="rounded-lg border border-border bg-surface/80 p-3 text-sm">
                <h3 className="font-semibold text-ink">{c.name}</h3>
                <p className="text-xs text-muted font-mono mt-1">{c.rule_id} · {c.timeframes.join(', ')}</p>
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
                    onClick={() => onChart(r.symbol, r.timeframe)}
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