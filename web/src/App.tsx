import { useMemo, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { useQmieDesk } from './hooks/useQmieDesk'
import { useTheme } from './hooks/useTheme'
import type { ChartAlertLevels, DeskTab, ScreenRow, SignalRow } from './types'
import { Scene3D } from './components/Scene3D'
import { TopBar } from './components/TopBar'
import { RadarPanel } from './components/RadarPanel'
import { SignalsPanel } from './components/SignalsPanel'
import { AllocationPanel } from './components/AllocationPanel'
import { JournalFlow } from './components/JournalFlow'
import { FlowsPanel } from './components/FlowsPanel'
import { FlowDeskPanel } from './components/FlowDeskPanel'
import { DerivativesFlowPanel } from './components/DerivativesFlowPanel'
import { ObserverTodayPanel } from './components/ObserverTodayPanel'
import { PersonaGateOverlay } from './components/PersonaGateScene'
import { defaultTabForPersona, labelForTab } from './deskNav'
import { DeskTicker } from './components/DeskTicker'
import { personaLabel, usePersona } from './hooks/usePersona'
import { AgentsPanel } from './components/AgentsPanel'
import { GuidePanel } from './components/GuidePanel'
import { ChartsPanel } from './components/ChartsPanel'
import { ScreensPanel } from './components/ScreensPanel'
import { LevierPanel } from './components/LevierPanel'
import { RulesPanel } from './components/RulesPanel'
import { IskrelCommandPanel } from './components/IskrelCommandPanel'
import { DeskShell, DeskSidebar } from './components/layout/DeskShell'
import { PageHeader } from './components/layout/ModuleCard'

export default function App() {
  const [tab, setTab] = useState<DeskTab>('orbit')
  const [personaGateOpen, setPersonaGateOpen] = useState(false)
  const { persona, setPersona } = usePersona()
  const [selected, setSelected] = useState<SignalRow | null>(null)
  const [chartFocus, setChartFocus] = useState<{
    symbol: string
    timeframe?: string
    alertLevels?: ChartAlertLevels | null
  } | null>(null)
  const [busy, setBusy] = useState(false)
  const [radarMsg, setRadarMsg] = useState<string | null>(null)
  const desk = useQmieDesk()
  const { theme, toggle: toggleTheme } = useTheme()

  const healthOk = desk.health?.status === 'ok' && !!desk.health?.db_ok
  const uptime = desk.health?.uptime_sec ?? 0
  const radarFailed = !!radarMsg && !radarMsg.startsWith('Radar pass') && !radarMsg.startsWith('Paper')

  const onRadar = async () => {
    setBusy(true)
    setRadarMsg(null)
    try {
      await desk.forceRadar()
      setRadarMsg('Radar pass queued — syncing snapshot')
    } catch (e) {
      setRadarMsg(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const onPaper = async () => {
    setBusy(true)
    setRadarMsg(null)
    try {
      const result = await desk.forcePaper()
      setRadarMsg(
        `Paper sync · opened ${result.opened ?? 0} · exits ${result.closed ?? 0} · never orders`,
      )
    } catch (e) {
      setRadarMsg(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const gradeMix = useMemo(() => {
    const g = { A_PLUS: 0, A: 0, B: 0, C: 0 }
    for (const s of desk.signals) {
      const key = s.grade === 'A+' ? 'A_PLUS' : (s.grade as keyof typeof g)
      if (key in g) g[key] += 1
    }
    return g
  }, [desk.signals])

  const goJournal = (s: SignalRow) => {
    setSelected(s)
    setTab('journal')
  }

  const goJournalFromScreen = (row: ScreenRow) => {
    const hit = row.signal_id != null ? desk.signals.find((s) => s.id === row.signal_id) : undefined
    if (hit) {
      goJournal(hit)
      return
    }
    if (row.signal_id == null) return
    goJournal({
      id: row.signal_id,
      symbol: row.symbol,
      side: row.side ?? undefined,
      grade: row.grade ?? undefined,
      score: row.score ?? undefined,
      signal_price: row.signal_price ?? undefined,
      stop_loss: row.stop_loss ?? undefined,
      take_profit: row.take_profit ?? undefined,
      timeframe: row.timeframe ?? undefined,
    })
  }

  const goChart = (
    symbol: string,
    timeframe?: string,
    alertLevels?: ChartAlertLevels | null,
  ) => {
    setChartFocus({ symbol, timeframe, alertLevels: alertLevels ?? null })
    setTab('charts')
  }

  const onPersonaPick = (p: NonNullable<typeof persona>) => {
    setPersona(p)
    setPersonaGateOpen(false)
    setTab(defaultTabForPersona(p))
  }

  return (
    <div className="relative min-h-screen overflow-x-hidden">
      <a href="#desk-main" className="skip-link">Skip to desk</a>
      <div className="pointer-events-none fixed inset-0 grid-floor opacity-30" />
      <div className="pointer-events-none fixed -left-24 top-10 h-64 w-64 rounded-full bg-cyan/10 blur-3xl theme-blob" />
      <div className="pointer-events-none fixed right-0 top-32 h-72 w-72 rounded-full bg-lime/10 blur-3xl theme-blob" />

      <PersonaGateOverlay
        open={personaGateOpen}
        onClose={() => setPersonaGateOpen(false)}
        onSelect={onPersonaPick}
      />

      <TopBar
        tab={tab}
        persona={persona}
        onTab={setTab}
        healthOk={healthOk}
        uptime={uptime}
        source={desk.health?.data_source}
        universe={desk.universeCount}
        onRefresh={() => void desk.refresh()}
        onRadar={() => void onRadar()}
        onPaper={() => void onPaper()}
        busy={busy || desk.loading}
        theme={theme}
        onTheme={toggleTheme}
        onSwitchCrew={() => setPersonaGateOpen(true)}
      />

      <DeskTicker
        healthOk={healthOk}
        source={desk.health?.data_source}
        universe={desk.universeCount}
        lastSync={desk.lastSync}
        paper={desk.paper}
        tabLabel={labelForTab(tab)}
      />

      <main id="desk-main" className="desk-main relative z-10 mx-auto px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
        <DeskShell sidebar={<DeskSidebar tab={tab} persona={persona} onTab={setTab} />}>
        {(desk.error || radarMsg) && (
          <div
            role="status"
            aria-live="polite"
            className={`mb-6 rounded-xl border px-4 py-3 text-sm ${
              desk.error || radarFailed
                ? 'border-magenta/40 bg-magenta/10 text-magenta'
                : 'border-cyan/40 bg-cyan/10 text-cyan'
            }`}
          >
            {desk.error ? `Sync: ${desk.error}` : null}
            {desk.error && radarMsg ? ' · ' : null}
            {radarMsg}
          </div>
        )}

        <AnimatePresence mode="wait">
          {tab === 'command' && (
            <motion.div
              key="command"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.22 }}
            >
              <PageHeader
                kicker="Next gen"
                title="Command"
                highlight="center"
                lede="One glass dashboard for Terminal, TEMA, vol channel, flow, and combo screens. Signal-only — forward test in Journal / paper."
              />
              <IskrelCommandPanel
                onNavigate={setTab}
                universe={desk.universeCount}
                healthOk={desk.health?.status === 'ok'}
              />
            </motion.div>
          )}

          {tab === 'orbit' && (
            <motion.div
              key="orbit"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.22 }}
            >
              <PageHeader
                kicker="Landing"
                title="Iskrel"
                highlight="Universe"
                lede="Glass core and crypto logos on the rails. Radar and strategy tables live on Ops. Signal-only — never orders."
                actions={
                  <div className="flex flex-wrap gap-2">
                    <button type="button" onClick={() => setPersonaGateOpen(true)} className="btn btn-accent">
                      Enter mission deck
                    </button>
                    {persona ? (
                      <button
                        type="button"
                        onClick={() => setTab(defaultTabForPersona(persona))}
                        className="btn"
                      >
                        {personaLabel(persona)} home
                      </button>
                    ) : null}
                  </div>
                }
              />
              <div className="h-[min(78vh,860px)] min-h-[520px]">
                <Scene3D
                  radar={desk.radar}
                  signalCount={desk.signals.length}
                  allowZoom
                  onEnterMission={() => setPersonaGateOpen(true)}
                />
              </div>
              <div className="mt-6 grid grid-cols-2 gap-4 md:grid-cols-4">
                <MiniStat label="A / A+" value={gradeMix.A + gradeMix.A_PLUS} tone="text-amber" />
                <MiniStat label="Signals" value={desk.signals.length} tone="text-cyan" />
                <MiniStat label="Universe" value={desk.universeCount} tone="text-lime" />
                <MiniStat
                  label="Synced"
                  value={desk.lastSync ? new Date(desk.lastSync).toLocaleTimeString() : '—'}
                  tone="text-muted"
                  mono={false}
                />
              </div>
            </motion.div>
          )}

          {tab === 'today' && (
            <motion.div
              key="today"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.22 }}
            >
              <PageHeader
                kicker="Space Observer"
                title="Today"
                highlight="digest"
                lede="One screen for lazy swing: breadth, paper book, top 4h A/A+, and briefing — then Screens when you want the full list."
              />
              <ObserverTodayPanel
                signals={desk.signals}
                radar={desk.radar}
                paper={desk.paper}
                briefing={desk.briefing}
                onOpenScreens={() => setTab('screens')}
                onOpenGuide={() => setTab('guide')}
              />
            </motion.div>
          )}

          {tab === 'ops' && (
            <motion.div
              key="ops"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.22 }}
              className="module-grid"
            >
              <PageHeader
                kicker="Operations"
                title="Radar +"
                highlight="strategy tables"
                lede="Trend Radar (1D spot). TEMA (4h leverage). LeveriScan (30m VWAP tape + #CryptoGainers). Never orders."
              />
              <LevierPanel snap={desk.levier} gainers={desk.levierGainers} />
              <div className="grid gap-8 xl:grid-cols-12">
                <div className="xl:col-span-8">
                  <RadarPanel radar={desk.radar} />
                </div>
                <aside className="module-grid xl:col-span-4">
                  {desk.paper && (
                    <div className="module-card">
                      <header className="module-card-header">
                        <h2 className="module-card-title">Paper book</h2>
                      </header>
                      <div className="module-card-body grid gap-4">
                        <div className="grid grid-cols-2 gap-3">
                          <MiniStat label="Open" value={desk.paper.open} tone="text-cyan" />
                          <MiniStat label="Closed" value={desk.paper.closed} tone="text-muted" />
                        </div>
                        <p className="text-sm text-muted">
                          PnL{' '}
                          <span className={`font-mono tabular ${desk.paper.closed_pnl >= 0 ? 'text-lime' : 'text-magenta'}`}>
                            {desk.paper.closed_pnl} USDT
                          </span>
                          · never orders
                        </p>
                      </div>
                    </div>
                  )}
                  <div className="module-card">
                    <header className="module-card-header">
                      <h2 className="module-card-title">Quick read</h2>
                    </header>
                    <div className="module-card-body space-y-3 text-sm text-muted">
                      <p>
                        <span className="font-semibold text-ink">Spot:</span> Radar expansions &amp; daily flip
                      </p>
                      <p>
                        <span className="font-semibold text-ink">Leverage:</span> TEMA A/A+ on 4h
                      </p>
                      <p>
                        <span className="font-semibold text-ink">Tape:</span> LeveriScan 30m · 48/day
                      </p>
                      <p>
                        <span className="font-semibold text-ink">Alerts:</span> Discord / Telegram on the API host
                      </p>
                    </div>
                  </div>
                </aside>
              </div>
              <SignalsPanel
                signals={desk.signals}
                selectedId={selected?.id}
                onSelect={goJournal}
                onChart={goChart}
              />
            </motion.div>
          )}

          {tab === 'screens' && (
            <motion.div
              key="screens"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.22 }}
            >
              <PageHeader
                kicker="Screens"
                title="Combo"
                highlight="review list"
                lede="Each row shows scanner entry, SL, and TP. Chart draws those levels; paper book forward-tests alerts. Not a new score."
              />
              <ScreensPanel
                lastSync={desk.lastSync}
                fills={desk.fills}
                onChart={goChart}
                onTrackManual={goJournalFromScreen}
              />
            </motion.div>
          )}

          {tab === 'charts' && (
            <motion.div
              key="charts"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.22 }}
            >
              <PageHeader
                kicker="Charts"
                title="Equity +"
                highlight="visualised trades"
                lede="SVG from closed fills and closed klines. Not TradingView. Not an order ticket."
              />
              <ChartsPanel
                focusSymbol={chartFocus?.symbol}
                focusTimeframe={chartFocus?.timeframe}
                fills={desk.fills}
                alertLevels={chartFocus?.alertLevels ?? null}
              />
            </motion.div>
          )}

          {tab === 'guide' && (
            <motion.div
              key="guide"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.22 }}
            >
              <GuidePanel guide={desk.guide} />
            </motion.div>
          )}

          {tab === 'agents' && (
            <motion.div
              key="agents"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.22 }}
            >
              <AgentsPanel briefing={desk.briefing} graph={desk.desk} loading={desk.loading} />
            </motion.div>
          )}

          {tab === 'book' && (
            <motion.div
              key="book"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.22 }}
            >
              <AllocationPanel plan={desk.allocation} />
            </motion.div>
          )}

          {tab === 'journal' && (
            <motion.div
              key="journal"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.22 }}
            >
              <JournalFlow
                selected={selected}
                fills={desk.fills}
                stats={desk.stats}
                onDone={() => void desk.refresh()}
                onViewChart={goChart}
              />
            </motion.div>
          )}

          {tab === 'rules' && (
            <motion.div
              key="rules"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.22 }}
            >
              <PageHeader
                kicker="Rule engine"
                title="Terminal"
                highlight="scanner"
                lede="Tickdeck-style catalogue + live feed + chart. Choose strategy and timeframe; API scans top-volume perps on bar close."
              />
              <RulesPanel onChart={goChart} />
            </motion.div>
          )}

          {tab === 'flow' && (
            <motion.div
              key="flow"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.22 }}
            >
              <FlowModulePage />
            </motion.div>
          )}

          {tab === 'flows' && (
            <motion.div
              key="flows"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.22 }}
            >
              <FlowsPanel />
            </motion.div>
          )}
        </AnimatePresence>
        </DeskShell>
      </main>

      <footer className="relative z-10 border-t border-line px-4 py-4 text-center text-sm text-muted">
        Iskrel Crypto · Orbit landing · Ops strategy tables · never places orders · QMIE engine
      </footer>
    </div>
  )
}

