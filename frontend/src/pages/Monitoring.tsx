import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChartBox, ChartTooltip } from "../components/charts";
import { Card, ErrorBox, SectionTitle, Spinner, StatCard } from "../components/ui";
import { useApp } from "../context";
import { api } from "../lib/api";
import { LEVEL_STYLE, scoreColor } from "../lib/risk";
import type { Monitoring as M } from "../lib/types";

export function Monitoring() {
  const { refreshKey } = useApp();
  const [m, setM] = useState<M | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { let live = true; api.monitoring().then((x) => live && setM(x)).catch((e) => live && setErr(e.message)); return () => { live = false; }; }, [refreshKey]);
  if (err) return <ErrorBox message={err} />;
  if (!m) return <Spinner />;
  const fb = m.feedback;

  return (
    <div className="space-y-8">
      <div><p className="label">Model monitoring</p><h1 className="text-2xl font-semibold tracking-tight">How the risk engine is behaving</h1>
        <p className="mt-1 max-w-2xl text-sm text-slate-500">Volume, alert rates, score distribution and the quality signal from your own review decisions — the metrics a fraud team would watch to spot drift or noisy rules.</p></div>
      <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Transactions processed" value={m.transactions_processed.toLocaleString()} sub={Object.entries(m.by_source).map(([k, v]) => `${k} ${v}`).join(" · ")} />
        <StatCard label="Alerts" value={m.alerts.total} sub={`${m.alerts.transaction} transaction · ${m.alerts.pattern} pattern · ${m.alerts.open} open`} />
        <StatCard label="High-risk share" value={`${m.high_risk_pct}%`} sub="of scored debits (61+)" />
        <StatCard label="Average risk score" value={m.avg_risk_score} sub={`median ${m.median_risk_score} · p95 ${m.p95_risk_score}`} />
      </section>

      <section className="grid gap-4 lg:grid-cols-3">
        <Card className="p-4 lg:col-span-2">
          <SectionTitle title="Risk score distribution" sub="Count of scored transactions per 10-point bucket" />
          <ChartBox h={220}>
            <ResponsiveContainer>
              <BarChart data={m.histogram} margin={{ left: -14, right: 4 }}>
                <CartesianGrid vertical={false} stroke="#eef0f6" />
                <XAxis dataKey="bucket" tickLine={false} axisLine={false} />
                <YAxis tickLine={false} axisLine={false} allowDecimals={false} scale="sqrt" />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: "#f1f5f9" }} />
                <Bar dataKey="count" name="Transactions" radius={[4, 4, 0, 0]}>{m.histogram.map((h, i) => <Cell key={i} fill={scoreColor(i * 10 + 5)} />)}</Bar>
              </BarChart>
            </ResponsiveContainer>
          </ChartBox>
          <p className="mt-1 text-[11px] text-slate-400">Square-root scale so the rare high-risk buckets stay visible.</p>
        </Card>
        <Card className="p-4">
          <SectionTitle title="Risk levels" />
          <ul className="space-y-3">{m.distribution.map((d) => (
            <li key={d.level}><div className="flex justify-between text-sm"><span className="inline-flex items-center gap-2"><span className={`h-2 w-2 rounded-full ${LEVEL_STYLE[d.level].dot}`} />{d.level}</span><span className="tabular-nums text-slate-600">{d.count} · {d.pct}%</span></div>
              <div className="mt-1 h-1.5 rounded-full bg-slate-100"><div className="h-full rounded-full" style={{ width: `${Math.max(d.pct, 1)}%`, background: LEVEL_STYLE[d.level].hex }} /></div></li>))}</ul>
        </Card>
      </section>

      <section className="grid gap-4 lg:grid-cols-2">
        <Card className="p-4">
          <SectionTitle title="Feedback quality" sub="What you told the system about its alerts" />
          <dl className="grid grid-cols-2 gap-3 text-sm">
            <div><dt className="label">Reviewed</dt><dd className="mt-1 text-2xl font-semibold">{fb.reviewed}</dd></div>
            <div><dt className="label">Alert precision</dt><dd className="mt-1 text-2xl font-semibold">{fb.alert_precision === null ? "—" : `${Math.round(fb.alert_precision * 100)}%`}</dd></div>
            <div><dt className="label">False-positive feedback</dt><dd className="mt-1 text-xl font-semibold text-emerald-700">{fb.false_positive_feedback}</dd><dd className="text-[11px] text-slate-400">"This was me" on a high-risk alert</dd></div>
            <div><dt className="label">Confirmed suspicious</dt><dd className="mt-1 text-xl font-semibold text-rose-700">{fb.confirmed_suspicious}</dd><dd className="text-[11px] text-slate-400">"I don't recognise this"</dd></div>
          </dl>
          <p className="mt-3 text-[11px] text-slate-400">{fb.note}</p>
        </Card>
        <Card className="p-4">
          <SectionTitle title="Engine performance" sub={`Risk engine v${m.engine.version}`} />
          <dl className="grid grid-cols-2 gap-3 text-sm">
            <div><dt className="label">Real-time events</dt><dd className="mt-1 text-2xl font-semibold">{m.engine.realtime_events}</dd></div>
            <div><dt className="label">Avg latency</dt><dd className="mt-1 text-2xl font-semibold">{m.engine.realtime_latency_ms_avg ?? "—"}{m.engine.realtime_latency_ms_avg !== null && <span className="text-sm font-medium text-slate-400"> ms</span>}</dd><dd className="text-[11px] text-slate-400">p95 {m.engine.realtime_latency_ms_p95 ?? "—"} ms</dd></div>
            <div className="col-span-2"><dt className="label">Last full re-score</dt><dd className="mt-1 text-sm">{m.engine.last_batch ? `${m.engine.last_batch.n_scored.toLocaleString()} transactions in ${(m.engine.last_batch.duration_ms / 1000).toFixed(1)} s` : "—"}</dd></div>
          </dl>
        </Card>
      </section>

      <Card className="p-4">
        <SectionTitle title="Average risk by week" sub="Drift check: a sustained rise means behaviour (or the model) is changing" />
        <ChartBox h={180}>
          <ResponsiveContainer>
            <LineChart data={m.weekly_avg_risk} margin={{ left: -14, right: 8 }}>
              <CartesianGrid vertical={false} stroke="#eef0f6" />
              <XAxis dataKey="week" tickLine={false} axisLine={false} minTickGap={30} />
              <YAxis tickLine={false} axisLine={false} domain={[0, "auto"]} />
              <Tooltip content={<ChartTooltip />} />
              <Line type="monotone" dataKey="avg" name="Avg risk" stroke="#6366f1" strokeWidth={2} dot={false} />
            </LineChart>
          </ResponsiveContainer>
        </ChartBox>
      </Card>
    </div>
  );
}
