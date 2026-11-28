"""
Re-run the scientists domain closed-book (no source evidence in the prompt).

1. Move the old open-book scientists answers and judgements to an archive.
2. Ask all 7 models the 100 questions; slow NVIDIA models use 4 parallel workers
   (each takes a quarter of the questions) and a larger output-token limit.
3. Judge every answer with the main judge, then the second judge on the same
   coverage as the other domains (all answers of the 4 original models, a seeded
   sample of 16 for each of the 3 newest).

Resumable: run again to finish anything that failed.
Run:  python scripts/rerun_scientists_closedbook.py
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
QF = ROOT / "data/final/scientists/pilot_sample_100.jsonl"
SHARDS = ROOT / "data/final/scientists/closedbook_shards"
ARCHIVE = ROOT / "results/archive_scientists_openbook"
LOG = ROOT / "logs/rerun_scientists_closedbook.log"
# provider: (request delay seconds, parallel workers)
PLAN = {"groq_gptoss120b": (2, 1), "groq_qwen": (2, 1), "gemini": (5, 1), "gemini_gemma": (5, 1),
        "nvidia_mistral": (3, 4), "nvidia_minimax": (3, 4), "nvidia_step": (3, 4)}
OLD4 = ["groq_gptoss120b", "groq_qwen", "gemini", "gemini_gemma"]


def log(msg):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


def archive_once():
    marker = ARCHIVE / "DONE"
    if marker.exists():
        return
    files = list(ROOT.glob("results/responses/*_scientists_pilot100.jsonl"))
    files += list(ROOT.glob("results/judgements/*/*_scientists_pilot100.jsonl"))
    for f in files:
        target = ARCHIVE / f.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(f), str(target))
    marker.write_text(datetime.now().isoformat(), encoding="utf-8")
    log(f"archived {len(files)} open-book files to {ARCHIVE.relative_to(ROOT)}")


def shard_files(n):
    rows = [l for l in QF.read_text(encoding="utf-8").splitlines() if l.strip()]
    SHARDS.mkdir(parents=True, exist_ok=True)
    paths = []
    for i in range(n):
        p = SHARDS / f"part{i}of{n}.jsonl"
        p.write_text("\n".join(rows[i::n]) + "\n", encoding="utf-8")
        paths.append(p)
    return paths


def run(args, env=None):
    with LOG.open("a", encoding="utf-8") as out:
        return subprocess.Popen([PY, "-u", *args], cwd=ROOT, stdout=out, stderr=subprocess.STDOUT, env=env)


def answer(provider):
    delay, workers = PLAN[provider]
    env = {**os.environ, "SCIENTISTS_CLOSED_BOOK": "1", "MODEL_MAX_TOKENS": "8000",
           "GEMINI_MAX_TOKENS": "24000", "REQUEST_TIMEOUT_SECONDS": "300"}
    files = shard_files(workers) if workers > 1 else [QF]
    for _ in range(3):  # extra passes pick up failed answers
        procs = [run(["models/run_models.py", "--domain", "scientists", "--provider", provider,
                      "--questions-file", str(f.relative_to(ROOT)), "--limit", "100",
                      "--run-name", "scientists_pilot100", "--request-delay", str(delay)], env)
                 for f in files]
        for p in procs:
            p.wait()
    run(["evaluation/llm_judge.py", "--responses", f"results/responses/{provider}_scientists_pilot100.jsonl",
         "--judge", "primary", "--request-delay", "2"]).wait()
    log(f"{provider}: answered and judged")


def main():
    archive_once()
    log("closed-book scientists run started")
    import threading
    threads = [threading.Thread(target=answer, args=(p,)) for p in PLAN]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    run(["evaluation/llm_judge.py", "--responses",
         *[f"results/responses/{p}_scientists_pilot100.jsonl" for p in OLD4],
         "--judge", "secondary", "--request-delay", "6"]).wait()
    run(["evaluation/llm_judge.py", "--responses",
         *[f"results/responses/{p}_scientists_pilot100.jsonl" for p in PLAN if p not in OLD4],
         "--judge", "secondary", "--sample", "16", "--seed", "42", "--request-delay", "6"]).wait()
    for args in (["evaluation/judge_leaderboard.py"], ["evaluation/judge_reliability.py"]):
        subprocess.run([PY, *args], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log("ALL DONE: closed-book scientists answered, judged, reports rebuilt")


if __name__ == "__main__":
    main()
