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
export interface TxnDetail extends Txn {
  description: string; raw_merchant: string; analysis: Analysis | null; ml_score: number | null; feedback: string | null; confidence: number;
  merchant_context: { previous_count: number; average_amount: number | null; first_seen: string; last_seen_before: string | null; total_count: number; nearby: Txn[] };
  alert: Alert | null;
}
export interface TxnPage { total: number; page: number; page_size: number; items: Txn[] }

export interface Recurring {
  merchant: string; category: string; cadence: string; amount: number; last_amount: number; last_date: string;
  next_expected: string; occurrences: number; annual_cost: number; price_change_pct: number | null; active: boolean;
}
export interface Dashboard {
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
    flagged: number; critical: number; high: number; medium: number; low: number; open_alerts: number;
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
