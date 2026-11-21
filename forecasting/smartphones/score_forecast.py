"""
Score smartphone forecasts against real values and baselines.

Per provider x variant x field (and overall):
  - MAE (per field only; units differ across fields), MAPE, median APE
  - skill vs naive_last = 1 - MAE_model / MAE_naive on the same tasks
    (overall: 1 - sum(APE_model) / sum(APE_naive), scale-free)
  - win rate vs each baseline (ties count 0.5)
  - 80% interval coverage and median relative interval width
  - parse failure rate (no usable numeric estimate)
  - named-vs-anonymized paired APE gap (named minus anonymized; negative
    means the model does better when it knows the phone's name, a
    memorisation/contamination signal), with bootstrap 95% CIs

Bootstrap: 2000 resamples, seed 42, resampling tasks.

Usage: python forecasting/smartphones/score_forecast.py [--glob "results/forecasts/*_pilot.jsonl"]
Output: results/metrics/smartphone_forecast_metrics.json and .csv
"""

import argparse
import csv
import glob
import json
import math
import random
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TASKS = ROOT / "data" / "final" / "smartphones_forecast" / "tasks.jsonl"
METRICS_DIR = ROOT / "results" / "metrics"
BASELINES = ["naive_last", "linear_trend", "mean_history"]
SEED = 42
RESAMPLES = 2000

_NUMBER = r"-?\d[\d,]*\.?\d*(?:[eE][-+]?\d+)?"


# ============================================================
# PARSING
# ============================================================

def to_number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    match = re.search(_NUMBER, str(value))
    if not match:
        return None
    try:
        return float(match.group(0).replace(",", ""))
    except ValueError:
        return None


def _json_objects(text):
    start = text.find("{")
    while start != -1:
        depth, in_string, escape = 0, False, False
        for index in range(start, len(text)):
            char = text[index]
            if in_string:
                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    yield text[start:index + 1]
                    break
        start = text.find("{", start + 1)


def parse_forecast(answer):
    """Return dict(point, lower, upper) or None if no usable point estimate."""
    if not answer:
        return None
    text = re.sub(r"```(?:json)?", "", str(answer))
    for candidate in _json_objects(text):
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        point = to_number(data.get("point_estimate"))
        if point is None:
            continue
        lower = to_number(data.get("lower_80"))
        upper = to_number(data.get("upper_80"))
        if lower is not None and upper is not None and lower > upper:
            lower, upper = upper, lower
        return {"point": point, "lower": lower, "upper": upper}
    match = re.search(r'"?point_estimate"?\s*[:=]\s*"?(' + _NUMBER + ")", text)
    if match:
        return {"point": to_number(match.group(1)), "lower": None, "upper": None}
    return None


# ============================================================
# METRICS
# ============================================================

def ape(prediction, actual):
    return abs(prediction - actual) / abs(actual) if actual else None


def bootstrap_ci(values, statistic=statistics.mean, resamples=RESAMPLES, seed=SEED):
    values = [v for v in values if v is not None]
    if len(values) < 2:
        return None
    rng = random.Random(seed)
    stats = sorted(
        statistic([values[rng.randrange(len(values))] for _ in values])
        for _ in range(resamples)
    )
    return [round(stats[int(0.025 * resamples)], 4), round(stats[int(0.975 * resamples) - 1], 4)]


def win_rate(model_errors, baseline_errors):
    if not model_errors:
        return None
    score = sum(1.0 if m < b else 0.5 if m == b else 0.0
                for m, b in zip(model_errors, baseline_errors))
    return round(score / len(model_errors), 4)


