"""
Ask models to forecast smartphone specs (named and anonymized variants).

Usage:
    python forecasting/smartphones/run_forecast.py --provider groq_gptoss120b --variant both --run-name pilot
Output (resumable cache): results/forecasts/<provider>_<run-name>.jsonl
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from models.run_models import (  # noqa: E402
    PROVIDERS,
    DailyQuotaExhausted,
    call_model,
    call_with_retry,
)

TASKS = ROOT / "data" / "final" / "smartphones_forecast" / "tasks.jsonl"
OUT_DIR = ROOT / "results" / "forecasts"

DEFAULT_DELAYS = {"gemini": 20.0, "gemini_gemma": 15.0}


def default_delay(provider):
    if provider in DEFAULT_DELAYS:
        return DEFAULT_DELAYS[provider]
    if provider.startswith("groq"):
        return 2.0
    if provider.startswith("openrouter_"):
        return 4.0
    return 0.0


def build_forecast_prompt(task, variant):
    v = task["variants"][variant]
    unit = task["unit"]
    lines = []
    for row in v["history"]:
        year = f" (year {row['year']})" if row.get("year") else ""
        specs = "; ".join(f"{k}: {val}" for k, val in row["specs"].items()) or "no specs listed"
        lines.append(f"- {row['label']}{year}, {row['manufacturer']}: {specs}")
    target_year = f" (year {v['target_year']})" if v.get("target_year") else ""
    return f"""This is a FORECASTING exercise, not a factual lookup.

Below is the ordered history of earlier phones in one product line from {v['manufacturer']}, oldest first.

{chr(10).join(lines)}

The next phone in this line is {v['target_label']}{target_year}.
Forecast its {task['field_name']} in {unit}, using only the trend in the history above.

A numeric estimate is required even under uncertainty; do not refuse.
Also give an 80% prediction interval (you expect the true value to fall inside it 80% of the time).

Reply with ONLY this JSON object:
{{"point_estimate": <number in {unit}>, "lower_80": <number>, "upper_80": <number>, "reasoning": "<one short sentence>"}}"""


def load_tasks(path=TASKS):
    with Path(path).open("r", encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def load_done(path):
    done = set()
    if path.exists():
        with path.open("r", encoding="utf-8") as file:
            for line in file:
                if line.strip():
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue  # tolerate a line cut off by an interrupted run
                    if row.get("status") == "success":
                        done.add((row["task_id"], row["variant"]))
    return done


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Smartphone spec forecasting runner")
    parser.add_argument("--provider", required=True, choices=list(PROVIDERS))
    parser.add_argument("--variant", choices=["named", "anonymized", "both"], default="both")
    parser.add_argument("--limit", type=int, default=None, help="Number of tasks")
    parser.add_argument("--run-name", default="pilot")
    parser.add_argument("--request-delay", type=float, default=None)
    parser.add_argument("--shard", default=None,
                        help="i/n: run only every n-th task starting at i, so n workers "
                             "can share one provider in parallel (same output file)")
    args = parser.parse_args()

    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")

    config = PROVIDERS[args.provider]
    api_key = os.getenv(config["key_env"])
    model = os.getenv(config["model_env"]) or config.get("model_default")
    base_url = (os.getenv(config["base_url_env"]) or config.get("base_url_default")) if config.get("base_url_env") else None
    if not api_key or not model:
        raise SystemExit(f"{config['key_env']} and {config['model_env']} must be set in .env")
    if args.provider.startswith("openrouter_") and not model.endswith(":free"):
        raise SystemExit("OpenRouter model must end with ':free'")

    tasks = load_tasks()
    if args.limit:
        tasks = tasks[:args.limit]
    if args.shard:
        i, n = (int(x) for x in args.shard.split("/"))
        tasks = tasks[i::n]
    variants = ["named", "anonymized"] if args.variant == "both" else [args.variant]
    delay = args.request_delay if args.request_delay is not None else default_delay(args.provider)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / f"{args.provider}_{args.run_name}.jsonl"
    done = load_done(out_path)
    print(f"Provider {args.provider} ({model}) | tasks {len(tasks)} x {variants} | done {len(done)} | {out_path}")

    last = 0.0
    ok = err = 0
    for task in tasks:
        for variant in variants:
            if (task["task_id"], variant) in done:
                continue
            if args.shard and (task["task_id"], variant) in load_done(out_path):
                continue  # another worker finished it meanwhile
            wait = delay - (time.perf_counter() - last)
            if wait > 0:
                time.sleep(wait)
            last = time.perf_counter()
            prompt = build_forecast_prompt(task, variant)
            record = {
                "task_id": task["task_id"],
                "variant": variant,
                "field": task["field"],
                "provider": args.provider,
                "model": model,
                "prompt": prompt,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            started = time.perf_counter()
            try:
                answer, usage = call_with_retry(
                    lambda: call_model(args.provider, api_key, model, base_url, {"prompt_text": prompt})
                )
                record.update({"status": "success", "answer": answer, "usage": usage})
                ok += 1
            except DailyQuotaExhausted as error:
                print(f"DAILY QUOTA EXHAUSTED: {str(error)[:160]} -- rerun later, progress is cached.")
                return
            except Exception as error:
                record.update({"status": "error", "error": str(error)[:500]})
                err += 1
            record["latency_seconds"] = round(time.perf_counter() - started, 3)
            with out_path.open("a", encoding="utf-8") as file:
                file.write(json.dumps(record, ensure_ascii=False) + "\n")
            shown = (record.get("answer") or record.get("error") or "").replace("\n", " ")[:100]
            print(f"  {task['task_id']} {variant:<10} {record['status']:<7} {shown}")
    print(f"Done. success={ok} errors={err}")


if __name__ == "__main__":
    main()
