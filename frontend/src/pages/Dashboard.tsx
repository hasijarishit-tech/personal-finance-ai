import { AlertTriangle, ArrowRight, ArrowUpRight, Plus, Repeat, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ComposedChart, Line, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChartBox, ChartTooltip } from "../components/charts";
import { LiveMonitorCard } from "../components/Live";
import { Card, ErrorBox, Gauge, RiskBadge, SectionTitle, Spinner, StatCard } from "../components/ui";
import { useApp } from "../context";
import { api } from "../lib/api";
import { delta, fmtShort, inr, inrCompact, monthLabel } from "../lib/format";
import { CATEGORY_COLORS, LEVEL_STYLE } from "../lib/risk";
import type { Dashboard as D } from "../lib/types";

function HealthGauge({ value, label }: { value: number; label: string }) {
  // Gauge colours are risk-based (high = bad); health is the opposite, so feed it the inverse for colour and show the real number.
  return <Gauge value={value} label={label} invert />;
}

export function Dashboard() {
  const { refreshKey, setUploadOpen, setSimulateOpen, openTxn, go } = useApp();
  const [month, setMonth] = useState<string | undefined>();
  const [d, setD] = useState<D | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api.dashboard(month).then((x) => { if (live) { setD(x); setErr(null); } }).catch((e) => live && setErr(e.message));
    return () => { live = false; };
  }, [month, refreshKey]);

  if (err) return <ErrorBox message={err} />;
  if (!d) return <Spinner label="Building your dashboard…" />;
  if (d.empty) {
    return (
      <Card className="mx-auto mt-10 max-w-xl p-10 text-center">
        <Sparkles className="mx-auto h-8 w-8 text-brand-600" />
        <h2 className="mt-3 text-xl font-semibold tracking-tight">Let's learn how you normally spend</h2>
        <p className="mt-2 text-sm text-slate-500">Upload a bank or card statement CSV and we'll build your personal spending profile, then flag anything that looks unusual for <i>you</i>.</p>
        <div className="mt-5 flex justify-center gap-2"><button className="btn btn-primary" onClick={() => setUploadOpen(true)}>Upload CSV</button><button className="btn btn-ghost" onClick={() => setUploadOpen(true)}>Use sample data</button></div>
      </Card>
    );
  }
  const o = d.overview, sp = d.spending, fr = d.fraud;
  const spendDelta = o.spending_prev ? delta(o.spending, o.spending_prev) : null;
  const recurringMonthly = sp.recurring.filter((r) => r.active).reduce((a, r) => a + r.annual_cost / 12, 0);
  const prevLabel = o.partial ? "same days last month" : "last month";

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="label">Financial overview</p>
          <div className="mt-1 flex items-center gap-2">
            <select className="input !w-auto !border-0 !bg-transparent !px-0 !py-0 text-2xl font-semibold tracking-tight" value={o.month} onChange={(e) => setMonth(e.target.value)} aria-label="Month">
              {[...d.months].reverse().map((m) => <option key={m} value={m}>{new Date(`${m}-01T00:00:00`).toLocaleDateString("en-IN", { month: "long", year: "numeric" })}</option>)}
            </select>
          </div>
          {o.partial && <p className="text-xs text-slate-500">Data through {fmtShort(o.data_through)} — month in progress</p>}
        </div>
        <div className="flex gap-2">
          <button className="btn btn-ghost" onClick={() => setUploadOpen(true)}><Plus className="h-4 w-4" />Add data</button>
          <button className="btn btn-primary" onClick={() => setSimulateOpen(true)}><Sparkles className="h-4 w-4" />Simulate transaction</button>
        </div>
      </div>

      {/* 1. How am I doing financially? */}
      <section aria-label="Financial health">
        <SectionTitle title="How am I doing financially?" sub={`Financial health is separate from fraud risk · based on ${d.health.basis_months?.join(", ")}`} />
        <div className="grid gap-4 lg:grid-cols-3">
          <Card className="flex flex-col items-center p-4">
            <span className="label self-start">Financial health score</span>
            <HealthGauge value={d.health.score} label={d.health.label.toUpperCase()} />
            <ul className="mt-1 w-full space-y-1.5">
              {d.health.components.map((c) => (
                <li key={c.key} title={c.detail} className="flex items-center gap-2 text-[11px] text-slate-500">
                  <span className="w-36 flex-none truncate">{c.label}</span>
                  <span className="h-1.5 flex-1 rounded-full bg-slate-100"><span className="block h-full rounded-full" style={{ width: `${c.score}%`, background: c.score >= 65 ? "#10b981" : c.score >= 40 ? "#f59e0b" : "#f43f5e" }} /></span>
                  <span className="w-6 text-right tabular-nums font-semibold text-slate-700">{c.score}</span>
                </li>))}
            </ul>
          </Card>
          <div className="grid grid-cols-2 gap-3 lg:col-span-2">
            <StatCard label={`Spending${o.partial ? " (MTD)" : ""}`} value={inr(o.spending)} delta={spendDelta} invertDelta sub={o.spending_prev !== null ? `vs ${inr(o.spending_prev)} ${prevLabel}` : undefined} />
            <StatCard label="Income" value={inr(o.income)} sub={o.income_prev !== null ? `${inr(o.income_prev)} last month` : undefined} />
            <StatCard label="Net cash flow" value={<span className={o.net_cash_flow < 0 ? "text-rose-600" : "text-emerald-600"}>{o.net_cash_flow < 0 ? "-" : "+"}{inr(Math.abs(o.net_cash_flow))}</span>} sub={o.partial ? "this month so far" : "income − spending"} />
            <StatCard label="Savings rate" value={d.health.savings_rate === null ? "—" : <span className={d.health.savings_rate < 0 ? "text-rose-600" : "text-slate-900"}>{(d.health.savings_rate * 100).toFixed(0)}%</span>} sub="3-month average · target 20%+" />
          </div>
        </div>
      </section>

      {/* 2. Is anything suspicious? */}
      <section aria-label="Suspicious activity">
        <SectionTitle title="Is anything suspicious?" sub="Unusual compared with your own behaviour — not a verdict" />
        <div className="grid gap-4 lg:grid-cols-3">
          <button onClick={() => go("review")} className={`group rounded-2xl border p-4 text-left transition hover:shadow-md ${fr.open_alerts + fr.open_pattern_alerts > 0 ? "border-rose-200/80 bg-gradient-to-br from-rose-50 to-white" : "border-slate-200/70 bg-white"}`}>
            <div className="flex items-start justify-between"><span className="label">Active alerts</span><AlertTriangle className={`h-4 w-4 ${fr.open_alerts + fr.open_pattern_alerts > 0 ? "text-rose-500" : "text-slate-300"}`} /></div>
            <p className="mt-2 text-4xl font-semibold tracking-tight">{fr.open_alerts + fr.open_pattern_alerts}</p>
            <p className="mt-1 text-xs text-slate-500">{fr.open_alerts} transaction · {fr.open_pattern_alerts} pattern · {o.month_label}</p>
            <p className="mt-3 inline-flex items-center gap-1 text-xs font-semibold text-brand-700">Review now <ArrowRight className="h-3.5 w-3.5 transition group-hover:translate-x-0.5" /></p>
          </button>
          <Card className="p-4">
            <span className="label">High-risk transactions</span>
            <div className="mt-2 flex items-baseline gap-3"><p className="text-4xl font-semibold tracking-tight">{fr.high + fr.critical}</p><p className="text-xs text-slate-500">this month</p></div>
            <div className="mt-3 grid grid-cols-3 gap-2 text-center text-[11px] text-slate-500">
              <span><b className="block text-base" style={{ color: LEVEL_STYLE.Critical.hex }}>{fr.critical}</b>Critical</span>
              <span><b className="block text-base" style={{ color: LEVEL_STYLE.High.hex }}>{fr.high}</b>High</span>
              <span><b className="block text-base" style={{ color: LEVEL_STYLE.Medium.hex }}>{fr.medium}</b>Medium</span>
            </div>
          </Card>
          <Card className="p-4">
            <span className="label">Risk trend</span>
            <ChartBox h={96}>
              <ResponsiveContainer>
                <AreaChart data={fr.trend_weekly.slice(-14)} margin={{ left: 0, right: 0, top: 6, bottom: 0 }}>
                  <defs><linearGradient id="gr" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#f43f5e" stopOpacity={0.3} /><stop offset="100%" stopColor="#f43f5e" stopOpacity={0} /></linearGradient></defs>
                  <Tooltip content={<ChartTooltip labelFmt={(l) => `Week of ${fmtShort(String(l))}`} />} />
                  <XAxis dataKey="period" hide />
                  <Area type="monotone" dataKey="max_risk" name="Peak risk" stroke="#f43f5e" strokeWidth={2} fill="url(#gr)" />
                </AreaChart>
              </ResponsiveContainer>
            </ChartBox>
            <p className="text-[11px] text-slate-400">Peak weekly risk, last 14 weeks</p>
          </Card>
        </div>
      </section>

      {/* 3. What's happening right now? */}
      <section aria-label="Live monitoring">
        <SectionTitle title="What's happening right now?" right={<button className="btn btn-ghost px-3 py-1.5 text-xs" onClick={() => go("live")}>Open live view <ArrowUpRight className="h-3.5 w-3.5" /></button>} />
        <LiveMonitorCard />
      </section>

      {/* 4. What changed? */}
      <section aria-label="What changed">
        <SectionTitle title="What changed?" sub={`Compared with ${d.changes.spending.comparison}, and your behaviour over the last 30 days vs the 90 before`} />
        <div className="grid gap-4 lg:grid-cols-3">
          <Card className="p-4">
            <span className="label">Spending vs previous month</span>
            <p className="mt-2 text-2xl font-semibold tracking-tight">{inr(d.changes.spending.current)}</p>
            <p className={`text-sm font-semibold ${(d.changes.spending.change_pct ?? 0) > 0 ? "text-rose-600" : "text-emerald-600"}`}>{d.changes.spending.change_pct === null ? "—" : `${d.changes.spending.change_pct > 0 ? "▲" : "▼"} ${Math.abs(d.changes.spending.change_pct).toFixed(0)}%`}<span className="ml-1 font-normal text-slate-500">vs {d.changes.spending.previous !== null ? inr(d.changes.spending.previous) : "—"}</span></p>
          </Card>
          <Card className="p-4">
            <span className="label">Category changes</span>
            <ul className="mt-2 space-y-2">
              {d.changes.categories.slice(0, 4).map((c) => (
                <li key={c.category} className="flex items-center justify-between gap-2 text-sm"><span className="truncate">{c.category}</span><span className={`tabular-nums font-semibold ${c.delta > 0 ? "text-rose-600" : "text-emerald-600"}`}>{c.delta > 0 ? "+" : "−"}{inr(Math.abs(c.delta))}{c.change_pct !== null && <span className="ml-1 text-[11px] font-medium text-slate-400">{c.change_pct > 0 ? "+" : ""}{c.change_pct.toFixed(0)}%</span>}</span></li>))}
            </ul>
          </Card>
          <Card className="p-4">
            <span className="label">Behavioural changes</span>
            {d.changes.behaviour.length === 0 ? <p className="mt-3 text-sm text-slate-400">Needs ~4 months of history.</p> : (
              <ul className="mt-2 space-y-2">
                {d.changes.behaviour.filter((b) => b.notable).slice(0, 4).concat(d.changes.behaviour.filter((b) => !b.notable)).slice(0, 4).map((b) => (
                  <li key={b.key} className="flex items-center justify-between gap-2 text-sm"><span className="truncate text-slate-700">{b.label}</span>
                    <span className={`flex-none tabular-nums text-xs font-semibold ${b.notable ? "rounded-full bg-amber-50 px-2 py-0.5 text-amber-700" : "text-slate-400"}`}>{b.change_pct === null ? "new" : `${b.change_pct > 0 ? "+" : ""}${b.change_pct.toFixed(0)}%`}</span></li>))}
              </ul>)}
          </Card>
        </div>
      </section>

      <section aria-label="Spending">
        <SectionTitle title="Spending" sub={`${o.month_label}${o.partial ? " so far" : ""}`} />
        <div className="grid gap-4 lg:grid-cols-3">
          <Card className="p-4 lg:col-span-2">
            <p className="label mb-2">Daily spending</p>
            <ChartBox>
              <ResponsiveContainer>
                <AreaChart data={sp.over_time} margin={{ left: -10, right: 8, top: 8 }}>
                  <defs><linearGradient id="g1" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#6366f1" stopOpacity={0.35} /><stop offset="100%" stopColor="#6366f1" stopOpacity={0} /></linearGradient></defs>
                  <CartesianGrid vertical={false} stroke="#eef0f6" />
                  <XAxis dataKey="day" tickLine={false} axisLine={false} />
                  <YAxis tickFormatter={inrCompact} tickLine={false} axisLine={false} width={52} />
                  <Tooltip content={<ChartTooltip fmt={(v) => inr(v)} labelFmt={(l) => `Day ${l}`} />} />
                  <Area type="monotone" dataKey="amount" name="Spent" stroke="#6366f1" strokeWidth={2} fill="url(#g1)" />
                </AreaChart>
              </ResponsiveContainer>
            </ChartBox>
          </Card>
          <Card className="p-4">
            <p className="label mb-2">By category</p>
            <div className="mx-auto h-[170px] w-[170px]">
              <ResponsiveContainer>
                <PieChart>
                  <Pie data={sp.by_category.slice(0, 8)} dataKey="amount" nameKey="category" innerRadius={50} outerRadius={80} paddingAngle={2} stroke="none">
                    {sp.by_category.slice(0, 8).map((_, i) => <Cell key={i} fill={CATEGORY_COLORS[i % CATEGORY_COLORS.length]} />)}
                  </Pie>
                  <Tooltip content={<ChartTooltip fmt={(v) => inr(v)} />} />
                </PieChart>
              </ResponsiveContainer>
            </div>
            <ul className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs">
              {sp.by_category.slice(0, 6).map((c, i) => (
                <li key={c.category} className="flex min-w-0 items-center gap-2"><span className="h-2 w-2 flex-none rounded-full" style={{ background: CATEGORY_COLORS[i % CATEGORY_COLORS.length] }} /><span className="truncate text-slate-600">{c.category}</span><span className="ml-auto tabular-nums font-semibold">{(c.share * 100).toFixed(0)}%</span></li>
              ))}
            </ul>
          </Card>
          <Card className="p-4 lg:col-span-2">
            <p className="label mb-2">Spending & income by month</p>
            <ChartBox h={220}>
              <ResponsiveContainer>
                <BarChart data={sp.monthly.slice(-13)} margin={{ left: -10, right: 8 }} barGap={2}>
                  <CartesianGrid vertical={false} stroke="#eef0f6" />
                  <XAxis dataKey="month" tickFormatter={monthLabel} tickLine={false} axisLine={false} />
                  <YAxis tickFormatter={inrCompact} tickLine={false} axisLine={false} width={52} />
                  <Tooltip content={<ChartTooltip fmt={(v) => inr(v)} labelFmt={(l) => monthLabel(String(l))} />} cursor={{ fill: "#f1f5f9" }} />
                  <Bar dataKey="income" name="Income" fill="#bbf7d0" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="spending" name="Spending" fill="#6366f1" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </ChartBox>
          </Card>
          <Card className="p-4">
            <p className="label mb-3">Top merchants</p>
            <ul className="space-y-3">
              {sp.top_merchants.slice(0, 6).map((m, i) => {
                const max = sp.top_merchants[0].amount || 1;
                return (
                  <li key={m.merchant}>
                    <div className="flex justify-between text-sm"><span className="truncate font-medium">{m.merchant}</span><span className="tabular-nums text-slate-600">{inr(m.amount)}</span></div>
                    <div className="mt-1 h-1.5 rounded-full bg-slate-100"><div className="h-full rounded-full" style={{ width: `${(m.amount / max) * 100}%`, background: CATEGORY_COLORS[i % CATEGORY_COLORS.length] }} /></div>
                  </li>
                );
              })}
            </ul>
          </Card>
          <Card className="p-4 lg:col-span-1">
            <p className="label mb-2">Largest transactions</p>
            <ul className="divide-y divide-slate-100">
              {sp.largest.map((t) => (
                <li key={t.id}>
                  <button onClick={() => openTxn(t.id)} className="flex w-full items-center justify-between gap-2 py-2.5 text-left hover:opacity-80">
                    <span className="min-w-0"><span className="block truncate text-sm font-medium">{t.merchant}</span><span className="text-xs text-slate-400">{fmtShort(t.date)} · {t.category}</span></span>
                    <span className="flex flex-none items-center gap-2"><span className="tabular-nums text-sm font-semibold">{inr(t.amount)}</span>{t.risk_score >= 31 && <RiskBadge score={t.risk_score} level={t.risk_level} compact />}</span>
                  </button>
                </li>
              ))}
            </ul>
          </Card>
          <Card className="p-4 lg:col-span-2">
            <div className="mb-2 flex items-center justify-between"><p className="label">Recurring payments</p><span className="text-xs text-slate-500">≈ {inr(recurringMonthly)}/month</span></div>
            {sp.recurring.length === 0 ? <p className="py-6 text-center text-sm text-slate-400">No regular payments detected yet.</p> : (
              <ul className="grid gap-x-6 sm:grid-cols-2">
                {sp.recurring.slice(0, 8).map((r) => (
                  <li key={r.merchant} className="flex items-center justify-between gap-2 border-b border-slate-100 py-2.5 last:border-0">
                    <span className="flex min-w-0 items-center gap-2"><Repeat className="h-3.5 w-3.5 flex-none text-slate-400" /><span className="min-w-0"><span className="block truncate text-sm font-medium">{r.merchant}</span><span className="text-xs text-slate-400">{r.cadence} · next ~{fmtShort(r.next_expected)}</span></span></span>
                    <span className="text-right"><span className="block tabular-nums text-sm font-semibold">{inr(r.amount)}</span>{r.price_change_pct && <span className="text-[11px] font-semibold text-amber-600">price {r.price_change_pct > 0 ? "↑" : "↓"} {Math.abs(r.price_change_pct).toFixed(0)}%</span>}</span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </section>

      <section aria-label="Fraud and anomaly detection">
        <SectionTitle title="Fraud & anomaly detection" sub="Unusual compared with your own behaviour — not a verdict" right={<button className="btn btn-ghost px-3 py-1.5 text-xs" onClick={() => go("transactions")}>All transactions <ArrowUpRight className="h-3.5 w-3.5" /></button>} />
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="grid grid-cols-2 gap-3 lg:col-span-1">
            {[["Flagged", fr.flagged, "text-slate-900"], ["Critical", fr.critical, LEVEL_STYLE.Critical.text], ["High risk", fr.high, LEVEL_STYLE.High.text], ["Medium risk", fr.medium, LEVEL_STYLE.Medium.text]].map(([l, v, c]) => (
              <Card key={String(l)} className="p-4"><span className="label">{l}</span><p className={`mt-2 text-3xl font-semibold tracking-tight ${c}`}>{v}</p><p className="mt-1 text-xs text-slate-400">this month</p></Card>
            ))}
          </div>
          <Card className="p-4 lg:col-span-2">
            <p className="label mb-2">Risk trend (weekly)</p>
            <ChartBox h={200}>
              <ResponsiveContainer>
                <ComposedChart data={fr.trend_weekly} margin={{ left: -14, right: 8 }}>
                  <CartesianGrid vertical={false} stroke="#eef0f6" />
                  <XAxis dataKey="period" tickFormatter={fmtShort} tickLine={false} axisLine={false} minTickGap={24} />
                  <YAxis yAxisId="l" domain={[0, 100]} tickLine={false} axisLine={false} width={40} />
                  <YAxis yAxisId="r" orientation="right" allowDecimals={false} tickLine={false} axisLine={false} width={30} />
                  <Tooltip content={<ChartTooltip labelFmt={(l) => `Week of ${fmtShort(String(l))}`} />} />
                  <Bar yAxisId="r" dataKey="flagged" name="Flagged txns" fill="#fecdd3" radius={[3, 3, 0, 0]} />
                  <Line yAxisId="l" type="monotone" dataKey="avg_risk" name="Avg risk" stroke="#6366f1" strokeWidth={2} dot={false} />
                  <Line yAxisId="l" type="monotone" dataKey="max_risk" name="Peak risk" stroke="#e11d48" strokeWidth={1.5} strokeDasharray="4 3" dot={false} />
                </ComposedChart>
              </ResponsiveContainer>
            </ChartBox>
          </Card>
          <Card className="p-4 lg:col-span-3">
            <p className="label mb-3">Most common reasons for alerts · {o.month_label}</p>
            {fr.top_reasons.length === 0 ? <p className="py-4 text-center text-sm text-slate-400">No alerts this month.</p> : (
              <ul className="grid gap-x-8 gap-y-3 sm:grid-cols-2">
                {fr.top_reasons.map((r) => (
                  <li key={r.code}>
                    <div className="flex justify-between text-sm"><span className="text-slate-700">{r.label}</span><span className="tabular-nums font-semibold">{r.count}</span></div>
                    <div className="mt-1 h-1.5 rounded-full bg-slate-100"><div className="h-full rounded-full bg-indigo-400" style={{ width: `${(r.count / fr.top_reasons[0].count) * 100}%` }} /></div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </section>
    </div>
  );
}
