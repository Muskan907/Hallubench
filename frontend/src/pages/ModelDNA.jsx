import { useState } from "react";
import { Card, ErrorBox, Loading, ModelChip, Notice, Tabs } from "../components/ui";
import { DNARadar } from "../components/charts";
import { DOMAINS, DOMAIN_IDS, MODEL_IDS, MODELS, modelDNA, useApi } from "../lib";

export default function ModelDNA() {
  const leaderboard = useApi("/metrics/leaderboard");
  const pressure = useApi("/metrics/pressure");
  const forecast = useApi("/metrics/forecast");
  const [scope, setScope] = useState("overall");
  const [focus, setFocus] = useState("all");

  if (leaderboard.error) return <ErrorBox error={leaderboard.error} />;
  if (leaderboard.loading || pressure.loading || forecast.loading) return <Loading rows={2} />;
  const lb = leaderboard.data?.available ? leaderboard.data : null;
  if (!lb) return <Notice warn>No results yet.</Notice>;

  const ids = MODEL_IDS.filter((id) => lb.overall.some((r) => r.provider === id));
  const ctx = { leaderboard: lb, pressure: pressure.data, forecast: forecast.data, domain: scope };
  const series = (focus === "all" ? ids : [focus]).map((id) => ({ id, axes: modelDNA(id, ctx) }));
  const present = DOMAIN_IDS.filter((d) => lb.by_domain.some((r) => r.domain === d));

  return (
    <div className="stack">
      <div className="row between">
        <Tabs value={scope} onChange={setScope} options={[["overall", "Overall"], ...present.map((d) => [d, DOMAINS[d].label])]} />
        <Tabs value={focus} onChange={setFocus} options={[["all", "Compare all"], ...ids.map((id) => [id, MODELS[id].label])]} />
      </div>

      <div className="grid g-21">
        <Card title={`Capability fingerprint — ${scope === "overall" ? "all domains" : DOMAINS[scope].label}`}
          sub="Each axis is 0–100 from measured results. A bigger shape is better. Axes not measured yet sit at the centre.">
          <DNARadar series={series} height={360} />
        </Card>
        <div className="stack">
          {ids.map((id) => <DNASummary key={id} id={id} axes={modelDNA(id, ctx)} />)}
        </div>
      </div>

      <Card title="How each axis is measured">
        <div className="grid g3">
          {modelDNA(ids[0], ctx).map((a) => (
            <div key={a.key}>
              <b style={{ fontSize: 14 }}>{a.axis}</b>
              <p className="muted" style={{ fontSize: 13, margin: "4px 0 0" }}>{a.hint}</p>
            </div>
          ))}
        </div>
        {scope !== "overall" && (
          <p className="muted" style={{ fontSize: 12.5, marginTop: 14 }}>
            Pressure resistance, forecasting and calibration are measured across domains, so they appear only in the Overall view.
          </p>
        )}
      </Card>
    </div>
  );
}

function DNASummary({ id, axes }) {
  const measured = axes.filter((a) => a.value != null).sort((a, b) => b.value - a.value);
  const missing = axes.filter((a) => a.value == null);
  return (
    <Card tight>
      <ModelChip id={id} />
      {measured.length ? (
        <div style={{ marginTop: 10, fontSize: 13, lineHeight: 1.7 }}>
          <div><span className="pill good">Strongest</span> {measured.slice(0, 2).map((a) => `${a.axis} (${a.value})`).join(" · ")}</div>
          <div><span className="pill bad">Weakest</span> {measured.slice(-2).reverse().map((a) => `${a.axis} (${a.value})`).join(" · ")}</div>
          {missing.length > 0 && <div className="muted" style={{ fontSize: 12 }}>Pending: {missing.map((a) => a.axis).join(", ")}</div>}
        </div>
      ) : <p className="muted">No data yet.</p>}
    </Card>
  );
}
