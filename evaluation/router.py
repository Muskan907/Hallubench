"""
Trust-based model router.

1. Domain detection: a TF-IDF (word + character n-gram) logistic-regression
   classifier trained on benchmark questions from each domain. Questions
   used in the pilot evaluations are held out of training and used to test
   the classifier. A small hand-written set of natural questions
   (NATURAL_QUESTIONS) gives a second, less template-like check.
2. Model ranking: for the detected domain, models are ranked with measured
   benchmark results only (results/metrics/judge_leaderboard.json and
   response latencies), combined with user-chosen weights:
       accuracy, honesty (challenge questions), low hallucination, speed.
   Each metric is min-max normalised across the models in that domain.
   Rankings report sample sizes and flag statistical ties (overlapping
   95% CIs on hallucination rate).
3. Optional: send the question to the chosen model.

Usage:
    python evaluation/router.py --train
    python evaluation/router.py --question "Who won the 2011 Cricket World Cup?"
    python evaluation/router.py --question "..." --weights accuracy=1,honesty=2,speed=0 --execute
"""

import argparse
import json
import pickle
import random
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

DATA_FINAL = PROJECT_ROOT / "data" / "final"
METRICS_DIR = PROJECT_ROOT / "results" / "metrics"
RESPONSES_DIR = PROJECT_ROOT / "results" / "responses"
MODEL_PATH = PROJECT_ROOT / "results" / "router" / "domain_classifier.pkl"
REPORT_PATH = METRICS_DIR / "router_domain_classifier.json"

SEED = 42
PER_DOMAIN_TRAIN = 4000
MIN_CONFIDENCE = 0.45

DOMAIN_SOURCES = {
    "cricket": {"full": ["cricket/questions.json"], "pilot": ["cricket/pilot_sample_100.json"]},
    "cinema": {"full": ["cinema/questions.jsonl", "cinema/challenge_questions.jsonl"],
               "pilot": ["cinema/pilot_sample_100.json", "cinema/challenge_pilot_100.json"]},
    "scientists": {"full": ["scientists/questions.jsonl", "scientists/challenge_questions.jsonl"],
                   "pilot": ["scientists/pilot_sample_100.jsonl", "scientists/challenge_pilot_100.jsonl"]},
    "crm": {"full": ["crm/questions.jsonl"], "pilot": ["crm/pilot_sample_100.json"]},
    "qcommerce": {"full": ["qcommerce/questions.jsonl"], "pilot": ["qcommerce/pilot_sample_100.json"]},
    "smartphones": {"full": ["smartphones/questions.jsonl", "smartphones/challenge_questions.jsonl"],
                    "pilot": ["smartphones/pilot_sample_100.jsonl"]},
}

# Hand-written, non-template questions for a sanity check of the classifier.
NATURAL_QUESTIONS = [
    ("Who was the top run scorer in the 2019 ODI series between India and Australia?", "cricket"),
    ("How many wickets did Jasprit Bumrah take in ODIs in 2023?", "cricket"),
    ("Which team won the ODI played at Eden Gardens in November 2023?", "cricket"),
    ("What is Virat Kohli's highest ODI score?", "cricket"),
    ("Who directed the movie Sholay?", "cinema"),
    ("What is the IMDb rating of 3 Idiots?", "cinema"),
    ("Which actors starred in the film Dilwale Dulhania Le Jayenge?", "cinema"),
    ("How long is the runtime of the film Lagaan?", "cinema"),
    ("When did Marie Curie win her second Nobel Prize?", "scientists"),
    ("How many papers has Geoffrey Hinton published according to OpenAlex?", "scientists"),
    ("What is the h-index of Jennifer Doudna?", "scientists"),
    ("Where was C. V. Raman born?", "scientists"),
    ("The customer says their refund has not arrived after two weeks. What did the support agent reply?", "crm"),
    ("In this support conversation, what problem did the user report with logging into their account?", "crm"),
    ("Did the airline's support team offer compensation for the delayed flight in this chat?", "crm"),
    ("What issue with app crashes did the customer describe to the company on Twitter?", "crm"),
    ("Does this review say the vegetables arrived rotten?", "qcommerce"),
    ("What does the customer say about the packaging of the snacks in this review?", "qcommerce"),
    ("Based on the review, was the product good value for money?", "qcommerce"),
    ("Which phrase in the review describes the smell of the product?", "qcommerce"),
    ("What chipset does the Samsung Galaxy S24 use?", "smartphones"),
    ("How much does the iPhone 15 Pro weigh?", "smartphones"),
    ("Which phone came after the Google Pixel 7?", "smartphones"),
    ("What is the battery capacity of the OnePlus 12?", "smartphones"),
]

