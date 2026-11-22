"""
Re-judge (main judge) the e-commerce and smartphone questions whose reference
changed in fix_references_qc_phones.py, one worker per model, then rebuild the
leaderboard and reliability reports. Resumable: run again to fill gaps.
Second judge: run with --secondary once the Gemini daily quota resets.
"""

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
LOG = ROOT / "logs/rejudge_reference_fix.log"
PROVIDERS = ["groq_gptoss120b", "groq_qwen", "gemini", "gemini_gemma",
             "nvidia_mistral", "nvidia_minimax", "nvidia_step"]
OLD4 = PROVIDERS[:4]


def changed_ids():
    latest = sorted((ROOT / "results/archive_reference_fix").glob("*/changed_ids.json"))[-1]
    data = json.loads(latest.read_text())
    return data["qcommerce"] + data["smartphones"] + data.get("crm", [])


def files(p):
    return [f"results/responses/{p}_{d}_pilot100.jsonl" for d in ("qcommerce", "smartphones", "crm")]


def main():
    ids = changed_ids()
    secondary = "--secondary" in sys.argv
    with LOG.open("a", encoding="utf-8") as out:
        out.write(f"{datetime.now():%H:%M:%S} start ({'secondary' if secondary else 'primary'})\n")
        out.flush()
        if secondary:
            # Same coverage as before: all answers of the 4 original models, the seeded
            # sample of 16 for the 3 newest. Cached judgements are skipped, so only the
            # removed (changed) ones are re-judged.
            new3 = [p for p in PROVIDERS if p not in OLD4]
            base = [PY, "-u", "evaluation/llm_judge.py", "--judge", "secondary", "--request-delay", "6"]
            for d in ("qcommerce", "smartphones", "crm"):
                subprocess.run([*base, "--responses", *[f"results/responses/{p}_{d}_pilot100.jsonl" for p in OLD4]],
                               cwd=ROOT, stdout=out, stderr=subprocess.STDOUT)
                subprocess.run([*base, "--responses", *[f"results/responses/{p}_{d}_pilot100.jsonl" for p in new3],
                                "--sample", "16", "--seed", "42"], cwd=ROOT, stdout=out, stderr=subprocess.STDOUT)
            procs = []
        else:
            procs = [subprocess.Popen([PY, "-u", "evaluation/llm_judge.py", "--responses", *files(p),
                                       "--judge", "primary", "--request-delay", "2", "--question-ids", *ids],
                                      cwd=ROOT, stdout=out, stderr=subprocess.STDOUT)
                     for p in PROVIDERS]
        for p in procs:
            p.wait()
        for args in (["evaluation/judge_leaderboard.py"], ["evaluation/judge_reliability.py"]):
            subprocess.run([PY, *args], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        out.write(f"{datetime.now():%H:%M:%S} ALL DONE, reports rebuilt\n")


if __name__ == "__main__":
    main()
