export type Candle = { time: number; open: number; high: number; low: number; close: number; volume?: number };
export type SeriesPoint = { time: number; value: number };

export type User = {
  id: string; email: string; username: string; is_admin: boolean; xp: number; rank: string;
  current_streak: number; best_score: number | null; plan: string;
};

export type Instrument = {
  symbol: string; name: string; kind: string; dataset: string; is_synthetic: boolean;
  anchor_date: string; future_dates: string[];
};

export type Challenge = {
  attempt_id: string; challenge_id: string; status: "active" | "scored" | "abandoned";
  mode: string; mode_name: string; blind: boolean; is_daily: boolean; daily_day: string | null;
  time_mode: "ist" | "blind"; blind_base: number; horizon_sessions: number; visible_sessions: number;
  is_synthetic: boolean; has_volume: boolean; instrument: Instrument | null;
  candles: Candle[]; future_slots: number[];
  sessions: { time: number; label: string; future: boolean }[];
  indicators: { ema20: SeriesPoint[]; ema50: SeriesPoint[]; ema200: SeriesPoint[]; rsi14: SeriesPoint[]; vwap: SeriesPoint[] };
  anchor: { time: number; close: number }; atr: number; snapshot: Snapshot;
  price_bounds: { min: number; max: number }; regimes: Record<string, string>;
  started_at: string; locked_at: string | null; scoring_version: string;
};

export type Explanation = { kind: "positive" | "negative" | "mixed" | "neutral"; text: string };

export type SessionScore = {
  session: number; bars: number; actual_change: number; predicted_change: number;
  actual_direction: number; predicted_direction: number; direction_score: number; path_score: number; score: number;
  actual_close: number; predicted_close: number; actual_high: number; actual_low: number;
  predicted_high: number; predicted_low: number;
};

export type Components = { trend: number; path: number; close: number; swing: number; volatility: number };

export type Result = {
  attempt_id: string; challenge_id: string; mode: string; mode_name: string; blind: boolean; is_daily: boolean;
  horizon_sessions: number; locked_at: string | null;
  future_candles: Candle[]; prediction: { time: number; price: number }[];
  prediction_series: SeriesPoint[]; baseline_series: Record<string, SeriesPoint[]>;
  score: {
    total: number; components: Components; weights: Components; raw_total: number;
    multipliers: { coverage: number; erratic: number };
    metrics: Record<string, any>; sessions: SessionScore[];
    baselines: Record<string, { total: number; components: Components }>;
    beats: Record<string, boolean>; version: string; config_hash: string;
  };
  explanations: Explanation[]; mistakes: { code: string; label: string }[];
  regime: { code: string; name: string; metrics: Record<string, any> }; regime_guess: string | null;
  progress: {
    xp: number; xp_breakdown: Record<string, number>; total_xp: number; streak: number; personal_best: boolean;
    achievements: { code: string; name: string; description: string; icon: string }[];
    rank: string; rank_up: boolean; regime_call_correct: boolean | null;
  } | null;
  instrument: Instrument | null; identity_hidden_until: string | null; is_synthetic: boolean;
  thesis: ThesisResult | null;
};

export type Meta = {
  modes: { code: string; name: string; horizons: number[] | null; blind: boolean }[];
  regimes: Record<string, string>;
  instruments: { symbol: string; name: string; kind: string; is_synthetic: boolean }[];
  any_synthetic: boolean; challenge_count: number; scoring_version: string;
  ranks: { name: string; min_games: number; min_rating: number }[];
  achievements: { code: string; name: string; description: string; icon: string }[];
};

export type LevelKind = "support" | "resistance" | "bsl" | "ssl" | "poi";
export type Level = { kind: LevelKind; price: number; time: number | null };
export type TradePlan = { side: "long" | "short"; entry: number; stop: number; target: number };
export type ThesisDraft = {
  bias: string | null; setup: string | null; signals: string[]; confidence: number | null; tags: string[]; notes: string;
};
export type Snapshot = Record<string, any> & { buckets: Record<string, string>; auto_signals: string[] };

export type LevelEval = {
  kind: LevelKind; price: number; side: "above" | "below"; distance_atr: number; touched: boolean;
  outcome: "untouched" | "reversed" | "broke" | "chop"; touch_time?: number | null;
  penetration_atr?: number; reversal_atr?: number; gapped?: boolean;
};
export type TradeEval = {
  filled: boolean; exit_reason: "target" | "stop" | "time" | "not_filled"; r?: number; ret_atr: number; ret_pct?: number;
  fill_price?: number; exit_price?: number; fill_time?: number | null; exit_time?: number | null;
  planned_rr?: number; mfe_r?: number; mae_r?: number; market_entry?: boolean;
};
export type ThesisResult = {
  bias: string | null; setup: string | null; signals: string[]; confidence: number | null; tags: string[]; notes: string | null;
  levels: Level[]; trade: TradePlan | null; snapshot: Snapshot;
  evaluation: { actual_bias: string; bias_correct: boolean | null; levels: LevelEval[]; trade: TradeEval | null };
};

export type StrategyOptions = {
  biases: Record<string, string>; setups: Record<string, string>;
  signals: { code: string; label: string; auto: boolean }[];
  level_kinds: Record<string, string>;
  features: { code: string; label: string; help: string }[];
  buckets: { code: string; label: string; values: Record<string, string> }[];
  num_ops: string[]; cat_ops: string[]; regimes: Record<string, string>; tags: string[]; min_matches: number;
};

export type Condition = { feature: string; op: string; value: number | string };
export type Rule = {
  conditions: Condition[]; side: "long" | "short"; horizon: number; exit: "hold" | "bracket";
  stop_atr: number; target_atr: number; symbols: string[];
};
export type BtSummary = {
  n: number; win_rate: number | null; avg_ret_atr: number | null; median_ret_atr: number | null; total_ret_atr: number;
  profit_factor: number | null; max_drawdown_atr: number; t_stat: number | null; avg_r?: number; total_r?: number; avg_ret_pct?: number;
};
export type BacktestResult = {
  rule: Rule; universe: number; matches: number; coverage_pct: number; baseline: BtSummary | null; synthetic: boolean;
  warnings: string[]; too_few?: boolean; summary?: BtSummary; edge_vs_baseline_atr?: number;
  exits?: Record<string, number>; equity?: number[];
  by_symbol?: (BtSummary & { key: string; label: string })[]; by_regime?: (BtSummary & { key: string; label: string })[];
  played?: { attempt_id: string; ret_atr: number | null }[];
};
export type SavedStrategy = { id: string; name: string; rule: Rule; notes: string | null; last_result: Partial<BacktestResult> | null; created_at: string; updated_at: string | null };

export type GroupStat = {
  key: string; label: string; n: number; avg_score: number | null; dir_acc: number | null; bias_n: number; bias_acc: number | null;
  trades: number; win_rate: number | null; avg_r: number | null; total_r: number | null; auto_agree?: number | null;
};
export type Lab = {
  games: number; with_thesis: number; overall: Omit<GroupStat, "key" | "label">;
  sections: { key: string; title: string; bucket?: string; groups: GroupStat[] }[];
  levels: { kind: string; label: string; n: number; touched_pct: number; reversed_pct: number | null; broke_pct: number | null; avg_distance_atr: number; held_pct: number }[];
  trades: { plans: number; filled: number; win_rate: number | null; avg_r: number | null; total_r: number | null; best_r: number | null; worst_r: number | null; by_exit: Record<string, number>; avg_planned_rr: number | null; equity: number[] };
  insights: Explanation[]; min_group: number;
};
