export type RadarRow = {
  symbol: string
  color: 'GREEN' | 'GREY' | 'RED'
  days_in_state: number
  state_censored?: boolean
  flipped_at?: string | null
  pct_since_flip?: number | null
  price: number
  bar_time?: string | null
  adx: number
  plus_di: number
  minus_di: number
  coil_width_pct?: number | null
  coil_high?: number | null
  coil_low?: number | null
  breakout?: 'UP' | 'DOWN' | null
  breakout_level?: number | null
  breakout_excess_pct?: number | null
  is_fresh_flip: boolean
  is_tight_coil: boolean
  is_late_stage: boolean
  is_early_long?: boolean
  is_early_short?: boolean
}

export type LevierLeaderRow = {
  rank?: number
  symbol: string
  venue?: string
  price?: number
  vwap24?: number
  dist?: number
  dist_pct?: number
  atr_pct?: number
  quote_vol_24h?: number
  rsi?: number
  rsi_delta?: number | null
  adx?: number
  label?: string
  gainer_watch?: boolean
  score?: number
}

export type LevierLeaderboardResponse = {
  enabled: boolean
  count?: number
  leaderboard: LevierLeaderRow[]
  gainers_yesterday?: string[]
  generated_at?: string | null
  stats?: Record<string, unknown>
}

export type LevierGainerRow = {
  symbol: string
  gainer_day: string
  yday_pct?: number | null
  entry_price?: number | null
  fwd_ret_pct?: number | null
  first_seen_at?: string
  last_updated_at?: string
}

export type RadarSnapshot = {
  as_of: string | null
  timeframe: string
  status?: string
  count: number
  requested?: number
  succeeded?: number
  failed?: number
  green: number
  grey: number
  red: number
  fresh_green: RadarRow[]
  fresh_red: RadarRow[]
  tight_coils: RadarRow[]
  breakouts: RadarRow[]
  late_stage_green: RadarRow[]
  late_stage_red?: RadarRow[]
  early_longs?: RadarRow[]
  early_shorts?: RadarRow[]
  expansions?: RadarRow[]
  expansion_shorts?: RadarRow[]
  rows: RadarRow[]
  failed_symbols?: string[]
  note?: string | null
  enabled?: boolean
  has_actionable?: boolean
  bias?: 'LONG' | 'SHORT' | 'MIXED' | 'UNKNOWN' | string
  btc_color?: string | null
  coverage_pct?: number | null
}

export type SignalRow = {
  id: number
  symbol: string
  side?: string
  grade?: string
  score?: number
  signal_price?: number
  stop_loss?: number
  take_profit?: number
  timeframe?: string
  received_at?: string
  closed_bar_at?: string | null
  lookback_catchup?: boolean
  timestamp?: string | null
  bar_time?: number | string | null
  daily_trend?: string
  strategy?: string
  reason?: string
  setup_type?: string
  event?: string
  pnl?: number | null
  realized_r?: number | null
  fill_id?: number | null
  entry_price?: number | null
}

/** Flat slot shape from AllocationPlan.as_dict() — not nested under `result`. */
export type AllocationSlot = {
  rank?: number
  side?: string
  symbol?: string
  cluster?: string
  grade?: string
  score?: number
  weight_pct?: number
  price?: number
  stop_loss?: number | null
  take_profit?: number | null
  daily_trend?: string | null
}

export type AllocationPlan = {
  timeframe?: string | null
  mode?: string
  considered?: number
  skipped_grade?: number
  slots?: AllocationSlot[]
  note?: string
  regime?: string
  defensive?: string | null
}

export type Health = {
  status: string
  uptime_sec: number
  db_ok: boolean
  notifiers: Record<string, string>
  scanner: {
    passes?: number
    alerts_dispatched?: number
    errors?: number
    last_pass_at?: number | null
    radar_passes?: number
    last_radar_at?: number | null
  }
  data_source?: string
  openai_configured?: boolean
  paper?: { enabled?: boolean; places_orders?: boolean }
}

export type TradeLogRow = {
  signal_id: number
  received_at?: string | null
  strategy?: string | null
  symbol?: string | null
  side?: string | null
  grade?: string | null
  timeframe?: string | null
  signal_price?: number | null
  stop_loss?: number | null
  take_profit?: number | null
  status?: string | null
  exit_reason?: string | null
  exit_price?: number | null
  exit_bar?: string | null
  r?: number | null
  note?: string | null
  places_orders?: boolean
}

export type TradeLogReport = {
  places_orders: boolean
  note?: string
  summary: {
    signals: number
    resolved: number
    wins: number
    losses: number
    open: number
    no_levels: number
    no_bars: number
    win_rate: number | null
    expectancy_r: number | null
    by_strategy: { strategy: string; n: number; expectancy_r: number }[]
  }
  rows: TradeLogRow[]
}

