export type RiskLevel = "Low" | "Medium" | "High" | "Critical";
export type Status = "clear" | "needs_review" | "verified" | "reported" | "review_later";

export interface Txn {
  id: number;
  date: string;
  has_time: boolean;
  merchant: string;
  amount: number;
  direction: "debit" | "credit";
  type: string;
  category: string;
  location: string | null;
  risk_score: number;
  risk_level: RiskLevel;
  status: Status;
  status_label: string;
  source: string;
  headline: string | null;
  top_reasons: string[];
}

export interface Reason { code: string; component: string; text: string; severity: number }
export interface Factor { key: string; label: string; weight: number; signal: number; points: number; detail: Record<string, unknown> }
export interface Analysis {
  score: number; level: RiskLevel; headline: string; confidence: number; learning: boolean; ml_score: number | null;
  factors: Factor[]; reasons: Reason[]; positives: string[];
}
export interface Alert {
  transaction: TxnDetail; title: string; amount_label: string; merchant: string; risk_score: number; risk_level: RiskLevel;
  reasons: Reason[]; factors: Factor[]; actions: { key: string; label: string }[]; disclaimer: string;
}
export interface Stage { stage: string; ms: number; detail: string; status: string }
export interface AlertRow {
  id: number; kind: "transaction" | "pattern"; pattern_type: string | null; transaction_id: number | null; level: RiskLevel | string;
  risk_score: number; title: string; summary: string; detail: Record<string, unknown>; status: string; created_at: string | null; event_time: string | null;
}
export interface ComparisonRow {
  label: string; this: number | string; normal: number | string; unit: string; deviation_pct: number | null; basis?: string; outside?: boolean;
}
export interface TxnDetail extends Txn {
  comparison: { rows: ComparisonRow[] } | null;
  similar: (Txn & { similarity: number })[];
  pipeline?: Stage[];
  new_alerts?: AlertRow[];
  processing_ms?: number;
  description: string; raw_merchant: string; analysis: Analysis | null; ml_score: number | null; feedback: string | null; confidence: number;
  merchant_context: { previous_count: number; average_amount: number | null; first_seen: string; last_seen_before: string | null; total_count: number; nearby: Txn[] };
  alert: Alert | null;
}
export interface TxnPage { total: number; page: number; page_size: number; items: Txn[] }

export interface Recurring {
  merchant: string; category: string; cadence: string; amount: number; last_amount: number; last_date: string;
  next_expected: string; occurrences: number; annual_cost: number; price_change_pct: number | null; active: boolean;
}
export interface Health {
  ready: boolean; score: number; label: string; basis_months: string[]; income: number; expenses: number; net_cash_flow: number;
  savings_rate: number | null; spending_volatility: number; recurring_monthly: number; recurring_share_of_income: number | null;
  unusual_spending: number; unusual_share: number; financial_risk: number; note: string;
  components: { key: string; label: string; score: number; weight: number; detail: string }[];
}
export interface BehaviourChange { key: string; label: string; current: number; baseline: number; unit: string; change_pct: number | null; notable: boolean }
export interface Dashboard {
  health: Health;
  changes: {
    spending: { current: number; previous: number | null; change_pct: number | null; comparison: string };
    categories: { category: string; amount: number; prev_amount: number; delta: number; change_pct: number | null }[];
    behaviour: BehaviourChange[];
  };
  empty: boolean;
  months: string[];
  overview: {
    month: string; month_label: string; partial: boolean; data_through: string; spending: number; spending_prev: number | null;
    income: number; income_prev: number | null; net_cash_flow: number; avg_transaction: number; transaction_count: number; debit_count: number;
    suspicious_count: number; unresolved_count: number; risk_score: number; risk_label: string;
    risk_breakdown: { alert_exposure: number; cash_flow_pressure: number; spending_volatility: number };
  };
  spending: {
    by_category: { category: string; amount: number; share: number; prev_amount: number }[];
    over_time: { day: number; amount: number }[];
    monthly: { month: string; spending: number; income: number; flagged: number }[];
    top_merchants: { merchant: string; amount: number; count: number }[];
    largest: Txn[];
    recurring: Recurring[];
  };
  fraud: {
    flagged: number; critical: number; high: number; medium: number; low: number; open_alerts: number; open_pattern_alerts: number;
    trend_weekly: { period: string; avg_risk: number; max_risk: number; flagged: number }[];
    top_reasons: { code: string; label: string; count: number }[];
  };
}

