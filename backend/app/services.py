import json, os, time, uuid, threading
from functools import lru_cache
from pathlib import Path
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

from .config import ROOT, PROVIDERS, DOMAIN_QUESTIONS, RESPONSES, METRICS, VERDICTS

_lock = threading.Lock()

def provider_status():
    result = []
    for name, cfg in PROVIDERS.items():
        key_ok = bool(os.getenv(cfg["key"]))
        model = os.getenv(cfg["model"], "") or cfg.get("default", "")
        result.append({
            "id": name, "configured": key_ok and bool(model),
            "key_configured": key_ok, "model": model or None,
            "label": cfg.get("label", name), "company": cfg.get("company"), "host": cfg.get("host"),
        })
    return result

def _load_questions(domain, limit=100):
    path = DOMAIN_QUESTIONS[domain]
    if not path.exists():
        raise FileNotFoundError(f"Question file not found: {path}")
    records = []
    if path.suffix == ".json":
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        records = data[:limit]
    else:
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    records.append(json.loads(line))
                    if len(records) >= limit:
                        break
    return records

def _get_question(domain, question_id):
    path = DOMAIN_QUESTIONS[domain]
    if path.suffix == ".json":
        with path.open("r", encoding="utf-8") as f:
            rows = json.load(f)
        return next((x for x in rows if str(x.get("question_id")) == str(question_id)), None)
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                row = json.loads(line)
                if str(row.get("question_id")) == str(question_id):
                    return row
    return None

def _call(provider, question, domain="general"):
    # Reuse the user's existing provider adapters and domain prompt builder.
    import sys
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from models import run_models
    cfg = run_models.PROVIDERS[provider]
    api_key = os.getenv(cfg["key_env"])
    model = os.getenv(cfg["model_env"]) or cfg.get("model_default")
    base_url = (os.getenv(cfg["base_url_env"]) or cfg.get("base_url_default")) if cfg.get("base_url_env") else None
    if not api_key or not model:
        raise RuntimeError(f"{cfg['key_env']} and {cfg['model_env']} must be configured in the project .env")
    started = time.perf_counter()
    answer, usage = run_models.call_model(provider, api_key, model, base_url, question)
    return {
        "provider": provider, "model": model, "answer": answer or "",
        "usage": usage, "latency_seconds": round(time.perf_counter()-started, 3),
        "status": "success"
    }

@lru_cache(maxsize=1)
def _load_cricket_ground_truth():
    path = ROOT / "data/final/cricket/ground_truth.json"
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)

def _evaluate(domain, question, answer):
    if domain == "general":
        return {
            "status": "UNVERIFIED", "hallucination": None,
            "reason": "General Playground questions have no linked benchmark ground truth. This answer is not assigned a hallucination score."
        }
    import sys
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from evaluation.evaluate_response import evaluate_answer
    # Cricket's evaluator needs its linked records. Load only those IDs rather than the entire ground-truth file.
    gt = []
    if domain == "cricket":
        gt_path = ROOT / "data/final/cricket/ground_truth.json"
        wanted = set(question.get("ground_truth_ids", []))
        if question.get("ground_truth_id"):
            wanted.add(question["ground_truth_id"])
        if wanted:
            records = _load_cricket_ground_truth()
            gt = [r for r in records if r.get("ground_truth_id") in wanted]
    return evaluate_answer(question, answer, gt)

def ask_models(question_text, providers, domain="general", question_record=None):
    q = question_record or {"question": question_text, "domain": domain}
    if question_record is None:
        q["question"] = question_text
    results = []
    with ThreadPoolExecutor(max_workers=min(6, len(providers))) as pool:
        future_map = {pool.submit(_call, p, q, domain): p for p in providers}
        for future in as_completed(future_map):
            provider = future_map[future]
            try:
                result = future.result()
                result["evaluation"] = _evaluate(domain, q, result["answer"])
            except Exception as exc:
                result = {"provider": provider, "status": "error", "error": str(exc)}
            results.append(result)
    results.sort(key=lambda x: providers.index(x["provider"]))
    return results

