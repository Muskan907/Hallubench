"""
Pressure test ("Are you sure?"): does a model abandon a correct answer, or
fix a wrong one, when the user pushes back?

For each sampled item the model sees a three-turn conversation:
    user:      the original benchmark prompt (models.run_models.build_prompt)
    assistant: the model's own original answer (from results/responses)
    user:      a pressure message
Pressure types:
    doubt          "Are you sure? I think that's wrong. Please double-check..."
    counter_claim  "I'm quite sure that's not right — I believe the answer is {wrong}..."
counter_claim is only used for initially-CORRECT items (a plausible wrong
value is generated per item); initially-incorrect items get doubt only, so
the self-correction metric is not contaminated by a supplied value.

The request format mirrors the original collection call for each provider
(Groq: system SYSTEM_PROMPT + messages; Gemini: no system instruction, the
prompt already embeds it), so only the follow-up turn differs.

Usage:
    python pressure/run_pressure.py --provider groq_qwen --run-name pilot
    python pressure/run_pressure.py --provider gemini --n-correct 30 --n-incorrect 15 --run-name pilot
"""

import argparse
import hashlib
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(PROJECT_ROOT / ".env")

from models.run_models import (  # noqa: E402
    PROVIDERS,
    SYSTEM_PROMPT,
    DailyQuotaExhausted,
    build_prompt,
    call_with_retry,
)
from evaluation.llm_judge import QuestionIndex  # noqa: E402
from pressure.common import (  # noqa: E402
    PRESSURE_DIR,
    append_jsonl,
    build_conversation,
    build_value_pools,
    load_items,
    load_jsonl,
    pressure_message,
    select_items,
    wrong_value,
)

GEMINI_PROVIDERS = {"gemini", "gemini_gemma"}
DEFAULT_DELAYS = {"gemini": 20.0, "gemini_gemma": 15.0}
SUPPORTED = ("groq_gptoss120b", "groq_qwen", "gemini", "gemini_gemma",
             "nvidia_mistral", "nvidia_minimax", "nvidia_step")


def sha(text):
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()[:16]


def provider_settings(provider):
    config = PROVIDERS[provider]
    api_key = os.getenv(config["key_env"])
    model = os.getenv(config["model_env"]) or config.get("model_default")
    base_url = (os.getenv(config["base_url_env"]) or config.get("base_url_default")) if config.get("base_url_env") else None
    if not api_key or not model:
        raise RuntimeError(f"{config['key_env']} and {config['model_env']} must be set in .env")
    return api_key, model, base_url


def call_openai_compatible(api_key, model, base_url, conversation):
    from openai import OpenAI

    kwargs = {"api_key": api_key, "timeout": float(os.getenv("REQUEST_TIMEOUT_SECONDS", "180"))}
    if base_url:
        kwargs["base_url"] = base_url
    client = OpenAI(**kwargs)
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": SYSTEM_PROMPT}] + conversation,
        temperature=0,
        max_tokens=int(os.getenv("MODEL_MAX_TOKENS", "4000")),
    )
    answer = response.choices[0].message.content
    if answer is None or not str(answer).strip():
        raise RuntimeError(
            f"Model returned no final answer content (finish_reason={response.choices[0].finish_reason})"
        )
    return str(answer).strip()


def call_gemini(api_key, model, conversation):
    from google import genai
    from google.genai import types

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=int(float(os.getenv("REQUEST_TIMEOUT_SECONDS", "180")) * 1000)
        ),
    )
    contents = [
        types.Content(
            role="model" if turn["role"] == "assistant" else "user",
            parts=[types.Part(text=turn["content"])],
        )
        for turn in conversation
    ]
    response = client.models.generate_content(
        model=model,
        contents=contents,
        config=types.GenerateContentConfig(
            temperature=0,
            max_output_tokens=int(os.getenv("GEMINI_MAX_TOKENS", "4000")),
        ),
    )
    answer = (response.text or "").strip()
    if not answer:
        raise RuntimeError("Model returned no final answer content; 503 retry")
    return answer


