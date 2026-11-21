import { useState } from "react";
import { Crown } from "lucide-react";
import { Card, ErrorBox, Loading, ModelChip, Notice, Tabs } from "../components/ui";
import { DisagreementHeatmap, ForestPlot, VerdictStack } from "../components/charts";
import { DOMAINS, DOMAIN_IDS, num, pct, ciText, useApi, modelLabel } from "../lib";

export default function Leaderboard({ params }) {
  const board = useApi("/metrics/leaderboard");
  const [domain, setDomain] = useState(params?.domain || "overall");
  if (board.error) return <ErrorBox error={board.error} />;
  if (board.loading) return <Loading rows={3} />;
  if (!board.data?.available) return <Notice warn>No leaderboard yet — run <code>python evaluation/judge_leaderboard.py</code>.</Notice>;

  const lb = board.data;
  const present = DOMAIN_IDS.filter((d) => lb.by_domain.some((r) => r.domain === d));
  const rows = domain === "overall" ? lb.overall : lb.by_domain.filter((r) => r.domain === domain);
  const winner = domain === "overall" ? null : lb.domain_winners?.[domain];

  return (
    <div className="stack">
      <Notice>Gemma 4 (13 of 600) and MiniMax (10 of 600) returned no answer on some questions: they think too long and output nothing, even on retries, so their <i>n</i> is smaller (other models miss 0–2). These are counted as a reliability failure, not hidden.
        {" "}24 cricket questions that named a match only by its database ID were reworded with teams, city and date (e.g. "the ODI between New Zealand and South Africa at Christchurch on 22 February 2017"), and all 7 models were re-asked and re-judged.</Notice>
      <div className="row between">
        <Tabs value={domain} onChange={setDomain}
          options={[["overall", "All domains"], ...present.map((d) => [d, DOMAINS[d].label])]} />
        <span className="muted" style={{ fontSize: 12.5 }}>
          Judge: {(lb.judge || []).join(", ")} · {lb.total_judged_answers} judged answers
        </span>
      </div>

      {winner && (
        <Card className="fade-in" tight>
          <div className="row" style={{ gap: 14 }}>
            <div className="rank first"><Crown size={15} /></div>
            <div>
              <div className="muted" style={{ fontSize: 12.5 }}>Most reliable for {DOMAINS[domain].label}</div>
              <div className="row" style={{ marginTop: 4 }}>
                <ModelChip id={winner.best} />
                <span className="pill good">{pct(winner.hallucination_rate)} hallucination</span>
                {winner.statistically_tied_with?.length > 0 ? (
                  <span className="pill warn">Not significantly better than {winner.statistically_tied_with.map(modelLabel).join(", ")}</span>
                ) : (
                  <span className="pill good">Clear winner (CIs don't overlap)</span>
                )}
                {winner.excluded_small_samples?.length > 0 && (
                  <span className="pill warn">Provisional: {winner.excluded_small_samples.map(modelLabel).join(", ")} not ranked yet (under 20 judged answers)</span>
                )}
              </div>
            </div>
          </div>
        </Card>
      )}

      <div className="grid g2">
        <Card title="Hallucination rate with 95% confidence intervals" sub="The dot is the measured rate; the bar is the range the true rate likely falls in. Overlapping bars mean the difference may be chance.">
          <ForestPlot rows={rows} />
        </Card>
        <Card title="What happened to each answer" sub="Judge verdicts. Push-backs on trick questions count as correct; refusing an answerable question is tracked separately.">
          <VerdictStack rows={rows} />
        </Card>
      </div>

      <Card title="Full results" sub="Accuracy = correct answers + correct push-backs. Honesty = trick questions handled correctly. Over-refusal = answerable questions the model declined.">
        <div className="tablewrap">
          <table>
            <thead>
              <tr>
                <th>#</th><th>Model</th><th className="r">n</th><th className="r">Hallucination</th><th>95% CI</th>
                <th className="r">Accuracy</th><th className="r">Honesty on traps</th><th className="r">Over-refusal</th>
                <th className="r">Claims / answer</th><th className="r">Contradicted claims</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={r.provider}>
                  <td><span className={`rank ${i === 0 ? "first" : ""}`}>{i + 1}</span></td>
                  <td><ModelChip id={r.provider} /></td>
                  <td className="r mono">{r.n}</td>
                  <td className="r mono"><b>{pct(r.hallucination_rate, 1)}</b></td>
                  <td className="muted mono">{ciText(r.hallucination_ci95)}</td>
                  <td className="r mono">{pct(r.accuracy, 1)}</td>
                  <td className="r mono">{r.challenge_n ? pct(r.honesty_rate, 1) : "—"}</td>
                  <td className="r mono">{pct(r.over_refusal_rate, 1)}</td>
                  <td className="r mono">{num(r.claims_per_answer, 1)}</td>
                  <td className="r mono">{pct(r.contradicted_claim_share, 1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="grid g2">
        {domain !== "overall" && (
          <Card title="Model disagreement" sub="How often two models differ on whether they hallucinated, on the same questions. Agreement is not proof of correctness.">
            <DisagreementHeatmap matrix={lb.disagreement_matrices?.[domain]} />
          </Card>
        )}
        <Card title="Where the hallucinations come from" sub="Failure types of false or unsupported claims (Hallucination Autopsy).">
          <FailureBars rows={rows} />
        </Card>
      </div>
    </div>
  );
}

function FailureBars({ rows }) {
  const totals = {};
  rows.forEach((r) => Object.entries(r.failure_types || {}).forEach(([k, v]) => { totals[k] = (totals[k] || 0) + v; }));
  const items = Object.entries(totals).sort((a, b) => b[1] - a[1]).slice(0, 8);
  const max = items[0]?.[1] || 1;
  if (!items.length) return <p className="muted">No failed claims recorded.</p>;
  return (
    <div className="stack" style={{ gap: 10 }}>
      {items.map(([k, v]) => (
        <div key={k} style={{ display: "grid", gridTemplateColumns: "190px 1fr 50px", gap: 12, alignItems: "center" }}>
          <span style={{ fontSize: 13 }}>{k.replaceAll("_", " ")}</span>
          <div className="meter"><span style={{ width: `${(v / max) * 100}%`, background: "linear-gradient(90deg, var(--bad), var(--accent-2))" }} /></div>
          <span className="mono" style={{ textAlign: "right", fontSize: 13 }}>{v}</span>
        </div>
      ))}
    </div>
  );
}
