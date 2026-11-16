import { Activity, Bot, Gauge as GaugeIcon, LayoutDashboard, List, ShieldAlert, SlidersHorizontal, UserRound, ShieldCheck, Plus, Sparkles } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { SimulateModal } from "./components/SimulateModal";
import { TransactionDrawer } from "./components/TransactionDrawer";
import { UploadModal } from "./components/UploadModal";
import { AppProvider, useApp } from "./context";
import { api } from "./lib/api";
import { Assistant } from "./pages/Assistant";
import { LiveAlerts } from "./components/Live";
import { Live } from "./pages/Live";
import { Monitoring } from "./pages/Monitoring";
import { Dashboard } from "./pages/Dashboard";
import { Profile } from "./pages/Profile";
import { Review } from "./pages/Review";
import { Scoring } from "./pages/Scoring";
import { Transactions } from "./pages/Transactions";

const NAV = [
  { id: "dashboard", label: "Dashboard", short: "Home", icon: LayoutDashboard },
  { id: "live", label: "Live monitoring", short: "Live", icon: Activity },
  { id: "transactions", label: "Transactions", short: "Activity", icon: List },
  { id: "review", label: "Review", short: "Review", icon: ShieldAlert },
  { id: "profile", label: "My profile", short: "Profile", icon: UserRound },
  { id: "assistant", label: "Assistant", short: "Ask AI", icon: Bot },
  { id: "monitoring", label: "Model monitoring", short: "Model", icon: GaugeIcon },
  { id: "scoring", label: "Methodology", short: "Scoring", icon: SlidersHorizontal },
] as const;
type View = (typeof NAV)[number]["id"];
const fromHash = (): View => (NAV.find((n) => `#/${n.id}` === window.location.hash)?.id ?? "dashboard") as View;

function Shell({ view, setView }: { view: View; setView: (v: View) => void }) {
  const { refreshKey, setUploadOpen, setSimulateOpen, live } = useApp();
  const [alerts, setAlerts] = useState(0);
  useEffect(() => { api.alerts().then((a) => setAlerts(a.count + a.pattern_count)).catch(() => setAlerts(0)); }, [refreshKey]);

  return (
    <div className="min-h-full lg:pl-64">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col border-r border-slate-200/70 bg-white px-4 py-5 lg:flex">
        <div className="flex items-center gap-2.5 px-2">
          <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-brand-600 text-white"><ShieldCheck className="h-5 w-5" /></span>
          <div><p className="text-[15px] font-semibold leading-tight tracking-tight">Personal Finance AI</p><p className="text-[11px] text-slate-400">Behavioural risk monitor</p></div>
        </div>
        <nav className="mt-7 space-y-1" aria-label="Main">
          {NAV.map((n) => (
            <button key={n.id} onClick={() => setView(n.id)} className={`flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition ${view === n.id ? "bg-brand-50 text-brand-700" : "text-slate-600 hover:bg-slate-50"}`} aria-current={view === n.id ? "page" : undefined}>
              <n.icon className="h-[18px] w-[18px]" />{n.label}
              {n.id === "live" && live !== "off" && <span className={`ml-auto h-2 w-2 rounded-full ${live === "live" ? "animate-pulse bg-emerald-500" : "bg-amber-400"}`} />}
              {n.id === "review" && alerts > 0 && <span className="ml-auto rounded-full bg-rose-500 px-2 py-0.5 text-[11px] font-semibold text-white">{alerts}</span>}
            </button>
          ))}
        </nav>
        <div className="mt-auto space-y-2">
          <button className="btn btn-ghost w-full" onClick={() => setUploadOpen(true)}><Plus className="h-4 w-4" />Add data</button>
          <button className="btn btn-primary w-full" onClick={() => setSimulateOpen(true)}><Sparkles className="h-4 w-4" />Simulate transaction</button>
          <p className="px-1 pt-2 text-[11px] leading-snug text-slate-400">Flags <i>potentially</i> suspicious activity. Never confirms fraud. Your data stays on this device.</p>
        </div>
      </aside>

      <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-200/70 bg-white/90 px-4 py-3 backdrop-blur lg:hidden">
        <div className="flex items-center gap-2"><span className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600 text-white"><ShieldCheck className="h-4 w-4" /></span><span className="text-sm font-semibold">Personal Finance AI</span></div>
        <div className="flex gap-2"><button className="btn btn-ghost !px-2.5 !py-1.5" onClick={() => setUploadOpen(true)} aria-label="Add data"><Plus className="h-4 w-4" /></button><button className="btn btn-primary !px-2.5 !py-1.5" onClick={() => setSimulateOpen(true)} aria-label="Simulate transaction"><Sparkles className="h-4 w-4" /></button></div>
      </header>

      <main className="mx-auto max-w-[1180px] px-4 pb-28 pt-6 sm:px-6 lg:px-8 lg:pb-10 lg:pt-8">
        {view === "dashboard" && <Dashboard />}
        {view === "live" && <Live />}
        {view === "transactions" && <Transactions />}
        {view === "review" && <Review />}
        {view === "profile" && <Profile />}
        {view === "assistant" && <Assistant />}
        {view === "monitoring" && <Monitoring />}
        {view === "scoring" && <Scoring />}
      </main>

      <nav className="fixed inset-x-0 bottom-0 z-30 flex justify-around overflow-x-auto border-t border-slate-200 bg-white/95 px-1 pb-[env(safe-area-inset-bottom)] backdrop-blur lg:hidden" aria-label="Main">
        {NAV.map((n) => (
          <button key={n.id} onClick={() => setView(n.id)} className={`relative flex min-w-[64px] flex-1 flex-col items-center gap-0.5 py-2 text-[10px] font-medium ${view === n.id ? "text-brand-700" : "text-slate-500"}`}>
            <n.icon className="h-5 w-5" />{n.short}
            {n.id === "review" && alerts > 0 && <span className="absolute right-[22%] top-1 h-2 w-2 rounded-full bg-rose-500" />}
          </button>
        ))}
      </nav>
      <TransactionDrawer /><SimulateModal /><UploadModal /><LiveAlerts />
    </div>
  );
}

export default function App() {
  const [view, setViewState] = useState<View>(fromHash);
  const setView = useCallback((v: string) => { window.location.hash = `/${v}`; setViewState(v as View); window.scrollTo({ top: 0 }); }, []);
  useEffect(() => { const h = () => setViewState(fromHash()); window.addEventListener("hashchange", h); return () => window.removeEventListener("hashchange", h); }, []);
  return <AppProvider go={setView}><Shell view={view} setView={setView} /></AppProvider>;
}