function FlowModulePage() {
  const [mode, setMode] = useState<'derivatives' | 'screener'>('derivatives')
  return (
    <>
      <PageHeader
        kicker="Spaceman module"
        title="Flow"
        highlight="desk"
        lede={
          mode === 'derivatives'
            ? 'Daily-style derivatives flow — multi-venue CVD, OI, funding, liquidations, and key levels. Cached server-side; never orders.'
            : 'Pure flow screeners — OI, CVD, volume profile, TPO, funding. Select a symbol for rule-based trade ideas. Manual review only.'
        }
      />
      <div className="mb-4 flex flex-wrap gap-1.5" role="tablist" aria-label="Flow views">
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'derivatives'}
          className={`nav-tab ${mode === 'derivatives' ? 'nav-tab-on' : ''}`}
          onClick={() => setMode('derivatives')}
        >
          Derivatives flow
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'screener'}
          className={`nav-tab ${mode === 'screener' ? 'nav-tab-on' : ''}`}
          onClick={() => setMode('screener')}
        >
          Screener
        </button>
      </div>
      {mode === 'derivatives' ? <DerivativesFlowPanel /> : <FlowDeskPanel />}
    </>
  )
}

function MiniStat({
  label,
  value,
  tone,
  mono = true,
}: {
  label: string
  value: string | number
  tone: string
  mono?: boolean
}) {
  return (
    <div className="stat-tile">
      <div className="text-sm font-semibold text-muted">{label}</div>
      <div className={`mt-1 ${mono ? 'font-mono text-xl tabular' : 'font-mono text-base tabular'} ${tone}`}>{value}</div>
    </div>
  )
}
