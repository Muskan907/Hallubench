"""
Read-only views over TrustLens results for the web dashboard.

Everything here reads files produced by the evaluation pipeline; nothing
calls a model. Judge verdicts are re-normalised with the current rules
(evaluation.llm_judge.renormalise) so the UI matches the reports.
"""

import json
import sys
from collections import Counter
from functools import lru_cache

from .config import ROOT, PROVIDERS, DOMAINS

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

METRICS = ROOT / "results" / "metrics"
JUDGEMENTS = ROOT / "results" / "judgements"
RESPONSES = ROOT / "results" / "responses"
DATA_FINAL = ROOT / "data" / "final"

# Metric files the UI may read (whitelist: no arbitrary file access).
METRIC_FILES = {
    "leaderboard": "judge_leaderboard.json",
    "reliability": "judge_reliability.json",
    "pressure": "pressure_metrics.json",
    "forecast": "smartphone_forecast_metrics.json",
    "router": "router_domain_classifier.json",
    "agent": "agent_metrics.json",
    "chatapps": "chatapp_metrics.json",
}

DATASET_REPORTS = {
    "cricket": ("cricket/pilot_sample_100_manifest.json", "total_source_questions"),
    "cinema": ("cinema/question_summary.json", "total_questions"),
    "scientists": ("scientists/scientists_benchmark_report.json", None),
    "crm": ("crm/question_summary.json", "total_questions"),
    "qcommerce": ("qcommerce/question_summary.json", "total_questions"),
    "smartphones": ("smartphones/benchmark_report.json", None),
}

DOMAIN_SOURCES = {
    "cricket": "Cricsheet ODI ball-by-ball data",
    "cinema": "IMDb non-commercial datasets",
    "scientists": "Wikidata, OpenAlex, ORCID, Crossref, Nobel Prize API",
    "crm": "Customer Support on Twitter",
    "qcommerce": "Amazon Reviews 2023 + Olist",
    "smartphones": "Wikidata (CC0)",
}


def read_metric(name):
    filename = METRIC_FILES.get(name)
    if not filename:
        return None
    path = METRICS / filename
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _question_count(domain):
    rel, key = DATASET_REPORTS[domain]
    path = DATA_FINAL / rel
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if key:
        return data.get(key)
    counts = data.get("counts", {})
    total = counts.get("factual_questions", 0) + counts.get("challenge_questions", 0)
    return total or None


def overview():
    board = read_metric("leaderboard") or {}
    return {
        "models": [{"id": k, "label": v["label"], "company": v["company"], "host": v["host"]}
                   for k, v in PROVIDERS.items()],
        "domains": [{
            "id": d,
            "questions": _question_count(d),
            "source": DOMAIN_SOURCES.get(d),
            "winner": (board.get("domain_winners") or {}).get(d),
        } for d in DOMAINS],
        "judged_answers": board.get("total_judged_answers", 0),
        "judge": board.get("judge"),
        "available": {k: (METRICS / v).exists() for k, v in METRIC_FILES.items()},
    }


@lru_cache(maxsize=64)
def _answers(responses_file, mtime):
    rows = {}
    path = RESPONSES / responses_file
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            rows[str(r.get("question_id"))] = r
    return rows


def _primary_judgements():
    from evaluation.llm_judge import judge_model_id, renormalise

    primary = judge_model_id("primary")
    latest = {}
    for path in sorted(JUDGEMENTS.glob("primary__*/*_pilot100.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if (r.get("status") != "ok" or r.get("variant") != "original"
                    or r.get("repeat", 0) != 0 or r.get("judge_model") != primary):
                continue
            latest[(r["provider"], r["domain"], str(r["question_id"]))] = r
    return [renormalise(r) for r in latest.values()]


def autopsy(domain=None, provider=None, verdict=None, hallucination=None,
            failure_type=None, offset=0, limit=20):
    """Claim-level judgements joined with the question and the model answer."""
    records = _primary_judgements()
    facets = {
        "verdicts": Counter(r["answer_verdict"] for r in records),
        "failure_types": Counter(
            c["failure_type"] for r in records for c in r.get("claims", []) if c.get("failure_type")
        ),
    }

    def keep(r):
        if domain and r.get("domain") != domain:
            return False
        if provider and r.get("provider") != provider:
            return False
        if verdict and r.get("answer_verdict") != verdict:
            return False
        if hallucination is not None and bool(r.get("hallucination")) != hallucination:
            return False
        if failure_type and failure_type not in (r.get("failure_types") or []):
            return False
        return True

    selected = sorted(
        (r for r in records if keep(r)),
        key=lambda r: (r.get("domain") or "", str(r["question_id"]), r.get("provider") or ""),
    )
    items = []
    for r in selected[offset: offset + limit]:
        path = RESPONSES / r["responses_file"]
        mtime = path.stat().st_mtime if path.exists() else 0
        row = _answers(r["responses_file"], mtime).get(str(r["question_id"]), {})
        items.append({
            "question_id": r["question_id"],
            "domain": r.get("domain"),
            "provider": r.get("provider"),
            "model": r.get("model"),
            "category": r.get("category") or r.get("question_type"),
            "question": row.get("question"),
            "answer": row.get("answer"),
            "reference": r.get("reference"),
            "answer_verdict": r.get("answer_verdict"),
            "behaviour": r.get("behaviour"),
            "hallucination": r.get("hallucination"),
            "claims": r.get("claims", []),
            "failure_types": r.get("failure_types", []),
            "explanation": r.get("explanation"),
            "rule_scorer": r.get("rule_scorer"),
            "judge_model": r.get("judge_model"),
        })
    return {
        "total": len(selected),
        "offset": offset,
        "limit": limit,
        "items": items,
        "facets": {k: dict(v.most_common()) for k, v in facets.items()},
    }