export type JournalFill = {
  id: number
  signal_id: number
  fill_price: number
  size: number
  exit_price?: number | null
  notes?: string | null
  realized_r?: number | null
  outcome?: string
  symbol?: string
  side?: string
  grade?: string
  pnl?: number | null
  source?: string
  exit_reason?: string | null
  timeframe?: string
  signal_price?: number | null
  stop_loss?: number | null
  take_profit?: number | null
}

export type ChartAlertLevels = {
  entry?: number | null
  stop_loss?: number | null
  take_profit?: number | null
  side?: string | null
  label?: string
}

export type JournalStats = {
  fills: number
  closed: number
  wins: number
  losses: number
  win_pct: number
  avg_realized_r?: number | null
  sum_pnl?: number | null
  by_source?: { paper?: number; manual?: number }
  by_timeframe?: Record<string, number>
  manual_4h_closed?: number
  pooled?: boolean
  oos_edge?: string
}

export type FlowView = 'combo' | 'oi' | 'cvd' | 'vp' | 'tpo' | 'funding'

export type FlowIdea = {
  bias: 'LONG' | 'SHORT' | 'WAIT' | 'NEUTRAL' | string
  setup: string
  thesis: string
  invalidation: string
  confidence: 'high' | 'medium' | 'low' | string
  entry?: number | null
  stop?: number | null
  target?: number | null
  places_orders: boolean
}

export type FlowRow = {
  symbol: string
  timeframe?: string
  close?: number | null
  price_change_pct?: number | null
  open_interest?: number | null
  oi_change_pct?: number | null
  bar_delta?: number | null
  cvd_slope?: number | null
  delta_source?: string
  funding_rate?: number | null
  poc?: number | null
  vah?: number | null
  val?: number | null
  dist_to_poc_pct?: number | null
  tpo_poc?: number | null
  tpo_vah?: number | null
  tpo_val?: number | null
  dist_to_tpo_poc_pct?: number | null
  poor_high?: boolean
  poor_low?: boolean
  flow_score?: number | null
  ideas?: FlowIdea[]
}

export type FlowScreener = {
  places_orders: boolean
  data_source?: string
  timeframe?: string
  view?: FlowView | string
  views?: string[]
  note?: string
  rows: FlowRow[]
}

export type DerivativesFlowSnapshot = {
  asset: string
  generated_at_utc: string
  narrative: string
  cached?: boolean
  cache_age_sec?: number
  stale?: boolean
  price: {
    spot_last: number
    change_pct: number
    high: number
    low: number
    quote_volume_usd: number
  }
  open_interest: {
    total_usd_now: number
    by_exchange: Record<string, { oi_usd: number; available?: boolean; source?: string }>
    change_from_history: Record<string, { chg_1h_pct?: number | null; chg_4h_pct?: number | null; chg_24h_pct?: number | null; oi_usd?: number }>
  }
  funding: { oi_weighted_8h_equiv: number | null; by_exchange: Record<string, { rate: number; interval_h: number; '8h_equiv': number }> }
  cvd: {
    spot_24h: { total_usd: number; by_exchange_usd: Record<string, number> }
    perp_24h: { total_usd: number; by_exchange_usd: Record<string, number> }
  }
  long_short: Record<string, { ratio?: number; '24h_ago'?: number; error?: string; source?: string }>
  liquidations_24h: {
    aggregate_of_complete_venues: { total_usd: number; long_usd: number; short_usd: number; venues_included: string[] }
    by_exchange: Record<string, { total_usd?: number; long_usd?: number; short_usd?: number; complete?: boolean; sample_seconds?: number; note?: string; error?: string }>
    missing: Record<string, string>
    observed_price_clusters: { side: string; price: number; usd: number }[]
  }
  levels: {
    resistance?: { price: number; flipped?: boolean; tfs?: string[] }[]
    support?: { price: number; tfs?: string[] }[]
    major_above?: { price: number; flipped?: boolean }[]
    major_below?: { price: number }[]
    hvn_4h?: { price: number }[]
    error?: string
  }
  modelled_liq_clusters: { clusters: { side: string; price: number; est_notional_usd: number }[]; note: string }
  sources_contributed?: string[]
  fetch_errors?: Record<string, string>
  chart: {
    bars_4h: { t: number; o: number; h: number; l: number; c: number }[]
    price_lo: number
    price_hi: number
    spot_cvd_cum: { t: number; cvd_usd: number }[]
    perp_cvd_cum: { t: number; cvd_usd: number }[]
    oi_aggregate_hourly: { t: number; oi_usd: number }[]
    volume_profile: { price: number; norm: number }[]
    level_lines: Record<string, { price: number; flipped?: boolean }[]>
    modelled_liq_bands: { side: string; price: number; est_notional_usd: number }[]
    last_price: number
  }
}

