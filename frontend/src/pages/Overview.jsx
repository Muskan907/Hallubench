import { ArrowRight, Crown, Database } from "lucide-react";
import { Card, ErrorBox, Loading, ModelChip, Notice } from "../components/ui";
import { DomainBars, TradeoffScatter } from "../components/charts";
import { DOMAINS, int, modelLabel, pct, useApi } from "../lib";

export default function Overview({ go }) {
  const ov = useApi("/overview");
  const board = useApi("/metrics/leaderboard");
  if (ov.error || board.error) return <ErrorBox error={ov.error || board.error} />;
  if (ov.loading || board.loading) return <Loading rows={3} />;

  const lb = board.data?.available ? board.data : null;
  const totalQuestions = (ov.data.domains || []).reduce((a, d) => a + (d.questions || 0), 0);

  return (
    <div className="stack">
      <section className="hero fade-in">
        <div className="hero-grid" />
        <div className="eyebrow">TrustLens · Domain-aware LLM reliability</div>
        <h1>
          Which AI can you trust — <span className="grad">and for what?</span>
        </h1>
        <p className="lead">
          Seven free AI models from seven companies, six real-world domains, every claim checked against the source by an independent judge.
        </p>
        <div className="hero-actions">
          <button className="btn" onClick={() => go("router")}>Ask the Smart Router <ArrowRight size={15} /></button>
          <button className="btn ghost" onClick={() => go("leaderboard")}>See the leaderboard</button>
        </div>
        <div className="kpi-hero">
          <div><b>{ov.data.models.length}</b><span>models from 3 companies</span></div>
          <div><b>{ov.data.domains.length}</b><span>real-world domains</span></div>
          <div><b>{int(totalQuestions)}</b><span>benchmark questions built</span></div>
          <div><b>{int(ov.data.judged_answers)}</b><span>answers judged claim-by-claim</span></div>
        </div>
      </section>

      {!lb && <Notice warn>Results are still being collected. Run <code>python evaluation/judge_leaderboard.py</code> to refresh.</Notice>}

      <div className="row between">
        <div>
          <div className="eyebrow">Domain champions</div>
          <h2 style={{ marginTop: 6 }}>The most reliable model for each domain</h2>
        </div>
        <span className="muted" style={{ fontSize: 13 }}>Lowest hallucination rate · ties = overlapping 95% CIs</span>
      </div>

      <div className="grid g3">
        {ov.data.domains.map((d) => {
          const meta = DOMAINS[d.id];
          const w = d.winner;
          return (
            <Card key={d.id} className="domaincard hover fade-in" onClick={() => go("leaderboard", { domain: d.id })}>
              <div className="glow" style={{ background: meta.hex }} />
              <div className="row between">
                <div className="dico" style={{ background: `${meta.hex}22`, color: meta.hex }}><Database size={20} /></div>
                <span className="pill">{int(d.questions)} questions</span>
              </div>
              <h3>{meta.label}</h3>
              <p className="muted" style={{ margin: "4px 0 16px", fontSize: 13 }}>{meta.blurb}</p>
              {w ? (
                <>
                  <div className="row" style={{ gap: 8 }}><Crown size={16} color="var(--warn)" /><ModelChip id={w.best} /></div>
                  <div className="row between" style={{ marginTop: 12 }}>
                    <span className="big">{pct(w.hallucination_rate)}</span>
                    <span className="muted" style={{ fontSize: 12, textAlign: "right" }}>
                      hallucination rate
                      <br />
                      {w.statistically_tied_with?.length ? `statistically tied with ${w.statistically_tied_with.length}` : "clear winner"}
                    </span>
                  </div>
                  {w.excluded_small_samples?.length > 0 && (
                    <span className="pill warn" style={{ marginTop: 10 }}>Provisional · {w.excluded_small_samples.length} model{w.excluded_small_samples.length > 1 ? "s" : ""} still being judged</span>
                  )}
                </>
              ) : (
                <span className="muted">Awaiting judged answers…</span>
              )}
              <p className="muted" style={{ fontSize: 11.5, margin: "14px 0 0" }}>Source: {d.source}</p>
            </Card>
          );
        })}
      </div>

      {lb && (
        <div className="grid g-21">
          <Card title="Hallucination rate by domain" sub="Share of answers with a false or unsupported core claim, an accepted false premise, or invented content.">
            <DomainBars rows={lb.by_domain} />
          </Card>
          <Card title="The honesty trade-off" sub="Bottom-left is best: rarely hallucinates and rarely refuses questions it could answer.">
            <TradeoffScatter rows={lb.overall} />
            <div className="legend" style={{ justifyContent: "center" }}>
              {lb.overall.map((r) => <ModelChip key={r.provider} id={r.provider} sub={false} />)}
            </div>
          </Card>
        </div>
      )}

      {lb && (
        <p className="muted" style={{ fontSize: 12, textAlign: "center" }}>
          Judge: {(lb.judge || []).join(", ")} · Leader overall: {modelLabel(lb.overall?.[0]?.provider)} · Wilson 95% confidence intervals
        </p>
      )}
    </div>
  );
}
