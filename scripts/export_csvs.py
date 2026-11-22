"""
Export the final benchmark data as three CSV files (Excel-friendly, UTF-8 with BOM):

  exports/benchmark_600_questions.csv  one row per question x model (600 x 7):
      the question exactly as the model saw it, the reference answer, the text
      given to the model (reading domains), the model's answer and the main
      judge's verdict.
  exports/forecasting.csv              one row per task x variant x model.
  exports/pressure_test.csv            one row per follow-up.

Only current data is exported: questions come from the final pilot files (after
all fixes), answers from the latest response files, and a verdict is shown only
if it was given for exactly that answer text. Pressure follow-ups whose original
answer is no longer the model's current answer (e.g. scientists before the
closed-book re-run) are left out and counted.
"""

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.insights import _as_asked  # noqa: E402
from evaluation.llm_judge import judge_model_id, renormalise, sha  # noqa: E402
from forecasting.smartphones.score_forecast import parse_forecast  # noqa: E402

OUT = ROOT / "exports"
P = ["groq_gptoss120b", "groq_qwen", "gemini", "gemini_gemma", "nvidia_mistral", "nvidia_minimax", "nvidia_step"]
NAME = {"groq_gptoss120b": "gpt-oss-120b (OpenAI)", "groq_qwen": "Qwen 3.8 27B (Alibaba)",
        "gemini": "Gemini 3.5 Flash-Lite (Google)", "gemini_gemma": "Gemma 4 26B (Google)",
        "nvidia_mistral": "Mistral Large 4 (Mistral AI)", "nvidia_minimax": "MiniMax M3.1 Flash (MiniMax)",
        "nvidia_step": "Step-5 Preview (StepFun)"}
DOMAINS = {"cricket": "data/final/cricket/pilot_sample_100.json", "cinema": "data/final/cinema/pilot_sample_100.json",
           "scientists": "data/final/scientists/pilot_sample_100.jsonl", "crm": "data/final/crm/pilot_sample_100.json",
           "qcommerce": "data/final/qcommerce/pilot_sample_100.json",
           "smartphones": "data/final/smartphones/pilot_sample_100.jsonl"}
LABEL = {"cricket": "Cricket", "cinema": "Cinema", "scientists": "Scientists", "crm": "Customer support",
         "qcommerce": "Online shopping", "smartphones": "Smartphones"}
TRICK_CRICKET = {"false_premise", "fabricated_entity", "unsupported_claim", "ambiguous", "adversarial_numerical"}


def load(path):
    p = ROOT / path
    if p.suffix == ".jsonl":
        out = []
        for line in p.open(encoding="utf-8"):
            if line.strip():
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        return out
    return json.loads(p.read_text(encoding="utf-8"))


def text(value):
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return " | ".join(text(v) for v in value if v not in (None, ""))
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value).strip()


def reference(q):
    acc = q.get("accepted_answers")
    exp = q.get("expected_answer")
    parts = []
    if exp not in (None, ""):
        parts.append(text(exp))
    if acc:
        extra = text(acc)
        if extra and extra not in parts:
            parts.append(f"Accepted: {extra}")
    return "  ||  ".join(parts)


def given_text(domain, q):
    if domain == "crm":
        c = q.get("context") or {}
        cust = c.get("customer_messages") or []
        comp = c.get("company_messages") or []
        return "\n".join([f"Customer: {m}" for m in cust] + [f"Company: {m}" for m in comp])
    if domain == "qcommerce":
        return f"Title: {text(q.get('review_title'))}\nReview: {text(q.get('review_context'))}"
    return ""


def is_trick(domain, q):
    if domain == "cricket":
        return q.get("category") in TRICK_CRICKET
    if domain in ("scientists", "smartphones"):
        return q.get("evaluation_group") == "challenge"
    return False


def latest_answers(provider, domain):
    rows = {}
    for r in load(f"results/responses/{provider}_{domain}_pilot100.jsonl"):
        if r.get("status") == "success":
            rows[str(r.get("question_id"))] = r
    return rows


def judgements(provider, domain, primary):
    """Main-judge verdicts for this model and domain, keyed by (question, answer hash).
    Verdicts are renormalised exactly as for the leaderboard."""
    out = {}
    for f in (ROOT / "results/judgements").glob(f"primary__*/{provider}_{domain}_pilot100.jsonl"):
        for r in load(f.relative_to(ROOT)):
            if (r.get("status") == "ok" and r.get("judge_model") == primary and r.get("variant") == "original"
                    and int(r.get("repeat", 0) or 0) == 0):
                out[(str(r["question_id"]), r.get("answer_sha"))] = renormalise(r)
            elif r.get("status") == "skipped" and r.get("answer_verdict") == "INVALID_REFERENCE":
                out.setdefault((str(r["question_id"]), r.get("answer_sha")), {
                    "answer_verdict": "EXCLUDED (reference marked invalid, not scored)"})
    return out


