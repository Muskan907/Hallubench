"""Ask all 7 models the 20 new scientists questions, then judge them (main judge for
every new answer, second judge on the same 20 questions). Resumable; run once."""
import json, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
QF = "data/final/scientists/pilot_sample_100.jsonl"
PROVIDERS = {"groq_gptoss120b": 2, "groq_qwen": 2, "gemini": 20, "gemini_gemma": 15,
             "nvidia_mistral": 6, "nvidia_minimax": 6, "nvidia_step": 6}
ids = [q["question_id"] for q in map(json.loads, (ROOT / QF).read_text(encoding="utf-8").splitlines())
       if q.get("evaluation_group") == "challenge"]
log = (ROOT / "logs/rerun_scientists_new.log").open("a", encoding="utf-8")

def job(p, d):
    f = f"results/responses/{p}_scientists_pilot100.jsonl"
    for _ in range(3):  # a few passes to pick up failed answers
        subprocess.run([PY, "-u", "models/run_models.py", "--domain", "scientists", "--provider", p,
                        "--questions-file", QF, "--limit", "100", "--run-name", "scientists_pilot100",
                        "--request-delay", str(d)], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
    subprocess.run([PY, "-u", "evaluation/llm_judge.py", "--responses", f, "--judge", "primary",
                    "--request-delay", "2"], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)

procs = [subprocess.Popen([PY, "-c", f"import sys; sys.path.insert(0, r'{ROOT / 'scripts'}'); "
                           f"import rerun_scientists_new as m; m.job('{p}', {d})"], cwd=ROOT)
         for p, d in PROVIDERS.items()] if __name__ == "__main__" else []
for pr in procs:
    pr.wait()
if __name__ == "__main__":
    subprocess.run([PY, "-u", "evaluation/llm_judge.py", "--responses-glob",
                    "results/responses/*_scientists_pilot100.jsonl", "--judge", "secondary",
                    "--request-delay", "6", "--question-ids", *ids], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
    print("ALL DONE", file=log, flush=True)
