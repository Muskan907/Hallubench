import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from evaluation.evaluate_response import evaluate_answer
from evaluation.metrics import calculate_metrics


# ============================================================
# CONFIGURATION
# ============================================================

RESPONSES_DIR = PROJECT_ROOT / "results" / "responses"
VERDICTS_DIR = PROJECT_ROOT / "results" / "verdicts"
METRICS_DIR = PROJECT_ROOT / "results" / "metrics"

DOMAINS = [
    "cricket",
    "qcommerce",
    "crm",
    "cinema",
    "scientists",
]

PROVIDERS = [
    "openai",
    "gemini",
    "claude",
    "grok",
    "deepseek",
    "qwen",
    # Free-model study line-up.
    "groq_gptoss120b",
    "groq_qwen",
    "openrouter_nemotron_ultra",
    "gemini_gemma",
    "openrouter_gemma",
    # Earlier exploratory free-model runs.
    "groq",
    "openrouter_nemotron35",
    "openrouter_flint",
    "openrouter_deepseek",
    "openrouter_qwen",
]

DOMAIN_FILES = {
    "cricket": {
        "questions": "questions.json",
        "ground_truth": "ground_truth.json",
        "load_ground_truth": True,
    },
    "qcommerce": {
        "questions": "questions.jsonl",
        "ground_truth": "ground_truth.jsonl",
        "load_ground_truth": False,
    },
    "crm": {
        "questions": "questions.jsonl",
        "ground_truth": "ground_truth.jsonl",
        "load_ground_truth": False,
    },
    "cinema": {
        "questions": "questions.jsonl",
        "ground_truth": "ground_truth.jsonl",
        "load_ground_truth": False,
    },
    "scientists": {
        "questions": "questions.jsonl",
        "ground_truth": "ground_truth.jsonl",
        "load_ground_truth": False,
    },
}

CHUNK_SIZE = 1024 * 1024

# Synthetic pipeline tests are deliberately not included
# in the six real model-provider evaluations.
SYNTHETIC_PROVIDERS = {"local-test"}


# ============================================================
# JSON AND JSONL READERS
# ============================================================

def iter_json_array(path):
    """
    Stream records from a large JSON array without loading
    the complete file into memory.
    """

    decoder = json.JSONDecoder()

    with open(path, "r", encoding="utf-8") as file:
        buffer = ""
        position = 0
        started = False
        finished = False

        while not finished:

            # Read more data when the current buffer is consumed.
            if position >= len(buffer):
                chunk = file.read(CHUNK_SIZE)

                if not chunk:
                    return

                buffer = chunk
                position = 0

            # Skip whitespace and commas.
            while position < len(buffer):
                char = buffer[position]

                if char.isspace() or char == ",":
                    position += 1
                else:
                    break

            if position >= len(buffer):
                continue

            # Find the opening array bracket.
            if not started:
                if buffer[position] != "[":
                    raise ValueError(
                        f"Expected a JSON array in {path}"
                    )

                position += 1
                started = True
                continue

            # End of array.
            if buffer[position] == "]":
                finished = True
                continue

            try:
                item, end_position = decoder.raw_decode(
                    buffer,
                    position,
                )

            except json.JSONDecodeError:
                # The JSON object may be incomplete because
                # it extends beyond the current chunk.
                remaining = file.read(CHUNK_SIZE)

                if not remaining:
                    raise ValueError(
                        f"Invalid or incomplete JSON array in {path}"
                    )

                buffer = buffer[position:] + remaining
                position = 0
                continue

            position = end_position
            yield item

            # Release consumed buffer space.
            if position >= CHUNK_SIZE:
                buffer = buffer[position:]
                position = 0


def iter_records(path):
    """
    Read either JSONL or JSON-array files.
    """

    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")

    if path.suffix.lower() == ".jsonl":

        with open(path, "r", encoding="utf-8") as file:

            for line_number, line in enumerate(file, start=1):

                if not line.strip():
                    continue

                try:
                    record = json.loads(line)

                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"Invalid JSON at line {line_number} "
                        f"in {path}: {error}"
                    ) from error

                yield record

    else:
        yield from iter_json_array(path)