export interface Profile {
  ready: boolean; n_transactions: number; n_merchants?: number; history_days?: number;
  mean_amount?: number; median_amount?: number; std_amount?: number; mad_amount?: number; p90_amount?: number; p95_amount?: number; p99_amount?: number;
  volatility_cv?: number; avg_monthly_spend?: number; monthly_spend_std?: number; avg_transactions_per_active_day?: number;
  avg_transactions_per_week?: number; avg_transactions_per_month?: number;
  typical_hours?: { from: number; to: number } | null; hour_histogram?: number[];
  categories?: { category: string; count: number; share_of_transactions: number; total: number; share_of_spend: number; median: number; p95: number }[];
  merchants?: { merchant: string; count: number; average: number; total: number; first_seen: string }[];
  user_trusted_merchants?: string[]; watched_merchants?: string[]; locations?: { location: string; count: number }[];
  daily_spend?: { mean: number; median: number; p95: number; std: number };
  weekday_pattern?: { labels: string[]; counts: number[]; spend: number[]; weekday_avg_txn: number; weekend_avg_txn: number; weekend_share_of_txns: number; weekend_share_of_spend: number; normal_days: string[] };
  velocity?: { txns_per_hour_p95: number; txns_per_hour_max: number; spend_per_hour_p95: number; typical_burst_30m: number; txns_per_day_mean: number };
  merchant_recency?: { merchant: string; count: number; days_since_first: number; days_since_last: number; average: number }[];
  new_merchants_last_30d?: number; persisted_at?: string | null;
  category_periods?: Record<string, { avg_monthly: number; avg_weekly: number; avg_daily: number }>;
  feedback?: { confirmed_by_user: number; reported_examples: number; watched_merchants: number };
}

export interface Monitoring {
  transactions_processed: number; debits_scored: number; by_source: Record<string, number>;
  alerts: { total: number; transaction: number; pattern: number; open: number; resolved: number; dismissed: number };
  high_risk_pct: number; avg_risk_score: number; median_risk_score: number; p95_risk_score: number;
  distribution: { level: RiskLevel; count: number; pct: number }[]; histogram: { bucket: string; count: number }[];
  feedback: { reviewed: number; confirmed_legitimate: number; confirmed_suspicious: number; review_later: number; false_positive_feedback: number; alert_precision: number | null; note: string };
  engine: { version: string; realtime_events: number; realtime_latency_ms_avg: number | null; realtime_latency_ms_p95: number | null; last_batch: { n_scored: number; duration_ms: number; at: string } | null };
  weekly_avg_risk: { week: string; avg: number; n: number }[];
}
export interface Network {
  ready: boolean; nodes?: number; edges?: number; counterparties?: number; note?: string;
  top_counterparties?: { name: string; category: string; transactions: number; volume: number; first_seen: string }[];
  repeated_transfers?: { name: string; count: number; total: number; same_amount: boolean }[];
  round_trips?: { name: string; sent: number; received: number }[];
  unusual_relationships?: { name: string; largest: number; typical_transfer_p90: number }[];
  location_hubs?: { location: string; new_counterparties: string[]; total_counterparties: number }[];
}

export interface Scoring {
  weights: Record<string, number>; defaults: Record<string, number>;
  components: { key: string; label: string; description: string; weight: number }[];
  curve_exponent: number; alert_threshold: number; ml_blend: number; ml_enabled: boolean; min_history: number;
  levels: { level: string; range: string }[]; rescored?: number;
}

export interface IngestSummary {
  source: string; rows_read: number; accepted: number; duplicates_skipped: number; rejected: number;
  rejected_rows: { row: number; reason: string }[]; warnings: string[]; scored: number;
}

export interface AssistantReply { answer: string; intent: string; suggestions: string[]; source_note?: string }