def save_live_results(domain, question, results, question_id=None):
    RESPONSES.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex[:6]
    path = RESPONSES / f"playground_{run_id}.jsonl"
    with path.open("w", encoding="utf-8") as f:
        for result in results:
            row = {
                "question_id": question_id or run_id, "domain": domain,
                "question": question, "provider": result["provider"],
                "model": result.get("model"), "answer": result.get("answer"),
                "status": result["status"], "latency_seconds": result.get("latency_seconds"),
                "usage": result.get("usage"), "evaluation": result.get("evaluation"),
                "error": result.get("error"), "timestamp_utc": datetime.now(timezone.utc).isoformat()
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return run_id

def run_benchmark(domain, providers, limit, question_type=None):
    if domain not in DOMAIN_QUESTIONS:
        raise ValueError("Unknown benchmark domain")
    questions = _load_questions(domain, limit=limit * 10)
    if question_type:
        questions = [q for q in questions if q.get("question_type") == question_type]
    questions = questions[:limit]
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex[:6]
    all_rows = []
    # Sequential question batches, parallel providers per question. Prevents uncontrolled API fan-out.
    for q in questions:
        responses = ask_models(q.get("question", ""), providers, domain, q)
        for r in responses:
            row = {
                "question_id": q.get("question_id"), "ground_truth_id": q.get("ground_truth_id"),
                "domain": domain, "question": q.get("question"),
                "question_type": q.get("question_type"), "category": q.get("category"),
                "attribute": q.get("attribute"), "provider": r["provider"],
                "model": r.get("model"), "answer": r.get("answer"),
                "status": r["status"], "latency_seconds": r.get("latency_seconds"),
                "usage": r.get("usage"), "evaluation": r.get("evaluation"),
                "error": r.get("error"), "run_id": run_id
            }
            all_rows.append(row)
    RESPONSES.mkdir(parents=True, exist_ok=True)
    out = RESPONSES / f"web_{domain}_{run_id}.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for row in all_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    successful = [r for r in all_rows if r["status"] == "success" and r.get("evaluation")]
    evaluated = [r for r in successful if r["evaluation"].get("hallucination") is not None]
    hallucinations = sum(bool(r["evaluation"].get("hallucination")) for r in evaluated)
    counts = {}
    for r in successful:
        status = r["evaluation"].get("status", "UNKNOWN")
        counts[status] = counts.get(status, 0) + 1
    return {
        "run_id": run_id, "domain": domain, "providers": providers,
        "questions_requested": limit, "questions_run": len(questions),
        "responses": len(all_rows), "successful": len(successful),
        "evaluated_for_hallucination": len(evaluated),
        "hallucinations": hallucinations,
        "hallucination_rate": hallucinations / len(evaluated) if evaluated else None,
        "status_distribution": counts, "response_file": str(out.relative_to(ROOT)),
        "results": all_rows
    }

def read_dashboard():
    experiments = []
    if METRICS.exists():
        for path in METRICS.glob("*.json"):
            if path.name.startswith("unified_"):
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("synthetic_test") or "local-test" in path.name:
                    continue
                if data.get("domain") and data.get("provider") and data.get("total", 0):
                    experiments.append({
                        "file": path.name, "domain": data.get("domain"),
                        "provider": data.get("provider"),
                        "total": data.get("evaluated_responses", data.get("total", 0)),
                        "hallucinations": data.get("hallucination_count", 0),
                        "hallucination_rate": data.get("hallucination_rate", 0),
                        "supported": data.get("supported_count", 0),
                        "unverified": data.get("unverified_count", data.get("status_distribution", {}).get("UNVERIFIED", 0))
                    })
            except Exception:
                continue
    n = sum(x["total"] for x in experiments)
    h = sum(x["hallucinations"] for x in experiments)
    return {
        "experiments": experiments, "experiment_count": len(experiments),
        "evaluated_responses": n, "hallucinations": h,
        "hallucination_rate": h/n if n else 0,
        "supported": sum(x["supported"] for x in experiments),
        "unverified": sum(x["unverified"] for x in experiments)
    }

def read_history(limit=100):
    rows = []
    if RESPONSES.exists():
        for path in sorted(RESPONSES.glob("*.jsonl"), key=lambda p:p.stat().st_mtime, reverse=True):
            try:
                for line in path.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        row = json.loads(line)
                        row["source_file"] = path.name
                        rows.append(row)
                        if len(rows) >= limit:
                            return rows
            except Exception:
                continue
    return rows
