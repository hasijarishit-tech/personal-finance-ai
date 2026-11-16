import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChartBox, ChartTooltip } from "../components/charts";
import { Card, Empty, ErrorBox, SectionTitle, Spinner } from "../components/ui";
import { useApp } from "../context";
import { api } from "../lib/api";
import { hourLabel, inr, pct } from "../lib/format";
import type { Network, Profile as P } from "../lib/types";

const Stat = ({ k, v, sub }: { k: string; v: string; sub?: string }) => (
  <Card className="p-4"><span className="label">{k}</span><p className="mt-2 text-2xl font-semibold tracking-tight">{v}</p>{sub && <p className="mt-1 text-xs text-slate-500">{sub}</p>}</Card>
);

export function Profile() {
  const { refreshKey } = useApp();
  const [p, setP] = useState<P | null>(null);
  const [net, setNet] = useState<Network | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.profile().then((x) => live && setP(x)).catch((e) => live && setErr(e.message));
    api.network().then((x) => live && setNet(x)).catch(() => {});
    return () => { live = false; };
  }, [refreshKey]);

  if (err) return <ErrorBox message={err} />;
  if (!p) return <Spinner />;
  if (!p.ready) return <Card><Empty title="No profile yet">Upload some transactions and we'll learn your normal behaviour.</Empty></Card>;
  const th = p.typical_hours;
  const hours = (p.hour_histogram ?? []).map((c, h) => ({ h, c, inWindow: th ? h >= th.from && h <= th.to : true }));

  return (
    <div className="space-y-8">
      <div>
        <p className="label">Your behavioural baseline</p>
        <h1 className="text-2xl font-semibold tracking-tight">What "normal" looks like for you</h1>
        <p className="mt-1 max-w-2xl text-sm text-slate-500">Built from {p.n_transactions?.toLocaleString()} transactions over {p.history_days} days. Unusual transactions you haven't confirmed are kept out of this baseline so they can't make themselves look normal.</p>
      </div>
      <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat k="Typical transaction" v={inr(p.median_amount ?? 0)} sub={`median · average ${inr(p.mean_amount ?? 0)}`} />
        <Stat k="Usual upper range" v={inr(p.p95_amount ?? 0)} sub={`95th percentile · 99th ${inr(p.p99_amount ?? 0)}`} />
        <Stat k="Volatility" v={(p.volatility_cv ?? 0).toFixed(2)} sub={`std dev ${inr(p.std_amount ?? 0)} (CV)`} />
        <Stat k="Avg monthly spend" v={inr(p.avg_monthly_spend ?? 0)} sub={`± ${inr(p.monthly_spend_std ?? 0)}`} />
        <Stat k="Transactions / week" v={String(p.avg_transactions_per_week)} sub={`${p.avg_transactions_per_month}/month`} />
        <Stat k="Per active day" v={String(p.avg_transactions_per_active_day)} sub="transactions" />
        <Stat k="Known merchants" v={String(p.n_merchants)} sub="in your baseline" />
        <Stat k="Usual spending hours" v={th ? `${hourLabel(th.from)} – ${hourLabel(th.to + 1)}` : "learning…"} sub="interactive payments" />
      </section>

      <section className="grid gap-4 lg:grid-cols-2">
        <Card className="p-4">
          <SectionTitle title="When you spend" sub="Transactions by hour of day (excludes auto-debits)" />
          <ChartBox h={200}>
            <ResponsiveContainer>
              <BarChart data={hours} margin={{ left: -20, right: 4 }}>
                <CartesianGrid vertical={false} stroke="#eef0f6" />
                <XAxis dataKey="h" tickFormatter={(h) => (h % 6 === 0 ? hourLabel(h) : "")} tickLine={false} axisLine={false} interval={0} />
                <YAxis tickLine={false} axisLine={false} allowDecimals={false} />
                <Tooltip content={<ChartTooltip labelFmt={(l) => hourLabel(Number(l))} />} cursor={{ fill: "#f1f5f9" }} />
                <Bar dataKey="c" name="Transactions" radius={[3, 3, 0, 0]}>{hours.map((x) => <Cell key={x.h} fill={x.inWindow ? "#6366f1" : "#cbd5e1"} />)}</Bar>
              </BarChart>
            </ResponsiveContainer>
          </ChartBox>
        </Card>
        <Card className="p-4">
          <SectionTitle title="Familiar places & merchants" />
          <p className="label mb-2">Locations</p>
          <div className="mb-4 flex flex-wrap gap-2">{(p.locations ?? []).map((l) => <span key={l.location} className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">{l.location} · {l.count}</span>)}</div>
          <p className="label mb-2">Merchants you've confirmed</p>
          <div className="flex flex-wrap gap-2">{(p.user_trusted_merchants ?? []).length ? p.user_trusted_merchants!.map((m) => <span key={m} className="rounded-full bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-700">✓ {m}</span>) : <span className="text-xs text-slate-400">None yet — choose "This was me" on a flagged transaction.</span>}</div>
          {(p.watched_merchants ?? []).length > 0 && (<><p className="label mb-2 mt-4">Merchants you didn't recognise</p><div className="flex flex-wrap gap-2">{p.watched_merchants!.map((m) => <span key={m} className="rounded-full bg-orange-50 px-3 py-1 text-xs font-medium text-orange-700">{m}</span>)}</div></>)}
        </Card>
      </section>

      <section className="grid gap-4 lg:grid-cols-2">
        <Card className="p-4">
          <SectionTitle title="Which days you spend" sub={p.weekday_pattern ? `${pct(p.weekday_pattern.weekend_share_of_txns)} of transactions on weekends · weekday avg ${inr(p.weekday_pattern.weekday_avg_txn)} vs weekend ${inr(p.weekday_pattern.weekend_avg_txn)}` : undefined} />
          <ChartBox h={180}>
            <ResponsiveContainer>
              <BarChart data={(p.weekday_pattern?.labels ?? []).map((l, i) => ({ day: l, count: p.weekday_pattern!.counts[i], weekend: i >= 5 }))} margin={{ left: -20, right: 4 }}>
                <CartesianGrid vertical={false} stroke="#eef0f6" />
                <XAxis dataKey="day" tickLine={false} axisLine={false} />
                <YAxis tickLine={false} axisLine={false} allowDecimals={false} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: "#f1f5f9" }} />
                <Bar dataKey="count" name="Transactions" radius={[3, 3, 0, 0]}>{(p.weekday_pattern?.labels ?? []).map((_, i) => <Cell key={i} fill={i >= 5 ? "#8b5cf6" : "#6366f1"} />)}</Bar>
              </BarChart>
            </ResponsiveContainer>
          </ChartBox>
        </Card>
        <Card className="p-4">
          <SectionTitle title="Velocity & daily rhythm" sub="How fast you normally transact" />
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
            {[
              ["Typical day's spend", inr(p.daily_spend?.median ?? 0)], ["Heaviest typical day (p95)", inr(p.daily_spend?.p95 ?? 0)],
              ["Transactions / hour (p95)", String(p.velocity?.txns_per_hour_p95 ?? 0)], ["Busiest hour ever", `${p.velocity?.txns_per_hour_max ?? 0} txns`],
              ["Spend / hour (p95)", inr(p.velocity?.spend_per_hour_p95 ?? 0)], ["Normal burst in 30 min", `up to ${Math.max(1, Math.round(p.velocity?.typical_burst_30m ?? 1)) + 1}`],
              ["Normal days", (p.weekday_pattern?.normal_days ?? []).join(" · ")], ["New merchants (30d)", String(p.new_merchants_last_30d ?? 0)],
            ].map(([k, v]) => <div key={k}><dt className="text-xs text-slate-400">{k}</dt><dd className="font-semibold text-slate-800">{v}</dd></div>)}
          </dl>
          <p className="mt-3 text-[11px] text-slate-400">Learned from {p.feedback?.confirmed_by_user ?? 0} confirmed and {p.feedback?.reported_examples ?? 0} reported transactions{p.persisted_at ? ` · profile saved ${new Date(p.persisted_at).toLocaleString("en-IN")}` : ""}.</p>
        </Card>
      </section>

      <section className="grid gap-4 lg:grid-cols-2">
        <Card className="p-4">
          <SectionTitle title="Typical categories" sub="Share of transactions and typical size" />
          <table className="w-full text-sm"><thead><tr className="label text-left"><th className="pb-2">Category</th><th className="pb-2 text-right">Share</th><th className="pb-2 text-right">Typical</th><th className="pb-2 text-right">95th pct</th></tr></thead>
            <tbody>{(p.categories ?? []).map((c) => (
              <tr key={c.category} className="border-t border-slate-100"><td className="py-2 font-medium">{c.category}</td>
                <td className="py-2"><div className="ml-auto flex items-center justify-end gap-2"><div className="h-1.5 w-16 rounded-full bg-slate-100"><div className="h-full rounded-full bg-indigo-400" style={{ width: `${Math.min(100, c.share_of_transactions * 250)}%` }} /></div><span className="w-10 text-right tabular-nums text-slate-600">{pct(c.share_of_transactions, 1)}</span></div></td>
                <td className="py-2 text-right tabular-nums">{inr(c.median)}</td><td className="py-2 text-right tabular-nums text-slate-500">{inr(c.p95)}</td></tr>))}</tbody></table>
        </Card>
        <Card className="p-4">
          <SectionTitle title="Typical merchants" sub="By number of transactions" />
          <table className="w-full text-sm"><thead><tr className="label text-left"><th className="pb-2">Merchant</th><th className="pb-2 text-right">Txns</th><th className="pb-2 text-right">Average</th><th className="pb-2 text-right">Known for</th><th className="pb-2 text-right">Last seen</th></tr></thead>
            <tbody>{(p.merchant_recency ?? []).map((m) => (
              <tr key={m.merchant} className="border-t border-slate-100"><td className="py-2 font-medium">{m.merchant}</td><td className="py-2 text-right tabular-nums">{m.count}</td><td className="py-2 text-right tabular-nums">{inr(m.average)}</td><td className="py-2 text-right text-slate-500">{m.days_since_first}d</td><td className="py-2 text-right text-slate-500">{m.days_since_last === 0 ? "today" : `${m.days_since_last}d ago`}</td></tr>))}</tbody></table>
        </Card>
      </section>

      {net?.ready && (
        <section>
          <SectionTitle title="Relationships" sub={`Counterparty graph (NetworkX): ${net.counterparties} counterparties · ${net.edges} links`} />
          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="p-4 lg:col-span-1"><p className="label mb-2">Biggest counterparties</p><ul className="space-y-1.5 text-sm">{(net.top_counterparties ?? []).slice(0, 6).map((c) => <li key={c.name} className="flex justify-between gap-2"><span className="truncate">{c.name}</span><span className="tabular-nums text-slate-600">{inr(c.volume)}</span></li>)}</ul></Card>
            <Card className="p-4 lg:col-span-2">
              <p className="label mb-2">Things worth a look</p>
              {!(net.repeated_transfers?.length || net.round_trips?.length || net.unusual_relationships?.length || net.location_hubs?.length) ? <p className="text-sm text-slate-500">No unusual relationships found.</p> : (
                <ul className="space-y-2 text-sm text-slate-700">
                  {(net.repeated_transfers ?? []).slice(0, 3).map((r) => <li key={r.name}>↻ {r.count} transfers to <b>{r.name}</b> ({inr(r.total)}){r.same_amount ? ", always the same amount" : ""}</li>)}
                  {(net.round_trips ?? []).map((r) => <li key={r.name}>⟲ Money out and back with <b>{r.name}</b>: sent {inr(r.sent)}, received {inr(r.received)}</li>)}
                  {(net.unusual_relationships ?? []).map((r) => <li key={r.name}>⚑ New payee <b>{r.name}</b> received {inr(r.largest)} (your usual transfer ≈ {inr(r.typical_transfer_p90)})</li>)}
                  {(net.location_hubs ?? []).map((r) => <li key={r.location}>◎ {r.new_counterparties.length} new counterparties appeared together in <b>{r.location}</b>: {r.new_counterparties.slice(0, 4).join(", ")}</li>)}
                </ul>)}
              <p className="mt-3 text-[11px] text-slate-400">{net.note}</p>
            </Card>
          </div>
        </section>
      )}
    </div>
  );
}