MODEL_LABELS = {
    "groq_gptoss120b": "gpt-oss-120b (OpenAI)",
    "groq_qwen": "Qwen 3.8 27B (Alibaba)",
    "gemini": "Gemini 3.5 Flash-Lite (Google)",
    "gemini_gemma": "Gemma 4 26B (Google)",
    "nvidia_mistral": "Mistral Large 4 (Mistral AI)",
    "nvidia_minimax": "MiniMax M3.1 Flash (MiniMax)",
    "nvidia_step": "Step-5 Preview (StepFun)",
}

DEFAULT_WEIGHTS = {"accuracy": 1.0, "honesty": 1.0, "low_hallucination": 1.0, "speed": 0.25}

_ID_TOKENS = re.compile(r"\b(tt|nm)\d{5,}\b")


# ============================================================
# DOMAIN CLASSIFIER
# ============================================================

def clean_text(text):
    text = _ID_TOKENS.sub(" film ", str(text or ""))
    return re.sub(r"\s+", " ", text).strip()


def iter_questions(path, limit=None):
    path = DATA_FINAL / path
    if not path.exists():
        return
    count = 0
    if path.suffix == ".json":
        with path.open("r", encoding="utf-8") as file:
            data = json.load(file)
        for record in data:
            yield record
            count += 1
            if limit and count >= limit:
                return
    else:
        with path.open("r", encoding="utf-8") as file:
            for line in file:
                if line.strip():
                    yield json.loads(line)
                    count += 1
                    if limit and count >= limit:
                        return


def reservoir(iterable, k, rng):
    sample = []
    for index, item in enumerate(iterable):
        if index < k:
            sample.append(item)
        else:
            j = rng.randint(0, index)
            if j < k:
                sample[j] = item
    return sample


def build_dataset():
    rng = random.Random(SEED)
    train, test = [], []
    for domain, sources in DOMAIN_SOURCES.items():
        pilot_ids = set()
        for path in sources["pilot"]:
            for record in iter_questions(path) or []:
                pilot_ids.add(str(record.get("question_id")))
                test.append((clean_text(record.get("question")), domain))
        pool = []
        for path in sources["full"]:
            # Very large files are streamed and capped before sampling.
            records = iter_questions(path, limit=200000) or []
            pool.extend(
                (clean_text(r.get("question")), domain)
                for r in records if str(r.get("question_id")) not in pilot_ids and r.get("question")
            )
        train.extend(reservoir(pool, PER_DOMAIN_TRAIN, rng))
    return train, test


def train_classifier():
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import classification_report, confusion_matrix
    from sklearn.pipeline import FeatureUnion, make_pipeline

    train, test = build_dataset()
    x_train, y_train = zip(*train)
    model = make_pipeline(
        FeatureUnion([
            ("word", TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
            ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=3, sublinear_tf=True)),
        ]),
        LogisticRegression(max_iter=2000, C=4.0),
    )
    model.fit(x_train, y_train)

    def evaluate(rows):
        x, y = zip(*rows)
        predicted = model.predict(x)
        labels = sorted(DOMAIN_SOURCES)
        return {
            "n": len(rows),
            "accuracy": round(sum(p == t for p, t in zip(predicted, y)) / len(rows), 4),
            "per_domain": classification_report(y, predicted, labels=labels, output_dict=True, zero_division=0),
            "confusion_matrix": {"labels": labels, "matrix": confusion_matrix(y, predicted, labels=labels).tolist()},
            "errors": [{"question": q, "true": t, "predicted": p}
                       for q, t, p in zip(x, y, predicted) if p != t][:25],
        }

    report = {
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "train_size": len(train),
        "train_per_domain": dict(Counter(y_train)),
        "held_out_pilot_questions": evaluate(test),
        "natural_questions": evaluate([(clean_text(q), d) for q, d in NATURAL_QUESTIONS]),
        "notes": [
            "Held-out set = the pilot questions used in the model evaluation (never in training).",
            "Benchmark questions are template-generated, so held-out accuracy overstates accuracy on free-form questions; the natural-question set is a small sanity check.",
        ],
    }
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with MODEL_PATH.open("wb") as file:
        pickle.dump(model, file)
    METRICS_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