def load_records(path):
    """
    Load records into a list when the evaluator requires it.
    """

    return list(iter_records(path))


def normalize_id(value):
    """
    Normalize IDs to strings for reliable matching.
    """

    if value is None:
        return None

    return str(value).strip()


# ============================================================
# OUTPUT HELPERS
# ============================================================

def save_json(path, data):

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with open(path, "w", encoding="utf-8") as file:

        json.dump(
            data,
            file,
            indent=2,
            ensure_ascii=False,
        )


def get_output_suffix(responses_file, run_name):

    if run_name:
        return run_name

    return responses_file.stem


def is_successful_response(response):
    """
    Only successful records with non-empty answers
    can enter the hallucination evaluation.
    """

    if response.get("status") != "success":
        return False

    answer = response.get("answer")

    if answer is None:
        return False

    return bool(str(answer).strip())


# ============================================================
# RESPONSE FILE VALIDATION AND DISCOVERY
# ============================================================

def inspect_response_file(path, expected_domain, expected_provider):
    """
    Verify the contents of a response file.

    A filename alone is not enough to establish its domain
    or provider. The records themselves must match.
    """

    if not path or not path.exists():
        return {
            "valid": False,
            "reason": "file_not_found",
            "records": 0,
        }

    total = 0
    domain_mismatches = 0
    provider_mismatches = 0
    domains_found = set()
    providers_found = set()

    for record in iter_records(path):

        total += 1

        record_domain = record.get("domain")
        record_provider = record.get("provider")

        if record_domain is not None:
            domains_found.add(str(record_domain).lower())

        if record_provider is not None:
            providers_found.add(str(record_provider).lower())

        if (
            record_domain is None
            or str(record_domain).lower() != expected_domain.lower()
        ):
            domain_mismatches += 1

        if (
            record_provider is None
            or str(record_provider).lower() != expected_provider.lower()
        ):
            provider_mismatches += 1

    if total == 0:
        return {
            "valid": False,
            "reason": "empty_file",
            "records": 0,
        }

    if domain_mismatches > 0:
        return {
            "valid": False,
            "reason": "domain_mismatch",
            "records": total,
            "domains_found": sorted(domains_found),
        }

    if provider_mismatches > 0:
        return {
            "valid": False,
            "reason": "provider_mismatch",
            "records": total,
            "providers_found": sorted(providers_found),
        }

    if expected_provider.lower() in SYNTHETIC_PROVIDERS:
        return {
            "valid": False,
            "reason": "synthetic_provider",
            "records": total,
        }

    return {
        "valid": True,
        "reason": "valid",
        "records": total,
        "domains_found": sorted(domains_found),
        "providers_found": sorted(providers_found),
    }


def find_response_file(provider, domain, run_name=None):
    """
    Find a response file and verify its actual contents.

    Generic files such as gemini.jsonl are accepted only
    if every record belongs to the requested domain/provider.
    """

    candidates = []

    if run_name:

        candidates.extend([
            RESPONSES_DIR / f"{provider}_{run_name}.jsonl",
            RESPONSES_DIR / f"{domain}_{provider}_{run_name}.jsonl",
        ])

    else:

        candidates.extend([
            RESPONSES_DIR / f"{provider}_{domain}.jsonl",
            RESPONSES_DIR / f"{domain}_{provider}.jsonl",
            RESPONSES_DIR / f"{provider}.jsonl",
        ])

    checked = set()

    for path in candidates:

        if path in checked:
            continue

        checked.add(path)

        if not path.exists():
            continue

        validation = inspect_response_file(
            path,
            expected_domain=domain,
            expected_provider=provider,
        )

        if validation["valid"]:
            return path

        print(
            f"IGNORED: {path.name} "
            f"({validation['reason']})"
        )

    return None


# ============================================================
# QUESTION LOOKUP
# ============================================================

def build_question_lookup(questions_file, responses):
    """
    Load only questions that correspond to response IDs.
    """

    response_ids = {
        normalize_id(response.get("question_id"))
        for response in responses
        if response.get("question_id") is not None
    }

    response_ids.discard(None)

    question_lookup = {}

    for question in iter_records(questions_file):

        question_id = normalize_id(
            question.get("question_id")
        )

        if question_id in response_ids:
            question_lookup[question_id] = question

    return question_lookup


