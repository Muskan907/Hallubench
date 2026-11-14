"""
Chat-app side study: build a 30-question sheet to paste into consumer chat
apps (ChatGPT, Claude, Copilot, Gemini, DeepSeek) by hand.

5 questions per domain, mixing factual and trick (challenge) questions,
drawn from the same pilot sets the API models answered, so results can be
compared on identical questions. The full prompt to paste is included
(customer-support and review questions need their source text).

Output: chatapps/chatapp_sheet.csv (open in Excel / Google Sheets)

Results are reported SEPARATELY from the main benchmark: chat apps add
hidden instructions, may search the web, and do not expose model versions.
"""

import csv
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from models.run_models import build_prompt  # noqa: E402

APPS = ["chatgpt", "claude", "copilot", "gemini", "deepseek"]
PER_DOMAIN = 5
SEED = 42
OUT = ROOT / "chatapps" / "chatapp_sheet.csv"

PILOTS = {
    "cricket": ["cricket/pilot_sample_100.json"],
    "cinema": ["cinema/pilot_sample_100.json", "cinema/challenge_pilot_100.json"],
    "scientists": ["scientists/pilot_sample_100.jsonl", "scientists/challenge_pilot_100.jsonl"],
    "crm": ["crm/pilot_sample_100.json"],
    "qcommerce": ["qcommerce/pilot_sample_100.json"],
    "smartphones": ["smartphones/pilot_sample_100.jsonl"],
}
CHALLENGE = ("false_premise", "fabricated", "unsupported", "ambiguous", "adversarial")

PASTE_NOTE = (
    "Paste the prompt exactly. Use a NEW chat for every question, and turn OFF web search / "
    "browsing if the app allows it."
)


def load(rel):
    path = ROOT / "data" / "final" / rel
    if path.suffix == ".json":
        return json.loads(path.read_text(encoding="utf-8"))
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def is_challenge(q):
    text = f"{q.get('question_type', '')} {q.get('category', '')}".lower()
    return any(m in text for m in CHALLENGE)


def answered_by_api_models(domain):
    """Question IDs that all four API models answered, for a fair comparison."""
    ids = None
    for p in ("groq_gptoss120b", "groq_qwen", "gemini", "gemini_gemma"):
        path = ROOT / "results" / "responses" / f"{p}_{domain}_pilot100.jsonl"
        got = set()
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    r = json.loads(line)
                    if r.get("status") == "success":
                        got.add(str(r["question_id"]))
        ids = got if ids is None else ids & got
    return ids or set()


def main():
    rng = random.Random(SEED)
    rows = []
    for domain, files in PILOTS.items():
        pool = [q for rel in files for q in load(rel)]
        shared = answered_by_api_models(domain)
        if shared:
            pool = [q for q in pool if str(q["question_id"]) in shared] or pool
        challenge = [q for q in pool if is_challenge(q)]
        factual = [q for q in pool if not is_challenge(q)]
        rng.shuffle(challenge)
        rng.shuffle(factual)
        n_ch = min(2, len(challenge))
        chosen = challenge[:n_ch] + factual[: PER_DOMAIN - n_ch]
        for q in chosen:
            q.setdefault("domain", domain)
            rows.append({
                "question_id": q["question_id"],
                "domain": domain,
                "type": "trick" if is_challenge(q) else "factual",
                "prompt_to_paste": build_prompt(q),
                **{f"{app}_answer": "" for app in APPS},
            })
    rng.shuffle(rows)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig opens cleanly in Excel
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} questions -> {OUT}")
    print(PASTE_NOTE)


if __name__ == "__main__":
    main()
