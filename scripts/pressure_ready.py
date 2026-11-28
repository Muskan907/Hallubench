"""Exit 0 if a provider's factual answers are (almost) fully judged by the current primary judge."""
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from evaluation.llm_judge import judge_model_id, model_slug  # noqa: E402

JUDGE_DIR = root / "results" / "judgements" / f"primary__{model_slug(judge_model_id('primary'))}"
provider = sys.argv[1]
answers = judged = 0
for d in ("cricket", "cinema", "scientists", "smartphones"):
    resp = root / f"results/responses/{provider}_{d}_pilot100.jsonl"
    if not resp.exists():
        sys.exit(1)
    ok = {json.loads(l)["question_id"] for l in resp.open(encoding="utf-8") if l.strip() and '"success"' in l}
    answers += len(ok)
    jpath = JUDGE_DIR / resp.name
    done = set()
    if jpath.exists():
        for l in jpath.open(encoding="utf-8"):
            try:
                r = json.loads(l)
            except Exception:
                continue
            if r.get("status") in ("ok", "skipped"):
                done.add(r["question_id"])
    judged += len(ok & done)
print(f"{provider}: answers={answers} judged={judged}")
sys.exit(0 if answers >= 360 and judged >= 0.95 * answers else 1)
