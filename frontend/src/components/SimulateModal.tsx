import { Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { useApp } from "../context";
import { api } from "../lib/api";
import { inr, nowLocalInput } from "../lib/format";
import type { TxnDetail } from "../lib/types";
import { TransactionAnalysis } from "./TransactionDrawer";
import { PipelineTrace } from "./Live";
import { Modal } from "./ui";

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
  const { simulateOpen, setSimulateOpen, refresh, openTxn, toast, go } = useApp();
  const [f, setF] = useState({ merchant: "", amount: "", when: nowLocalInput(), category: "", location: "", type: "" });
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<TxnDetail | null>(null);

  useEffect(() => { if (simulateOpen) setF((x) => ({ ...x, when: x.when || nowLocalInput() })); }, [simulateOpen]);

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
      <p className="-mt-2 mb-4 text-sm text-slate-500">Manual entry: the event goes through the same real-time pipeline as a live feed — validation → normalisation → features → your behavioural profile → risk engine → alert engine. No bank connection involved. For a continuous feed, use <button className="font-semibold text-brand-700 hover:underline" onClick={() => { setSimulateOpen(false); go("live"); }}>Live monitoring</button>.</p>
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
          {(result.new_alerts ?? []).length > 0 && (
            <div className="mb-4 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900">
              <p className="font-semibold">{result.new_alerts!.length} alert{result.new_alerts!.length > 1 ? "s" : ""} generated</p>
              <ul className="mt-1 list-disc pl-5 text-xs">{result.new_alerts!.map((a) => <li key={a.id}>{a.title}: {a.summary}</li>)}</ul>
            </div>
          )}
          {result.pipeline && <div className="mb-4 rounded-xl bg-slate-50 p-3"><p className="label mb-2">Pipeline · {result.processing_ms?.toFixed(0)} ms</p><PipelineTrace stages={result.pipeline} /></div>}
          <TransactionAnalysis t={result} onChange={setResult} />
        </div>
      )}
    </Modal>
  );
}
