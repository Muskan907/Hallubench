"""
Keep running smartphone forecasts with parallel workers until every task is
done (or the time limit passes). Survives sleep and Wi-Fi drops: a round that
fails with connection errors simply ends, and the next round retries after a
pause. Finished forecasts are cached, so nothing is repeated.

Run:  python scripts/forecast_until_done.py nvidia_mistral:8 nvidia_step:8 gemini_gemma:1
"""

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOTAL = 350          # 175 tasks x (named, anonymised)
PAUSE = 60           # seconds between rounds
MAX_HOURS = 24
ROUND_LIMIT = 40 * 60  # seconds


def done(provider):
    path = ROOT / f"results/forecasts/{provider}_pilot.jsonl"
    seen = set()
    if path.exists():
        for line in path.open(encoding="utf-8"):
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("status") == "success":
                seen.add((row["task_id"], row["variant"]))
    return len(seen)


def log(msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with (ROOT / "logs/forecast_until_done.log").open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def main():
    plan = dict((a.split(":")[0], int(a.split(":")[1])) for a in sys.argv[1:])
    # Gemma can think for >8,000 tokens on some forecasts before answering;
    # a larger cap lets it finish (it only matters when the cap is reached).
    env = {**__import__("os").environ, "REQUEST_TIMEOUT_SECONDS": __import__("os").environ.get("REQUEST_TIMEOUT_SECONDS", "400"), "GEMINI_MAX_TOKENS": "24000",
           "MODEL_MAX_TOKENS": "16000"}  # Step/Mistral also think past 4,000 tokens
    deadline = time.time() + MAX_HOURS * 3600
    while time.time() < deadline:
        todo = {p: n for p, n in plan.items() if done(p) < TOTAL}
        log("progress: " + ", ".join(f"{p} {done(p)}/{TOTAL}" for p in plan))
        if not todo:
            log("all forecasts done")
            return
        procs = []
        for p, n in todo.items():
            for i in range(n):
                logf = (ROOT / f"logs/forecast_{p}_loop{i}.log").open("a", encoding="utf-8")
                procs.append(subprocess.Popen(
                    [sys.executable, "-u", "forecasting/smartphones/run_forecast.py", "--provider", p,
                     "--variant", "both", "--run-name", "pilot", "--shard", f"{i}/{n}"],
                    cwd=ROOT, env=env, stdout=logf, stderr=subprocess.STDOUT))
        # A worker can hang after sleep or a Wi-Fi drop; never let one block
        # the loop: stop whatever is still running after ROUND_LIMIT.
        round_end = time.time() + ROUND_LIMIT
        for proc in procs:
            try:
                proc.wait(timeout=max(1, round_end - time.time()))
            except subprocess.TimeoutExpired:
                proc.kill()
        time.sleep(PAUSE)


if __name__ == "__main__":
    main()