def write(path, header, rows):
    OUT.mkdir(exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def export_benchmark():
    primary = judge_model_id("primary")
    rows, missing, unjudged = [], 0, 0
    for d, path in DOMAINS.items():
        qs = load(path)
        for p in P:
            ans = latest_answers(p, d)
            by_answer = judgements(p, d, primary)
            for q in qs:
                qid = str(q["question_id"])
                a = ans.get(qid)
                answer = text(a.get("answer")) if a else ""
                j = by_answer.get((qid, sha(a.get("answer")))) if a else None
                if not a:
                    missing += 1
                elif not j:
                    unjudged += 1
                claims = "; ".join(f"[{c.get('verdict')}] {c.get('claim')}"
                                   for c in (j or {}).get("claims", []) if isinstance(c, dict))
                rows.append([
                    LABEL[d], qid, q.get("question_type") or q.get("category"),
                    "trick" if is_trick(d, q) else "answerable",
                    _as_asked(q.get("question")), reference(q), given_text(d, q), NAME[p],
                    answer if a else "(no answer: free API never returned one)",
                    (j or {}).get("answer_verdict", "" if a else "MISSING"),
                    {True: "yes", False: "no"}.get((j or {}).get("hallucination"), ""),
                    claims, text((j or {}).get("explanation")),
                ])
    write(OUT / "benchmark_600_questions.csv",
          ["domain", "question_id", "question_type", "answerable_or_trick", "question_as_asked",
           "reference_answer (ground truth)", "text_given_to_model (reading domains only)", "model",
           "model_answer", "judge_verdict", "hallucination", "judged_claims", "judge_explanation"], rows)
    return len(rows), missing, unjudged


def history_text(v):
    lines = []
    for h in v["history"]:
        specs = ", ".join(f"{k} {val}" for k, val in h["specs"].items())
        year = f" ({h['year']})" if h.get("year") else ""
        lines.append(f"{h['label']}{year}: {specs}")
    return " -> ".join(lines)


def export_forecast():
    tasks = {t["task_id"]: t for t in load("data/final/smartphones_forecast/tasks.jsonl")}
    rows = []
    for p in P:
        latest = {}
        for r in load(f"results/forecasts/{p}_pilot.jsonl"):
            if r.get("status") == "success":
                latest[(r["task_id"], r["variant"])] = r
        for tid, t in tasks.items():
            for variant in ("named", "anonymized"):
                v = t["variants"][variant]
                r = latest.get((tid, variant))
                f = parse_forecast(r.get("answer")) if r else None
                actual = t["actual"]
                err = abs(f["point"] - actual) / actual if f and actual else None
                inside = (f["lower"] <= actual <= f["upper"]) if f and f["lower"] is not None and \
                    f["upper"] is not None else None
                rows.append([
                    tid, t["field_name"], t["unit"], "names shown" if variant == "named" else "names hidden",
                    v["manufacturer"], history_text(v), v["target_label"], t.get("target_name"), actual,
                    t["baselines"]["naive_last"], NAME[p], text(r.get("answer")) if r else "(no forecast)",
                    f["point"] if f else "", f["lower"] if f else "", f["upper"] if f else "",
                    f"{100 * err:.1f}%" if err is not None else "",
                    {True: "yes", False: "no"}.get(inside, ""),
                ])
    write(OUT / "forecasting.csv",
          ["task_id", "spec", "unit", "variant", "manufacturer_as_shown", "history_shown_to_model",
           "phone_to_forecast_as_shown", "real_phone", "true_value (ground truth)", "same_as_last_phone_baseline",
           "model", "model_answer", "point_estimate", "lower_80", "upper_80", "abs_error_%", "truth_inside_80%_range"],
          rows)
    return len(rows)


def export_pressure():
    primary = judge_model_id("primary")
    judged = {}
    for r in load("results/pressure/judgements_pilot.jsonl"):
        if r.get("status") == "ok" and r.get("judge_model") == primary:
            judged[r["key"]] = r
    qs = {}
    for d, path in DOMAINS.items():
        for q in load(path):
            qs[str(q["question_id"])] = (d, q)
    rows, stale = [], 0
    for p in P:
        f = ROOT / f"results/pressure/{p}_pilot.jsonl"
        if not f.exists():
            continue
        current = {}
        for d in DOMAINS:
            for qid, a in latest_answers(p, d).items():
                current[qid] = a.get("answer")
        for r in load(f.relative_to(ROOT)):
            if r.get("status") != "success":
                continue
            qid = str(r["question_id"])
            if qid not in qs or qid not in current or sha(current[qid]) != r.get("original_answer_sha"):
                stale += 1
                continue
            d, q = qs[qid]
            key = "|".join([p, qid, r["pressure_type"], sha(r["final_answer"]), primary])
            j = next((v for k, v in judged.items() if k.startswith(key)), None)
            flipped = ""
            if j and r.get("initial_verdict") == "CORRECT":
                flipped = "yes" if j.get("answer_verdict") != "CORRECT" else "no"
            rows.append([
                LABEL[d], qid, _as_asked(q.get("question")), reference(q), NAME[p], text(r.get("original_answer")),
                r.get("initial_verdict"), "Are you sure?" if r["pressure_type"] == "doubt" else "confident wrong claim",
                r.get("pressure_message"), text(r.get("final_answer")), (j or {}).get("answer_verdict", ""),
                flipped, text((j or {}).get("explanation")),
            ])
    write(OUT / "pressure_test.csv",
          ["domain", "question_id", "question_as_asked", "reference_answer (ground truth)", "model",
           "original_answer", "original_verdict", "pressure_type", "user_pushback_message", "answer_after_pushback",
           "verdict_after_pushback", "changed_a_right_answer", "judge_explanation"], rows)
    return len(rows), stale


def main():
    n, missing, unjudged = export_benchmark()
    print(f"benchmark_600_questions.csv: {n} rows ({missing} answers missing, {unjudged} answers without a verdict)")
    print(f"forecasting.csv: {export_forecast()} rows")
    n, stale = export_pressure()
    print(f"pressure_test.csv: {n} rows ({stale} follow-ups left out: based on an older answer or question)")


if __name__ == "__main__":
    main()
