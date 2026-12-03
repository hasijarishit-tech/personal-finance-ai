import { Banknote, Cable } from "lucide-react";
import { LiveFeed, LiveMonitorCard } from "../components/Live";
import { Card } from "../components/ui";
import { useApp } from "../context";

export function Live() {
  const { liveCount, liveAlerts } = useApp();
  return (
    <div className="space-y-5">
      <div>
        <p className="label">Real-time</p>
        <h1 className="text-2xl font-semibold tracking-tight">Live transaction monitoring</h1>
        <p className="mt-1 max-w-2xl text-sm text-slate-500">A simulated feed that shows what a bank integration would look like. Every event is scored the moment it arrives, the dashboard updates, and risky ones raise an alert straight away.</p>
      </div>
      <LiveMonitorCard expanded />
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2"><LiveFeed onlyLast={10} /></div>
        <div className="space-y-4">
          <Card className="p-4"><p className="label">This session</p><p className="mt-2 text-3xl font-semibold tracking-tight">{liveCount}</p><p className="text-xs text-slate-500">transactions processed · {liveAlerts.length} alert{liveAlerts.length === 1 ? "" : "s"} awaiting your answer</p></Card>
          <Card className="p-4 text-xs leading-relaxed text-slate-600">
            <p className="flex items-center gap-1.5 text-sm font-semibold text-slate-800"><Cable className="h-4 w-4 text-brand-600" />How a real feed would connect</p>
            <p className="mt-2">The simulator emits the same event shape as <code className="rounded bg-slate-100 px-1">POST /api/ingest/events</code>. A bank/aggregator webhook, a Kafka consumer or a payment-processor callback only needs to deliver those events — the validation, behavioural engine and alert engine do not change.</p>
            <p className="mt-2 flex items-start gap-1.5"><Banknote className="mt-0.5 h-3.5 w-3.5 flex-none text-slate-400" />No bank integration or credentials exist in this app. Events here are synthetic.</p>
          </Card>
        </div>
      </div>
    </div>
  );
}