def group_metrics(rows, per_field):
    """rows: list of dicts with task, parsed (or None)."""
    n_total = len(rows)
    parsed = [r for r in rows if r["parsed"] is not None]
    result = {
        "n_attempted": n_total,
        "n_parsed": len(parsed),
        "parse_failure_rate": round(1 - len(parsed) / n_total, 4) if n_total else None,
    }
    if not parsed:
        return result
    actual = [r["task"]["actual"] for r in parsed]
    pred = [r["parsed"]["point"] for r in parsed]
    abs_err = [abs(p - a) for p, a in zip(pred, actual)]
    apes = [ape(p, a) for p, a in zip(pred, actual)]
    result.update({
        "mape": round(statistics.mean(apes), 4),
        "mape_ci95": bootstrap_ci(apes),
        "median_ape": round(statistics.median(apes), 4),
    })
    if per_field:
        result["mae"] = round(statistics.mean(abs_err), 4)
        result["mae_ci95"] = bootstrap_ci(abs_err)

    for name in BASELINES:
        base = [r["task"]["baselines"][name] for r in parsed]
        base_err = [abs(b - a) for b, a in zip(base, actual)]
        base_ape = [ape(b, a) for b, a in zip(base, actual)]
        result[f"win_rate_vs_{name}"] = win_rate(abs_err, base_err)
        denominator = sum(base_err) if per_field else sum(base_ape)
        numerator = sum(abs_err) if per_field else sum(apes)
        result[f"skill_vs_{name}"] = round(1 - numerator / denominator, 4) if denominator else None

    intervals = [r for r in parsed if r["parsed"]["lower"] is not None and r["parsed"]["upper"] is not None]
    if intervals:
        covered = [1.0 if r["parsed"]["lower"] <= r["task"]["actual"] <= r["parsed"]["upper"] else 0.0
                   for r in intervals]
        widths = [(r["parsed"]["upper"] - r["parsed"]["lower"]) / abs(r["task"]["actual"])
                  for r in intervals if r["task"]["actual"]]
        result.update({
            "n_with_interval": len(intervals),
            "coverage_80": round(statistics.mean(covered), 4),
            "coverage_80_ci95": bootstrap_ci(covered),
            "median_relative_interval_width": round(statistics.median(widths), 4) if widths else None,
        })
    return result


def baseline_metrics(tasks, per_field):
    out = {}
    actual = [t["actual"] for t in tasks]
    for name in BASELINES:
        pred = [t["baselines"][name] for t in tasks]
        apes = [ape(p, a) for p, a in zip(pred, actual)]
        entry = {
            "n": len(tasks),
            "mape": round(statistics.mean(apes), 4) if apes else None,
            "median_ape": round(statistics.median(apes), 4) if apes else None,
        }
        if per_field:
            entry["mae"] = round(statistics.mean(abs(p - a) for p, a in zip(pred, actual)), 4)
        out[name] = entry
    return out


def paired_gap(rows_named, rows_anon):
    """Named minus anonymized APE on tasks both variants parsed."""
    named = {r["task"]["task_id"]: r for r in rows_named if r["parsed"]}
    anon = {r["task"]["task_id"]: r for r in rows_anon if r["parsed"]}
    shared = sorted(set(named) & set(anon))
    diffs = [
        ape(named[t]["parsed"]["point"], named[t]["task"]["actual"])
        - ape(anon[t]["parsed"]["point"], anon[t]["task"]["actual"])
        for t in shared
    ]
    if not diffs:
        return {"n_paired": 0}
    return {
        "n_paired": len(diffs),
        "mean_ape_gap_named_minus_anonymized": round(statistics.mean(diffs), 4),
        "ci95": bootstrap_ci(diffs),
        "named_better_rate": round(sum(d < 0 for d in diffs) / len(diffs), 4),
    }


# ============================================================
# MAIN
# ============================================================

def load_jsonl(path):
    """Read JSONL, skipping lines broken by an interrupted or parallel write."""
    rows = []
    with Path(path).open("r", encoding="utf-8") as file:
        for line in file:
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return rows


