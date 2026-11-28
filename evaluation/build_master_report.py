
import json
from pathlib import Path
from datetime import datetime, timezone
from collections import Counter, defaultdict

ROOT = Path(__file__).resolve().parent.parent
METRICS_DIR = ROOT / "results" / "metrics"

OUTPUT_JSON = METRICS_DIR / "unified_evaluation_summary.json"
OUTPUT_CSV = METRICS_DIR / "unified_evaluation_summary.csv"

VALID_DOMAINS = {
    "cricket",
    "qcommerce",
    "crm",
    "cinema",
    "scientists",
}


def load_json(path):
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        print(f"[SKIP] Could not read {path.name}: {exc}")
        return None


def get_status_counts(metrics):
    counts = Counter()

    # Prefer explicit verdict-level counts if available.
    verdicts = metrics.get("verdicts", [])
    if isinstance(verdicts, list) and verdicts:
        for verdict in verdicts:
            if isinstance(verdict, dict):
                status = verdict.get("status") or verdict.get("verdict")
                if status:
                    counts[str(status).upper()] += 1

    if counts:
        return counts

    # Otherwise use the status distribution stored in metrics.
    distribution = metrics.get("status_distribution", {})
    if isinstance(distribution, dict):
        for status, count in distribution.items():
            try:
                counts[str(status).upper()] += int(count)
            except (TypeError, ValueError):
                pass

    return counts


def get_number(metrics, key, fallback=0):
    value = metrics.get(key, fallback)
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def identify_experiment(path, metrics):
    domain = str(metrics.get("domain", "")).lower()
    provider = str(metrics.get("provider", "")).lower()
    model = metrics.get("model") or metrics.get("model_name")

    if not domain or domain not in VALID_DOMAINS:
        parts = path.stem.split("_")
        if len(parts) >= 2 and parts[0] in VALID_DOMAINS:
            domain = parts[0]
            provider = provider or parts[1]

    if not provider:
        parts = path.stem.split("_")
        if len(parts) >= 2:
            provider = parts[1]

    return domain, provider, model


def discover_metrics():
    experiments = []

    if not METRICS_DIR.exists():
        print(f"[ERROR] Metrics directory not found: {METRICS_DIR}")
        return experiments

    for path in sorted(METRICS_DIR.glob("*.json")):
        # Exclude old legacy files and generated master reports.
        if path.name.endswith("_metrics.json"):
            continue

        if path.name in {
            "unified_evaluation_summary.json",
        }:
            continue

        metrics = load_json(path)
        if not isinstance(metrics, dict):
            continue

        domain, provider, model = identify_experiment(path, metrics)

        # Ignore unknown domains and synthetic pipeline tests.
        if domain not in VALID_DOMAINS:
            continue

        if provider in {"local-test", "local_test", "synthetic"}:
            print(f"[SKIP] Synthetic result: {path.name}")
            continue

        total = get_number(metrics, "total")

        if total <= 0:
            print(f"[SKIP] No evaluated responses: {path.name}")
            continue

        statuses = get_status_counts(metrics)

        # Avoid treating API errors as evaluated answers.
        evaluated = sum(statuses.values())
        if not statuses:
            evaluated = total

        experiment = {
            "file": path.name,
            "domain": domain,
            "provider": provider or "unknown",
            "model": model or "unknown",
            "total": total,
            "evaluated": evaluated,
            "hallucination_count": get_number(
                metrics, "hallucination_count"
            ),
            "hallucination_rate": metrics.get(
                "hallucination_rate", 0
            ),
            "supported_count": get_number(
                metrics, "supported_count", statuses.get("SUPPORTED", 0)
            ),
            "unverified_count": get_number(
                metrics, "unverified_count", statuses.get("UNVERIFIED", 0)
            ),
            "refusal_correction_count": get_number(
                metrics,
                "refusal_correction_count",
                statuses.get("REFUSAL_CORRECTION", 0),
            ),
            "incorrect_refusal_count": get_number(
                metrics,
                "incorrect_refusal_count",
                statuses.get("INCORRECT_REFUSAL", 0),
            ),
            "answer_failure_count": get_number(
                metrics, "answer_failure_count"
            ),
            "status_distribution": dict(statuses),
            "source_file": str(path.relative_to(ROOT)),
        }

        # Recalculate hallucination rate from actual evaluated answers.
        if evaluated > 0:
            experiment["hallucination_rate"] = (
                experiment["hallucination_count"] / evaluated
            )

        experiments.append(experiment)
        print(f"[ADD] {domain} | {provider} | {path.name}")

    return experiments


