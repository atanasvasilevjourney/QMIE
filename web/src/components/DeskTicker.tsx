import type { PaperSnapshot } from '../types'

export function DeskTicker({
  healthOk,
  source,
  universe,
  lastSync,
  paper,
  tabLabel,
}: {
  healthOk: boolean
  source?: string
  universe: number
  lastSync: number | null
  paper: PaperSnapshot | null
  tabLabel: string
}) {
  const syncLabel =
    lastSync != null
      ? new Date(lastSync).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' })
      : '—'

  return (
    <div className="desk-ticker" role="status" aria-live="polite">
      <MotionLive ok={healthOk} />
      <span className="desk-ticker-pill">
        <span className="desk-ticker-key">Module</span>
        <span className="desk-ticker-val">{tabLabel}</span>
      </span>
      <span className="desk-ticker-pill">
        <span className="desk-ticker-key">Feed</span>
        <span className="desk-ticker-val">{(source || '—').toUpperCase()}</span>
      </span>
      <span className="desk-ticker-pill">
        <span className="desk-ticker-key">Universe</span>
        <span className="desk-ticker-val tabular">{universe}</span>
      </span>
      <span className="desk-ticker-pill">
        <span className="desk-ticker-key">Sync</span>
        <span className="desk-ticker-val tabular">{syncLabel}</span>
      </span>
      {paper ? (
        <span className="desk-ticker-pill">
          <span className="desk-ticker-key">Paper</span>
          <span className="desk-ticker-val tabular">
            {paper.open} open · {paper.closed} closed
          </span>
        </span>
      ) : null}
      <span className="desk-ticker-tag">Signal-only</span>
    </div>
  )
}

function MotionLive({ ok }: { ok: boolean }) {
  return (
    <span className={`desk-ticker-live ${ok ? 'desk-ticker-live-ok' : 'desk-ticker-live-bad'}`}>
      <span className="desk-ticker-live-dot" aria-hidden />
      {ok ? 'LIVE' : 'DEGRADED'}
    </span>
  )
}