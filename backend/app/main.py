from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
import json

from .config import ROOT, DOMAINS, DOMAIN_QUESTIONS, PROVIDERS
from .schemas import AskRequest, BenchmarkRequest, RouteRequest, RouteWeights
from .services import provider_status, ask_models, save_live_results, run_benchmark, read_dashboard, read_history, _load_questions

app = FastAPI(title="TrustLens API", version="1.0.0", description="LLM hallucination benchmarking and live comparison API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"]
)

@app.get("/api/health")
def health():
    return {"status": "ok", "project": "TrustLens"}

@app.get("/api/config")
def config():
    return {"domains": DOMAINS, "providers": provider_status()}

@app.get("/api/dashboard")
def dashboard():
    return read_dashboard()

@app.get("/api/history")
def history(limit: int = 100):
    return {"items": read_history(max(1, min(limit, 500)))}

@app.get("/api/datasets/{domain}/sample")
def dataset_sample(domain: str, limit: int = 20):
    if domain not in DOMAIN_QUESTIONS:
        raise HTTPException(404, "Unknown domain")
    try:
        questions = _load_questions(domain, min(max(limit, 1), 100))
        return {"domain": domain, "count": len(questions), "questions": questions}
    except Exception as exc:
        raise HTTPException(500, str(exc))

@app.post("/api/playground/ask")
def playground(req: AskRequest):
    providers = list(dict.fromkeys(req.providers))
    if any(p not in PROVIDERS for p in providers):
        raise HTTPException(400, "One or more providers are invalid")
    if req.domain not in ["general"] + DOMAINS:
        raise HTTPException(400, "Invalid domain")
    try:
        results = ask_models(req.question, providers, req.domain)
        run_id = save_live_results(req.domain, req.question, results)
        return {"run_id": run_id, "question": req.question, "domain": req.domain, "results": results}
    except Exception as exc:
        raise HTTPException(500, str(exc))

@app.post("/api/benchmark/run")
def benchmark(req: BenchmarkRequest):
    providers = list(dict.fromkeys(req.providers))
    if req.domain not in DOMAINS:
        raise HTTPException(400, "Invalid domain")
    if any(p not in PROVIDERS for p in providers):
        raise HTTPException(400, "One or more providers are invalid")
    try:
        return run_benchmark(req.domain, providers, req.limit, req.question_type)
    except Exception as exc:
        raise HTTPException(500, str(exc))

@app.get("/api/reports/master")
def master_report():
    path = ROOT / "results/metrics/unified_evaluation_summary.json"
    if not path.exists():
        return {"available": False, "message": "Run evaluation/build_master_report.py to generate the master report."}
    return json.loads(path.read_text(encoding="utf-8"))


# ------------------------------------------------------------------
# Trust-based router and recommendations (evaluation/router.py)
# ------------------------------------------------------------------

def _router():
    import sys
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from evaluation import router
    return router


@app.post("/api/route")
def route_question(req: RouteRequest):
    """Detect the question's domain and pick the most reliable model for it."""
    try:
        return _router().route(req.question, req.weights.model_dump(), execute=req.execute)
    except FileNotFoundError as exc:
        raise HTTPException(409, str(exc))
    except Exception as exc:
        raise HTTPException(500, str(exc))


@app.get("/api/recommend")
def recommend(domain: str, accuracy: float = 1.0, honesty: float = 1.0,
              low_hallucination: float = 1.0, speed: float = 0.25):
    """Rank models for a domain from measured benchmark results."""
    if domain not in DOMAINS + ["smartphones", "general"]:
        raise HTTPException(400, "Invalid domain")
    weights = RouteWeights(accuracy=accuracy, honesty=honesty,
                           low_hallucination=low_hallucination, speed=speed).model_dump()
    try:
        return _router().rank_models(domain, weights)
    except FileNotFoundError as exc:
        raise HTTPException(409, str(exc))


@app.get("/api/leaderboard")
def leaderboard():
    path = ROOT / "results/metrics/judge_leaderboard.json"
    if not path.exists():
        raise HTTPException(409, "Run evaluation/judge_leaderboard.py first.")
    return json.loads(path.read_text(encoding="utf-8"))


# ------------------------------------------------------------------
# Dashboard data (read-only views over results/)
# ------------------------------------------------------------------
from typing import Optional  # noqa: E402

from . import insights  # noqa: E402


@app.get("/api/overview")
def overview():
    return insights.overview()


@app.get("/api/metrics/{name}")
def metric(name: str):
    if name not in insights.METRIC_FILES:
        raise HTTPException(404, "Unknown metric")
    data = insights.read_metric(name)
    if data is None:
        return {"available": False,
                "message": f"{insights.METRIC_FILES[name]} has not been produced yet."}
    return {"available": True, **data}


@app.get("/api/autopsy")
def autopsy(domain: Optional[str] = None, provider: Optional[str] = None,
            verdict: Optional[str] = None, hallucination: Optional[bool] = None,
            failure_type: Optional[str] = None, offset: int = 0, limit: int = 20):
    limit = max(1, min(limit, 50))
    return insights.autopsy(domain, provider, verdict, hallucination, failure_type,
                            max(0, offset), limit)