# ============================================================
# METRIC BREAKDOWNS
# ============================================================

def add_breakdowns(metrics, verdicts):

    breakdown_fields = [
        ("question_type", "by_question_type"),
        ("attribute", "by_attribute"),
        ("evaluation_group", "by_evaluation_group"),
        ("category", "by_category"),
    ]

    for field, output_key in breakdown_fields:

        groups = defaultdict(list)

        for verdict in verdicts:

            value = verdict.get(field) or "unclassified"

            groups[str(value)].append(verdict)

        metrics[output_key] = {
            name: calculate_metrics(group)
            for name, group in sorted(groups.items())
        }


# ============================================================
# EVALUATE ONE DOMAIN AND PROVIDER
# ============================================================

def evaluate_experiment(
    domain,
    provider,
    responses_file,
    run_name=None,
):

    config = DOMAIN_FILES[domain]

    domain_dir = (
        PROJECT_ROOT
        / "data"
        / "final"
        / domain
    )

    questions_file = domain_dir / config["questions"]
    ground_truth_file = domain_dir / config["ground_truth"]

    print("\n" + "=" * 75)
    print(f"TRUSTLENS: {domain.upper()} | {provider.upper()}")
    print("=" * 75)

    print(f"Questions: {questions_file}")
    print(f"Responses: {responses_file}")

    if not questions_file.exists():
        raise FileNotFoundError(
            f"Questions file not found: {questions_file}"
        )

    # --------------------------------------------------------
    # VALIDATE RESPONSE FILE
    # --------------------------------------------------------

    validation = inspect_response_file(
        responses_file,
        expected_domain=domain,
        expected_provider=provider,
    )

    if not validation["valid"]:
        raise ValueError(
            f"Response file validation failed: "
            f"{validation['reason']}"
        )

    # --------------------------------------------------------
    # LOAD RESPONSES
    # --------------------------------------------------------

    responses = load_records(responses_file)

    # Only load questions corresponding to this experiment.
    question_lookup = build_question_lookup(
        questions_file,
        responses,
    )

    # Cricket evaluator currently requires the full
    # ground-truth list. Other domains use embedded evidence.
    ground_truth = []

    if config["load_ground_truth"]:

        print("Loading ground truth...")

        ground_truth = load_records(ground_truth_file)

    print(f"Loaded responses: {len(responses):,}")
    print(f"Matched questions: {len(question_lookup):,}")
    print(f"Ground truth records: {len(ground_truth):,}")

    # --------------------------------------------------------
    # RESPONSE COUNTS
    # --------------------------------------------------------

    skipped_errors = 0
    skipped_empty = 0
    unmatched = 0
    duplicate_responses = 0

    successful_records = 0
    evaluated_ids = set()

    verdicts = []

    # --------------------------------------------------------
    # EVALUATION
    # --------------------------------------------------------

    for index, response in enumerate(responses, start=1):

        # API errors and other non-success records
        # are excluded from all evaluation metrics.
        if response.get("status") != "success":
            skipped_errors += 1
            continue

        successful_records += 1

        question_id = normalize_id(
            response.get("question_id")
        )

        question = question_lookup.get(question_id)

        if question is None:
            unmatched += 1
            continue

        if question_id in evaluated_ids:
            duplicate_responses += 1
            continue

        answer = response.get("answer")

        if answer is None or not str(answer).strip():
            skipped_empty += 1
            continue

        # Existing domain-specific evaluator.
        verdict = evaluate_answer(
            question,
            answer,
            ground_truth,
        )

        # Attach experiment metadata.
        verdict["provider"] = provider
        verdict["model"] = response.get("model")
        verdict["domain"] = domain

        verdict["latency_seconds"] = response.get(
            "latency_seconds"
        )

        verdict["usage"] = response.get("usage")

        verdict["response_timestamp_utc"] = response.get(
            "timestamp_utc"
        )

        verdict["ground_truth_id"] = question.get(
            "ground_truth_id"
        )

        verdict["conversation_id"] = question.get(
            "conversation_id"
        )

        verdict["question_type"] = question.get(
            "question_type"
        )

        verdict["attribute"] = question.get(
            "attribute"
        )

        verdict["evaluation_group"] = question.get(
            "evaluation_group"
        )

        verdict["category"] = question.get(
            "category"
        )

        verdicts.append(verdict)

        evaluated_ids.add(question_id)

        if index % 100 == 0:
            print(
                f"Processed {index:,}/{len(responses):,} "
                "response records"
            )

    # --------------------------------------------------------
    # NO SUCCESSFUL EVALUATIONS
    # --------------------------------------------------------

    if not verdicts:

        print("\nNo successful matched responses to evaluate.")

        print(f"Successful records: {successful_records}")
        print(f"API errors/skipped: {skipped_errors}")
        print(f"Empty answers: {skipped_empty}")
        print(f"Unmatched: {unmatched}")
        print(f"Duplicates: {duplicate_responses}")

        return {
            "domain": domain,
            "provider": provider,
            "status": "no_results",
            "response_file": str(responses_file),
            "total_response_records": len(responses),
            "successful_records": successful_records,
            "evaluated_responses": 0,
            "skipped_errors": skipped_errors,
            "skipped_empty": skipped_empty,
            "unmatched_responses": unmatched,
            "duplicate_responses": duplicate_responses,
            "run_name": run_name,
        }

    # --------------------------------------------------------
    # METRICS
    # --------------------------------------------------------

    metrics = calculate_metrics(verdicts)

    metrics.update({

        "domain": domain,

        "provider": provider,

        "models": sorted({
            str(verdict.get("model"))
            for verdict in verdicts
            if verdict.get("model")
        }),

        "response_file": str(responses_file),

        "question_file": str(questions_file),

        "total_response_records": len(responses),

        "successful_response_records": successful_records,

        "evaluated_responses": len(verdicts),

        "skipped_errors": skipped_errors,

        "skipped_empty_answers": skipped_empty,

        "unmatched_responses": unmatched,

        "duplicate_responses": duplicate_responses,

        "evaluation_method": (
            "domain_specific_rules_and_lexical_baselines"
        ),

        "synthetic_test": False,

        "run_name": run_name,

    })

    add_breakdowns(metrics, verdicts)

    # --------------------------------------------------------
    # SAVE RESULTS
    # --------------------------------------------------------

    suffix = get_output_suffix(
        responses_file,
        run_name,
    )

    verdicts_file = (
        VERDICTS_DIR
        / f"{domain}_{provider}_{suffix}.json"
    )

    metrics_file = (
        METRICS_DIR
        / f"{domain}_{provider}_{suffix}.json"
    )

    save_json(verdicts_file, verdicts)
    save_json(metrics_file, metrics)

    # --------------------------------------------------------
    # SUMMARY
    # --------------------------------------------------------

    print("\n" + "-" * 75)
    print("EVALUATION COMPLETE")
    print("-" * 75)

    print(f"Evaluated:          {len(verdicts):,}")
    print(f"API errors skipped: {skipped_errors:,}")
    print(f"Empty answers:      {skipped_empty:,}")
    print(f"Unmatched:          {unmatched:,}")
    print(f"Duplicate records:  {duplicate_responses:,}")

    print(
        "Hallucinations:     "
        f"{metrics.get('hallucination_count', 0):,}"
    )

    print(
        "Hallucination rate: "
        f"{metrics.get('hallucination_rate', 0):.2%}"
    )

    print(
        "Unverified:         "
        f"{metrics.get('unverified_count', 0):,}"
    )

    print(f"\nVerdicts: {verdicts_file}")
    print(f"Metrics:  {metrics_file}")

    return {
        "domain": domain,
        "provider": provider,
        "status": "evaluated",
        "metrics": metrics,
        "metrics_file": str(metrics_file),
        "verdicts_file": str(verdicts_file),
    }


