import { Send, ShieldCheck, Sparkles } from "lucide-react";
import { Fragment, useEffect, useRef, useState } from "react";
import { Card } from "../components/ui";
import { useApp } from "../context";
import { api } from "../lib/api";

interface Msg { role: "user" | "ai"; text: string; note?: string; suggestions?: string[] }

function Inline({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*|\*[^*]+\*)/g);
  return <>{parts.map((p, i) => p.startsWith("**") ? <b key={i} className="font-semibold text-slate-900">{p.slice(2, -2)}</b> : p.startsWith("*") && p.length > 2 ? <i key={i}>{p.slice(1, -1)}</i> : <Fragment key={i}>{p}</Fragment>)}</>;
}
function Rich({ text }: { text: string }) {
  return (
    <div className="space-y-1 text-sm leading-relaxed text-slate-700">
      {text.split("\n").map((l, i) => l.trim() === "" ? <div key={i} className="h-1.5" /> :
        l.startsWith("    ↳") ? <p key={i} className="ml-5 text-xs text-slate-500"><Inline text={l.trim()} /></p> :
        l.startsWith("•") ? <p key={i} className="flex gap-2"><span className="text-brand-500">•</span><span><Inline text={l.slice(1).trim()} /></span></p> :
        <p key={i}><Inline text={l} /></p>)}
    </div>
  );
}

const STARTERS = ["Show me suspicious transactions", "Why did I spend more this month?", "What are my biggest spending categories?", "Which merchants have I never used before?", "Do I have any recurring subscriptions?", "What were my largest unusual transactions?", "How has my spending changed over the last 3 months?"];

export function Assistant() {
  const { toast } = useApp();
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs, busy]);

  const ask = async (text: string) => {
    const question = text.trim();
    if (!question || busy) return;
    setMsgs((m) => [...m, { role: "user", text: question }]);
    setQ(""); setBusy(true);
    try {
      const r = await api.ask(question);
      setMsgs((m) => [...m, { role: "ai", text: r.answer, note: r.source_note, suggestions: r.suggestions }]);
    } catch (e) { toast((e as Error).message, "error"); } finally { setBusy(false); }
  };

  return (
    <div className="mx-auto flex h-[calc(100vh-9rem)] max-w-3xl flex-col lg:h-[calc(100vh-5rem)]">
      <div className="mb-3"><p className="label">AI financial assistant</p><h1 className="text-2xl font-semibold tracking-tight">Ask about your money</h1></div>
      <Card className="flex min-h-0 flex-1 flex-col">
        <div className="flex-1 space-y-4 overflow-y-auto p-4 sm:p-5">
          {msgs.length === 0 && (
            <div className="py-6 text-center">
              <span className="mx-auto flex h-11 w-11 items-center justify-center rounded-2xl bg-brand-50 text-brand-600"><Sparkles className="h-5 w-5" /></span>
              <p className="mt-3 text-sm font-semibold">What would you like to know?</p>
              <p className="mx-auto mt-1 max-w-md text-xs text-slate-500">Answers are computed from your uploaded transactions only. If something can't be derived from your data, I'll say so rather than guess.</p>
              <div className="mt-4 flex flex-wrap justify-center gap-2">{STARTERS.map((s) => <button key={s} className="btn btn-soft px-3 py-1.5 text-xs" onClick={() => ask(s)}>{s}</button>)}</div>
            </div>
          )}
          {msgs.map((m, i) => m.role === "user" ? (
            <div key={i} className="flex justify-end"><div className="anim-rise max-w-[85%] rounded-2xl rounded-br-md bg-brand-600 px-4 py-2.5 text-sm text-white">{m.text}</div></div>
          ) : (
            <div key={i} className="anim-rise flex gap-3">
              <span className="mt-0.5 flex h-7 w-7 flex-none items-center justify-center rounded-full bg-brand-50 text-brand-600"><Sparkles className="h-3.5 w-3.5" /></span>
              <div className="min-w-0 max-w-[92%] rounded-2xl rounded-tl-md bg-slate-50 px-4 py-3">
                <Rich text={m.text} />
                {m.note && <p className="mt-2 border-t border-slate-200/70 pt-2 text-[11px] text-slate-400">{m.note}</p>}
                {m.suggestions && m.suggestions.length > 0 && <div className="mt-2 flex flex-wrap gap-1.5">{m.suggestions.slice(0, 4).map((s) => <button key={s} className="rounded-full bg-white px-2.5 py-1 text-xs font-medium text-brand-700 ring-1 ring-inset ring-brand-100 hover:bg-brand-50" onClick={() => ask(s)}>{s}</button>)}</div>}
              </div>
            </div>
          ))}
          {busy && <p className="text-xs text-slate-400">Looking at your transactions…</p>}
          <div ref={end} />
        </div>
        <form onSubmit={(e) => { e.preventDefault(); ask(q); }} className="border-t border-slate-100 p-3">
          <div className="flex gap-2"><input className="input" placeholder="Ask about your spending, merchants, subscriptions or alerts…" value={q} onChange={(e) => setQ(e.target.value)} maxLength={500} aria-label="Question" /><button className="btn btn-primary" disabled={busy || !q.trim()} aria-label="Send"><Send className="h-4 w-4" /></button></div>
          <p className="mt-2 flex items-center gap-1.5 text-[11px] text-slate-400"><ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />Runs locally on your data — nothing is sent to an external AI service.</p>
        </form>
      </Card>
    </div>
  );
}
