import { X } from "lucide-react";
import { useEffect, useState } from "react";
import { useApp } from "../context";
import { api } from "../lib/api";
import { fmtDate, hourLabel, inr } from "../lib/format";
import type { TxnDetail } from "../lib/types";
import { FeedbackButtons } from "./FeedbackButtons";
import { PipelineTrace } from "./Live";
import { Card, FactorBars, Gauge, ReasonList, RiskBadge, Spinner, StatusPill } from "./ui";
import { LEVEL_STYLE } from "../lib/risk";

export function TransactionAnalysis({ t, onChange }: { t: TxnDetail; onChange?: (t: TxnDetail) => void }) {
  const a = t.analysis;
  const flagged = t.direction === "debit" && t.risk_score >= 31;
  const s = LEVEL_STYLE[t.risk_level];
  return (
    <div className="space-y-5">
      <div className={`rounded-2xl p-4 ring-1 ring-inset ${flagged ? `${s.bg} ${s.ring}` : "bg-slate-50 ring-slate-200"}`}>
        <div className="flex items-center gap-4">
          {t.direction === "debit" ? <Gauge value={t.risk_score} size={132} label="RISK SCORE" /> : null}
          <div className="min-w-0 flex-1">
            <p className={`text-sm font-semibold ${flagged ? s.text : "text-slate-800"}`}>{a?.headline ?? "Transaction"}</p>
            <p className="mt-1 text-xs text-slate-500">
              {t.direction === "credit" ? "Incoming payments are not scored for spending risk." :
                a?.learning ? "Your baseline is still being learned, so scores are cautious." :
                flagged ? "Unusual compared with your own history. This is not a confirmation of fraud." : "Matches your normal behaviour."}
            </p>
            <div className="mt-2 flex flex-wrap gap-2"><RiskBadge score={t.risk_score} level={t.risk_level} /><StatusPill status={t.status} label={t.status_label} /></div>
          </div>
        </div>
      </div>

      {flagged && t.status !== "verified" && t.status !== "reported" && (
        <div>
          <p className="label mb-2">Was this you?</p>
          <FeedbackButtons id={t.id} onDone={onChange} />
        </div>
      )}
      {(t.status === "verified" || t.status === "reported") && (
        <p className="rounded-xl bg-slate-50 px-3 py-2 text-xs text-slate-600">
          {t.status === "verified" ? "You confirmed this transaction. It now counts as part of your normal behaviour." : "You told us you don't recognise this. It's excluded from your normal behaviour — consider contacting your bank directly."}
        </p>
      )}

      {a && a.reasons.filter((r) => r.code !== "LEARNING").length > 0 && (
        <div>
          <p className="label mb-2">Why was this flagged?</p>
          <ReasonList reasons={a.reasons} tone="alert" />
        </div>
      )}
      {t.comparison && t.comparison.rows.length > 0 && (
        <div>
          <p className="label mb-2">Behaviour comparison</p>
          <div className="divide-y divide-slate-100 rounded-xl border border-slate-100">
            {t.comparison.rows.map((r) => (
              <div key={r.label} className="flex items-center justify-between gap-3 px-3 py-2.5 text-sm">
                <div className="min-w-0"><p className="font-medium text-slate-800">{r.label}</p>{r.basis && <p className="text-[11px] text-slate-400">vs {r.basis}</p>}</div>
                <div className="text-right tabular-nums">
                  <p className="font-semibold text-slate-900">{r.unit === "inr" ? inr(Number(r.this)) : r.unit === "pct" ? `${r.this}%` : r.unit === "hour" ? hourLabel(Number(r.this)) : r.this}</p>
                  <p className="text-[11px] text-slate-500">normal: {r.unit === "inr" ? inr(Number(r.normal)) : r.normal}{r.deviation_pct !== null && <span className={`ml-1.5 font-semibold ${r.deviation_pct > 50 ? "text-rose-600" : "text-slate-600"}`}>{r.deviation_pct > 0 ? "+" : ""}{r.deviation_pct.toFixed(0)}%</span>}{r.outside && <span className="ml-1.5 font-semibold text-rose-600">outside usual</span>}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
      {a && a.positives.length > 0 && (
        <div>
          <p className="label mb-2">Why it looks normal</p>
          <ul className="space-y-1.5 text-sm text-slate-700">{a.positives.map((p) => <li key={p} className="flex gap-2"><span className="text-emerald-500">✓</span>{p}</li>)}</ul>
        </div>
      )}
      {a && t.direction === "debit" && (
        <div>
          <p className="label mb-3">Risk factors</p>
          <FactorBars factors={a.factors} />
          {a.ml_score !== null && <p className="mt-3 text-xs text-slate-500">ML cross-check (Isolation Forest): {(a.ml_score * 100).toFixed(0)} / 100 outlier score — supplementary, can only raise the score slightly.</p>}
        </div>
      )}

      {t.similar && t.similar.length > 0 && (
        <div>
          <p className="label mb-2">Similar transactions in your history</p>
          <ul className="divide-y divide-slate-100 rounded-xl border border-slate-100 text-sm">
            {t.similar.map((n) => (
              <li key={n.id} className="flex items-center justify-between gap-2 px-3 py-2">
                <span className="min-w-0"><span className="block truncate font-medium">{n.merchant} · {inr(n.amount)}</span><span className="text-xs text-slate-400">{fmtDate(n.date, true, n.has_time)} · {n.category}</span></span>
                <span className="flex flex-none items-center gap-2"><RiskBadge score={n.risk_score} level={n.risk_level} compact /><StatusPill status={n.status} label={n.status_label} /></span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {t.pipeline && t.pipeline.length > 0 && (
        <div><p className="label mb-2">Real-time pipeline ({t.processing_ms?.toFixed(0)} ms)</p><PipelineTrace stages={t.pipeline} /></div>
      )}

      <div>
        <p className="label mb-2">Details</p>
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
          {[
            ["Date", fmtDate(t.date, true, t.has_time)], ["Amount", `${t.direction === "credit" ? "+" : "-"}${inr(t.amount, true)}`],
            ["Type", t.type], ["Category", t.category], ["Location", t.location ?? "—"], ["Source", t.source],
          ].map(([k, v]) => (<div key={k}><dt className="text-xs text-slate-400">{k}</dt><dd className="font-medium text-slate-800">{v}</dd></div>))}
          <div className="col-span-2"><dt className="text-xs text-slate-400">Description</dt><dd className="font-medium text-slate-800">{t.description || t.raw_merchant}</dd></div>
        </dl>
      </div>

      <div>
        <p className="label mb-2">Merchant history</p>
        <Card className="p-3 text-sm text-slate-700">
          {t.merchant_context.previous_count === 0 ? <>First time you've transacted with <b>{t.merchant}</b>.</> :
            <><b>{t.merchant_context.previous_count}</b> earlier transaction{t.merchant_context.previous_count > 1 ? "s" : ""} · average {inr(t.merchant_context.average_amount ?? 0)} · first seen {fmtDate(t.merchant_context.first_seen)}.</>}
        </Card>
        {t.merchant_context.nearby.length > 0 && (
          <div className="mt-3">
            <p className="mb-1.5 text-xs text-slate-400">Other transactions within 6 hours</p>
            <ul className="divide-y divide-slate-100 rounded-xl border border-slate-100 text-sm">
              {t.merchant_context.nearby.map((n) => (
                <li key={n.id} className="flex items-center justify-between px-3 py-2"><span className="truncate">{n.merchant}<span className="ml-2 text-xs text-slate-400">{fmtDate(n.date, true, n.has_time)}</span></span><span className="tabular-nums font-medium">{inr(n.amount)}</span></li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}

export function TransactionDrawer() {
  const { txnId, closeTxn, refreshKey } = useApp();
  const [t, setT] = useState<TxnDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (txnId === null) return;
    let live = true;
    setErr(null);
    api.transaction(txnId).then((d) => live && setT(d)).catch((e) => live && setErr(e.message));
    return () => { live = false; };
  }, [txnId, refreshKey]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && closeTxn();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [closeTxn]);
  useEffect(() => { if (txnId === null) setT(null); }, [txnId]);

  if (txnId === null) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-label="Transaction analysis">
      <div className="anim-fade absolute inset-0 bg-slate-900/30" onClick={closeTxn} />
      <aside className="anim-slide relative flex h-full w-full max-w-[460px] flex-col bg-white shadow-2xl">
        <header className="flex items-start justify-between border-b border-slate-100 px-5 py-4">
          <div className="min-w-0">
            <p className="label">Transaction analysis</p>
            <h3 className="truncate text-lg font-semibold tracking-tight">{t ? t.merchant : "…"}</h3>
            {t && <p className="text-2xl font-semibold tabular-nums">{t.direction === "credit" ? "+" : ""}{inr(t.amount, true)}</p>}
          </div>
          <button onClick={closeTxn} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700" aria-label="Close"><X className="h-5 w-5" /></button>
        </header>
        <div className="flex-1 overflow-y-auto px-5 py-5">
          {err ? <p className="text-sm text-rose-700">{err}</p> : !t ? <Spinner /> : <TransactionAnalysis t={t} onChange={setT} />}
        </div>
      </aside>
    </div>
  );
}
