import { Radio, Send, Zap } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useApp } from "../context";
import { api } from "../lib/api";
import { inr, nowLocalInput } from "../lib/format";
import type { TxnDetail } from "../lib/types";
import { TransactionAnalysis } from "./TransactionDrawer";
import { Modal, RiskBadge } from "./ui";

const CATEGORIES = ["", "Groceries", "Dining", "Transport", "Fuel", "Shopping", "Entertainment", "Utilities", "Rent", "Subscriptions", "Health", "Travel", "Cash Withdrawal", "Transfers", "Education", "Insurance", "Investments", "Electronics", "Jewellery", "Other"];
const TYPES = ["", "UPI", "Card", "Net Banking", "ATM", "Auto-debit", "Transfer"];

const atHour = (h: number, m = 0) => {
  const d = new Date();
  d.setHours(h, m, 0, 0);
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 16);
};

const PRESETS = [
  { label: "Everyday lunch", merchant: "Swiggy", amount: "380", when: () => atHour(13, 10), category: "", location: "Bengaluru" },
  { label: "2:47 AM electronics, new store", merchant: "XYZ Store", amount: "8999", when: () => atHour(2, 47), category: "Electronics", location: "Online" },
  { label: "Overseas jewellery", merchant: "Luxe Jewellers Dubai", amount: "64500", when: () => atHour(3, 12), category: "Jewellery", location: "Dubai" },
];

export function SimulateModal() {
  const { simulateOpen, setSimulateOpen, refresh, openTxn, toast } = useApp();
  const [tab, setTab] = useState<"single" | "stream">("single");
  const [f, setF] = useState({ merchant: "", amount: "", when: nowLocalInput(), category: "", location: "", type: "" });
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<TxnDetail | null>(null);
  const [feed, setFeed] = useState<TxnDetail[]>([]);
  const [live, setLive] = useState(false);
  const timer = useRef<number | null>(null);

  useEffect(() => { if (simulateOpen) setF((x) => ({ ...x, when: x.when || nowLocalInput() })); else setLive(false); }, [simulateOpen]);

  useEffect(() => {
    if (!live) { if (timer.current) window.clearInterval(timer.current); return; }
    const tick = async () => {
      try {
        const t = await api.streamNext();
        setFeed((x) => [t, ...x].slice(0, 8));
        refresh();
      } catch (e) { toast((e as Error).message, "error"); setLive(false); }
    };
    tick();
    timer.current = window.setInterval(tick, 3500);
    return () => { if (timer.current) window.clearInterval(timer.current); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const amount = Number(f.amount);
    if (!f.merchant.trim()) return toast("Enter a merchant name.", "error");
    if (!(amount > 0)) return toast("Enter an amount greater than zero.", "error");
    setBusy(true);
    try {
      const t = await api.simulate({ merchant: f.merchant.trim(), amount, datetime: f.when || undefined, category: f.category || undefined, location: f.location || undefined, type: f.type || undefined });
      setResult(t);
      refresh();
    } catch (err) { toast((err as Error).message, "error"); }
    finally { setBusy(false); }
  };

  return (
    <Modal open={simulateOpen} onClose={() => setSimulateOpen(false)} title="Simulate a new transaction" wide>
      <p className="-mt-2 mb-4 text-sm text-slate-500">Send a transaction through the live ingestion → behavioural engine → risk engine pipeline. No bank connection involved.</p>
      <div className="mb-4 inline-flex rounded-xl bg-slate-100 p-1 text-sm font-semibold">
        {([["single", "Single transaction", Send], ["stream", "Live stream", Radio]] as const).map(([k, label, Icon]) => (
          <button key={k} onClick={() => setTab(k)} className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 ${tab === k ? "bg-white shadow-sm text-slate-900" : "text-slate-500"}`}><Icon className="h-3.5 w-3.5" />{label}</button>
        ))}
      </div>

      {tab === "single" && (
        <>
          <div className="mb-3 flex flex-wrap gap-2">
            {PRESETS.map((p) => (
              <button key={p.label} type="button" className="btn btn-soft px-3 py-1.5 text-xs" onClick={() => { setF({ merchant: p.merchant, amount: p.amount, when: p.when(), category: p.category, location: p.location, type: "" }); setResult(null); }}>
                <Zap className="h-3 w-3" />{p.label}
              </button>
            ))}
          </div>
          <form onSubmit={submit} className="grid grid-cols-2 gap-3">
            <label className="col-span-2 sm:col-span-1"><span className="label">Merchant</span><input className="input mt-1" value={f.merchant} onChange={(e) => setF({ ...f, merchant: e.target.value })} placeholder="e.g. XYZ Store" required /></label>
            <label className="col-span-2 sm:col-span-1"><span className="label">Amount (₹)</span><input className="input mt-1" type="number" min="0.01" step="0.01" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} placeholder="8999" required /></label>
            <label><span className="label">Date & time</span><input className="input mt-1" type="datetime-local" value={f.when} onChange={(e) => setF({ ...f, when: e.target.value })} /></label>
            <label><span className="label">Category</span>
              <select className="input mt-1" value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>{CATEGORIES.map((c) => <option key={c} value={c}>{c || "Auto-detect"}</option>)}</select></label>
            <label><span className="label">Location (optional)</span><input className="input mt-1" value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} placeholder="Bengaluru" /></label>
            <label><span className="label">Payment type</span>
              <select className="input mt-1" value={f.type} onChange={(e) => setF({ ...f, type: e.target.value })}>{TYPES.map((c) => <option key={c} value={c}>{c || "Auto-detect"}</option>)}</select></label>
            <div className="col-span-2 flex justify-end"><button className="btn btn-primary" disabled={busy}>{busy ? "Assessing…" : "Assess risk"}</button></div>
          </form>
          {result && (
            <div className="anim-rise mt-5 border-t border-slate-100 pt-5">
              <div className="mb-3 flex items-center justify-between">
                <p className="text-sm font-semibold">Real-time assessment · {result.merchant} · {inr(result.amount)}</p>
                <button className="btn btn-ghost px-3 py-1.5 text-xs" onClick={() => { setSimulateOpen(false); openTxn(result.id); }}>Open in drawer</button>
              </div>
              <TransactionAnalysis t={result} onChange={setResult} />
            </div>
          )}
        </>
      )}

      {tab === "stream" && (
        <div>
          <div className="flex items-center justify-between rounded-xl bg-slate-50 p-3">
            <p className="text-sm text-slate-600">Simulates a bank pushing a new transaction every few seconds. Most are routine; some are deliberately unusual.</p>
            <button className={`btn ml-3 flex-none ${live ? "bg-rose-600 text-white hover:bg-rose-700" : "btn-primary"}`} onClick={() => setLive(!live)}>{live ? "Stop" : "Start stream"}</button>
          </div>
          <ul className="mt-3 space-y-2">
            {feed.length === 0 && <li className="py-8 text-center text-sm text-slate-400">No events yet.</li>}
            {feed.map((t) => (
              <li key={t.id} className="anim-rise">
                <button onClick={() => { setSimulateOpen(false); openTxn(t.id); }} className="flex w-full items-center justify-between gap-3 rounded-xl border border-slate-100 px-3 py-2.5 text-left hover:bg-slate-50">
                  <span className="min-w-0"><span className="block truncate text-sm font-medium">{t.merchant} · {inr(t.amount)}</span><span className="block truncate text-xs text-slate-500">{t.top_reasons[0] ?? "Consistent with your usual behaviour"}</span></span>
                  <RiskBadge score={t.risk_score} level={t.risk_level} compact />
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Modal>
  );
}