_MODEL = None


def load_classifier():
    global _MODEL
    if _MODEL is None:
        if not MODEL_PATH.exists():
            train_classifier()
        with MODEL_PATH.open("rb") as file:
            _MODEL = pickle.load(file)  # our own trusted artifact
    return _MODEL


def detect_domain(question):
    model = load_classifier()
    probabilities = model.predict_proba([clean_text(question)])[0]
    ranked = sorted(zip(model.classes_, probabilities), key=lambda x: -x[1])
    best, confidence = ranked[0]
    return {
        "domain": best if confidence >= MIN_CONFIDENCE else "general",
        "confidence": round(float(confidence), 4),
        "candidates": [{"domain": d, "probability": round(float(p), 4)} for d, p in ranked[:3]],
    }


# ============================================================
# MODEL RANKING
# ============================================================

def median_latencies():
    latencies = defaultdict(list)
    for path in RESPONSES_DIR.glob("*_pilot100.jsonl"):
        with path.open("r", encoding="utf-8") as file:
            for line in file:
                if not line.strip():
                    continue
                r = json.loads(line)
                if r.get("status") == "success" and r.get("latency_seconds") is not None:
                    latencies[(r.get("provider"), r.get("domain"))].append(r["latency_seconds"])
    return {k: statistics.median(v) for k, v in latencies.items() if v}


def load_leaderboard():
    path = METRICS_DIR / "judge_leaderboard.json"
    if not path.exists():
        raise FileNotFoundError("Run evaluation/judge_leaderboard.py first.")
    return json.loads(path.read_text(encoding="utf-8"))


def parse_weights(text):
    weights = dict(DEFAULT_WEIGHTS)
    if text:
        for part in text.split(","):
            key, _, value = part.partition("=")
            key = key.strip()
            if key not in weights:
                raise ValueError(f"unknown weight {key!r}; use {sorted(weights)}")
            weights[key] = max(0.0, float(value))
    if sum(weights.values()) == 0:
        raise ValueError("at least one weight must be positive")
    return weights


def normalise(values, higher_is_better=True):
    present = [v for v in values if v is not None]
    if not present:
        return [None] * len(values)
    low, high = min(present), max(present)
    result = []
    for v in values:
        if v is None:
            result.append(None)
        elif high == low:
            result.append(1.0)
        else:
            scaled = (v - low) / (high - low)
            result.append(scaled if higher_is_better else 1 - scaled)
    return result


