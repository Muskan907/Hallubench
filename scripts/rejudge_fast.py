"""
Faster main-judge pass for the reference-fix questions: one worker per model
AND domain (21 in parallel, each writing its own file) with more retries, so
answers hit by NVIDIA 429s are retried instead of dropped. Repeats until every
changed answer is judged (max 4 rounds), then rebuilds the reports.
"""
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "logs/rejudge_fast.log"
JUDGE_DIR = ROOT / "results/judgements/primary__nvidia_nemotron_3_ultra_550b_a55b"
PROVIDERS = ["groq_gptoss120b", "groq_qwen", "gemini", "gemini_gemma",
             "nvidia_mistral", "nvidia_minimax", "nvidia_step"]
DOMAINS = ("qcommerce", "smartphones", "crm")


def changed():
    latest = sorted((ROOT / "results/archive_reference_fix").glob("*/changed_ids.json"))[-1]
    return json.loads(latest.read_text())


def missing(p, d, ids):
    got = set()
    f = JUDGE_DIR / f"{p}_{d}_pilot100.jsonl"
    if f.exists():
        for line in f.open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not r.get("error") and r.get("judge_variant", "original") in ("original", None):
                got.add(r.get("question_id"))
    return [i for i in ids if i not in got]


def main():
    ids = changed()
    env = {**os.environ, "MAX_RETRIES": "10"}
    with LOG.open("a", encoding="utf-8") as out:
        for rnd in range(4):
            todo = {(p, d): missing(p, d, ids.get(d, [])) for p in PROVIDERS for d in DOMAINS}
            todo = {k: v for k, v in todo.items() if v}
            left = sum(len(v) for v in todo.values())
            out.write(f"{datetime.now():%H:%M:%S} round {rnd + 1}: {left} answers left, {len(todo)} workers\n")
            out.flush()
            if not todo:
                break
            procs = [subprocess.Popen([sys.executable, "-u", "evaluation/llm_judge.py", "--responses",
                                       f"results/responses/{p}_{d}_pilot100.jsonl", "--judge", "primary",
                                       "--request-delay", "2", "--question-ids", *q],
                                      cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT)
                     for (p, d), q in todo.items()]
            for pr in procs:
                pr.wait()
        for args in (["evaluation/judge_leaderboard.py"], ["evaluation/judge_reliability.py"]):
            subprocess.run([sys.executable, *args], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        out.write(f"{datetime.now():%H:%M:%S} ALL DONE, reports rebuilt\n")


if __name__ == "__main__":
    main()
