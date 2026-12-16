import type {
  AgentBriefing,
  AllocationPlan,
  ChecklistCard,
  DeskGraph,
  Health,
  JournalFill,
  JournalStats,
  RadarSnapshot,
  SignalRow,
  AnalysisCard,
  TradingGuide,
  PaperSnapshot,
  ChartBook,
  ChartPrice,
  ScreenBook,
  FlowScreener,
  DerivativesFlowSnapshot,
  FlowOrderflowPayload,
  LevierGainerRow,
  LevierLeaderboardResponse,
} from '../types'
import { clipApiErrorBody, pickPreferredApiError } from './apiBody'
import { RENDER_API, resolveApiBases } from './bases'

const BASES = resolveApiBases(import.meta.env.VITE_QMIE_API)

function describeNetworkError(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err)
  if (raw.includes('Vercel SPA') || raw.includes('NOT_FOUND')) {
    return `desk API missed FastAPI (Vercel has no scanner). Use ${RENDER_API} — cold start can take ~30s`
  }
  if (raw === 'Failed to fetch' || raw.includes('NetworkError') || raw.includes('Failed to fetch')) {
    const env = (import.meta.env.VITE_QMIE_API || '').trim()
    if (env) {
      return `desk API unreachable — VITE_QMIE_API=${env} (scanner is not Vercel; host FastAPI with Docker)`
    }
    return 'desk API unreachable — open http://127.0.0.1:5173 (Vite /qmie → :8080) or :8080 directly'
  }
  return raw
}

async function parseScannerJson<T>(res: Response, path: string): Promise<T> {
  const ct = res.headers.get('content-type') || ''
  if (!res.ok || !ct.includes('application/json')) {
    const text = await res.text().catch(() => '')
    throw new Error(
      `${res.status} ${path}: ${clipApiErrorBody(text) || res.statusText || ct || 'non-JSON'}`,
    )
  }
  return res.json() as Promise<T>
}

async function getJson<T>(path: string): Promise<T> {
  const failures: Error[] = []
  for (const base of BASES) {
    try {
      const res = await fetch(`${base}${path}`)
      return await parseScannerJson<T>(res, path)
    } catch (e) {
      failures.push(e instanceof Error ? e : new Error(String(e)))
    }
  }
  throw new Error(describeNetworkError(pickPreferredApiError(failures)))
}

async function sendJson<T>(
  path: string,
  method: 'POST' | 'PATCH',
  body?: unknown,
): Promise<T> {
  const failures: Error[] = []
  for (const base of BASES) {
    try {
      const res = await fetch(`${base}${path}`, {
        method,
        headers: body ? { 'content-type': 'application/json' } : undefined,
        body: body ? JSON.stringify(body) : undefined,
      })
      return await parseScannerJson<T>(res, path)
    } catch (e) {
      failures.push(e instanceof Error ? e : new Error(String(e)))
    }
  }
  throw new Error(describeNetworkError(pickPreferredApiError(failures)))
}

