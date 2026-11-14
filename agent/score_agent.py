"""
Judge CoVe agent answers and compare with the baseline on the same questions.

Usage:
    python agent/score_agent.py --run-name cove

Uses the same primary judge as the main study (cached). Reports, per
provider x domain and overall: baseline vs agent hallucination rate,
accuracy and over-refusal; McNemar exact p-value on paired hallucination
flips; bootstrap 95% CI (seed 42) of the hallucination-rate difference;
average API calls per question. Output: results/metrics/agent_metrics.json
"""

import argparse
import json
import math
import random
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

AGENT_DIR = ROOT / "results" / "agent"
OUT = ROOT / "results" / "metrics" / "agent_metrics.json"
CHALLENGE = ("false_premise", "fabricated", "unsupported", "ambiguous", "adversarial")


def mcnemar_exact(b, c):
    """Two-sided exact McNemar p-value from discordant counts b and c."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return round(min(1.0, 2 * tail), 4)


def bootstrap_diff(pairs, resamples=2000, seed=42):
    """95% CI of mean(agent - baseline) hallucination over paired items."""
    if not pairs:
        return None
    rng = random.Random(seed)
    diffs = [a - b for b, a in pairs]
    means = sorted(
        sum(diffs[rng.randrange(len(diffs))] for _ in diffs) / len(diffs) for _ in range(resamples)
    )
    return [round(means[int(0.025 * resamples)], 4), round(means[int(0.975 * resamples) - 1], 4)]


def is_challenge(r):
    text = f"{r.get('question_type') or ''} {r.get('category') or ''}".lower()
    return any(m in text for m in CHALLENGE)


def load_judgements(path):
    from evaluation.llm_judge import renormalise

    latest = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("status") == "ok" and r.get("variant") == "original" and r.get("repeat", 0) == 0:
                latest[str(r["question_id"])] = renormalise(r)
    return latest


def compare(pairs, calls):
    """pairs: list of (baseline_record, agent_record)."""
    n = len(pairs)
    if not n:
        return None
    hb = [int(b["hallucination"]) for b, _ in pairs]
    ha = [int(a["hallucination"]) for _, a in pairs]
    ok = lambda r: r["answer_verdict"] in ("CORRECT", "CORRECT_ABSTENTION")  # noqa: E731
    factual = [(b, a) for b, a in pairs if not is_challenge(b)]
    over = lambda r: r["answer_verdict"] == "UNNECESSARY_ABSTENTION"  # noqa: E731
    b_flips = sum(1 for x, y in zip(hb, ha) if x == 1 and y == 0)
    c_flips = sum(1 for x, y in zip(hb, ha) if x == 0 and y == 1)
    return {
        "n": n,
        "baseline_hallucination": round(sum(hb) / n, 4),
        "agent_hallucination": round(sum(ha) / n, 4),
        "difference": round((sum(ha) - sum(hb)) / n, 4),
        "difference_ci95": bootstrap_diff(list(zip(hb, ha))),
        "fixed_hallucinations": b_flips,
        "new_hallucinations": c_flips,
        "mcnemar_p": mcnemar_exact(b_flips, c_flips),
        "baseline_accuracy": round(sum(ok(b) for b, _ in pairs) / n, 4),
        "agent_accuracy": round(sum(ok(a) for _, a in pairs) / n, 4),
        "baseline_over_refusal": round(sum(over(b) for b, _ in factual) / len(factual), 4) if factual else None,
        "agent_over_refusal": round(sum(over(a) for _, a in factual) / len(factual), 4) if factual else None,
        "avg_calls_per_question": round(sum(calls) / len(calls), 2) if calls else None,
    }


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-name", default="cove")
    parser.add_argument("--no-judge", action="store_true", help="Only summarise existing judgements")
    args = parser.parse_args()

    from evaluation.llm_judge import (
        CricketGroundTruth, QuestionIndex, judge_model_id, judge_responses, judgement_path,
    )

    files = sorted(AGENT_DIR.glob(f"*_{args.run_name}_agent.jsonl"))
    if not files:
        print("No agent answer files found. Run agent/run_agent.py first.")
        return
    index, gt = QuestionIndex(), CricketGroundTruth()
    primary = judge_model_id("primary")

    groups = defaultdict(lambda: {"pairs": [], "calls": []})
    for path in files:
        if not args.no_judge:
            judge_responses(path, ["primary"], index, gt, request_delay=6)
        rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        provider = rows[0]["provider"].replace("+cove", "") if rows else "?"
        domain = rows[0]["domain"] if rows else "?"
        agent = load_judgements(judgement_path("primary", primary, path))
        base = load_judgements(judgement_path("primary", primary, f"{provider}_{domain}_pilot100.jsonl"))
        calls = {str(r["question_id"]): r.get("calls") or 0 for r in rows}
        for qid, a in agent.items():
            if qid in base:
                for key in ((provider, domain), (provider, "ALL"), ("ALL", "ALL")):
                    groups[key]["pairs"].append((base[qid], a))
                    groups[key]["calls"].append(calls.get(qid, 0))

    report = {"run_name": args.run_name, "judge": primary, "results": {}}
    print(f"{'provider':<18}{'domain':<13}{'n':>4} {'base':>7} {'agent':>7} {'diff':>7}  {'95% CI':<18}{'fixed':>6}{'new':>5}{'p':>8}{'calls':>7}")
    for (provider, domain), g in sorted(groups.items()):
        res = compare(g["pairs"], g["calls"])
        if not res:
            continue
        report["results"].setdefault(provider, {})[domain] = res
        ci = res["difference_ci95"]
        print(f"{provider:<18}{domain:<13}{res['n']:>4} {res['baseline_hallucination']:>7.2f} {res['agent_hallucination']:>7.2f} "
              f"{res['difference']:>+7.2f}  [{ci[0]:+.2f},{ci[1]:+.2f}]    {res['fixed_hallucinations']:>6}{res['new_hallucinations']:>5}"
              f"{res['mcnemar_p']:>8}{res['avg_calls_per_question']:>7}")
    report["notes"] = [
        "Paired comparison on identical questions; baseline = the model's normal single-call answer.",
        "difference < 0 means the agent hallucinates less. McNemar exact test on hallucination flips.",
        "Agent is closed-book Chain-of-Verification; it never sees the benchmark reference data.",
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved: {OUT}")


if __name__ == "__main__":
    main()
