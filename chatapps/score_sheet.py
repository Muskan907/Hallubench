"""
Score the filled chat-app sheet with the same LLM judge as the main study.

Reads chatapps/chatapp_sheet.csv (answers pasted into <app>_answer columns),
writes one response file per app, judges every answer with the primary
judge (cached), and writes results/metrics/chatapp_metrics.json with
per-app hallucination rate and accuracy (Wilson 95% CIs), plus the four API
models on the SAME questions for comparison.

Usage: python chatapps/score_sheet.py
"""

import csv
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evaluation.llm_judge import (  # noqa: E402
    CricketGroundTruth, JUDGEMENTS_DIR, QuestionIndex, judge_model_id, judge_responses,
    model_slug, renormalise,
)

SHEET = ROOT / "chatapps" / "chatapp_sheet.csv"
RESP = ROOT / "results" / "responses"
OUT = ROOT / "results" / "metrics" / "chatapp_metrics.json"
APPS = ["chatgpt", "claude", "copilot", "gemini", "deepseek"]
API_MODELS = ["groq_gptoss120b", "groq_qwen", "gemini", "gemini_gemma"]


def wilson(k, n, z=1.96):
    if not n:
        return None, [None, None]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(p, 4), [round(max(0, c - h), 4), round(min(1, c + h), 4)]


def judged(path, qids):
    """Latest primary-judge verdict per question for one response file."""
    jpath = JUDGEMENTS_DIR / f"primary__{model_slug(judge_model_id('primary'))}" / f"{path.stem}.jsonl"
    out = {}
    if jpath.exists():
        for line in jpath.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("status") == "ok" and r.get("variant") == "original" and r.get("repeat", 0) == 0 \
                    and str(r["question_id"]) in qids:
                out[str(r["question_id"])] = renormalise(r)
    return out


def summarise(records):
    n = len(records)
    h = sum(r["hallucination"] for r in records)
    c = sum(r["answer_verdict"] in ("CORRECT", "CORRECT_ABSTENTION") for r in records)
    rate, ci = wilson(h, n)
    acc, acc_ci = wilson(c, n)
    return {"n": n, "hallucination_rate": rate, "hallucination_ci95": ci, "accuracy": acc, "accuracy_ci95": acc_ci}


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    with SHEET.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    qids = {r["question_id"] for r in rows}
    index, gt = QuestionIndex(), CricketGroundTruth()

    report = {"questions": len(rows), "chat_apps": {}, "api_models_same_questions": {}}
    for app in APPS:
        answered = [r for r in rows if r.get(f"{app}_answer", "").strip()]
        if not answered:
            continue
        path = RESP / f"chat_{app}_chatapps.jsonl"
        with path.open("w", encoding="utf-8") as f:
            for r in answered:
                f.write(json.dumps({
                    "question_id": r["question_id"], "domain": r["domain"], "provider": f"chat_{app}",
                    "model": f"{app} (consumer chat app)", "answer": r[f"{app}_answer"].strip(),
                    "status": "success",
                }, ensure_ascii=False) + "\n")
        print(f"Judging {len(answered)} {app} answers...")
        judge_responses(path, ["primary"], index, gt, request_delay=6)
        report["chat_apps"][app] = summarise(list(judged(path, qids).values()))

    for p in API_MODELS:
        records = []
        for d in {r["domain"] for r in rows}:
            records += judged(RESP / f"{p}_{d}_pilot100.jsonl", qids).values()
        if records:
            report["api_models_same_questions"][p] = summarise(records)

    report["notes"] = [
        "Chat apps add hidden instructions, may use web search and memory, and hide model versions;"
        " results are a separate comparison, not part of the main benchmark.",
        "API models are scored on the same questions for a like-for-like comparison.",
    ]
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    for group in ("chat_apps", "api_models_same_questions"):
        for name, s in report[group].items():
            print(f"{name:<18} n={s['n']:<3} hallucination={s['hallucination_rate']}  accuracy={s['accuracy']}")
    print(f"Saved: {OUT}")


if __name__ == "__main__":
    main()
