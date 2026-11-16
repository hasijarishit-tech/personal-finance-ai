import type { ReactNode } from "react";

export function ChartTooltip({ active, payload, label, fmt, labelFmt }: {
  active?: boolean; payload?: { name?: string; value?: number | string; color?: string; dataKey?: string }[]; label?: string | number;
  fmt?: (v: number, name?: string) => string; labelFmt?: (l: string | number) => string;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs shadow-lg">
      {label !== undefined && <p className="mb-1 font-semibold text-slate-700">{labelFmt ? labelFmt(label) : label}</p>}
      {payload.map((p, i) => (
        <p key={i} className="flex items-center gap-1.5 text-slate-600">
          <span className="h-2 w-2 rounded-full" style={{ background: p.color }} />
          {p.name}: <span className="font-semibold text-slate-900">{fmt ? fmt(Number(p.value), p.name) : p.value}</span>
        </p>
      ))}
    </div>
  );
}

export const ChartBox = ({ children, h = 240 }: { children: ReactNode; h?: number }) => <div style={{ height: h }} className="w-full">{children}</div>;
