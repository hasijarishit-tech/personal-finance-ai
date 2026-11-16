import { CheckCircle2, FileUp, ShieldCheck, Trash2 } from "lucide-react";
import { useRef, useState } from "react";
import { useApp } from "../context";
import { api } from "../lib/api";
import type { IngestSummary } from "../lib/types";
import { Modal } from "./ui";

export function UploadModal() {
  const { uploadOpen, setUploadOpen, refresh, toast, go } = useApp();
  const [file, setFile] = useState<File | null>(null);
  const [replace, setReplace] = useState(true);
  const [busy, setBusy] = useState(false);
  const [report, setReport] = useState<IngestSummary | null>(null);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const done = (r: IngestSummary) => { setReport(r); setFile(null); refresh(); go("dashboard"); };
  const run = async (fn: () => Promise<IngestSummary>) => {
    setBusy(true); setReport(null);
    try { done(await fn()); } catch (e) { toast((e as Error).message, "error"); } finally { setBusy(false); }
  };

  return (
    <Modal open={uploadOpen} onClose={() => { setUploadOpen(false); setReport(null); }} title="Add transactions">
      <div
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); const f = e.dataTransfer.files?.[0]; if (f) setFile(f); }}
        onClick={() => input.current?.click()}
        className={`flex cursor-pointer flex-col items-center rounded-2xl border-2 border-dashed px-4 py-8 text-center transition ${drag ? "border-brand-500 bg-brand-50" : "border-slate-200 hover:border-slate-300 hover:bg-slate-50"}`}
      >
        <FileUp className="h-7 w-7 text-brand-600" />
        <p className="mt-2 text-sm font-semibold">{file ? file.name : "Drop a bank or card statement CSV here"}</p>
        <p className="mt-0.5 text-xs text-slate-500">{file ? `${(file.size / 1024).toFixed(0)} KB` : "or click to browse · columns are detected automatically"}</p>
        <input ref={input} type="file" accept=".csv,text/csv" hidden onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      </div>

      <div className="mt-4 flex flex-col gap-2 text-sm">
        <label className="flex items-center gap-2"><input type="radio" checked={replace} onChange={() => setReplace(true)} /> Replace my current data</label>
        <label className="flex items-center gap-2"><input type="radio" checked={!replace} onChange={() => setReplace(false)} /> Add to existing data <span className="text-xs text-slate-400">(duplicates are skipped)</span></label>
      </div>
      <button className="btn btn-primary mt-4 w-full" disabled={!file || busy} onClick={() => file && run(() => api.uploadCsv(file, replace))}>{busy ? "Processing…" : "Upload & analyse"}</button>

      {report && (
        <div className="anim-rise mt-4 rounded-xl bg-emerald-50 p-3 text-sm text-emerald-900">
          <p className="flex items-center gap-1.5 font-semibold"><CheckCircle2 className="h-4 w-4" /> Imported {report.accepted.toLocaleString()} transactions</p>
          <p className="mt-1 text-xs">Read {report.rows_read.toLocaleString()} rows · {report.duplicates_skipped} duplicates skipped · {report.rejected} rejected · {report.scored.toLocaleString()} risk-scored</p>
          {report.warnings.map((w) => <p key={w} className="mt-1 text-xs text-amber-800">⚠ {w}</p>)}
          {report.rejected_rows.length > 0 && <ul className="mt-2 list-disc pl-5 text-xs text-amber-900">{report.rejected_rows.slice(0, 5).map((r) => <li key={r.row}>Row {r.row}: {r.reason}</li>)}</ul>}
        </div>
      )}

      <div className="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-4">
        <button className="btn btn-soft" disabled={busy} onClick={() => run(api.loadSample)}>Load sample dataset</button>
        <button className="btn btn-ghost text-rose-700" disabled={busy} onClick={async () => { if (window.confirm("Delete all transactions from this app?")) { await api.clearData(); refresh(); toast("All data cleared.", "success"); } }}><Trash2 className="h-4 w-4" />Clear data</button>
      </div>
      <p className="mt-4 flex items-start gap-2 text-xs text-slate-500"><ShieldCheck className="mt-0.5 h-4 w-4 flex-none text-emerald-600" />Your data stays on this machine. We never ask for bank passwords, UPI PINs, card CVVs or any login credentials — only the transactions in your file.</p>
    </Modal>
  );
}
