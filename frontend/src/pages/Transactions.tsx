import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Card, Empty, ErrorBox, RiskBadge, Spinner, StatusPill } from "../components/ui";
import { useApp } from "../context";
import { api } from "../lib/api";
import { fmtDate, inr } from "../lib/format";
import type { TxnPage } from "../lib/types";

const COLS: { key: string; label: string; sort?: string; cls?: string }[] = [
  { key: "date", label: "Date", sort: "date" }, { key: "merchant", label: "Merchant", sort: "merchant" },
  { key: "amount", label: "Amount", sort: "amount", cls: "text-right" }, { key: "type", label: "Type" },
  { key: "category", label: "Category", sort: "category" }, { key: "location", label: "Location" },
  { key: "risk", label: "Risk", sort: "risk" }, { key: "status", label: "Status" },
];

export function Transactions() {
  const { refreshKey, openTxn } = useApp();
  const [f, setF] = useState({ q: "", level: "", status: "", category: "", direction: "", date_from: "", date_to: "" });
  const [sort, setSort] = useState({ by: "date", order: "desc" });
  const [page, setPage] = useState(1);
  const [data, setData] = useState<TxnPage | null>(null);
  const [cats, setCats] = useState<string[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [debounced, setDebounced] = useState(f.q);

  useEffect(() => { const t = setTimeout(() => setDebounced(f.q), 250); return () => clearTimeout(t); }, [f.q]);
  useEffect(() => { api.categories().then((c) => setCats(c.categories)).catch(() => {}); }, [refreshKey]);
  useEffect(() => { setPage(1); }, [debounced, f.level, f.status, f.category, f.direction, f.date_from, f.date_to]);
  useEffect(() => {
    let live = true;
    api.transactions({ ...f, q: debounced, sort: sort.by, order: sort.order, page, page_size: 25 })
      .then((d) => { if (live) { setData(d); setErr(null); } }).catch((e) => live && setErr(e.message));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debounced, f.level, f.status, f.category, f.direction, f.date_from, f.date_to, sort, page, refreshKey]);

  const toggleSort = (s?: string) => { if (!s) return; setSort((x) => (x.by === s ? { by: s, order: x.order === "desc" ? "asc" : "desc" } : { by: s, order: "desc" })); };
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  return (
    <div className="space-y-4">
      <div><p className="label">Transactions</p><h1 className="text-2xl font-semibold tracking-tight">Every transaction, with its risk analysis</h1></div>
      <Card className="p-3">
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-6">
          <div className="relative lg:col-span-2"><Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" /><input className="input !pl-9" placeholder="Search merchant or description" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} aria-label="Search" /></div>
          <select className="input" value={f.level} onChange={(e) => setF({ ...f, level: e.target.value })} aria-label="Risk level"><option value="">All risk levels</option><option value="High,Critical">High & critical</option><option value="Medium,High,Critical">Medium and above</option><option value="Low">Low</option><option value="Medium">Medium</option><option value="High">High</option><option value="Critical">Critical</option></select>
          <select className="input" value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })} aria-label="Status"><option value="">All statuses</option><option value="needs_review">Needs review</option><option value="review_later">Review later</option><option value="verified">Confirmed by you</option><option value="reported">Not recognised</option><option value="clear">Clear</option></select>
          <select className="input" value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} aria-label="Category"><option value="">All categories</option>{cats.map((c) => <option key={c}>{c}</option>)}</select>
          <select className="input" value={f.direction} onChange={(e) => setF({ ...f, direction: e.target.value })} aria-label="Direction"><option value="">Debits & credits</option><option value="debit">Spending only</option><option value="credit">Income only</option></select>
        </div>
      </Card>

      {err ? <ErrorBox message={err} /> : !data ? <Spinner /> : (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[920px] text-sm">
              <thead className="border-b border-slate-100 bg-slate-50/70">
                <tr>{COLS.map((c) => (
                  <th key={c.key} className={`label px-4 py-3 text-left ${c.cls ?? ""}`}>
                    {c.sort ? <button className="inline-flex items-center gap-1 hover:text-slate-800" onClick={() => toggleSort(c.sort)}>{c.label}{sort.by === c.sort && (sort.order === "desc" ? <ArrowDown className="h-3 w-3" /> : <ArrowUp className="h-3 w-3" />)}</button> : c.label}
                  </th>))}</tr>
              </thead>
              <tbody>
                {data.items.map((t) => (
                  <tr key={t.id} onClick={() => openTxn(t.id)} className="cursor-pointer border-b border-slate-50 transition hover:bg-indigo-50/40" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && openTxn(t.id)}>
                    <td className="whitespace-nowrap px-4 py-3 text-slate-600">{fmtDate(t.date, true, t.has_time)}</td>
                    <td className="px-4 py-3 font-medium text-slate-900">{t.merchant}</td>
                    <td className={`whitespace-nowrap px-4 py-3 text-right tabular-nums font-semibold ${t.direction === "credit" ? "text-emerald-600" : "text-slate-900"}`}>{t.direction === "credit" ? "+" : ""}{inr(t.amount, true)}</td>
                    <td className="px-4 py-3 text-slate-600">{t.type}</td>
                    <td className="px-4 py-3 text-slate-600">{t.category}</td>
                    <td className="px-4 py-3 text-slate-500">{t.location ?? "—"}</td>
                    <td className="px-4 py-3">{t.direction === "debit" ? <RiskBadge score={t.risk_score} level={t.risk_level} /> : <span className="text-xs text-slate-400">n/a</span>}</td>
                    <td className="px-4 py-3"><StatusPill status={t.status} label={t.status_label} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {data.items.length === 0 && <Empty title="No transactions match these filters">Try clearing a filter or searching for a different merchant.</Empty>}
          </div>
          <div className="flex items-center justify-between border-t border-slate-100 px-4 py-3 text-sm text-slate-500">
            <span>{data.total.toLocaleString()} transactions</span>
            <div className="flex items-center gap-2">
              <button className="btn btn-ghost !px-2 !py-1" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label="Previous page"><ChevronLeft className="h-4 w-4" /></button>
              <span className="tabular-nums">Page {page} of {pages}</span>
              <button className="btn btn-ghost !px-2 !py-1" disabled={page >= pages} onClick={() => setPage(page + 1)} aria-label="Next page"><ChevronRight className="h-4 w-4" /></button>
            </div>
          </div>
        </Card>
      )}
    </div>
  );
}
