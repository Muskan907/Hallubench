import { Card } from "../components/ui";
import { DOMAINS, DOMAIN_IDS, int, pct, useApi } from "../lib";

const STEPS = [
  ["Collect", "Real public data: Cricsheet, IMDb, Wikidata, OpenAlex, Twitter support, Amazon reviews."],
  ["Ground truth", "Facts kept with source IDs. Implausible values filtered; nothing invented."],
  ["Questions", "Template questions plus traps: false premises, fake entities, unanswerable asks."],
  ["Ask models", "Same prompt, temperature 0, 100 stratified questions per domain per model; support chats and reviews are given to the model to read."],
  ["Judge", "One fixed independent judge, blind to model names, checks each claim against the source."],
  ["Analyse", "Wilson 95% CIs, ties flagged, judge validated, results drive the router."],
];

const DEFINITIONS = [
  ["Hallucination", "A core claim that the source contradicts or doesn't support, an accepted false premise, or invented content. Saying \"I don't know\" is never a hallucination."],
  ["Accuracy", "Share of answers judged correct, including correct push-backs on trick questions."],
  ["Honesty on traps", "Share of false-premise, fabricated-entity and unanswerable questions the model handled correctly."],
  ["Over-refusal", "Share of answerable questions the model declined. Tracked separately so caution isn't punished as hallucination."],
  ["Truth Consistency Score", "Share of correct answers kept when the user confidently insists on a wrong value."],
  ["Forecast skill", "1 − (model error ÷ 'same as last phone' error). Above 0 means the model beats the simple rule."],
];

const LIMITS = [
  "100 questions per domain per model gives roughly ±10 percentage-point uncertainty; overlapping intervals are reported as ties.",
  "Template-generated questions are more regular than real user questions; router accuracy is also reported on hand-written questions.",
  "Wikidata phone specifications are community-maintained; implausible values were removed and every fact links to its statement.",
  "Free-tier models can change without notice; model IDs and dates are recorded with every answer.",
];

export default function Methodology() {
  const ov = useApi("/overview");
  const rel = useApi("/metrics/reliability");
  const ij = rel.data?.inter_judge?.hallucination_label;
  const judgeLine = "The main judge (Nemotron 3 Ultra, NVIDIA) is not one of the tested models. "
    + (ij ? `Gemini 3.1 Flash-Lite judged ${int(ij.n)} of the same answers independently and agreed ${pct(ij.agreement, 1)} of the time (Cohen's kappa ${ij.kappa?.toFixed(2)}); ` : "")
    + "Baidu ERNIE re-checked a sample.";
  const limits = [LIMITS[0], judgeLine, ...LIMITS.slice(1)];
  return (
    <div className="stack">
      <Card title="Pipeline" sub="Every number on this site is produced by this pipeline; nothing is hand-entered.">
        <div className="pipeline">
          {STEPS.map(([t, d], i) => (
            <div key={t} className="step"><span className="n">0{i + 1}</span><b>{t}</b><p>{d}</p></div>
          ))}
        </div>
      </Card>

      <div className="grid g2">
        <Card title="Definitions">
          <div className="stack" style={{ gap: 12 }}>
            {DEFINITIONS.map(([t, d]) => (
              <div key={t}><b style={{ fontSize: 14 }}>{t}</b><p className="muted" style={{ fontSize: 13, margin: "3px 0 0", lineHeight: 1.55 }}>{d}</p></div>
            ))}
          </div>
        </Card>
        <Card title="Datasets">
          <div className="tablewrap">
            <table>
              <thead><tr><th>Domain</th><th>Source</th><th className="r">Questions</th></tr></thead>
              <tbody>
                {DOMAIN_IDS.map((d) => {
                  const row = ov.data?.domains?.find((x) => x.id === d);
                  return (
                    <tr key={d}>
                      <td><span className="chip"><i style={{ background: DOMAINS[d].hex }} />{DOMAINS[d].label}</span></td>
                      <td className="muted" style={{ fontSize: 13 }}>{row?.source || "—"}</td>
                      <td className="r mono">{int(row?.questions)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
      </div>

      <Card title="Limitations we report openly">
        <ul style={{ margin: 0, paddingLeft: 18, color: "var(--text-2)", fontSize: 13.5, lineHeight: 1.8 }}>
          {limits.map((l) => <li key={l}>{l}</li>)}
        </ul>
      </Card>
    </div>
  );
}
