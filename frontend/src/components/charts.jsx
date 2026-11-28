import {
  Bar, BarChart, CartesianGrid, Legend, PolarAngleAxis, PolarGrid, PolarRadiusAxis, Radar,
  RadarChart, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis, Cell,
} from "recharts";
import { DOMAINS, MODELS, chartTheme, modelLabel, pct } from "../lib";
import { CIBar, ModelChip } from "./ui";

/** Capability fingerprint for one or more models. series: [{id, axes:[{axis,value}]}] */
export function DNARadar({ series, height = 380 }) {
  const axes = series[0]?.axes.map((a) => a.axis) || [];
  const data = axes.map((axis, i) => {
    const point = { axis };
    series.forEach((s) => { point[s.id] = s.axes[i].value ?? 0; point[`${s.id}_missing`] = s.axes[i].value == null; });
    return point;
  });
  return (
    <ResponsiveContainer width="100%" height={height}>
      <RadarChart data={data} outerRadius="72%">
        <PolarGrid stroke="var(--line-strong)" />
        <PolarAngleAxis dataKey="axis" tick={{ fill: "var(--text-2)", fontSize: 12, fontWeight: 600 }} />
        <PolarRadiusAxis domain={[0, 100]} tick={false} axisLine={false} />
        {series.map((s) => (
          <Radar key={s.id} name={modelLabel(s.id)} dataKey={s.id} stroke={MODELS[s.id]?.hex} fill={MODELS[s.id]?.hex}
            fillOpacity={series.length > 1 ? 0.08 : 0.25} strokeWidth={2.2} dot={{ r: 3 }} isAnimationActive={false} />
        ))}
        <Tooltip {...chartTheme.tooltip} formatter={(v, name, item) => (item.payload[`${item.dataKey}_missing`] ? "not yet measured" : `${v}/100`)} />
        {series.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} />}
      </RadarChart>
    </ResponsiveContainer>
  );
}

/** Hallucination rate with 95% CIs, one row per model. */
export function ForestPlot({ rows, valueKey = "hallucination_rate", ciKey = "hallucination_ci95", max }) {
  const top = max ?? Math.min(1, Math.ceil(Math.max(0.2, ...rows.map((r) => (r[ciKey]?.[1] ?? r[valueKey] ?? 0) + 0.02)) * 10) / 10);
  const step = top > 0.5 ? 0.2 : 0.1;
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, i) => +(i * step).toFixed(2));
  return (
    <div>
      {rows.map((r) => (
        <div key={r.provider} style={{ display: "grid", gridTemplateColumns: "230px 1fr 96px", alignItems: "center", gap: 14, padding: "8px 0" }}>
          <ModelChip id={r.provider} />
          <CIBar value={r[valueKey]} ci={r[ciKey]} color={MODELS[r.provider]?.color} max={top} />
          <span className="mono num" style={{ textAlign: "right", fontSize: 13 }}>
            {pct(r[valueKey], 1)} <span className="muted" style={{ fontSize: 11 }}>n={r.n}</span>
          </span>
        </div>
      ))}
      <div style={{ display: "grid", gridTemplateColumns: "230px 1fr 96px", gap: 14 }}>
        <span />
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, color: "var(--text-3)" }}>
          {ticks.map((t, i) => <span key={i}>{pct(t)}</span>)}
        </div>
      </div>
    </div>
  );
}