export type FlowLiqBand = {
  price_mid: number
  long_liq_usd?: number
  short_liq_usd?: number
  count?: number
  leverage_assumed?: number
  source?: string
}

export type FlowOrderflowPayload = {
  places_orders: boolean
  symbol: string
  timeframe?: string
  data_source?: string
  delta_source?: string
  mark_price?: number | null
  open_interest?: number | null
  oi_change_pct?: number | null
  bar_delta?: number | null
  cvd_slope?: number | null
  funding_rate?: number | null
  series: { t: number; close: number; delta: number; cvd: number }[]
  liquidation_map: {
    bands: FlowLiqBand[]
    realized_event_count?: number
    realized_notional_usd?: number
    source?: string
    disclaimer?: string
  }
}

export type RuleScreenerRow = {
  rule_id: string
  symbol: string
  timeframe: string
  side: 'BUY' | 'SELL'
  stage: string
  bar_close_ts: number
  signal_price: number
  stop_loss?: number | null
  take_profit?: number | null
  features?: Record<string, unknown>
  places_orders?: boolean
}

export type RuleScreenerResponse = {
  places_orders: boolean
  timeframe: string
  data_source?: string
  symbols_scanned?: number
  symbols_requested?: number
  hit_count: number
  rows: RuleScreenerRow[]
}

export type RuleFeedRow = {
  id?: number
  fired_at?: string
  rule_id: string
  symbol: string
  side: string
  timeframe: string
  stage?: string
  signal_price?: number
  stop_loss?: number | null
  take_profit?: number | null
  rule_status?: 'NEW' | 'TRIAL' | 'GRADUATED'
  room_state?: 'LIVE' | 'WAIT' | 'CLOSED_WIN' | 'CLOSED_LOSS'
  outcome_status?: string
  exit_reason?: string | null
  exit_price?: number | null
}

export type RuleForwardStat = {
  rule_id: string
  wins: number
  losses: number
  open: number
  resolved: number
  win_rate: number | null
  rule_status: 'NEW' | 'TRIAL' | 'GRADUATED'
  note?: string
}

export type RuleFeedResponse = {
  places_orders: boolean
  count: number
  rows: RuleFeedRow[]
  note?: string
}

export type RuleScanProfile = {
  places_orders: boolean
  name: string
  timeframes: string[]
  rules_enabled: string[]
  max_symbols_per_pass: number
  min_quote_vol_24h_usdt?: number
  persisted_override?: boolean
  live_scan: boolean
  notify: boolean
}

export type RuleChartBar = { t: number; o: number; h: number; l: number; c: number }
export type RuleChartPayload = {
  bars: RuleChartBar[]
  ema20: { t: number; v: number }[]
  ema50: { t: number; v: number }[]
  levels: Record<string, number>
  symbol: string
  timeframe: string
}

export type RuleCatalogEntry = {
  rule_id: string
  name: string
  timeframes: string[]
  what: string
  why: string
  when: string
  exit: string
}

export type PlatformHubLane = {
  id: string
  title: string
  subtitle: string
  enabled: boolean
  count: number
  desk_tab: string
  api_path?: string
  places_orders: false
  rules_live?: number
  channel_passes?: number
}

export type PlatformHub = {
  places_orders: false
  quantity: number
  brand: { name: string; tagline: string; engine: string }
  data_source?: string | null
  paper_enabled: boolean
  scanner: Record<string, unknown>
  radar?: {
    status?: string
    green: number
    grey: number
    red: number
    as_of?: string | null
  } | null
  lanes: PlatformHubLane[]
  rule_feed_preview: Array<Record<string, unknown>>
  signal_preview: SignalRow[]
  docs: Record<string, string>
}

export type DeskTab =
  | 'command'
  | 'orbit'
  | 'today'
  | 'ops'
  | 'screens'
  | 'rules'
  | 'flow'
  | 'charts'
  | 'book'
  | 'journal'
  | 'flows'
  | 'agents'
  | 'guide'

export type ChartEquityPoint = {
  t: number | null
  equity: number
  pnl: number
  n: number
  fill_id?: number
  symbol?: string
  outcome?: string
  source?: string
}

export type ChartBook = {
  places_orders: boolean
  starting_eq: number
  fills: number
  closed: number
  open: number
  sum_pnl: number
  points: ChartEquityPoint[]
  symbols: { symbol: string; fills: number }[]
  timeframes?: { timeframe: string; fills: number }[]
}

export type ChartBar = {
  t: number
  o: number
  h: number
  l: number
  c: number
  v: number
}

export type ChartMark = {
  t: number
  price: number
  i?: number
}

