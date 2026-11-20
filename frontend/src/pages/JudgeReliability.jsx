import { CheckCircle2, Repeat, Ruler, Scale, UserCheck, Users } from "lucide-react";
import { Card, ErrorBox, Loading, Notice } from "../components/ui";
import { num, pct, useApi } from "../lib";

const JUDGES = [
  { role: "primary", label: "Main judge", fallback: "nvidia/nemotron-3-ultra-550b-a55b", company: "NVIDIA", covers: "All 7 models, every answer" },
  { role: "secondary", label: "Second judge", fallback: "gemini-3.1-flash-lite", company: "Google", covers: "The 4 original models (judged before the 3 newest models were added)" },
  { role: "other:baidu/ernie-5.5-flash-preview:free", label: "Third judge (sample)", fallback: "baidu/ernie-5.5-flash-preview", company: "Baidu", covers: "A small random sample" },
];
const ROLE_NAME = { primary: "Nemotron 3 Ultra (main)", secondary: "Gemini 3.1 Flash-Lite (second)", "other:baidu/ernie-5.5-flash-preview:free": "ERNIE 5.5 Flash (third)" };

const kappaWord = (k) => (k == null ? "not measured" : k < 0.2 ? "slight" : k < 0.4 ? "fair" : k < 0.6 ? "moderate" : k < 0.8 ? "substantial" : "almost perfect");

export default function JudgeReliability() {
  const res = useApi("/metrics/reliability");
  if (res.error) return <ErrorBox error={res.error} />;
  if (res.loading) return <Loading rows={2} />;
  const d = res.data;
  if (!d?.available) return <Notice warn>Run <code>python evaluation/judge_reliability.py</code> to produce the report.</Notice>;

  const primary = d.per_judge?.primary || {};
  const inter = d.inter_judge?.hallucination_label || {};
  const pairs = Object.entries(d.inter_judge_pairs || {})
    .map(([key, v]) => {
      const [a, b] = key.split(" vs ");
      return { a, b, name: `${ROLE_NAME[a] || a} vs ${ROLE_NAME[b] || b}`, ...(v.hallucination_label || {}) };
    })
    .filter((p) => ROLE_NAME[p.a] && ROLE_NAME[p.b] && p.n)
    .sort((x, y) => y.n - x.n);
  const tests = [
    { icon: UserCheck, title: "Agreement with humans", value: primary.human_agreement?.hallucination_label?.agreement, n: primary.human_agreement?.hallucination_label?.n,
      kappa: primary.human_agreement?.hallucination_label?.kappa, desc: "Judge verdicts compared with blind hand labels. The real proof the judge is right.", pending: !d.human_labels_found },
    { icon: Users, title: "Agreement with the second judge", value: inter.agreement, n: inter.n, kappa: inter.kappa,
      desc: "Gemini 3.1 Flash-Lite (Google) judged the same answers of the 4 original models on its own; this is how often it reached the same verdict as the main judge." },
    { icon: Repeat, title: "Repeatability", value: primary.repeatability?.hallucination_label?.agreement, n: primary.repeatability?.hallucination_label?.n,
      desc: "Same answer judged twice — does the verdict stay the same?" },
    { icon: Ruler, title: "No length bias", value: primary.length_bias?.flip_rate != null ? 1 - primary.length_bias.flip_rate : null, n: primary.length_bias?.n,
      desc: "Answer padded with filler words (no new facts). Verdict should not change." },
    { icon: Scale, title: "Agreement with rule-based scorer", value: primary.rule_scorer_agreement?.agreement, n: primary.rule_scorer_agreement?.n, kappa: primary.rule_scorer_agreement?.kappa,
      desc: "Low is expected: the old keyword rules miss paraphrases and correct refusals. Disagreements go to human review." },
  ];

  return (
    <div className="stack">
      <Card tight>
        <div className="row" style={{ gap: 16 }}>
          <CheckCircle2 size={22} color="var(--accent)" />
          <div style={{ flex: 1 }}>
            <b>One fixed main judge scores every model; a second judge checks it.</b>
            <span className="muted" style={{ fontSize: 13.5 }}> Judging is blind: a judge sees only the question, the source-verified correct answer and the model's response, never the model's name or company.</span>
          </div>
        </div>
      </Card>

      <Card title="Judges used" sub="Three independent AI judges from three companies; none of them is a tested model." tight>
        <div className="tablewrap">
          <table>
            <thead><tr><th>Role</th><th>Judge model</th><th>Company</th><th className="r">Answers judged</th><th>Covers</th></tr></thead>
            <tbody>
              {JUDGES.map((j) => (
                <tr key={j.role}>
                  <td><b>{j.label}</b></td>
                  <td className="mono" style={{ fontSize: 13 }}>{(d.judges?.[j.role] || [j.fallback]).join(", ")}</td>
                  <td>{j.company}</td>
                  <td className="r mono">{d.judgement_counts?.[j.role] ?? "—"}</td>
                  <td className="muted" style={{ fontSize: 13 }}>{j.covers}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {pairs.length > 0 && (
        <Card title="How often the judges agree" sub="Same answer, judged separately by two judges: share of identical hallucination verdicts." tight>
          <div className="tablewrap">
            <table>
              <thead><tr><th>Judge pair</th><th className="r">Shared answers</th><th className="r">Agreement</th><th className="r">Cohen's κ</th></tr></thead>
              <tbody>
                {pairs.map((p) => (
                  <tr key={p.name}>
                    <td>{p.name}</td>
                    <td className="r mono">{p.n}</td>
                    <td className="r mono">{pct(p.agreement, 1)}</td>
                    <td className="r mono">{num(p.kappa)} <span className="muted">({kappaWord(p.kappa)})</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <div className="grid g3">
        {tests.map((t) => (
          <Card key={t.title} tight className="fade-in">
            <div className="row between">
              <div className="row"><t.icon size={18} color="var(--accent-2)" /><b style={{ fontSize: 14 }}>{t.title}</b></div>
              {t.pending || t.value == null ? <span className="pill warn">Pending</span> : <span className="pill good">n = {t.n}</span>}
            </div>
            <div style={{ fontSize: 26, fontWeight: 800, letterSpacing: "-0.03em", margin: "8px 0 2px" }} className="num">
              {t.value == null ? "—" : pct(t.value, 0)}
            </div>
            {t.kappa != null && <div className="muted" style={{ fontSize: 12.5 }}>Cohen's κ = {num(t.kappa)} ({kappaWord(t.kappa)})</div>}
            <p className="muted" style={{ fontSize: 13, marginBottom: 0 }}>{t.desc}</p>
          </Card>
        ))}
        <Card tight>
          <b style={{ fontSize: 14 }}>Reading these numbers</b>
          <ul className="muted" style={{ fontSize: 13, lineHeight: 1.7, paddingLeft: 18, marginBottom: 0 }}>
            {(d.notes || []).map((n) => <li key={n}>{n}</li>)}
          </ul>
        </Card>
      </div>

      {primary.length_bias?.n > 0 && (
        <Card title="Length-bias detail" tight>
          <p className="muted" style={{ fontSize: 13.5, margin: 0 }}>
            Of {primary.length_bias.n} padded answers, {primary.length_bias.more_lenient_when_longer} became more lenient and {primary.length_bias.stricter_when_longer} stricter.
          </p>
        </Card>
      )}
    </div>
  );
}
