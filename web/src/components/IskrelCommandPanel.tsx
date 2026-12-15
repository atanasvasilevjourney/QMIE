import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { DeskTab, PlatformHub } from '../types'
import { ModuleCard } from './layout/ModuleCard'
import { formatPrice } from '../lib/formatPrice'
import { Empty, PanelShell } from './RadarPanel'

export function IskrelCommandPanel({
  onNavigate,
  universe,
  healthOk,
}: {
  onNavigate: (tab: DeskTab) => void
  universe: number
  healthOk: boolean
}) {
  const [hub, setHub] = useState<PlatformHub | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(true)

  useEffect(() => {
    let cancelled = false
    const load = () => {
      api
        .platformHub()
        .then((h) => {
          if (!cancelled) {
            setHub(h)
            setErr(null)
          }
        })
        .catch((e) => {
          if (!cancelled) setErr(e instanceof Error ? e.message : String(e))
        })
        .finally(() => {
          if (!cancelled) setBusy(false)
        })
    }
    load()
    const id = window.setInterval(load, 25_000)
    return () => {
      cancelled = true
      window.clearInterval(id)
    }
  }, [])

  const radar = hub?.radar

  return (
    <div className="command-stack">
      <PanelShell
        title="Iskrel Command"
        subtitle="Next-gen desk · parallel signal lanes · forward-test ledger · never orders"
      >
        <div className="mb-6 flex flex-wrap gap-3">
          <StatusPill ok={healthOk} label={healthOk ? 'API online' : 'Degraded'} />
          {hub?.data_source && <StatusPill ok label={`Data ${hub.data_source.toUpperCase()}`} />}
          <StatusPill ok={hub?.paper_enabled ?? false} label={hub?.paper_enabled ? 'Paper on' : 'Paper off'} />
          <StatusPill ok label={`Universe ${universe}`} />
          {radar && (
            <span className="text-sm text-muted">
              Radar{' '}
              <span className="text-lime">{radar.green}G</span> ·{' '}
              <span className="text-muted">{radar.grey}Y</span> ·{' '}
              <span className="text-magenta">{radar.red}R</span>
            </span>
          )}
        </div>

        {err && <p className="mb-4 text-sm text-magenta">{err}</p>}
        {busy && !hub && <p className="text-sm text-muted">Loading mission data…</p>}

        {hub && (
          <>
            <div className="command-lane-grid">
              {hub.lanes.map((lane) => (
                <button
                  key={lane.id}
                  type="button"
                  className={`command-lane-card ${lane.enabled ? '' : 'command-lane-off'}`}
                  onClick={() => onNavigate(lane.desk_tab as DeskTab)}
                >
                  <h3 className="font-display text-lg font-semibold tracking-tight text-ink">{lane.title}</h3>
                  <p className="mt-1 text-sm text-muted">{lane.subtitle}</p>
                  <div className="mt-3 font-mono text-2xl tabular text-cyan">
                    {lane.count}
                    <span className="text-sm font-normal text-muted"> live rows</span>
                  </div>
                  {!lane.enabled && <span className="meta-chip mt-2">Enable on Render host</span>}
                  {lane.id === 'terminal' && lane.rules_live != null && (
                    <span className="meta-chip meta-chip-lime mt-2">{lane.rules_live} rules armed</span>
                  )}
                </button>
              ))}
            </div>

            <div className="mt-8 grid gap-6 lg:grid-cols-2">
              <ModuleCard title="Rule terminal feed" subtitle="SSE + graduation · open Terminal for chart">
                <FeedList
                  empty="No rule fires yet — enable RULE_ENGINE_LIVE_SCAN on host"
                  rows={hub.rule_feed_preview.map((r) => {
                    const tf = String(r.timeframe ?? '')
                    const side = String(r.side ?? '')
                    const px = r.signal_price as number | null | undefined
                    return {
                      key: `${String(r.rule_id)}-${String(r.symbol)}-${String(r.fired_at)}`,
                      primary: `${String(r.symbol)} · ${String(r.rule_id)}`,
                      secondary: `${tf.toUpperCase()} ${side} @ ${formatPrice(px)}`,
                      badge: String(r.rule_status || r.room_state || ''),
                    }
                  })}
                  onOpen={() => onNavigate('rules')}
                />
              </ModuleCard>
              <ModuleCard title="Latest alerts" subtitle="TEMA · daily · channel · rules in one store">
                <FeedList
                  empty="No signals stored yet"
                  rows={hub.signal_preview.map((s) => ({
                    key: String(s.id ?? s.symbol),
                    primary: `${s.symbol} · ${(s.strategy || '').replace('QMIE-', '')}`,
                    secondary: `${(s.timeframe || '').toUpperCase()} ${s.side || ''} ${s.grade || ''}`.trim(),
                    badge: s.grade || undefined,
                  }))}
                  onOpen={() => onNavigate('ops')}
                />
              </ModuleCard>
            </div>
          </>
        )}
      </PanelShell>
    </div>
  )
}

function StatusPill({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span
      className={`meta-chip ${ok ? 'meta-chip-lime' : 'meta-chip-magenta'}`}
    >
      {label}
    </span>
  )
}

function FeedList({
  rows,
  empty,
  onOpen,
}: {
  rows: { key: string; primary: string; secondary: string; badge?: string | null }[]
  empty: string
  onOpen: () => void
}) {
  return (
    <div>
      <ul className="space-y-2">
        {rows.map((r) => (
          <li key={r.key} className="rounded-xl border border-line bg-surface px-3 py-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-mono text-sm text-ink">{r.primary}</span>
              {r.badge && <span className="meta-chip">{r.badge}</span>}
            </div>
            <p className="text-sm text-muted">{r.secondary}</p>
          </li>
        ))}
        {!rows.length && <Empty>{empty}</Empty>}
      </ul>
      <button type="button" className="btn btn-sm mt-4" onClick={onOpen}>
        Open module
      </button>
    </div>
  )
}