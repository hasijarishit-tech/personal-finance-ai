import { Activity, AlertTriangle, Pause, Play, Square, X } from "lucide-react";
import { useEffect, useState } from "react";
import { LIVE_INTERVAL_MS, useApp } from "../context";
import { fmtDate, inr } from "../lib/format";
import { LEVEL_STYLE } from "../lib/risk";
import type { RiskLevel, Stage, TxnDetail } from "../lib/types";
import { FeedbackButtons } from "./FeedbackButtons";
import { Card, ReasonList, RiskBadge } from "./ui";

export const statusText = (level: RiskLevel) =>
  level === "Low" ? "Normal" : level === "Medium" ? "Unusual" : "Potentially Suspicious";

function LiveDot({ state }: { state: "off" | "live" | "paused" }) {
  return (
    <span className="relative inline-flex h-2.5 w-2.5">
      {state === "live" && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />}
      <span className={`relative inline-flex h-2.5 w-2.5 rounded-full ${state === "live" ? "bg-emerald-500" : state === "paused" ? "bg-amber-400" : "bg-slate-300"}`} />
    </span>
  );
}

export function PipelineTrace({ stages }: { stages: Stage[] }) {
  return (
    <ol className="space-y-1.5">
      {stages.map((s, i) => (
        <li key={i} className="flex items-start gap-2 text-xs">
          <span className="mt-0.5 flex h-4 w-4 flex-none items-center justify-center rounded-full bg-emerald-100 text-[10px] font-bold text-emerald-700">{i + 1}</span>
          <span className="min-w-0 flex-1"><span className="font-semibold text-slate-700">{s.stage}</span> <span className="text-slate-500">{s.detail}</span></span>
          <span className="flex-none tabular-nums text-slate-400">{s.ms} ms</span>
        </li>
      ))}
    </ol>
  );
}

/** Live monitoring control + last transaction + risk + status. Used on the dashboard and the Live page. */
export function LiveMonitorCard({ expanded = false }: { expanded?: boolean }) {
  const { live, startLive, pauseLive, resumeLive, stopLive, liveEvents, liveCount, liveBusy, openTxn } = useApp();
  const last = liveEvents[0];
  const [secs, setSecs] = useState(LIVE_INTERVAL_MS / 1000);
  useEffect(() => {
    if (live !== "live") return;
    setSecs(LIVE_INTERVAL_MS / 1000);
    const id = window.setInterval(() => setSecs((s) => (s <= 1 ? LIVE_INTERVAL_MS / 1000 : s - 1)), 1000);
    return () => window.clearInterval(id);
  }, [live, liveCount]);
  const st = last ? LEVEL_STYLE[last.risk_level] : null;

  return (
    <Card className={`overflow-hidden ${live === "live" ? "ring-1 ring-emerald-200" : ""}`}>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-3.5">
        <div className="flex items-center gap-2.5">
          <LiveDot state={live} />
          <span className="text-xs font-bold uppercase tracking-[0.14em] text-slate-700">
            Live monitoring {live === "live" ? <span className="text-emerald-600">●</span> : live === "paused" ? <span className="text-amber-500">paused</span> : <span className="text-slate-400">off</span>}
          </span>
        </div>
        <div className="flex gap-2">
          {live === "off" && <button className="btn btn-primary" onClick={startLive}><Play className="h-4 w-4" />Start live monitoring</button>}
          {live === "live" && <button className="btn btn-ghost" onClick={pauseLive}><Pause className="h-4 w-4" />Pause</button>}
          {live === "paused" && <button className="btn btn-primary" onClick={resumeLive}><Play className="h-4 w-4" />Resume</button>}
          {live !== "off" && <button className="btn btn-ghost text-slate-500" onClick={stopLive} aria-label="Stop monitoring"><Square className="h-4 w-4" />Stop</button>}
        </div>
      </div>

      {!last ? (
        <div className="px-5 py-8 text-center">
          <Activity className="mx-auto h-6 w-6 text-slate-300" />
          <p className="mt-2 text-sm font-medium text-slate-700">{live === "live" ? "Waiting for the first transaction…" : "Monitoring is off"}</p>
          <p className="mx-auto mt-1 max-w-sm text-xs text-slate-500">Starts a simulated feed — one transaction every few seconds goes through validation, feature engineering, your behavioural profile, the risk engine and the alert engine. No bank connection involved.</p>
        </div>
      ) : (
        <div className="grid gap-4 px-5 py-4 sm:grid-cols-3">
          <div><p className="label">Last transaction</p><button onClick={() => openTxn(last.id)} className="mt-1.5 text-left hover:opacity-80"><p className="text-2xl font-semibold tabular-nums tracking-tight">{inr(last.amount)}</p><p className="text-sm text-slate-600">{last.merchant}</p><p className="text-[11px] text-slate-400">{fmtDate(last.date, true, last.has_time)}</p></button></div>
          <div><p className="label">Risk</p><p className="mt-1.5 text-3xl font-semibold tabular-nums tracking-tight" style={{ color: st!.hex }}>{last.risk_score}<span className="text-base font-medium text-slate-400"> / 100</span></p><div className="mt-1"><RiskBadge score={last.risk_score} level={last.risk_level} compact /></div></div>
          <div><p className="label">Status</p><p className={`mt-1.5 text-base font-semibold ${st!.text}`}>{statusText(last.risk_level)}</p><p className="mt-1 text-[11px] text-slate-500">{last.processing_ms !== undefined ? `Processed in ${last.processing_ms.toFixed(0)} ms` : ""}</p></div>
        </div>
      )}

      {live !== "off" && (
        <div className="flex items-center justify-between border-t border-slate-100 bg-slate-50/60 px-5 py-2 text-[11px] text-slate-500">
          <span>{liveCount} processed this session{liveBusy ? " · analysing…" : ""}</span>
          <span>{live === "live" ? `next transaction in ${secs}s` : "feed paused"}</span>
        </div>
      )}

      {expanded && last && (
        <div className="grid gap-5 border-t border-slate-100 p-5 lg:grid-cols-2">
          <div>
            <p className="label mb-2">Why this score</p>
            {last.analysis && last.analysis.reasons.filter((r) => r.code !== "LEARNING").length > 0
              ? <ReasonList reasons={last.analysis.reasons.slice(0, 5)} tone={last.risk_score >= 61 ? "alert" : "neutral"} />
              : <p className="text-sm text-slate-500">Consistent with your usual behaviour.</p>}
          </div>
          <div><p className="label mb-2">Pipeline for this event</p>{last.pipeline ? <PipelineTrace stages={last.pipeline} /> : null}</div>
        </div>
      )}
    </Card>
  );
}