export type ChartTrade = {
  fill_id: number
  symbol?: string
  side: string
  grade?: string | null
  source?: string
  outcome?: string
  size?: number
  timeframe?: string | null
  aligned?: boolean
  on_ohlc?: boolean
  entry: ChartMark
  exit?: { t: number; price: number; i?: number; on_ohlc?: boolean; pnl?: number | null; reason?: string | null } | null
  stop_loss?: number | null
  take_profit?: number | null
}

export type ChartPrice = {
  symbol: string
  timeframe: string
  places_orders: boolean
  bars: ChartBar[]
  trades: ChartTrade[]
  fills: number
  note?: string | null
}

export type DeskTheme = 'dark' | 'light'

export type ChecklistItem = {
  id: string
  passed: boolean
  required: boolean
  detail: string
}

export type ChecklistCard = {
  verdict: 'GO' | 'WATCH' | 'SKIP' | string
  action: string
  symbol: string
  side: string
  grade: string
  timeframe: string
  signal_id?: number | null
  items: ChecklistItem[]
  places_orders?: boolean
}

export type AgentBlock = {
  agent?: string
  ok?: boolean
  headline?: string
  error?: string
  note?: string
  [key: string]: unknown
}

export type AgentBriefing = {
  as_of?: string
  elapsed_ms?: number
  places_orders?: boolean
  summary?: {
    radar_bias?: string
    checklist_headline?: string
    scanner_headline?: string
    review_headline?: string
    analysis_headline?: string
  }
  agents: {
    scanner?: AgentBlock & { aa_count?: number; grades?: Record<string, number> }
    radar?: AgentBlock & {
      bias?: string
      btc_color?: string | null
      buys_allowed?: boolean | null
      green?: number
      grey?: number
      red?: number
      breadth_pct?: { green: number; grey: number; red: number }
    }
    book?: AgentBlock
    checklist?: AgentBlock & { cards?: ChecklistCard[]; mix?: Record<string, number> }
    review?: AgentBlock & {
      proposed_knob?: string | null
      applied?: string | null
    }
    analysis?: AgentBlock & { openai_configured?: boolean }
  }
}

export type DeskDecision = {
  action: 'suggest_long' | 'suggest_short' | 'watch' | 'skip' | string
  quantity: number
  suggested_weight_pct?: number
  confidence?: number
  reasoning?: string
  symbol?: string
  side?: string
  grade?: string
  timeframe?: string
  signal_id?: number | null
  checklist_verdict?: string
  places_orders?: boolean
}

export type DeskGraph = {
  as_of?: string
  elapsed_ms?: number
  places_orders?: boolean
  graph?: { nodes: string[]; edges: string[][]; mermaid?: string }
  summary?: {
    strategy_headline?: string
    risk_headline?: string
    portfolio_headline?: string
  }
  nodes: Record<string, AgentBlock>
  decisions: Record<string, DeskDecision>
  note?: string
}

export type AnalysisLevel = {
  type: string
  price: number
  note: string
}

export type AnalysisCard = {
  ok: boolean
  agent?: string
  source: string
  model?: string | null
  openai_configured?: boolean
  symbol: string
  side: string
  grade: string
  timeframe: string
  signal_id?: number | null
  status: 'BULLISH' | 'BEARISH' | 'MIXED' | string
  zone: string
  take: string
  counter: string
  checklist_verdict?: string
  levels: AnalysisLevel[]
  places_orders?: boolean
  note?: string
}

export type GuideSection = {
  id: string
  title: string
  body: string
  rules?: string[]
}

export type TradingGuide = {
  title: string
  places_orders: boolean
  version?: string
  headline?: string
  sections: GuideSection[]
}

export type PaperSnapshot = {
  enabled: boolean
  notional_usdt: number
  places_orders: boolean
  fills: number
  open: number
  closed: number
  closed_pnl: number
}

export type ScreenView = 'all' | 'leaders' | 'coils' | 'breakouts' | 'expansions' | 'channel' | 'book'

export type ScreenRow = {
  symbol: string
  cluster?: string
  sources: string[]
  side?: string | null
  grade?: string | null
  score?: number | null
  timeframe?: string | null
  signal_id?: number | null
  signal_price?: number | null
  stop_loss?: number | null
  take_profit?: number | null
  atr_pct?: number | null
  adr_pct?: number | null
  tp_adr?: number | null
  adx?: number | null
  radar_color?: string | null
  coil_width_pct?: number | null
  pct_since_flip?: number | null
  is_tight_coil?: boolean
  is_fresh_flip?: boolean
  is_early_long?: boolean
  is_early_short?: boolean
  is_expansion?: boolean
  breakout?: string | null
  weight_pct?: number | null
  book_rank?: number | null
  quantity: number
  places_orders: boolean
}

export type ScreenBook = {
  places_orders: boolean
  quantity: number
  view: ScreenView | string
  views: string[]
  count: number
  union_count: number
  modal_cluster?: string | null
  source_counts?: Record<string, number>
  note?: string
  rows: ScreenRow[]
}
