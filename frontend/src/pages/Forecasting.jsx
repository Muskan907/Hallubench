import { useState } from "react";
import { Card, ErrorBox, Loading, ModelChip, Notice, Tabs } from "../components/ui";
import { ModelBars } from "../components/charts";
import { MODELS, MODEL_IDS, num, pct, pretty, useApi } from "../lib";

const BASELINES = { naive_last: "Same as last phone", linear_trend: "Straight-line trend", mean_history: "Average of history" };

export default function Forecasting() {
  const res = useApi("/metrics/forecast");
  const [variant, setVariant] = useState("anonymized");
  if (res.error) return <ErrorBox error={res.error} />;
  if (res.loading) return <Loading rows={2} />;
  const d = res.data;
  if (!d?.available) return <Notice warn>Forecasting results are not scored yet — they are produced automatically as runs finish.</Notice>;

  // Show a model once at least 50 of 175 forecasts are scored; flag it as partial below 170.
  const nParsed = (id) => d.providers?.[id]?.[variant]?.ALL?.n_parsed ?? 0;
  const ready = (id) => nParsed(id) >= 50;
  const ids = MODEL_IDS.filter((id) => d.providers?.[id]?.[variant]?.ALL && ready(id));
  const pendingIds = MODEL_IDS.filter((id) => d.providers?.[id]?.[variant]?.ALL && !ready(id));
  const base = d.baselines?.ALL || {};
  const fields = Object.keys(d.baselines || {}).filter((k) => k !== "ALL");

  const winData = ids.map((id) => ({
    label: MODELS[id].short,
    value: +(100 * (d.providers[id][variant].ALL.win_rate_vs_naive_last ?? 0)).toFixed(1),
    color: MODELS[id].hex,
  }));

  return (
    <div className="stack">
      {ids.some((id) => nParsed(id) < 170) && <Notice>Partial results (still running on the free API): {ids.filter((id) => nParsed(id) < 170).map((id) => `${MODELS[id].short} ${nParsed(id)} of 175`).join(", ")}. Compare these with care.</Notice>}
      {pendingIds.length > 0 && <Notice>Still running: {pendingIds.map((id) => MODELS[id].short).join(", ")}. They appear here once at least 50 of 175 forecasts are scored.</Notice>}
      <div className="grid g3">
        <Card tight title="The task" sub="Given the earlier phones in a series (e.g. Galaxy S20 → S21 → S22), predict the next phone's weight, size, thickness, battery or storage." />
        <Card tight title="The bar to beat" sub="Three simple rules: copy the last phone, extend a straight-line trend, or average the history. A model only shows forecasting skill if it beats them." />
        <Card tight title="Remembering vs forecasting" sub="Each task is asked twice: with real names and with names hidden. Doing better with real names means the model is recalling, not predicting." />
      </div>

      <div className="row between">
        <Tabs value={variant} onChange={setVariant} options={[["anonymized", "Names hidden (pure forecasting)"], ["named", "Real names"]]} />
        <span className="muted" style={{ fontSize: 12.5 }}>Lower error is better · bootstrap 95% CIs (2,000 resamples)</span>
      </div>

      <div className="grid g2">
        <Card title="Does it beat the simplest rule?" sub="Share of tasks where the model's forecast is closer to the truth than 'same as the last phone' (same tasks, fair comparison). Above 50% = real forecasting skill.">
          <ModelBars data={winData} height={290} reference={50} referenceLabel="coin-flip 50%" />
        </Card>
        <Card title="Are the 80% ranges honest?" sub="A calibrated model's 80% range contains the true value 80% of the time (dashed line). Far below = overconfident.">
          <ModelBars data={ids.map((id) => ({ label: MODELS[id].short, value: +(100 * (d.providers[id][variant].ALL.coverage_80 ?? 0)).toFixed(1), color: MODELS[id].hex }))}
            reference={80} referenceLabel="ideal 80%" height={290} />
        </Card>
      </div>

      <Card title="Detailed results" sub="Skill > 0 means the model beats 'same as last phone' on the same tasks. Memory gap < 0 means lower error with real names (it remembers rather than forecasts); hover for the 95% CI. Baselines cover all 175 tasks, so compare models with them via the skill column while runs are incomplete.">
        <div className="tablewrap">
          <table>
            <thead><tr><th>Model</th><th className="r">Tasks</th><th className="r">Avg % error</th><th className="r">Median % error</th><th className="r">Skill vs last phone</th><th className="r">Beats last phone</th><th className="r">80% range coverage</th><th className="r">Gap</th></tr></thead>
            <tbody>
              {ids.map((id) => {
                const a = d.providers[id][variant].ALL;
                const gap = d.named_vs_anonymized?.[id]?.ALL;
                return (
                  <tr key={id}>
                    <td><ModelChip id={id} /></td>
                    <td className="r mono">{a.n_parsed}/{a.n_attempted}</td>
                    <td className="r mono">{pct(a.mape, 1)}</td>
                    <td className="r mono">{pct(a.median_ape, 1)}</td>
                    <td className="r mono" style={{ color: a.skill_vs_naive_last > 0 ? "var(--good)" : "var(--bad)" }}>{num(a.skill_vs_naive_last)}</td>
                    <td className="r mono">{pct(a.win_rate_vs_naive_last)}</td>
                    <td className="r mono">{pct(a.coverage_80)}</td>
                    <td className="r mono" title={gap?.ci95 ? `95% CI ${num(100 * gap.ci95[0], 1)} to ${num(100 * gap.ci95[1], 1)} points` : ""}>
                      {gap ? `${num(100 * gap.mean_ape_gap_named_minus_anonymized, 1)} pts` : "—"}
                    </td>
                  </tr>
                );
              })}
              {Object.entries(base).map(([k, v]) => (
                <tr key={k}>
                  <td className="muted">Baseline · {BASELINES[k] || k}</td>
                  <td className="r mono muted">{v.n}</td>
                  <td className="r mono muted">{pct(v.mape, 1)}</td>
                  <td className="r mono muted">{pct(v.median_ape, 1)}</td>
                  <td colSpan={4} />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <Card title="Error by specification" sub="Average % error per target field (names hidden).">
        <div className="tablewrap">
          <table>
            <thead><tr><th>Field</th>{ids.map((id) => <th key={id} className="r">{MODELS[id].label}</th>)}<th className="r">Last-phone baseline</th></tr></thead>
            <tbody>
              {fields.map((f) => (
                <tr key={f}>
                  <td>{pretty(f)}</td>
                  {ids.map((id) => <td key={id} className="r mono">{pct(d.providers[id].anonymized?.[f]?.mape, 1)}</td>)}
                  <td className="r mono muted">{pct(d.baselines[f]?.naive_last?.mape, 1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