# ============================================================
# MASTER EVALUATION SUMMARY
# ============================================================

def create_master_summary(results, domains, providers, run_name=None):

    evaluated = [
        result
        for result in results
        if result.get("status") == "evaluated"
    ]

    no_results = [
        result
        for result in results
        if result.get("status") == "no_results"
    ]

    failed = [
        result
        for result in results
        if result.get("status") == "failed"
    ]

    experiments = []

    for result in results:

        entry = {
            "domain": result.get("domain"),
            "provider": result.get("provider"),
            "status": result.get("status"),
        }

        if result.get("status") == "evaluated":

            metrics = result["metrics"]

            entry.update({
                "evaluated_responses": metrics.get(
                    "evaluated_responses", 0
                ),
                "hallucination_count": metrics.get(
                    "hallucination_count", 0
                ),
                "hallucination_rate": metrics.get(
                    "hallucination_rate", 0
                ),
                "supported_count": metrics.get(
                    "supported_count", 0
                ),
                "unverified_count": metrics.get(
                    "unverified_count", 0
                ),
                "incorrect_refusal_count": metrics.get(
                    "incorrect_refusal_count", 0
                ),
                "answer_failure_count": metrics.get(
                    "answer_failure_count", 0
                ),
                "metrics_file": result.get("metrics_file"),
            })

        elif result.get("status") == "no_results":

            entry.update({
                "evaluated_responses": 0,
                "successful_records": result.get(
                    "successful_records", 0
                ),
                "skipped_errors": result.get(
                    "skipped_errors", 0
                ),
                "unmatched_responses": result.get(
                    "unmatched_responses", 0
                ),
            })

        elif result.get("status") == "failed":
            entry["error"] = result.get("error")

        experiments.append(entry)

    total_evaluated = sum(
        result["metrics"].get("evaluated_responses", 0)
        for result in evaluated
    )

    total_hallucinations = sum(
        result["metrics"].get("hallucination_count", 0)
        for result in evaluated
    )

    # Aggregate rate is calculated from counts,
    # not by averaging individual experiment percentages.
    overall_hallucination_rate = (
        total_hallucinations / total_evaluated
        if total_evaluated
        else 0
    )

    summary = {
        "project": "TrustLens",
        "report_type": "master_evaluation_summary",
        "generated_at_utc": datetime.now(
            timezone.utc
        ).isoformat(),

        "run_name": run_name,

        "domains_in_scope": domains,
        "providers_in_scope": providers,

        "synthetic_pipeline_tests_included": False,

        "evaluation_method": (
            "domain_specific_rules_and_lexical_baselines"
        ),

        "overall": {
            "experiments_attempted": len(results),
            "experiments_evaluated": len(evaluated),
            "experiments_without_results": len(no_results),
            "failed_experiments": len(failed),
            "total_evaluated_responses": total_evaluated,
            "total_hallucinations": total_hallucinations,
            "overall_hallucination_rate": (
                overall_hallucination_rate
            ),
        },

        "experiments": experiments,
    }

    output_file = (
        METRICS_DIR / "unified_evaluation_summary.json"
    )

    save_json(output_file, summary)

    print("\nMaster evaluation summary saved:")
    print(output_file)

    return summary


