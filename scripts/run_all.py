"""
TrustLens runner (Python; replaces run_all.sh, which crashed under Git Bash
when started in the background on Windows).

Two independent loops, every 20 minutes:
  answers : model answers + smartphone forecasts (one worker per model)
  judging : judge answers (3 workers), pressure test, judge reliability
            checks, then refresh all reports
Every job is cached/resumable, so re-running only does unfinished work.
A job already running (from this runner or elsewhere) is skipped.

Run:  python scripts/run_all.py        (leave it running; Ctrl+C to stop)
"""

import glob
import json
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "logs"
PY = sys.executable
PASS_SLEEP = 1200
PROVIDERS = ["groq_gptoss120b", "groq_qwen", "gemini", "gemini_gemma",
             "nvidia_mistral", "nvidia_minimax", "nvidia_step"]
DOMAINS = ["cricket", "cinema", "scientists", "crm", "qcommerce", "smartphones"]
QF = {
    "cricket": "data/final/cricket/pilot_sample_100.json",
    "cinema": "data/final/cinema/pilot_sample_100.json",
    "scientists": "data/final/scientists/pilot_sample_100.jsonl",
    "crm": "data/final/crm/pilot_sample_100.json",
    "qcommerce": "data/final/qcommerce/pilot_sample_100.json",
    "smartphones": "data/final/smartphones/pilot_sample_100.jsonl",
}
DELAY = {"groq_gptoss120b": 2, "groq_qwen": 2, "gemini": 20, "gemini_gemma": 15,
         "nvidia_mistral": 6, "nvidia_minimax": 6, "nvidia_step": 6}
# NVIDIA free API: ~40 requests/minute shared by the whole account.
PARALLEL_DOMAINS = {"nvidia_mistral", "nvidia_minimax", "nvidia_step"}  # slow thinking models: run domains side by side

_lock = threading.Lock()
_running = set()  # job keys started by this runner and not finished


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    with (LOGS / "runner.log").open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def others_running(pattern):
    """True if a python process outside this runner matches the pattern."""
    ps = ("(Get-CimInstance Win32_Process -Filter \"name='python.exe'\" | "
          f"Where-Object {{ $_.CommandLine -match '{pattern}' }} | Measure-Object).Count")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                             capture_output=True, text=True, timeout=60).stdout.strip()
        return int(out or 0) > 0
    except Exception:
        return False


def run(key, args, logfile, pattern=None):
    """Run one job to completion unless it is already running."""
    with _lock:
        if key in _running:
            return
        _running.add(key)
    try:
        if pattern and others_running(pattern):
            return
        with (LOGS / logfile).open("a", encoding="utf-8") as out:
            subprocess.run([PY, "-u", *args], cwd=ROOT, stdout=out, stderr=subprocess.STDOUT)
    except Exception as error:
        log(f"job {key} failed to start: {error}")
    finally:
        with _lock:
            _running.discard(key)


def done_count(path):
    path = ROOT / path
    if not path.exists():
        return 0
    return sum(1 for line in path.open(encoding="utf-8") if '"status": "success"' in line)


def parallel(funcs):
    threads = [threading.Thread(target=f, daemon=True) for f in funcs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


# ------------------------------------------------------------------ answers
def answer_domain(p, d):
    if done_count(f"results/responses/{p}_{d}_pilot100.jsonl") < 100:
        run(f"ans-{p}-{d}",
            ["models/run_models.py", "--domain", d, "--provider", p, "--questions-file", QF[d],
             "--limit", "100", "--run-name", f"{d}_pilot100", "--request-delay", str(DELAY[p])],
            f"main_{p}.log", pattern=f"provider {p} .*run-name {d}_pilot100")


def provider_chain(p):
    if p in PARALLEL_DOMAINS:
        parallel([lambda d=d: answer_domain(p, d) for d in DOMAINS])
    else:
        for d in DOMAINS:
            answer_domain(p, d)
    if done_count(f"results/forecasts/{p}_pilot.jsonl") < 350:
        run(f"fc-{p}", ["forecasting/smartphones/run_forecast.py", "--provider", p,
                        "--variant", "both", "--run-name", "pilot"],
            f"main_forecast_{p}.log", pattern=f"run_forecast.py --provider {p} ")


def answers_loop():
    for n in range(1, 145):
        parallel([lambda p=p: provider_chain(p) for p in PROVIDERS])
        log(f"answers pass {n} done")
        time.sleep(PASS_SLEEP)


# ------------------------------------------------------------------ judging
def judge_group(domains):
    for d in domains:
        for p in PROVIDERS:
            f = f"results/responses/{p}_{d}_pilot100.jsonl"
            if (ROOT / f).exists():
                run(f"judge-{p}-{d}", ["evaluation/llm_judge.py", "--responses", f,
                                       "--judge", "primary", "--request-delay", "2"],
                    "main_judge.log", pattern=f"llm_judge.py --responses {f}")


def files(domains):
    out = []
    for d in domains:
        out += sorted(x for x in glob.glob(str(ROOT / f"results/responses/*_{d}_pilot100.jsonl"))
                      if "nvidia_kimi" not in x)  # Kimi dropped: NVIDIA endpoint kept timing out
    return [str(Path(x).relative_to(ROOT)) for x in out]


def judging_loop():
    for n in range(1, 145):
        parallel([lambda g=g: judge_group(g) for g in
                  (["cricket"], ["cinema"], ["scientists", "crm"], ["qcommerce", "smartphones"])])
        for p in PROVIDERS:
            ready = subprocess.run([PY, "scripts/pressure_ready.py", p], cwd=ROOT,
                                   capture_output=True, text=True).returncode == 0
            if ready:
                run(f"pressure-{p}", ["pressure/run_pressure.py", "--provider", p, "--run-name", "pilot"],
                    f"pressure_{p}.log", pattern=f"run_pressure.py --provider {p} ")
        run("rel-primary", ["evaluation/llm_judge.py", "--responses",
                            *files(["cricket", "cinema", "scientists", "smartphones"]),
                            "--judge", "primary", "--sample", "4", "--seed", "7", "--repeat", "2",
                            "--length-bias", "--request-delay", "6"], "reliability_primary.log")
        for args, logfile in (
            (["evaluation/judge_reliability.py"], "reliability_report.txt"),
            (["evaluation/judge_leaderboard.py"], "leaderboard_latest.txt"),
            (["forecasting/smartphones/score_forecast.py", "--glob", "results/forecasts/*_pilot.jsonl"], "forecast_score.log"),
        ):
            run(f"report-{args[0]}", args, logfile)
        if glob.glob(str(ROOT / "results/pressure/*_pilot.jsonl")):
            run("pressure-score", ["pressure/score_pressure.py", "--run-name", "pilot"], "pressure_score.log")
        log(f"judging pass {n} done")
        time.sleep(PASS_SLEEP)


def keep_awake():
    """Ask Windows not to sleep while this runner is alive (like a video player).
    The display may still turn off; the setting ends when the runner exits."""
    if sys.platform != "win32":
        return
    import ctypes
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    log("Windows sleep blocked while the runner runs (screen may still turn off)")


def guarded(name, loop):
    """Log any crash instead of dying silently, then keep the loop going."""
    def wrapper():
        while True:
            try:
                loop()
                return
            except Exception as error:
                log(f"{name} loop crashed: {error!r}; restarting in 60 s")
                time.sleep(60)
    return wrapper


def main():
    LOGS.mkdir(exist_ok=True)
    log("TrustLens runner started")
    keep_awake()
    parallel([guarded("answers", answers_loop), guarded("judging", judging_loop)])


if __name__ == "__main__":
    main()
