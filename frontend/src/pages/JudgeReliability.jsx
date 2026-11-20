import { CheckCircle2, Repeat, Ruler, Scale, UserCheck, Users } from "lucide-react";
import { Card, ErrorBox, Loading, Notice } from "../components/ui";
import { num, pct, useApi } from "../lib";

const kappaWord = (k) => (k == null ? "not measured" : k < 0.2 ? "slight" : k < 0.4 ? "fair" : k < 0.6 ? "moderate" : k < 0.8 ? "substantial" : "almost perfect");

export default function JudgeReliability() {
  const res = useApi("/metrics/reliability");
  if (res.error) return <ErrorBox error={res.error} />;
  if (res.loading) return <Loading rows={2} />;
  const d = res.data;
  if (!d?.available) return <Notice warn>Run <code>python evaluation/judge_reliability.py</code> to produce the report.</Notice>;

  const primary = d.per_judge?.primary || {};
  const inter = d.inter_judge?.hallucination_label || {};
  const tests = [
    { icon: UserCheck, title: "Agreement with humans", value: primary.human_agreement?.hallucination_label?.agreement, n: primary.human_agreement?.hallucination_label?.n,
      kappa: primary.human_agreement?.hallucination_label?.kappa, desc: "Judge verdicts compared with blind hand labels. The real proof the judge is right.", pending: !d.human_labels_found },
    { icon: Users, title: "Agreement with a second judge", value: inter.agreement, n: inter.n, kappa: inter.kappa,
      desc: "Two independent judges (Gemini 3.1 Flash-Lite on 2,359 answers, Baidu ERNIE on a sample) re-judge the same answers." },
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
            <b>One fixed judge scores every model.</b>
            <span className="muted" style={{ fontSize: 13.5 }}> Primary judge: {(d.judges?.primary || []).join(", ")} · it never sees which model wrote an answer, and it is given the source data, so it compares instead of guessing.</span>
          </div>
        </div>
      </Card>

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