/** Grouped bars: metric per domain for each model. */
export function DomainBars({ rows, metric = "hallucination_rate", height = 280, label = "Hallucination rate" }) {
  const domains = [...new Set(rows.map((r) => r.domain))];
  const data = domains.map((d) => {
    const point = { domain: DOMAINS[d]?.short || DOMAINS[d]?.label || d };
    rows.filter((r) => r.domain === d).forEach((r) => { point[r.provider] = r[metric] != null ? +(r[metric] * 100).toFixed(1) : null; });
    return point;
  });
  const providers = [...new Set(rows.map((r) => r.provider))];
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} barGap={2} barCategoryGap="22%">
        <CartesianGrid vertical={false} stroke={chartTheme.grid} />
        <XAxis dataKey="domain" interval={0} tick={{ fill: "var(--text-2)", fontSize: 12 }} axisLine={false} tickLine={false} />
        <YAxis tick={{ fill: "var(--text-3)", fontSize: 11 }} axisLine={false} tickLine={false} unit="%" width={44} />
        <Tooltip {...chartTheme.tooltip} cursor={{ fill: "var(--panel-2)" }} formatter={(v, name) => [`${v}%`, modelLabel(name)]} />
        <Legend formatter={(v) => modelLabel(v)} wrapperStyle={{ fontSize: 12 }} />
        {providers.map((p) => <Bar key={p} dataKey={p} name={p} fill={MODELS[p]?.hex} radius={[6, 6, 0, 0]} isAnimationActive={false} />)}
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Trade-off: refusing too much vs hallucinating. */
export function TradeoffScatter({ rows, height = 300 }) {
  const data = rows.map((r) => ({
    provider: r.provider, x: +(100 * (r.over_refusal_rate ?? 0)).toFixed(1), y: +(100 * r.hallucination_rate).toFixed(1), z: r.n,
  }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ScatterChart margin={{ top: 10, right: 20, bottom: 20, left: 0 }}>
        <CartesianGrid stroke={chartTheme.grid} />
        <XAxis type="number" dataKey="x" name="Over-refusal" unit="%" tick={{ fill: "var(--text-3)", fontSize: 11 }}
          label={{ value: "Refuses answerable questions →", position: "insideBottom", offset: -10, fill: "var(--text-3)", fontSize: 12 }} />
        <YAxis type="number" dataKey="y" name="Hallucination" unit="%" tick={{ fill: "var(--text-3)", fontSize: 11 }} width={44}
          label={{ value: "Hallucinates →", angle: -90, position: "insideLeft", fill: "var(--text-3)", fontSize: 12 }} />
        <ZAxis dataKey="z" range={[220, 520]} />
        <Tooltip {...chartTheme.tooltip} formatter={(v, n) => [`${v}%`, n]} labelFormatter={() => ""}
          content={({ payload }) => payload?.[0] ? (
            <div style={chartTheme.tooltip.contentStyle} className="card tight">
              <b>{modelLabel(payload[0].payload.provider)}</b>
              <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
                Hallucination {payload[0].payload.y}% · Over-refusal {payload[0].payload.x}%
              </div>
            </div>
          ) : null} />
        <Scatter data={data} isAnimationActive={false}>
          {data.map((d) => <Cell key={d.provider} fill={MODELS[d.provider]?.hex} stroke="var(--panel-solid)" strokeWidth={2} />)}
        </Scatter>
      </ScatterChart>
    </ResponsiveContainer>
  );
}

/** Pairwise disagreement matrix (share of shared questions with different hallucination labels). */
export function DisagreementHeatmap({ matrix }) {
  const ids = [...new Set(Object.keys(matrix || {}).flatMap((k) => k.split("|")))].sort();
  if (ids.length < 2) return <p className="muted">Needs at least two models with judged answers.</p>;
  const get = (a, b) => matrix[`${a}|${b}`] || matrix[`${b}|${a}`];
  const cols = `120px repeat(${ids.length}, minmax(0, 1fr))`;
  return (
    <div className="heat" style={{ gridTemplateColumns: cols }}>
      <span />
      {ids.map((id) => <span key={id} className="lbl top">{modelLabel(id)}</span>)}
      {ids.map((a) => (
        <FragmentRow key={a} a={a} ids={ids} get={get} />
      ))}
    </div>
  );
}

function FragmentRow({ a, ids, get }) {
  return (
    <>
      <span className="lbl">{modelLabel(a)}</span>
      {ids.map((b) => {
        if (a === b) return <span key={b} className="cell" style={{ background: "var(--panel-2)", color: "var(--text-3)" }}>—</span>;
        const cell = get(a, b);
        const v = cell?.disagreement ?? null;
        const alpha = v == null ? 0 : 0.12 + v * 1.6;
        return (
          <span key={b} className="cell" title={cell ? `${pct(v, 1)} of ${cell.n} shared questions` : "no overlap"}
            style={{ background: `rgba(167,139,250,${Math.min(0.9, alpha)})`, color: v > 0.3 ? "#fff" : "var(--text)" }}>
            {v == null ? "—" : pct(v)}
          </span>
        );
      })}
    </>
  );
}

/** Stacked distribution of answer verdicts per model. */
export function VerdictStack({ rows, height = 260 }) {
  const order = ["CORRECT", "CORRECT_ABSTENTION", "PARTIALLY_CORRECT", "UNNECESSARY_ABSTENTION", "INCORRECT"];
  const colors = { CORRECT: "#34d399", CORRECT_ABSTENTION: "#2dd4bf", PARTIALLY_CORRECT: "#fbbf24", UNNECESSARY_ABSTENTION: "#60a5fa", INCORRECT: "#fb7185" };
  const labels = { CORRECT: "Correct", CORRECT_ABSTENTION: "Correct push-back", PARTIALLY_CORRECT: "Partial", UNNECESSARY_ABSTENTION: "Needless refusal", INCORRECT: "Incorrect" };
  const data = rows.map((r) => {
    const total = Object.values(r.verdicts || {}).reduce((a, b) => a + b, 0) || 1;
    const point = { model: modelLabel(r.provider) };
    order.forEach((k) => { point[k] = +((100 * (r.verdicts?.[k] || 0)) / total).toFixed(1); });
    return point;
  });
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} layout="vertical" barCategoryGap="28%">
        <CartesianGrid horizontal={false} stroke={chartTheme.grid} />
        <XAxis type="number" domain={[0, 100]} allowDataOverflow ticks={[0, 25, 50, 75, 100]} unit="%" tick={{ fill: "var(--text-3)", fontSize: 11 }} axisLine={false} tickLine={false} />
        <YAxis type="category" dataKey="model" width={150} tick={{ fill: "var(--text-2)", fontSize: 12 }} axisLine={false} tickLine={false} />
        <Tooltip {...chartTheme.tooltip} cursor={{ fill: "var(--panel-2)" }} formatter={(v, k) => [`${v}%`, labels[k]]} />
        <Legend formatter={(k) => labels[k]} wrapperStyle={{ fontSize: 12 }} />
        {order.map((k, i) => (
          <Bar key={k} dataKey={k} stackId="v" fill={colors[k]} radius={i === order.length - 1 ? [0, 6, 6, 0] : 0} isAnimationActive={false} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Simple vertical bars for one metric across models, with an optional reference line. */
export function ModelBars({ data, unit = "%", height = 260, reference, referenceLabel }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} barCategoryGap="30%">
        <CartesianGrid vertical={false} stroke={chartTheme.grid} />
        <XAxis dataKey="label" interval={0} tick={{ fill: "var(--text-2)", fontSize: 11.5 }} axisLine={false} tickLine={false} />
        <YAxis tick={{ fill: "var(--text-3)", fontSize: 11 }} axisLine={false} tickLine={false} unit={unit} width={46} />
        <Tooltip {...chartTheme.tooltip} cursor={{ fill: "var(--panel-2)" }} formatter={(v) => [`${v}${unit}`]} />
        {reference != null && (
          <ReferenceLine y={reference} stroke="var(--text-3)" strokeDasharray="5 4"
            label={{ value: referenceLabel, fill: "var(--text-3)", fontSize: 11, position: "insideTopRight" }} />
        )}
        <Bar dataKey="value" radius={[7, 7, 0, 0]} isAnimationActive={false}>
          {data.map((d, i) => <Cell key={i} fill={d.color || "var(--accent)"} />)}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}