def build_summary(experiments):
    domain_summary = defaultdict(
        lambda: {
            "experiments": 0,
            "evaluated": 0,
            "hallucinations": 0,
            "supported": 0,
            "unverified": 0,
            "incorrect_refusals": 0,
            "refusal_corrections": 0,
        }
    )

    provider_summary = defaultdict(
        lambda: {
            "experiments": 0,
            "evaluated": 0,
            "hallucinations": 0,
            "supported": 0,
            "unverified": 0,
        }
    )

    total_evaluated = 0
    total_hallucinations = 0
    total_supported = 0
    total_unverified = 0
    total_incorrect_refusals = 0
    total_refusal_corrections = 0

    combined_statuses = Counter()

    for exp in experiments:
        domain = domain_summary[exp["domain"]]
        provider = provider_summary[exp["provider"]]

        for summary in (domain, provider):
            summary["experiments"] += 1
            summary["evaluated"] += exp["evaluated"]
            summary["hallucinations"] += exp["hallucination_count"]
            summary["supported"] += exp["supported_count"]
            summary["unverified"] += exp["unverified_count"]

        domain["incorrect_refusals"] += exp["incorrect_refusal_count"]
        domain["refusal_corrections"] += exp["refusal_correction_count"]

        total_evaluated += exp["evaluated"]
        total_hallucinations += exp["hallucination_count"]
        total_supported += exp["supported_count"]
        total_unverified += exp["unverified_count"]
        total_incorrect_refusals += exp["incorrect_refusal_count"]
        total_refusal_corrections += exp["refusal_correction_count"]

        combined_statuses.update(exp["status_distribution"])

    def add_rates(summary):
        for item in summary.values():
            evaluated = item["evaluated"]
            item["hallucination_rate"] = (
                item["hallucinations"] / evaluated if evaluated else 0
            )
            item["supported_rate"] = (
                item["supported"] / evaluated if evaluated else 0
            )
            item["unverified_rate"] = (
                item["unverified"] / evaluated if evaluated else 0
            )

    add_rates(domain_summary)
    add_rates(provider_summary)

    overall = {
        "experiments": len(experiments),
        "evaluated_responses": total_evaluated,
        "hallucinations": total_hallucinations,
        "hallucination_rate": (
            total_hallucinations / total_evaluated
            if total_evaluated else 0
        ),
        "supported": total_supported,
        "unverified": total_unverified,
        "incorrect_refusals": total_incorrect_refusals,
        "refusal_corrections": total_refusal_corrections,
        "status_distribution": dict(combined_statuses),
    }

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "report_type": "TrustLens unified evaluation report",
        "overall": overall,
        "by_domain": dict(domain_summary),
        "by_provider": dict(provider_summary),
        "experiments": experiments,
        "limitations": [
            "Only successfully evaluated responses are included.",
            "Synthetic local-test pipeline results are excluded.",
            "Old files ending in _metrics.json are excluded to avoid duplicates.",
            "UNVERIFIED responses are not counted as supported or hallucinated.",
            "Small sample sizes must not be interpreted as reliable model rankings.",
        ],
    }


def save_csv(experiments):
    import csv

    fields = [
        "domain",
        "provider",
        "model",
        "evaluated",
        "hallucination_count",
        "hallucination_rate",
        "supported_count",
        "unverified_count",
        "incorrect_refusal_count",
        "refusal_correction_count",
        "file",
    ]

    with OUTPUT_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()

        for exp in experiments:
            writer.writerow({
                field: exp.get(field, "")
                for field in fields
            })


def main():
    print("\n========== TRUSTLENS MASTER REPORT ==========\n")

    experiments = discover_metrics()

    if not experiments:
        print("\nNo valid experiment metrics found.")
        return

    report = build_summary(experiments)

    METRICS_DIR.mkdir(parents=True, exist_ok=True)

    with OUTPUT_JSON.open("w", encoding="utf-8") as f:
        json.dump(report, f, indent=4, ensure_ascii=False)

    save_csv(experiments)

    overall = report["overall"]

    print("\n============== OVERALL RESULTS ==============")
    print(f"Experiments:          {overall['experiments']}")
    print(f"Evaluated responses:  {overall['evaluated_responses']}")
    print(f"Hallucinations:       {overall['hallucinations']}")
    print(f"Hallucination rate:   {overall['hallucination_rate']:.2%}")
    print(f"Supported:            {overall['supported']}")
    print(f"Unverified:           {overall['unverified']}")
    print(f"Incorrect refusals:   {overall['incorrect_refusals']}")
    print(f"Refusal corrections:  {overall['refusal_corrections']}")

    print("\n================ BY DOMAIN ==================")
    for domain, values in report["by_domain"].items():
        print(
            f"{domain:12} | "
            f"n={values['evaluated']:4} | "
            f"hallucinations={values['hallucinations']:3} | "
            f"rate={values['hallucination_rate']:.2%} | "
            f"unverified={values['unverified']}"
        )

    print("\n=============== BY PROVIDER =================")
    for provider, values in report["by_provider"].items():
        print(
            f"{provider:12} | "
            f"n={values['evaluated']:4} | "
            f"hallucinations={values['hallucinations']:3} | "
            f"rate={values['hallucination_rate']:.2%}"
        )

    print("\nSaved:")
    print(f"JSON: {OUTPUT_JSON}")
    print(f"CSV:  {OUTPUT_CSV}")
    print("\n=============================================\n")


if __name__ == "__main__":
    main()