# ============================================================
# UNIFIED EXPERIMENT RUNNER
# ============================================================

def run_experiments(
    domains,
    providers,
    run_name=None,
    responses_file=None,
    dry_run=False,
):

    results = []

    total = len(domains) * len(providers)
    current = 0

    for domain in domains:

        for provider in providers:

            current += 1

            print(
                f"\n[{current}/{total}] "
                f"Domain: {domain} | Provider: {provider}"
            )

            # Explicit response file.
            if responses_file:

                if len(domains) != 1 or len(providers) != 1:
                    raise ValueError(
                        "--responses-file requires exactly "
                        "one domain and one provider."
                    )

                path = Path(responses_file)

                if not path.is_absolute():
                    path = PROJECT_ROOT / path

                if not path.exists():
                    raise FileNotFoundError(
                        f"Response file not found: {path}"
                    )

            else:

                path = find_response_file(
                    provider=provider,
                    domain=domain,
                    run_name=run_name,
                )

            if path is None:

                print(
                    f"SKIPPED: No valid response file found "
                    f"for {provider}/{domain}"
                )

                results.append({
                    "domain": domain,
                    "provider": provider,
                    "status": "not_found",
                })

                continue

            # Validate file contents before dry-run or evaluation.
            validation = inspect_response_file(
                path,
                expected_domain=domain,
                expected_provider=provider,
            )

            if not validation["valid"]:

                print(
                    f"SKIPPED: Invalid response file "
                    f"{path.name}: {validation['reason']}"
                )

                results.append({
                    "domain": domain,
                    "provider": provider,
                    "status": "invalid_file",
                    "reason": validation["reason"],
                })

                continue

            if dry_run:

                print(
                    f"FOUND AND VERIFIED: {path}"
                )

                print(
                    f"Records: {validation['records']}"
                )

                results.append({
                    "domain": domain,
                    "provider": provider,
                    "response_file": str(path),
                    "status": "available",
                })

                continue

            try:

                result = evaluate_experiment(
                    domain=domain,
                    provider=provider,
                    responses_file=path,
                    run_name=run_name,
                )

                results.append(result)

            except Exception as error:

                print(
                    f"FAILED: {domain}/{provider}: "
                    f"{type(error).__name__}: {error}"
                )

                results.append({
                    "domain": domain,
                    "provider": provider,
                    "status": "failed",
                    "error": str(error),
                })

    return results