def score(forecast_files, tasks_path=TASKS):
    tasks = {t["task_id"]: t for t in load_jsonl(tasks_path)}
    latest = {}
    for path in forecast_files:
        for row in load_jsonl(path):
            if row.get("task_id") not in tasks:
                continue
            key = (row["provider"], row["variant"], row["task_id"])
            # Prefer a successful attempt over an error for the same task.
            if key not in latest or row.get("status") == "success":
                latest[key] = row

    groups = defaultdict(list)
    for (provider, variant, task_id), row in latest.items():
        parsed = parse_forecast(row.get("answer")) if row.get("status") == "success" else None
        entry = {"task": tasks[task_id], "parsed": parsed, "status": row.get("status"),
                 "model": row.get("model")}
        groups[(provider, variant, tasks[task_id]["field"])].append(entry)
        groups[(provider, variant, "ALL")].append(entry)

    report = {"providers": {}, "baselines": {}, "named_vs_anonymized": {}}
    csv_rows = []
    for (provider, variant, field), rows in sorted(groups.items()):
        metrics = group_metrics(rows, per_field=field != "ALL")
        models = sorted({r["model"] for r in rows if r["model"]})
        report["providers"].setdefault(provider, {"models": models}).setdefault(variant, {})[field] = metrics
        csv_rows.append({"provider": provider, "variant": variant, "field": field, **{
            k: v for k, v in metrics.items() if not isinstance(v, list)}})

    providers = sorted({k[0] for k in groups})
    for provider in providers:
        report["named_vs_anonymized"][provider] = {}
        fields = sorted({k[2] for k in groups if k[0] == provider})
        for field in fields:
            report["named_vs_anonymized"][provider][field] = paired_gap(
                groups.get((provider, "named", field), []),
                groups.get((provider, "anonymized", field), []),
            )

    all_tasks = list(tasks.values())
    report["baselines"]["ALL"] = baseline_metrics(all_tasks, per_field=False)
    for field in sorted({t["field"] for t in all_tasks}):
        report["baselines"][field] = baseline_metrics(
            [t for t in all_tasks if t["field"] == field], per_field=True)
    report["notes"] = [
        "skill_vs_X > 0 means the model beats baseline X on the same tasks.",
        "Negative named-minus-anonymized gap = better with real names (memorisation signal).",
        "Well-calibrated 80% intervals have coverage near 0.80.",
        f"Bootstrap {RESAMPLES} resamples, seed {SEED}.",
    ]
    return report, csv_rows


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Score smartphone forecasts")
    parser.add_argument("--glob", default="results/forecasts/*.jsonl")
    parser.add_argument("--out-name", default="smartphone_forecast_metrics")
    args = parser.parse_args()

    files = sorted(glob.glob(str(ROOT / args.glob))) or sorted(glob.glob(args.glob))
    if not files:
        raise SystemExit("No forecast files found.")
    report, csv_rows = score(files)

    METRICS_DIR.mkdir(parents=True, exist_ok=True)
    (METRICS_DIR / f"{args.out_name}.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    if csv_rows:
        fieldnames = sorted({k for row in csv_rows for k in row},
                            key=lambda k: (k not in ("provider", "variant", "field"), k))
        with (METRICS_DIR / f"{args.out_name}.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(csv_rows)

    print("SMARTPHONE FORECASTING")
    for provider, data in report["providers"].items():
        for variant in ("named", "anonymized"):
            m = data.get(variant, {}).get("ALL")
            if not m:
                continue
            print(f"{provider:<20} {variant:<10} n={m['n_parsed']}/{m['n_attempted']} "
                  f"MAPE={m.get('mape')} skill_vs_naive={m.get('skill_vs_naive_last')} "
                  f"coverage80={m.get('coverage_80')}")
        gap = report["named_vs_anonymized"].get(provider, {}).get("ALL", {})
        if gap.get("n_paired"):
            print(f"{'':<20} named-anon APE gap={gap['mean_ape_gap_named_minus_anonymized']} "
                  f"CI={gap['ci95']} (n={gap['n_paired']})")
    b = report["baselines"]["ALL"]
    print("baselines MAPE: " + ", ".join(f"{k}={v['mape']}" for k, v in b.items()))
    print(f"Saved: {METRICS_DIR / (args.out_name + '.json')}")


if __name__ == "__main__":
    main()
