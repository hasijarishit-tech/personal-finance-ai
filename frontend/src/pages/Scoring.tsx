import { RotateCcw } from "lucide-react";
import { useEffect, useState } from "react";
import { Card, ErrorBox, Spinner } from "../components/ui";
import { useApp } from "../context";
import { api } from "../lib/api";
import { FACTOR_COLORS, LEVEL_STYLE } from "../lib/risk";
import type { RiskLevel, Scoring as S } from "../lib/types";

export function Scoring() {
  const { refresh, toast } = useApp();
  const [cfg, setCfg] = useState<S | null>(null);
  const [raw, setRaw] = useState<Record<string, number>>({});
  const [extra, setExtra] = useState({ curve_exponent: 1.6, alert_threshold: 61, ml_blend: 0.15, ml_enabled: true });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = (c: S) => {
    setCfg(c);
    setRaw(Object.fromEntries(Object.entries(c.weights).map(([k, v]) => [k, Math.round(v * 100)])));
    setExtra({ curve_exponent: c.curve_exponent, alert_threshold: c.alert_threshold, ml_blend: c.ml_blend, ml_enabled: c.ml_enabled });
  };
  useEffect(() => { api.scoring().then(load).catch((e) => setErr(e.message)); }, []);

  if (err) return <ErrorBox message={err} />;
  if (!cfg) return <Spinner />;
  const total = Object.values(raw).reduce((a, b) => a + b, 0) || 1;

  const apply = async () => {
    if (total <= 0) return toast("At least one weight must be above zero.", "error");
    setBusy(true);
    try {
      const c = await api.updateScoring({ weights: Object.fromEntries(Object.entries(raw).map(([k, v]) => [k, v / total])), ...extra });
      load(c); refresh(); toast(`Weights saved — ${c.rescored?.toLocaleString()} transactions re-scored.`, "success");
    } catch (e) { toast((e as Error).message, "error"); } finally { setBusy(false); }
  };
  const reset = async () => { setBusy(true); try { const c = await api.resetScoring(); load(c); refresh(); toast("Restored default scoring.", "success"); } finally { setBusy(false); } };

  return (
    <div className="space-y-6">
      <div><p className="label">Scoring methodology</p><h1 className="text-2xl font-semibold tracking-tight">How every risk score is calculated</h1>
        <p className="mt-1 max-w-2xl text-sm text-slate-500">Transparent and adjustable. Six behavioural signals, each between 0 and 1, are combined with these weights. Nothing here is random, and nothing claims to prove fraud.</p></div>

      <Card className="p-5">
        <p className="label mb-2">Formula</p>
        <pre className="overflow-x-auto rounded-xl bg-slate-900 p-4 text-[13px] leading-relaxed text-slate-100">{`weighted = Σ weightᵢ × signalᵢ          (signals: amount, merchant, category, time, velocity, deviation)
risk     = 100 × (1 − (1 − weighted)^${extra.curve_exponent.toFixed(1)})      ← calibration curve
risk    ×= 0.4 + 0.6 × baseline_confidence   ← cautious while your baseline is still learning
risk     = max(risk, (1−b)·risk + b·ML)      ← Isolation Forest may nudge the score up, never down`}</pre>
      </Card>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="p-5 lg:col-span-2">
          <p className="label mb-4">Component weights</p>
          <div className="space-y-5">
            {cfg.components.map((c) => (
              <div key={c.key}>
                <div className="flex items-baseline justify-between"><span className="text-sm font-semibold" style={{ color: FACTOR_COLORS[c.key] }}>{c.label}</span>
                  <span className="text-sm tabular-nums"><b>{((raw[c.key] / total) * 100).toFixed(0)}%</b> <span className="text-xs text-slate-400">default {(cfg.defaults[c.key] * 100).toFixed(0)}%</span></span></div>
                <input type="range" min={0} max={60} value={raw[c.key]} onChange={(e) => setRaw({ ...raw, [c.key]: Number(e.target.value) })} className="mt-1 w-full" style={{ accentColor: FACTOR_COLORS[c.key] }} aria-label={`${c.label} weight`} />
                <p className="text-xs text-slate-500">{c.description}</p>
              </div>
            ))}
          </div>
        </Card>
        <div className="space-y-4">
          <Card className="p-5">
            <p className="label mb-3">Tuning</p>
            <label className="block text-sm"><span className="flex justify-between"><span>Curve exponent</span><b className="tabular-nums">{extra.curve_exponent.toFixed(1)}</b></span><input type="range" min={1} max={3} step={0.1} className="mt-1 w-full accent-indigo-600" value={extra.curve_exponent} onChange={(e) => setExtra({ ...extra, curve_exponent: Number(e.target.value) })} /></label>
            <label className="mt-4 block text-sm"><span className="flex justify-between"><span>Review queue threshold</span><b className="tabular-nums">{extra.alert_threshold}</b></span><input type="range" min={31} max={90} className="mt-1 w-full accent-indigo-600" value={extra.alert_threshold} onChange={(e) => setExtra({ ...extra, alert_threshold: Number(e.target.value) })} /></label>
            <label className="mt-4 block text-sm"><span className="flex justify-between"><span>ML (Isolation Forest) influence</span><b className="tabular-nums">{Math.round(extra.ml_blend * 100)}%</b></span><input type="range" min={0} max={0.5} step={0.05} className="mt-1 w-full accent-indigo-600" value={extra.ml_blend} onChange={(e) => setExtra({ ...extra, ml_blend: Number(e.target.value) })} /></label>
            <label className="mt-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={extra.ml_enabled} onChange={(e) => setExtra({ ...extra, ml_enabled: e.target.checked })} />Enable ML cross-check</label>
          </Card>
          <Card className="p-5">
            <p className="label mb-3">Risk levels</p>
            <ul className="space-y-1.5 text-sm">{cfg.levels.map((l) => <li key={l.level} className="flex items-center justify-between"><span className="inline-flex items-center gap-2"><span className={`h-2 w-2 rounded-full ${LEVEL_STYLE[l.level as RiskLevel].dot}`} />{l.level}</span><span className="tabular-nums text-slate-500">{l.range}</span></li>)}</ul>
          </Card>
        </div>
      </div>
      <div className="flex gap-2"><button className="btn btn-primary" disabled={busy} onClick={apply}>{busy ? "Re-scoring…" : "Save & re-score all transactions"}</button><button className="btn btn-ghost" disabled={busy} onClick={reset}><RotateCcw className="h-4 w-4" />Reset to defaults</button></div>
    </div>
  );
}