export const api = {
  health: () => getJson<Health>('/health'),
  platformHub: () => getJson<import('../types').PlatformHub>('/platform/hub'),
  radar: () => getJson<RadarSnapshot>('/radar'),
  radarOnce: (notify = false) =>
    sendJson<{ ok: boolean; queued?: boolean; already_running?: boolean }>(
      `/radar/once?notify=${notify}`,
      'POST',
    ),
  signals: (limit = 40) => getJson<SignalRow[]>(`/signals?limit=${limit}`),
  allocation: () => getJson<AllocationPlan>('/allocation'),
  universe: () => getJson<{ count: number; symbols: string[]; timeframes: string[] }>('/universe'),
  journal: (limit = 30) => getJson<JournalFill[]>(`/journal?limit=${limit}`),
  tradeLog: (limit = 120) => getJson<import('../types').TradeLogReport>(`/journal/log?limit=${limit}`),
  walkTradeLog: (limit = 120) =>
    sendJson<import('../types').TradeLogReport>(`/journal/log/walk?limit=${limit}`, 'POST'),
  journalStats: () => getJson<JournalStats>('/journal/stats?grades=A%2B,A'),
  createFill: (payload: {
    signal_id: number
    fill_price: number
    size: number
    exit_price?: number
    notes?: string
  }) => sendJson<JournalFill>('/journal', 'POST', payload),
  closeFill: (id: number, exit_price: number, notes?: string) =>
    sendJson<JournalFill>(`/journal/${id}`, 'PATCH', { exit_price, notes }),
  briefing: () => getJson<AgentBriefing>('/agents/briefing'),
  desk: () => getJson<DeskGraph>('/agents/desk'),
  checklist: (signalId: number) => getJson<ChecklistCard>(`/agents/checklist/${signalId}`),
  analysis: (signalId: number) => getJson<AnalysisCard>(`/agents/analysis/${signalId}`),
  guide: () => getJson<TradingGuide>('/guide'),
  paper: () => getJson<PaperSnapshot>('/paper'),
  paperSync: () =>
    sendJson<{ opened?: number; closed?: number; checked?: number; places_orders?: boolean }>(
      '/paper/sync',
      'POST',
    ),
  chartsBook: (limit = 500) => getJson<ChartBook>(`/charts/book?limit=${limit}`),
  chartsPrice: (symbol: string, timeframe = '1h', limit = 180) =>
    getJson<ChartPrice>(
      `/charts/price?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}&limit=${limit}`,
    ),
  screens: (view = 'all') => getJson<ScreenBook>(`/screens?view=${encodeURIComponent(view)}`),
  flowScreener: (timeframe = '4h', limit = 18, view = 'combo') =>
    getJson<FlowScreener>(
      `/flow/screener?timeframe=${encodeURIComponent(timeframe)}&limit=${limit}&view=${encodeURIComponent(view)}`,
    ),
  derivativesFlow: (symbol = 'BTC', refresh = false) =>
    getJson<DerivativesFlowSnapshot>(
      `/api/flow?symbol=${encodeURIComponent(symbol)}&refresh=${refresh ? 'true' : 'false'}`,
    ),
  flowOrderflow: (symbol: string, timeframe = '4h', limit = 48) =>
    getJson<FlowOrderflowPayload>(
      `/flow/orderflow/${encodeURIComponent(symbol)}?timeframe=${encodeURIComponent(timeframe)}&limit=${limit}`,
    ),
  levierLeaderboard: () => getJson<LevierLeaderboardResponse>('/levier/leaderboard'),
  levierGainers: (limit = 50) =>
    getJson<{ count: number; rows: LevierGainerRow[] }>(`/levier/gainers?limit=${limit}`),
  levierOnce: (notify = false) =>
    sendJson<{ ok: boolean; leaders?: number }>(`/levier/once?notify=${notify}`, 'POST'),
  rulesCatalog: () =>
    getJson<{ rules: import('../types').RuleCatalogEntry[]; tema_independent: boolean }>('/rules/catalog'),
  rulesScreener: (timeframe = '4h', ruleId?: string, limit = 48) => {
    const q = new URLSearchParams({ timeframe, limit: String(limit) })
    if (ruleId) q.set('rule_id', ruleId)
    return getJson<import('../types').RuleScreenerResponse>(`/rules/screener?${q}`)
  },
  rulesFeed: (limit = 40) =>
    getJson<import('../types').RuleFeedResponse>(`/rules/feed?limit=${limit}`),
  rulesStats: () =>
    getJson<{ rules: import('../types').RuleForwardStat[] }>('/rules/stats'),
  rulesProfile: () => getJson<import('../types').RuleScanProfile>('/rules/profile'),
  rulesProfilePatch: (body: Partial<import('../types').RuleScanProfile>) =>
    sendJson<import('../types').RuleScanProfile>('/rules/profile', 'PATCH', body),
  chartsRule: (
    symbol: string,
    timeframe: string,
    limit: number,
    entry?: number,
    stop?: number,
    takeProfit?: number,
  ) => {
    const q = new URLSearchParams({
      symbol,
      timeframe,
      limit: String(limit),
    })
    if (entry != null) q.set('entry', String(entry))
    if (stop != null) q.set('stop', String(stop))
    if (takeProfit != null) q.set('take_profit', String(takeProfit))
    return getJson<import('../types').RuleChartPayload>(`/charts/rule?${q}`)
  },
}