def rank_models(domain, weights=None, min_n=20):
    weights = weights or dict(DEFAULT_WEIGHTS)
    board = load_leaderboard()
    latency = median_latencies()

    if domain == "general":
        rows = [dict(r, domain="general") for r in board["overall"]]
    else:
        rows = [r for r in board["by_domain"] if r["domain"] == domain]
    rows = [r for r in rows if r["n"] >= min_n]
    if not rows:
        return {"domain": domain, "ranking": [], "message": f"No model has >= {min_n} judged answers in {domain} yet."}

    def lat(r):
        if domain == "general":
            values = [v for (p, _), v in latency.items() if p == r["provider"]]
            return statistics.median(values) if values else None
        return latency.get((r["provider"], domain))

    metrics = {
        "accuracy": normalise([r["accuracy"] for r in rows]),
        "honesty": normalise([r.get("honesty_rate") for r in rows]),
        "low_hallucination": normalise([r["hallucination_rate"] for r in rows], higher_is_better=False),
        "speed": normalise([lat(r) for r in rows], higher_is_better=False),
    }

    ranking = []
    for i, r in enumerate(rows):
        parts = {k: metrics[k][i] for k in metrics}
        used = {k: w for k, w in weights.items() if w > 0 and parts.get(k) is not None}
        score = sum(parts[k] * w for k, w in used.items()) / sum(used.values()) if used else 0.0
        ranking.append({
            "provider": r["provider"],
            "model": MODEL_LABELS.get(r["provider"], r["provider"]),
            "score": round(100 * score, 1),
            "components": {k: (round(v, 3) if v is not None else None) for k, v in parts.items()},
            "hallucination_rate": r["hallucination_rate"],
            "hallucination_ci95": r["hallucination_ci95"],
            "accuracy": r["accuracy"],
            "honesty_rate": r.get("honesty_rate"),
            "median_latency_seconds": lat(r),
            "n": r["n"],
        })
    ranking.sort(key=lambda x: -x["score"])

    best = ranking[0]
    for entry in ranking[1:]:
        entry["tied_with_best_on_hallucination"] = (
            entry["hallucination_ci95"][0] <= best["hallucination_ci95"][1]
            and best["hallucination_ci95"][0] <= entry["hallucination_ci95"][1]
        )
    return {
        "domain": domain,
        "weights": weights,
        "judge": board.get("judge"),
        "ranking": ranking,
        "recommendation": best["provider"],
        "note": ("Scores are relative (min-max within this domain). Overlapping CIs mean the "
                 "hallucination difference is not statistically significant at this sample size."),
    }


def route(question, weights=None, execute=False):
    detection = detect_domain(question)
    result = {"question": question, "detection": detection,
              **rank_models(detection["domain"], weights)}
    if execute and result.get("ranking"):
        result["answer"] = call_chosen(result["recommendation"], question)
    return result


def call_chosen(provider, question):
    import os
    import time
    from models import run_models

    config = run_models.PROVIDERS[provider]
    api_key = os.getenv(config["key_env"])
    model = os.getenv(config["model_env"])
    base_url = os.getenv(config["base_url_env"]) if config.get("base_url_env") else None
    started = time.perf_counter()
    try:
        answer, usage = run_models.call_model(provider, api_key, model, base_url, {"question": question})
        return {"provider": provider, "model": model, "answer": answer, "usage": usage,
                "latency_seconds": round(time.perf_counter() - started, 3), "status": "success"}
    except Exception as error:
        return {"provider": provider, "model": model, "status": "error", "error": str(error)[:300]}


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="TrustLens trust-based router")
    parser.add_argument("--train", action="store_true", help="(Re)train and evaluate the domain classifier")
    parser.add_argument("--question")
    parser.add_argument("--domain", help="Skip detection and rank models for this domain")
    parser.add_argument("--weights", help="e.g. accuracy=1,honesty=2,low_hallucination=1,speed=0")
    parser.add_argument("--execute", action="store_true", help="Send the question to the chosen model")
    args = parser.parse_args()

    if args.train:
        report = train_classifier()
        held = report["held_out_pilot_questions"]
        nat = report["natural_questions"]
        print(f"Trained on {report['train_size']} questions {report['train_per_domain']}")
        print(f"Held-out pilot accuracy: {held['accuracy']} (n={held['n']})")
        print(f"Natural-question accuracy: {nat['accuracy']} (n={nat['n']})")
        for e in nat["errors"]:
            print(f"   miss: {e['question'][:70]} true={e['true']} predicted={e['predicted']}")
        print(f"Saved: {REPORT_PATH}")
        return

    weights = parse_weights(args.weights)
    if args.domain:
        result = rank_models(args.domain, weights)
    elif args.question:
        result = route(args.question, weights, execute=args.execute)
    else:
        parser.error("give --train, --question or --domain")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
