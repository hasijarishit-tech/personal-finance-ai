import { ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { FeedbackButtons } from "../components/FeedbackButtons";
import { Card, Empty, ErrorBox, FactorBars, Gauge, ReasonList, Spinner } from "../components/ui";
import { useApp } from "../context";
import { api } from "../lib/api";
import { fmtDate } from "../lib/format";
import { LEVEL_STYLE } from "../lib/risk";
import type { Alert, AlertRow } from "../lib/types";

export function Review() {
  const { refreshKey, refresh, openTxn } = useApp();
  const [items, setItems] = useState<Alert[] | null>(null);
  const [patterns, setPatterns] = useState<AlertRow[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(null);

  useEffect(() => {
    let live = true;
    api.alerts().then((d) => { if (live) { setItems(d.items); setPatterns(d.patterns); setErr(null); } }).catch((e) => live && setErr(e.message));
    return () => { live = false; };
  }, [refreshKey]);

  if (err) return <ErrorBox message={err} />;
  if (!items) return <Spinner />;

  return (
    <div className="space-y-4">
      <div>
        <p className="label">Review</p>
        <h1 className="text-2xl font-semibold tracking-tight">Transactions that look unusual for you</h1>
        <p className="mt-1 max-w-2xl text-sm text-slate-500">These are anomalies against your own spending habits — not confirmed fraud. Your answers teach the system what's normal for you.</p>
      </div>
      {patterns.length > 0 && (
        <div className="space-y-3">
          <p className="label">Pattern alerts · {patterns.length}</p>
          <div className="grid gap-3 md:grid-cols-2">
            {patterns.map((p) => (
              <Card key={p.id} className="anim-rise border-amber-200/80 bg-gradient-to-br from-amber-50/60 to-white p-4">
                <div className="flex items-start justify-between gap-2">
                  <div><p className="text-xs font-semibold uppercase tracking-wider text-amber-700">{p.title.replace("Pattern alert: ", "Pattern · ")} · {p.level}</p>
                    <p className="mt-1.5 text-sm text-slate-700">{p.summary}</p>
                    {p.event_time && <p className="mt-1 text-[11px] text-slate-400">{fmtDate(p.event_time, true)}</p>}</div>
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  {((p.detail.txn_ids as number[] | undefined) ?? []).slice(0, 1).map((id) => <button key={id} className="btn btn-ghost px-3 py-1.5 text-xs" onClick={() => openTxn(id)}>View transactions</button>)}
                  <button className="btn btn-soft px-3 py-1.5 text-xs" onClick={async () => { await api.dismissAlert(p.id); refresh(); }}>This is fine — dismiss</button>
                </div>
              </Card>
            ))}
          </div>
        </div>
      )}
      {items.length === 0 ? (
        <Card><Empty title="All caught up"><span className="inline-flex items-center gap-1.5"><ShieldCheck className="h-4 w-4 text-emerald-600" />Nothing needs your attention right now.</span></Empty></Card>
      ) : items.map((a) => {
        const s = LEVEL_STYLE[a.risk_level];
        const t = a.transaction;
        return (
          <Card key={t.id} className="anim-rise overflow-hidden">
            <div className="flex">
              <div className="w-1.5 flex-none" style={{ background: s.hex }} />
              <div className="min-w-0 flex-1 p-5">
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div className="min-w-0">
                    <p className={`text-xs font-semibold uppercase tracking-wider ${s.text}`}>{a.title}{t.status === "review_later" && <span className="ml-2 rounded-full bg-indigo-50 px-2 py-0.5 normal-case tracking-normal text-indigo-700">Saved for later</span>}</p>
                    <p className="mt-1 text-3xl font-semibold tracking-tight">{a.amount_label}</p>
                    <p className="mt-1 text-sm text-slate-600"><b>{a.merchant}</b> · {fmtDate(t.date, true, t.has_time)}{t.location ? ` · ${t.location}` : ""} · {t.type}</p>
                  </div>
                  <div className="flex items-center gap-1"><Gauge value={a.risk_score} size={120} label={a.risk_level.toUpperCase()} /></div>
                </div>
                <div className="mt-4 grid gap-5 md:grid-cols-2">
                  <div><p className="label mb-2">Why?</p><ReasonList reasons={a.reasons} tone="alert" /></div>
                  {open === t.id && <div><p className="label mb-3">Risk factors</p><FactorBars factors={a.factors} /></div>}
                </div>
                <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
                  <FeedbackButtons id={t.id} />
                  <div className="flex gap-3 text-sm">
                    <button className="font-semibold text-brand-700 hover:underline" onClick={() => setOpen(open === t.id ? null : t.id)}>{open === t.id ? "Hide factors" : "Show risk factors"}</button>
                    <button className="font-semibold text-slate-500 hover:underline" onClick={() => openTxn(t.id)}>Full analysis</button>
                  </div>
                </div>
              </div>
            </div>
          </Card>
        );
      })}
    </div>
  );
}
