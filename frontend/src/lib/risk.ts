import type { RiskLevel } from "./types";

export const LEVEL_STYLE: Record<RiskLevel, { text: string; bg: string; ring: string; dot: string; hex: string; soft: string }> = {
  Low: { text: "text-emerald-700", bg: "bg-emerald-50", ring: "ring-emerald-200", dot: "bg-emerald-500", hex: "#10b981", soft: "#d1fae5" },
  Medium: { text: "text-amber-700", bg: "bg-amber-50", ring: "ring-amber-200", dot: "bg-amber-500", hex: "#f59e0b", soft: "#fef3c7" },
  High: { text: "text-orange-700", bg: "bg-orange-50", ring: "ring-orange-200", dot: "bg-orange-500", hex: "#f97316", soft: "#ffedd5" },
  Critical: { text: "text-rose-700", bg: "bg-rose-50", ring: "ring-rose-200", dot: "bg-rose-500", hex: "#e11d48", soft: "#ffe4e6" },
};

export const levelFor = (score: number): RiskLevel => (score <= 30 ? "Low" : score <= 60 ? "Medium" : score <= 80 ? "High" : "Critical");
export const scoreColor = (score: number) => LEVEL_STYLE[levelFor(score)].hex;

export const FACTOR_COLORS: Record<string, string> = {
  amount: "#6366f1", merchant: "#8b5cf6", category: "#0ea5e9", time: "#14b8a6", velocity: "#f59e0b", deviation: "#ec4899",
};
export const CATEGORY_COLORS = ["#6366f1", "#0ea5e9", "#14b8a6", "#f59e0b", "#ec4899", "#8b5cf6", "#22c55e", "#f97316", "#64748b", "#06b6d4"];

export const STATUS_STYLE: Record<string, string> = {
  clear: "text-slate-600 bg-slate-100",
  needs_review: "text-rose-700 bg-rose-50",
  verified: "text-emerald-700 bg-emerald-50",
  reported: "text-orange-700 bg-orange-50",
  review_later: "text-indigo-700 bg-indigo-50",
};