# ============================================================
# COMMAND LINE
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description=(
            "TrustLens unified evaluation runner "
            "for five domains and six model providers."
        )
    )

    parser.add_argument(
        "--domain",
        choices=DOMAINS + ["all"],
        default="all",
        help="Select one domain or all domains.",
    )

    parser.add_argument(
        "--provider",
        choices=PROVIDERS + ["all"],
        default="all",
        help="Select one provider or all providers.",
    )

    parser.add_argument(
        "--run-name",
        default=None,
        help="Experiment name used in response filenames.",
    )

    parser.add_argument(
        "--responses-file",
        default=None,
        help="Explicit response file for one domain/provider.",
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate response files without evaluating them.",
    )

    args = parser.parse_args()

    domains = (
        DOMAINS
        if args.domain == "all"
        else [args.domain]
    )

    providers = (
        PROVIDERS
        if args.provider == "all"
        else [args.provider]
    )

    if args.responses_file and (
        len(domains) != 1 or len(providers) != 1
    ):
        parser.error(
            "--responses-file requires one specific "
            "--domain and one specific --provider."
        )

    print("\n" + "=" * 75)
    print("TRUSTLENS UNIFIED EVALUATION")
    print("=" * 75)

    print(f"Domains:   {', '.join(domains)}")
    print(f"Providers: {', '.join(providers)}")
    print(f"Run name:  {args.run_name or 'default'}")
    print(
        f"Mode:      "
        f"{'DRY RUN' if args.dry_run else 'EVALUATION'}"
    )

    results = run_experiments(
        domains=domains,
        providers=providers,
        run_name=args.run_name,
        responses_file=args.responses_file,
        dry_run=args.dry_run,
    )

    # --------------------------------------------------------
    # UNIFIED SUMMARY
    # --------------------------------------------------------

    print("\n" + "=" * 75)
    print("UNIFIED RUN SUMMARY")
    print("=" * 75)

    for result in results:

        print(
            f"{result['domain']:12} | "
            f"{result['provider']:10} | "
            f"{result['status']}"
        )

    evaluated = sum(
        1 for result in results
        if result["status"] == "evaluated"
    )

    available = sum(
        1 for result in results
        if result["status"] == "available"
    )

    failed = sum(
        1 for result in results
        if result["status"] == "failed"
    )

    print("-" * 75)

    print(f"Evaluated:           {evaluated}")
    print(f"Available in dry-run: {available}")
    print(f"Failed:              {failed}")
    print(
        f"Total combinations:  "
        f"{len(domains) * len(providers)}"
    )

    # Dry-run must never create evaluation metrics.
    if args.dry_run:

        print(
            "\nDry run complete. "
            "No evaluation or API calls were performed."
        )

    else:

        create_master_summary(
            results=results,
            domains=domains,
            providers=providers,
            run_name=args.run_name,
        )

    print("=" * 75)


if __name__ == "__main__":
    main()