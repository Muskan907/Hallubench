import { useState } from "react";
import { ChevronLeft, ChevronRight, Microscope } from "lucide-react";
import { Card, Empty, ErrorBox, Loading, ModelChip, Verdict } from "../components/ui";
import { DOMAINS, DOMAIN_IDS, MODELS, MODEL_IDS, VERDICT_LABEL, VERDICT_STYLE, pretty, useApi } from "../lib";

const PAGE = 8;

export default function Autopsy() {
  const [f, setF] = useState({ domain: "", provider: "", verdict: "", hallucination: "true", failure_type: "" });
  const [offset, setOffset] = useState(0);
  const query = new URLSearchParams(
    Object.entries({ ...f, offset, limit: PAGE }).filter(([, v]) => v !== "" && v != null)
  ).toString();
  const res = useApi(`/autopsy?${query}`, [query]);
  const set = (k) => (e) => { setOffset(0); setF((s) => ({ ...s, [k]: e.target.value })); };

  const facets = res.data?.facets;
  return (
    <div className="stack">
      <Card tight>
        <div className="grid" style={{ gridTemplateColumns: "repeat(5, minmax(0,1fr))", gap: 12 }}>
          <label className="field">Domain
            <select value={f.domain} onChange={set("domain")}>
              <option value="">All domains</option>
              {DOMAIN_IDS.map((d) => <option key={d} value={d}>{DOMAINS[d].label}</option>)}
            </select>
          </label>
          <label className="field">Model
            <select value={f.provider} onChange={set("provider")}>
              <option value="">All models</option>
              {MODEL_IDS.map((m) => <option key={m} value={m}>{MODELS[m].label}</option>)}
            </select>
          </label>
          <label className="field">Show
            <select value={f.hallucination} onChange={set("hallucination")}>
              <option value="true">Hallucinations only</option>
              <option value="false">Non-hallucinations only</option>
              <option value="">Everything</option>
            </select>
          </label>
          <label className="field">Verdict
            <select value={f.verdict} onChange={set("verdict")}>
              <option value="">Any verdict</option>
              {Object.keys(VERDICT_LABEL).map((v) => (
                <option key={v} value={v}>{VERDICT_LABEL[v]}{facets?.verdicts?.[v] ? ` (${facets.verdicts[v]})` : ""}</option>
              ))}
            </select>
          </label>
          <label className="field">Failure type
            <select value={f.failure_type} onChange={set("failure_type")}>
              <option value="">Any failure</option>
              {Object.entries(facets?.failure_types || {}).map(([k, v]) => <option key={k} value={k}>{pretty(k)} ({v})</option>)}
            </select>
          </label>
        </div>
      </Card>

      <ErrorBox error={res.error} />
      {res.loading && <Loading rows={3} />}
      {res.data && !res.loading && (
        <>
          <div className="row between">
            <span className="muted" style={{ fontSize: 13 }}>
              {res.data.total.toLocaleString()} matching answers · showing {res.data.total ? offset + 1 : 0}–{Math.min(offset + PAGE, res.data.total)}
            </span>
            <div className="row">
              <button className="iconbtn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))} aria-label="Previous"><ChevronLeft size={16} /></button>
              <button className="iconbtn" disabled={offset + PAGE >= res.data.total} onClick={() => setOffset(offset + PAGE)} aria-label="Next"><ChevronRight size={16} /></button>
            </div>
          </div>
          {res.data.items.length === 0 && (f.hallucination === "true" ? (
            <Empty title="No hallucinations to show here">
              No model hallucinated on the questions shown for this selection.{" "}
              <button style={{ background: "none", border: "none", padding: 0, color: "var(--accent)", cursor: "pointer", font: "inherit", textDecoration: "underline" }} onClick={() => { setOffset(0); setF((s) => ({ ...s, hallucination: "" })); }}>Show all answers</button>
            </Empty>
          ) : <Empty title="Nothing matches these filters">Try widening the filters.</Empty>)}
          {res.data.items.map((item) => <AutopsyCard key={`${item.provider}-${item.question_id}`} item={item} />)}
        </>
      )}
    </div>
  );
}

function AutopsyCard({ item }) {
  const counts = item.claims.reduce((acc, c) => ({ ...acc, [c.verdict]: (acc[c.verdict] || 0) + 1 }), {});
  return (
    <Card className="fade-in">
      <div className="row between" style={{ marginBottom: 12 }}>
        <div className="row">
          <ModelChip id={item.provider} />
          <span className="pill">{DOMAINS[item.domain]?.label || item.domain}</span>
          {item.category && <span className="pill">{pretty(item.category)}</span>}
        </div>
        <div className="row">
          {item.hallucination ? <span className="pill bad">Hallucination</span> : <span className="pill good">No hallucination</span>}
          <Verdict value={item.answer_verdict} />
        </div>
      </div>

      <h3 style={{ fontSize: 16, lineHeight: 1.45 }}>{item.question}</h3>

      <div className="grid g2 mt">
        <div>
          <div className="eyebrow" style={{ marginBottom: 8 }}>Model answer</div>
          <div className="answerbox">{item.answer}</div>
        </div>
        <div>
          <div className="row between" style={{ marginBottom: 8 }}>
            <div className="eyebrow"><Microscope size={12} style={{ verticalAlign: -1 }} /> Claim-by-claim autopsy</div>
            <div className="row" style={{ gap: 6 }}>
              {Object.entries(counts).map(([k, v]) => <span key={k} className={`pill ${VERDICT_STYLE[k] ?? ""}`}>{v} {k.toLowerCase()}</span>)}
            </div>
          </div>
          <div className="stack" style={{ gap: 8 }}>
            {item.claims.map((c, i) => (
              <div key={i} className={`claim ${c.verdict}`}>
                <span className={`pill ${VERDICT_STYLE[c.verdict] ?? ""}`} style={{ alignSelf: "start" }}>{c.verdict}</span>
                <div>
                  <p>{c.claim} {!c.is_core && <span className="muted" style={{ fontSize: 11 }}>(background)</span>}</p>
                  {c.failure_type && <div className="ev">Failure: <b>{pretty(c.failure_type)}</b></div>}
                  {c.reference_evidence && <div className="ev">Evidence: {c.reference_evidence}</div>}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {item.explanation && <p style={{ fontSize: 13.5, color: "var(--text-2)", margin: "14px 0 0" }}><b>Judge's reasoning:</b> {item.explanation}</p>}

      <details style={{ marginTop: 12 }}>
        <summary>Reference data the judge used</summary>
        <div className="refbox" style={{ marginTop: 8 }}>{item.reference}</div>
        {item.rule_scorer?.status && (
          <p className="muted" style={{ fontSize: 12 }}>
            Rule-based scorer said: {item.rule_scorer.status}
            {item.rule_scorer.hallucination != null && item.rule_scorer.hallucination !== item.hallucination ? " — disagrees with the judge" : ""}
          </p>
        )}
      </details>
    </Card>
  );
}
