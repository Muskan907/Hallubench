import { useState } from "react";
import { Compass, Send, Sparkles } from "lucide-react";
import { Card, ErrorBox, ModelChip, Notice } from "../components/ui";
import { DOMAINS, api, ciText, domainLabel, pct, useApi } from "../lib";

const EXAMPLES = [
  "What chipset does the Samsung Galaxy S24 use?",
  "How many ODI wickets did Jasprit Bumrah take in 2023?",
  "Who directed the film Sholay?",
  "When did Marie Curie win her second Nobel Prize?",
  "The customer says the refund never arrived. What did support reply?",
];

const WEIGHT_INFO = {
  accuracy: "Gets the answer right",
  honesty: "Pushes back on trick questions",
  low_hallucination: "Rarely states false facts",
  speed: "Answers quickly",
};

export default function Router() {
  const [q, setQ] = useState("");
  const [weights, setWeights] = useState({ accuracy: 1, honesty: 1, low_hallucination: 1.5, speed: 0.25 });
  const [execute, setExecute] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [res, setRes] = useState(null);
  const classifier = useApi("/metrics/router");

  async function run(question = q) {
    if (!question.trim()) return;
    setQ(question); setBusy(true); setError(""); setRes(null);
    try {
      setRes(await api("/route", { method: "POST", body: JSON.stringify({ question, weights, execute }) }));
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }

  const acc = classifier.data?.available ? classifier.data : null;
  return (
    <div className="stack">
      <div className="grid g-21">
        <Card title="Ask anything" sub="TrustLens detects the domain of your question, then picks the model with the best measured record for that domain.">
          <textarea rows={3} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type a question…"
            onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) run(); }} />
          <div className="row" style={{ marginTop: 10, gap: 6 }}>
            {EXAMPLES.map((ex) => <button key={ex} className="pill" style={{ cursor: "pointer" }} onClick={() => run(ex)}>{ex}</button>)}
          </div>
          <div className="row between" style={{ marginTop: 16 }}>
            <label className="check"><input type="checkbox" checked={execute} onChange={(e) => setExecute(e.target.checked)} /> Also get the answer from the recommended model</label>
            <button className="btn" disabled={busy || !q.trim()} onClick={() => run()}><Send size={15} /> {busy ? "Routing…" : "Route question"}</button>
          </div>
        </Card>
        <Card title="What matters to you?" sub="Weights decide how models are ranked. All scores come from measured benchmark results.">
          <div className="stack" style={{ gap: 14 }}>
            {Object.keys(weights).map((k) => (
              <label key={k} className="field">
                <span className="row between"><span>{WEIGHT_INFO[k]}</span><span className="mono">{weights[k]}</span></span>
                <input type="range" min="0" max="3" step="0.25" value={weights[k]} onChange={(e) => setWeights((w) => ({ ...w, [k]: Number(e.target.value) }))} />
              </label>
            ))}
          </div>
        </Card>
      </div>

      <ErrorBox error={error} />
      {res && <RouteResult res={res} />}

      {acc && (
        <Card tight>
          <div className="row" style={{ gap: 14 }}>
            <Compass size={20} color="var(--accent)" />
            <span style={{ fontSize: 13.5 }}>
              <b>Domain detection accuracy:</b> {pct(acc.held_out_pilot_questions?.accuracy)} on {acc.held_out_pilot_questions?.n} held-out benchmark questions,{" "}
              {pct(acc.natural_questions?.accuracy)} on {acc.natural_questions?.n} hand-written natural questions.
              <span className="muted"> Low-confidence questions fall back to the best overall model.</span>
            </span>
          </div>
        </Card>
      )}
    </div>
  );
}

function RouteResult({ res }) {
  const det = res.detection || {};
  const best = res.ranking?.[0];
  return (
    <div className="stack fade-in">
      <div className="grid g3">
        <Card tight>
          <div className="muted" style={{ fontSize: 12.5 }}>Detected domain</div>
          <div style={{ fontSize: 24, fontWeight: 800, marginTop: 4 }}>{domainLabel(det.domain)}</div>
          <div className="meter" style={{ marginTop: 10 }}><span style={{ width: `${(det.confidence || 0) * 100}%`, background: DOMAINS[det.domain]?.hex || "var(--accent)" }} /></div>
          <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>{pct(det.confidence)} confident · runner-up: {domainLabel(det.candidates?.[1]?.domain)}</div>
        </Card>
        <Card tight>
          <div className="muted" style={{ fontSize: 12.5 }}>Recommended model</div>
          {best ? (
            <>
              <div style={{ marginTop: 8 }}><ModelChip id={best.provider} /></div>
              <div className="row" style={{ marginTop: 10 }}>
                <span className="pill good">score {best.score}</span>
                <span className="pill">{pct(best.hallucination_rate)} hallucination</span>
              </div>
            </>
          ) : <div className="muted" style={{ marginTop: 8 }}>{res.message}</div>}
        </Card>
        <Card tight>
          <div className="muted" style={{ fontSize: 12.5 }}>Why</div>
          <p style={{ fontSize: 13, margin: "6px 0 0", lineHeight: 1.55 }}>
            Ranked on {best?.n ?? 0} judged {domainLabel(det.domain)} answers per model. {res.note}
          </p>
        </Card>
      </div>

      {res.ranking?.length > 0 && (
        <Card title="Ranking for this question">
          <div className="tablewrap">
            <table>
              <thead><tr><th>#</th><th>Model</th><th className="r">Score</th><th className="r">Hallucination</th><th>95% CI</th><th className="r">Accuracy</th><th className="r">Honesty</th><th className="r">Median latency</th><th /></tr></thead>
              <tbody>
                {res.ranking.map((r, i) => (
                  <tr key={r.provider}>
                    <td><span className={`rank ${i === 0 ? "first" : ""}`}>{i + 1}</span></td>
                    <td><ModelChip id={r.provider} /></td>
                    <td className="r mono"><b>{r.score}</b></td>
                    <td className="r mono">{pct(r.hallucination_rate, 1)}</td>
                    <td className="mono muted">{ciText(r.hallucination_ci95)}</td>
                    <td className="r mono">{pct(r.accuracy, 1)}</td>
                    <td className="r mono">{pct(r.honesty_rate, 1)}</td>
                    <td className="r mono">{r.median_latency_seconds != null ? `${r.median_latency_seconds.toFixed(1)} s` : "—"}</td>
                    <td>{i === 0 ? <span className="pill good">Recommended</span> : r.tied_with_best_on_hallucination ? <span className="pill warn">Not significantly different</span> : null}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {res.answer && (
        <Card title={<span className="row"><Sparkles size={16} color="var(--accent)" /> Answer from {res.answer.model}</span>}>
          {res.answer.status === "success" ? <div className="answerbox">{res.answer.answer}</div> : <Notice warn>{res.answer.error}</Notice>}
          {res.answer.latency_seconds && <p className="muted" style={{ fontSize: 12 }}>{res.answer.latency_seconds} s</p>}
        </Card>
      )}
    </div>
  );
}
