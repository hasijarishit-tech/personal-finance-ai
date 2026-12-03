import { Loader2, TrendingDown, TrendingUp } from "lucide-react";
import type { ReactNode } from "react";
import { LEVEL_STYLE, STATUS_STYLE, FACTOR_COLORS, scoreColor } from "../lib/risk";
import type { Factor, Reason, RiskLevel, Status } from "../lib/types";

export const Card = ({ children, className = "" }: { children: ReactNode; className?: string }) => (
  <div className={`card ${className}`}>{children}</div>
);

export function SectionTitle({ title, sub, right }: { title: string; sub?: string; right?: ReactNode }) {
  return (
    <div className="mb-3 flex items-end justify-between gap-3">
      <div>
        <h2 className="text-base font-semibold tracking-tight text-slate-900">{title}</h2>
        {sub && <p className="mt-0.5 text-xs text-slate-500">{sub}</p>}
      </div>
      {right}
    </div>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-16 text-sm text-slate-500">
      <Loader2 className="h-4 w-4 animate-spin" /> {label ?? "Loading…"}
    </div>
  );
}

export function ErrorBox({ message, retry }: { message: string; retry?: () => void }) {
  return (
    <div className="card border-rose-200 bg-rose-50 p-5 text-sm text-rose-800">
      <p className="font-semibold">Something went wrong</p>
      <p className="mt-1">{message}</p>
      {retry && <button className="btn btn-ghost mt-3" onClick={retry}>Try again</button>}
    </div>
  );
}

export function RiskBadge({ score, level, compact = false }: { score: number; level: RiskLevel; compact?: boolean }) {
  const s = LEVEL_STYLE[level];
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ring-inset ${s.bg} ${s.text} ${s.ring}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${s.dot}`} />
      {compact ? score : `${score} · ${level}`}
    </span>
  );
}

export function StatusPill({ status, label }: { status: Status; label: string }) {
  return <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-medium ${STATUS_STYLE[status] ?? STATUS_STYLE.clear}`}>{label}</span>;
}

export function StatCard({ label, value, sub, delta, invertDelta, icon, tone }: {
  label: string; value: ReactNode; sub?: ReactNode; delta?: number | null; invertDelta?: boolean; icon?: ReactNode; tone?: "default" | "alert";
}) {
  const good = delta === null || delta === undefined ? null : invertDelta ? delta <= 0 : delta >= 0;
  return (
    <Card className={`p-4 ${tone === "alert" ? "border-rose-200/80 bg-gradient-to-br from-rose-50/70 to-white" : ""}`}>
      <div className="flex items-start justify-between">
        <span className="label">{label}</span>
        {icon && <span className="text-slate-400">{icon}</span>}
      </div>
      <div className="mt-2 text-[26px] font-semibold leading-none tracking-tight text-slate-900">{value}</div>
      <div className="mt-2 flex items-center gap-2 text-xs text-slate-500">
        {delta !== null && delta !== undefined && (
          <span className={`inline-flex items-center gap-0.5 font-semibold ${good ? "text-emerald-600" : "text-rose-600"}`}>
            {delta >= 0 ? <TrendingUp className="h-3 w-3" /> : <TrendingDown className="h-3 w-3" />}
            {Math.abs(delta).toFixed(0)}%
          </span>
        )}
        {sub && <span>{sub}</span>}
      </div>
    </Card>
  );
}