export function LiveFeed({ onlyLast = 8 }: { onlyLast?: number }) {
  const { liveEvents, openTxn } = useApp();
  if (liveEvents.length === 0) return null;
  return (
    <Card className="p-4">
      <p className="label mb-2">Transaction feed</p>
      <ul className="divide-y divide-slate-100">
        {liveEvents.slice(0, onlyLast).map((t) => (
          <li key={t.id} className="anim-rise">
            <button onClick={() => openTxn(t.id)} className="flex w-full items-center justify-between gap-3 py-2.5 text-left hover:opacity-80">
              <span className="min-w-0"><span className="block truncate text-sm font-medium">{t.merchant} · {inr(t.amount)}</span><span className="block truncate text-xs text-slate-500">{t.top_reasons[0] ?? "Consistent with your usual behaviour"}</span></span>
              <RiskBadge score={t.risk_score} level={t.risk_level} compact />
            </button>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** Immediate in-app alerts for High / Critical live transactions and pattern alerts. */
export function LiveAlerts() {
  const { liveAlerts, patternPopups, dismissLiveAlert, dismissPatternPopup, openTxn, go, refresh } = useApp();
  if (!liveAlerts.length && !patternPopups.length) return null;
  return (
    <div className="pointer-events-none fixed left-1/2 top-3 z-[70] flex w-[min(94vw,440px)] -translate-x-1/2 flex-col gap-3 lg:left-auto lg:right-6 lg:translate-x-0" aria-live="assertive">
      {liveAlerts.map(({ key, txn }) => {
        const s = LEVEL_STYLE[txn.risk_level];
        const reasons = (txn.analysis?.reasons ?? []).filter((r) => r.code !== "LEARNING").slice(0, 4);
        return (
          <div key={key} className="anim-slide pointer-events-auto overflow-hidden rounded-2xl border border-rose-200 bg-white shadow-2xl" role="alert">
            <div className="flex items-start gap-3 bg-gradient-to-r from-rose-50 to-white p-4">
              <span className="flex h-9 w-9 flex-none items-center justify-center rounded-xl bg-rose-100 text-rose-600"><AlertTriangle className="h-5 w-5" /></span>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold text-slate-900">Potentially suspicious transaction</p>
                <p className="mt-0.5 text-2xl font-semibold tabular-nums">{inr(txn.amount)} <span className="text-base font-medium text-slate-500">{txn.merchant}</span></p>
                <p className={`text-sm font-semibold ${s.text}`}>Risk score: {txn.risk_score}/100 · {txn.risk_level}</p>
              </div>
              <button className="rounded-lg p-1 text-slate-400 hover:bg-slate-100" onClick={() => dismissLiveAlert(key)} aria-label="Dismiss"><X className="h-4 w-4" /></button>
            </div>
            <div className="px-4 pb-4 pt-1">
              <p className="label mb-1.5">Why?</p>
              <ReasonList reasons={reasons} tone="alert" />
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <FeedbackButtons id={txn.id} size="sm" onDone={() => { dismissLiveAlert(key); refresh(); }} />
                <button className="text-xs font-semibold text-brand-700 hover:underline" onClick={() => openTxn(txn.id)}>Full analysis</button>
              </div>
            </div>
          </div>
        );
      })}
      {patternPopups.map(({ key, alert }) => (
        <div key={key} className="anim-slide pointer-events-auto rounded-2xl border border-amber-200 bg-amber-50/95 p-4 shadow-xl" role="alert">
          <div className="flex items-start justify-between gap-2">
            <div><p className="text-sm font-semibold text-amber-900">{alert.title}</p><p className="mt-1 text-sm text-amber-900/80">{alert.summary}</p></div>
            <button className="rounded-lg p-1 text-amber-700/60 hover:bg-amber-100" onClick={() => dismissPatternPopup(key)} aria-label="Dismiss"><X className="h-4 w-4" /></button>
          </div>
          <button className="mt-2 text-xs font-semibold text-amber-900 hover:underline" onClick={() => { dismissPatternPopup(key); go("review"); }}>Open in Review →</button>
        </div>
      ))}
    </div>
  );
}
