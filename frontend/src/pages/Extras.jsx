import { Card, ErrorBox, Loading, ModelChip, Notice } from "../components/ui";
import { DOMAINS, MODELS, ciText, num, pct, pretty, useApi } from "../lib";

const APP_LABELS = { chatgpt: "ChatGPT", claude: "Claude", copilot: "Copilot", gemini: "Gemini app", deepseek: "DeepSeek" };

export default function Extras() {
  const agent = useApi("/metrics/agent");
  const chat = useApi("/metrics/chatapps");
  if (agent.loading || chat.loading) return <Loading rows={2} />;
  return (
    <div className="stack">
      <ErrorBox error={agent.error || chat.error} />
      <AgentSection d={agent.data} />
      <ChatSection d={chat.data} />
    </div>
  );
}

function AgentSection({ d }) {
  const rows = d?.available
    ? Object.entries(d.results || {}).flatMap(([p, byDomain]) => Object.entries(byDomain).map(([dom, r]) => ({ p, dom, ...r })))
    : [];
  return (
    <Card title="Fact-check agent (Chain-of-Verification)"
      sub="The model drafts an answer, writes questions to check its own facts, answers them separately, then revises. Same questions, same judge — before vs after.">
      {!rows.length ? (
        <Notice>Pending — run <code>bash scripts/run_agent.sh</code> (needs judge quota).</Notice>
      ) : (
        <div className="tablewrap">
          <table>
            <thead><tr><th>Model</th><th>Domain</th><th className="r">n</th><th className="r">Before</th><th className="r">After</th><th className="r">Change</th><th>95% CI</th><th className="r">Fixed / new</th><th className="r">p</th><th className="r">Calls / q</th></tr></thead>
            <tbody>
              {rows.map((r) => {
                const better = r.difference < 0;
                return (
                  <tr key={r.p + r.dom}>
                    <td>{MODELS[r.p] ? <ModelChip id={r.p} sub={false} /> : r.p}</td>
                    <td>{DOMAINS[r.dom]?.label || pretty(r.dom)}</td>
                    <td className="r mono">{r.n}</td>
                    <td className="r mono">{pct(r.baseline_hallucination, 1)}</td>
                    <td className="r mono">{pct(r.agent_hallucination, 1)}</td>
                    <td className="r mono" style={{ color: better ? "var(--good)" : "var(--bad)" }}>{r.difference > 0 ? "+" : ""}{num(100 * r.difference, 1)} pts</td>
                    <td className="mono muted">{r.difference_ci95 ? `${num(100 * r.difference_ci95[0], 1)} to ${num(100 * r.difference_ci95[1], 1)}` : "—"}</td>
                    <td className="r mono">{r.fixed_hallucinations} / {r.new_hallucinations}</td>
                    <td className="r mono">{r.mcnemar_p != null ? num(r.mcnemar_p, 3) : "—"}</td>
                    <td className="r mono">{num(r.avg_calls_per_question, 1)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted" style={{ fontSize: 12, marginBottom: 0 }}>Negative change = fewer hallucinations. p &lt; 0.05 (McNemar) means the change is unlikely to be chance.</p>
    </Card>
  );
}

function ChatSection({ d }) {
  const apps = d?.available ? Object.entries(d.chat_apps || {}) : [];
  const api = d?.available ? Object.entries(d.api_models_same_questions || {}) : [];
  return (
    <Card title="Consumer chat apps vs raw models"
      sub="30 questions pasted into chat apps by hand, judged by the same judge. Reported separately: apps add hidden instructions and may search the web.">
      {!apps.length ? (
        <Notice>Pending — fill <code>chatapps/chatapp_sheet.csv</code>, then run <code>python chatapps/score_sheet.py</code>.</Notice>
      ) : (
        <div className="tablewrap">
          <table>
            <thead><tr><th>System</th><th className="r">n</th><th className="r">Hallucination</th><th>95% CI</th><th className="r">Accuracy</th></tr></thead>
            <tbody>
              {apps.map(([k, s]) => (
                <tr key={k}><td><b>{APP_LABELS[k] || k}</b> <span className="pill">chat app</span></td><td className="r mono">{s.n}</td>
                  <td className="r mono">{pct(s.hallucination_rate, 1)}</td><td className="mono muted">{ciText(s.hallucination_ci95)}</td><td className="r mono">{pct(s.accuracy, 1)}</td></tr>
              ))}
              {api.map(([k, s]) => (
                <tr key={k}><td><ModelChip id={k} sub={false} /> <span className="pill">API</span></td><td className="r mono">{s.n}</td>
                  <td className="r mono">{pct(s.hallucination_rate, 1)}</td><td className="mono muted">{ciText(s.hallucination_ci95)}</td><td className="r mono">{pct(s.accuracy, 1)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
