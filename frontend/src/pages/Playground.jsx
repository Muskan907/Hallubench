import { useState } from "react";
import { Clock, Send } from "lucide-react";
import { Card, ErrorBox, ModelChip, Notice } from "../components/ui";
import { MODELS, MODEL_IDS, api, useApi } from "../lib";

export default function Playground() {
  const config = useApi("/config");
  const [q, setQ] = useState("");
  const [selected, setSelected] = useState(MODEL_IDS);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [results, setResults] = useState([]);
  const ready = new Set((config.data?.providers || []).filter((p) => p.configured).map((p) => p.id));
  const toggle = (id) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));

  async function ask() {
    if (!q.trim() || !selected.length) return;
    setBusy(true); setError(""); setResults([]);
    try {
      const d = await api("/playground/ask", { method: "POST", body: JSON.stringify({ question: q, providers: selected, domain: "general" }) });
      setResults(d.results || []);
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }

  return (
    <div className="stack">
      <Card title="Ask all models at once" sub="The same question goes to every selected model in parallel. Free-form questions have no reference answer, so they are not scored — use the Smart Router for evidence-based recommendations.">
        <textarea rows={3} value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. Who was the Player of the Match in the 2011 Cricket World Cup final?" />
        <div className="row between" style={{ marginTop: 14 }}>
          <div className="row">
            {MODEL_IDS.map((id) => (
              <label key={id} className="check" style={{ opacity: ready.has(id) ? 1 : 0.5 }}>
                <input type="checkbox" checked={selected.includes(id)} onChange={() => toggle(id)} disabled={!ready.has(id)} />
                <ModelChip id={id} sub={false} />
              </label>
            ))}
          </div>
          <button className="btn" disabled={busy || !q.trim() || !selected.length} onClick={ask}><Send size={15} /> {busy ? "Asking…" : "Ask models"}</button>
        </div>
        <p className="muted" style={{ fontSize: 12, marginBottom: 0 }}>Each model costs one free-tier request.</p>
      </Card>

      <ErrorBox error={error} />
      {busy && <Notice>Waiting for {selected.length} model{selected.length > 1 ? "s" : ""}… free tiers can take 5–40 seconds.</Notice>}

      {results.length > 0 && (
        <div className="grid g2">
          {results.map((r) => (
            <Card key={r.provider} className="fade-in" style={{ borderTop: `3px solid ${MODELS[r.provider]?.hex || "var(--line)"}` }}>
              <div className="row between" style={{ marginBottom: 10 }}>
                <ModelChip id={r.provider} />
                <span className="muted row" style={{ gap: 6, fontSize: 12.5 }}><Clock size={13} /> {r.latency_seconds ?? "—"} s</span>
              </div>
              {r.status === "success" ? <div className="answerbox">{r.answer}</div> : <Notice warn>{r.error}</Notice>}
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