/** Semi-circular 0-100 gauge, coloured by risk band. */
export function Gauge({ value, size = 160, label, invert = false }: { value: number; size?: number; label?: string; invert?: boolean }) {
  const r = 52, cx = 70, cy = 70;
  const arc = (from: number, to: number) => {
    const a = (p: number) => Math.PI * (1 - p / 100);
    const x = (p: number) => cx + r * Math.cos(a(p));
    const y = (p: number) => cy - r * Math.sin(a(p));
    return `M ${x(from)} ${y(from)} A ${r} ${r} 0 0 1 ${x(to)} ${y(to)}`;
  };
  const v = Math.max(0, Math.min(100, value));
  const color = scoreColor(invert ? 100 - v : v);
  return (
    <svg width={size} height={size * 0.62} viewBox="0 0 140 88" role="img" aria-label={`${label ?? "Risk"} ${value} of 100`}>
      <path d={arc(0, 100)} fill="none" stroke="#e2e8f0" strokeWidth="11" strokeLinecap="round" />
      {v > 0 && <path d={arc(0, Math.max(v, 1.5))} fill="none" stroke={color} strokeWidth="11" strokeLinecap="round" />}
      <text x="70" y="64" textAnchor="middle" className="fill-slate-900" style={{ fontSize: 30, fontWeight: 700 }}>{Math.round(value)}</text>
      <text x="70" y="82" textAnchor="middle" className="fill-slate-400" style={{ fontSize: 9, fontWeight: 600, letterSpacing: 1 }}>{label ?? "OUT OF 100"}</text>
    </svg>
  );
}

/** Visual breakdown of the six risk components. */
export function FactorBars({ factors }: { factors: Factor[] }) {
  const maxPts = Math.max(...factors.map((f) => f.points), 1);
  return (
    <div className="space-y-3">
      {factors.map((f) => (
        <div key={f.key}>
          <div className="mb-1 flex items-baseline justify-between text-xs">
            <span className="font-medium text-slate-700">{f.label} <span className="font-normal text-slate-400">· weight {(f.weight * 100).toFixed(0)}%</span></span>
            <span className="tabular-nums font-semibold text-slate-700">{f.points > 0 ? `+${f.points.toFixed(0)} pts` : "—"}</span>
          </div>
          <div className="relative h-2 overflow-hidden rounded-full bg-slate-100">
            <div className="absolute inset-y-0 left-0 rounded-full opacity-25" style={{ width: `${f.signal * 100}%`, background: FACTOR_COLORS[f.key] }} title="signal strength" />
            <div className="absolute inset-y-0 left-0 rounded-full transition-all" style={{ width: `${(f.points / maxPts) * 100}%`, background: FACTOR_COLORS[f.key] }} />
          </div>
        </div>
      ))}
      <div className="flex items-center justify-between border-t border-slate-200 pt-2 text-sm font-semibold text-slate-900">
        <span>Total risk score</span><span className="tabular-nums">{Math.round(factors.reduce((a, f) => a + f.points, 0))} / 100</span>
      </div>
      <p className="text-[11px] text-slate-400">Solid bar = points added to the score · pale bar = how strongly this signal fired (0–100%).</p>
    </div>
  );
}

export function ReasonList({ reasons, tone = "neutral" }: { reasons: Reason[]; tone?: "neutral" | "alert" }) {
  const shown = reasons.filter((r) => r.code !== "LEARNING");
  return (
    <ul className="space-y-2">
      {shown.map((r, i) => (
        <li key={i} className="flex gap-2.5 text-sm text-slate-700">
          <span className={`mt-[7px] h-1.5 w-1.5 flex-none rounded-full ${tone === "alert" ? "bg-rose-400" : "bg-indigo-400"}`} />
          <span>{r.text}</span>
        </li>
      ))}
    </ul>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      <p className="text-sm font-semibold text-slate-800">{title}</p>
      {children && <div className="mt-1 max-w-sm text-sm text-slate-500">{children}</div>}
    </div>
  );
}

export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-[60] flex items-end justify-center sm:items-center" role="dialog" aria-modal="true" aria-label={title}>
      <div className="anim-fade absolute inset-0 bg-slate-900/40 backdrop-blur-[2px]" onClick={onClose} />
      <div className={`anim-rise relative max-h-[92vh] w-full overflow-y-auto rounded-t-3xl bg-white p-5 shadow-2xl sm:rounded-3xl sm:p-6 ${wide ? "sm:max-w-2xl" : "sm:max-w-lg"}`}>
        <div className="mb-4 flex items-center justify-between">
          <h3 className="text-lg font-semibold tracking-tight">{title}</h3>
          <button onClick={onClose} className="rounded-lg px-2 py-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700" aria-label="Close">✕</button>
        </div>
        {children}
      </div>
    </div>
  );
}
