"""
Run the CoVe fact-check agent on questions whose baseline answers were
already judged, so baseline and agent can be compared on the same items.

Usage:
    python agent/run_agent.py --provider groq_gptoss120b --per-domain 25 --run-name cove
    python agent/run_agent.py --provider gemini --per-domain 25 --run-name cove [--wikipedia]

Outputs (resumable):
    results/agent/<provider>_<run>.jsonl                 full traces
    results/agent/<provider>_<domain>_<run>_agent.jsonl  final answers in
                                                         responses format
"""

import argparse
import json
import random
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from agent.cove import ModelClient, run_cove  # noqa: E402
from models.run_models import DailyQuotaExhausted  # noqa: E402

AGENT_DIR = ROOT / "results" / "agent"
BASELINE_JUDGE_DIR = ROOT / "results" / "judgements" / "primary__gemini_3_1_flash_lite"
DEFAULT_DOMAINS = ["cricket", "cinema", "scientists", "smartphones"]


def baseline_items(provider, domain):
    """Baseline judgements (latest per question) for one provider/domain."""
    from evaluation.llm_judge import renormalise

    path = BASELINE_JUDGE_DIR / f"{provider}_{domain}_pilot100.jsonl"
    latest = {}
    if not path.exists():
        return latest
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("status") == "ok" and r.get("variant") == "original" and r.get("repeat", 0) == 0:
            latest[str(r["question_id"])] = renormalise(r)
    return latest


def stratified_sample(items, n, seed):
    """Seeded sample keeping the baseline hallucination mix (proportional)."""
    ids = sorted(items)
    if n >= len(ids):
        return ids
    rng = random.Random(seed)
    groups = defaultdict(list)
    for qid in ids:
        groups[bool(items[qid].get("hallucination"))].append(qid)
    chosen = []
    for key in sorted(groups):
        share = round(n * len(groups[key]) / len(ids))
        chosen += rng.sample(groups[key], min(share, len(groups[key])))
    remaining = [q for q in ids if q not in chosen]
    rng.shuffle(remaining)
    chosen += remaining[: max(0, n - len(chosen))]
    return sorted(chosen[:n])


def load_cache(path):
    done = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("status") == "success":
                done[(r["domain"], str(r["question_id"]))] = r
    return done


def write_response_files(provider, run_name, cache):
    by_domain = defaultdict(list)
    for (domain, _qid), r in sorted(cache.items()):
        by_domain[domain].append(r)
    for domain, rows in by_domain.items():
        out = AGENT_DIR / f"{provider}_{domain}_{run_name}_agent.jsonl"
        with out.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps({
                    "question_id": r["question_id"], "domain": domain,
                    "question": r.get("question"),
                    "provider": f"{provider}+cove", "model": r.get("model"),
                    "answer": r["final_answer"], "status": "success",
                    "calls": r.get("calls"), "latency_seconds": r.get("latency_seconds"),
                }, ensure_ascii=False) + "\n")


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="TrustLens CoVe fact-check agent")
    parser.add_argument("--provider", required=True)
    parser.add_argument("--domains", nargs="*", default=DEFAULT_DOMAINS)
    parser.add_argument("--per-domain", type=int, default=25)
    parser.add_argument("--run-name", default="cove")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--wikipedia", action="store_true", help="Add public Wikipedia evidence to verification")
    parser.add_argument("--request-delay", type=float, default=None)
    args = parser.parse_args()

    from evaluation.llm_judge import QuestionIndex

    AGENT_DIR.mkdir(parents=True, exist_ok=True)
    trace_path = AGENT_DIR / f"{args.provider}_{args.run_name}.jsonl"
    cache = load_cache(trace_path)
    client = ModelClient(args.provider, args.request_delay)
    index = QuestionIndex()

    stop = False
    for domain in args.domains:
        items = baseline_items(args.provider, domain)
        if not items:
            print(f"[{domain}] no baseline judgements for {args.provider}; skipped")
            continue
        chosen = stratified_sample(items, args.per_domain, args.seed)
        print(f"[{domain}] {len(chosen)} questions (from {len(items)} judged baseline answers)")
        for qid in chosen:
            if (domain, qid) in cache:
                continue
            question = index.get(domain, qid)
            if not question:
                print(f"  {qid}: question record not found; skipped")
                continue
            question = {**question, "domain": domain}
            try:
                trace = run_cove(client, question, use_wikipedia=args.wikipedia)
            except DailyQuotaExhausted as error:
                print(f"  DAILY QUOTA EXHAUSTED for {args.provider}: {str(error)[:150]}. Re-run later (resumes).")
                stop = True
                break
            except Exception as error:  # record and continue
                record = {"domain": domain, "question_id": qid, "status": "error",
                          "error": str(error)[:400], "provider": args.provider}
                with trace_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
                print(f"  {qid}: ERROR {str(error)[:120]}")
                continue
            record = {
                "domain": domain, "question_id": qid, "question": question.get("question"),
                "provider": args.provider, "model": client.model, "status": "success",
                "baseline_verdict": items[qid].get("answer_verdict"),
                "baseline_hallucination": items[qid].get("hallucination"),
                "created_at": datetime.now(timezone.utc).isoformat(), **trace,
            }
            with trace_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            cache[(domain, qid)] = record
            print(f"  {qid}: {trace['calls']} calls, {len(trace['verification'])} checks, {trace['latency_seconds']}s")
        if stop:
            break

    write_response_files(args.provider, args.run_name, cache)
    print(f"Done: {len(cache)} questions cached -> {trace_path}")


if __name__ == "__main__":
    main()