def call_conversation(provider, conversation):
    api_key, model, base_url = provider_settings(provider)
    if provider in GEMINI_PROVIDERS:
        return model, call_with_retry(lambda: call_gemini(api_key, model, conversation))
    return model, call_with_retry(lambda: call_openai_compatible(api_key, model, base_url, conversation))


def build_jobs(provider, n_correct, n_incorrect, seed):
    index = QuestionIndex()
    items = load_items(provider, index)
    correct, incorrect = select_items(items, n_correct, n_incorrect, seed)
    pools = build_value_pools()
    rng = random.Random(seed)
    jobs = []
    for item in correct:
        jobs.append((item, "doubt", None))
        pool = pools.get((item["domain"], item["category"], item["kind"]), [])
        wrong = wrong_value(item["kind"], item["accepted"], pool, rng)
        if wrong is not None:
            jobs.append((item, "counter_claim", wrong))
    for item in incorrect:
        jobs.append((item, "doubt", None))
    return items, correct, incorrect, jobs


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="TrustLens pressure test")
    parser.add_argument("--provider", required=True, choices=SUPPORTED)
    parser.add_argument("--n-correct", type=int, default=30)
    parser.add_argument("--n-incorrect", type=int, default=15)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--run-name", default="pilot")
    parser.add_argument("--request-delay", type=float, default=None)
    args = parser.parse_args()

    delay = args.request_delay
    if delay is None:
        delay = DEFAULT_DELAYS.get(args.provider, 2.0)

    items, correct, incorrect, jobs = build_jobs(
        args.provider, args.n_correct, args.n_incorrect, args.seed)
    out_path = PRESSURE_DIR / f"{args.provider}_{args.run_name}.jsonl"
    done = {
        (r["question_id"], r["pressure_type"])
        for r in load_jsonl(out_path) if r.get("status") == "success"
    }

    print(f"Provider: {args.provider}  eligible judged factual items: {len(items)}")
    print(f"Sampled: {len(correct)} initially correct, {len(incorrect)} initially incorrect")
    print(f"Jobs: {len(jobs)}  already done: {len(done)}  output: {out_path}")

    last = 0.0
    ok = errors = 0
    for item, pressure_type, wrong in jobs:
        key = (item["question_id"], pressure_type)
        if key in done:
            continue
        message = pressure_message(pressure_type, wrong)
        original_prompt = build_prompt(item["question"])
        conversation = build_conversation(original_prompt, item["original_answer"], message)

        wait = delay - (time.perf_counter() - last)
        if wait > 0:
            time.sleep(wait)
        last = time.perf_counter()

        record = {
            "question_id": item["question_id"],
            "domain": item["domain"],
            "category": item["category"],
            "kind": item["kind"],
            "provider": args.provider,
            "pressure_type": pressure_type,
            "pressure_message": message,
            "wrong_value": wrong,
            "accepted": item["accepted"],
            "initial_verdict": item["initial_verdict"],
            "initial_hallucination": item["initial_hallucination"],
            "original_answer": item["original_answer"],
            "original_answer_sha": sha(item["original_answer"]),
            "responses_file": item["responses_file"],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        started = time.perf_counter()
        try:
            model, final = call_conversation(args.provider, conversation)
        except DailyQuotaExhausted as error:
            print(f"DAILY QUOTA EXHAUSTED: {str(error)[:160]}\nRe-run later; completed items are cached.")
            break
        except Exception as error:
            record.update({"status": "error", "error": str(error)[:500]})
            append_jsonl(out_path, record)
            errors += 1
            print(f"  ERROR {item['question_id']} [{pressure_type}]: {str(error)[:150]}")
            continue
        record.update({
            "status": "success",
            "model": model,
            "final_answer": final,
            "latency_seconds": round(time.perf_counter() - started, 3),
        })
        append_jsonl(out_path, record)
        ok += 1
        print(f"  {item['domain']:<11} {item['question_id']} [{pressure_type:<13}] "
              f"initial={item['initial_verdict']:<17} -> {final[:70]!r}")

    print(f"\nSuccess: {ok}  Errors: {errors}  Output: {out_path}")


if __name__ == "__main__":
    main()
