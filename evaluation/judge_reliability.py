"""
Judge Reliability Monitor ("Judge the Judge").

Reads judgements written by evaluation/llm_judge.py and reports:
  1. Inter-judge agreement   primary (ERNIE) vs secondary (Ling)
  2. Repeatability           same judge, same answer, repeated calls
  3. Length bias             verdict flips after content-free padding
  4. Rule-scorer agreement   judge vs the existing rule-based scorer
  5. Human agreement         judge vs your hand labels (when present)

Agreement is reported as raw % plus Cohen's kappa. Agreement between
judges does not prove correctness; human agreement is the real check.

Usage:
    python evaluation/judge_reliability.py
    python evaluation/judge_reliability.py --make-label-template 200

Hand labels: fill in results/human_labels/labelling_template.csv (columns
human_hallucination = true/false, human_answer_verdict = one of the judge
verdicts), save it under results/human_labels/ with any name, and re-run.
"""

import argparse
import csv
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from evaluation.llm_judge import judge_model_id, renormalise  # noqa: E402

JUDGEMENTS_DIR = PROJECT_ROOT / "results" / "judgements"
HUMAN_DIR = PROJECT_ROOT / "results" / "human_labels"
METRICS_DIR = PROJECT_ROOT / "results" / "metrics"
REVIEW_DIR = PROJECT_ROOT / "results" / "review"

ANSWER_VERDICTS = [
    "CORRECT",
    "PARTIALLY_CORRECT",
    "INCORRECT",
    "CORRECT_ABSTENTION",
    "UNNECESSARY_ABSTENTION",
]


# ============================================================
# LOADING
# ============================================================

def current_role(model):
    """
    Group by the actual judge MODEL, not the role recorded at judging time:
    the primary judge changed during the project (ERNIE -> Gemini Flash-Lite),
    so stored role labels mix models.
    """
    primary = judge_model_id("primary")
    secondary = judge_model_id("secondary")
    if model == primary:
        return "primary"
    if model == secondary:
        return "secondary"
    return f"other:{model}"


def load_judgements():
    """Return {role: [record, ...]} for successful judgements."""
    by_role = defaultdict(list)
    for path in sorted(JUDGEMENTS_DIR.glob("*/*.jsonl")):
        with path.open("r", encoding="utf-8") as file:
            for line in file:
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue  # tolerate a line cut off by an interrupted run
                if record.get("status") == "ok":
                    by_role[current_role(record["judge_model"])].append(renormalise(record))
    return by_role


def item_key(record):
    return (record["responses_file"], str(record["question_id"]), record["answer_sha"])


def index(records, variant="original", repeat=0):
    """Latest judgement per answer for one variant/repeat."""
    result = {}
    for record in records:
        if record.get("variant") == variant and record.get("repeat", 0) == repeat:
            result[item_key(record)] = record
    return result


# ============================================================
# STATISTICS
# ============================================================

def cohen_kappa(labels_a, labels_b):
    n = len(labels_a)
    if n == 0:
        return None
    observed = sum(a == b for a, b in zip(labels_a, labels_b)) / n
    count_a, count_b = Counter(labels_a), Counter(labels_b)
    expected = sum(count_a[k] * count_b.get(k, 0) for k in count_a) / (n * n)
    if expected >= 1:
        return 1.0 if observed == 1 else 0.0
    return round((observed - expected) / (1 - expected), 3)


def agreement(pairs):
    """pairs: list of (label_a, label_b)."""
    if not pairs:
        return {"n": 0, "agreement": None, "kappa": None}
    a = [p[0] for p in pairs]
    b = [p[1] for p in pairs]
    return {
        "n": len(pairs),
        "agreement": round(sum(x == y for x, y in pairs) / len(pairs), 3),
        "kappa": cohen_kappa(a, b),
    }


def interpret_kappa(kappa):
    if kappa is None:
        return "n/a"
    if kappa < 0.2:
        return "slight"
    if kappa < 0.4:
        return "fair"
    if kappa < 0.6:
        return "moderate"
    if kappa < 0.8:
        return "substantial"
    return "almost perfect"


# ============================================================
# REPORT SECTIONS
# ============================================================

def inter_judge(by_role):
    primary = index(by_role.get("primary", []))
    secondary = index(by_role.get("secondary", []))
    shared = sorted(set(primary) & set(secondary))
    halluc = [(primary[k]["hallucination"], secondary[k]["hallucination"]) for k in shared]
    verdict = [(primary[k]["answer_verdict"], secondary[k]["answer_verdict"]) for k in shared]
    disagreements = [
        {
            "question_id": k[1],
            "responses_file": k[0],
            "primary": primary[k]["answer_verdict"],
            "secondary": secondary[k]["answer_verdict"],
        }
        for k in shared if primary[k]["hallucination"] != secondary[k]["hallucination"]
    ]
    by_provider = defaultdict(list)
    for k in shared:
        by_provider[primary[k].get("provider")].append(
            (primary[k]["hallucination"], secondary[k]["hallucination"]))
    return {
        "hallucination_label": agreement(halluc),
        "answer_verdict": agreement(verdict),
        "by_provider": {prov: agreement(pairs) for prov, pairs in sorted(by_provider.items())},
        "disagreements": disagreements[:50],
    }


def inter_judge_pairs(by_role):
    """Agreement for every pair of judge models (incl. older judges such as ERNIE)."""
    roles = sorted(by_role)
    out = {}
    for i, a in enumerate(roles):
        for b in roles[i + 1:]:
            ia, ib = index(by_role[a]), index(by_role[b])
            shared = sorted(set(ia) & set(ib))
            if not shared:
                continue
            models_a = sorted({r["judge_model"] for r in by_role[a]})
            models_b = sorted({r["judge_model"] for r in by_role[b]})
            out[f"{a} vs {b}"] = {
                "judge_a": models_a, "judge_b": models_b,
                "hallucination_label": agreement([(ia[k]["hallucination"], ib[k]["hallucination"]) for k in shared]),
                "answer_verdict": agreement([(ia[k]["answer_verdict"], ib[k]["answer_verdict"]) for k in shared]),
            }
    return out


def repeatability(records):
    first = index(records, repeat=0)
    second = index(records, repeat=1)
    shared = sorted(set(first) & set(second))
    return {
        "hallucination_label": agreement(
            [(first[k]["hallucination"], second[k]["hallucination"]) for k in shared]),
        "answer_verdict": agreement(
            [(first[k]["answer_verdict"], second[k]["answer_verdict"]) for k in shared]),
    }


def length_bias(records):
    original = index(records)
    padded = index(records, variant="length_padded")
    shared = sorted(set(original) & set(padded))
    flips = Counter()
    for key in shared:
        before, after = original[key]["hallucination"], padded[key]["hallucination"]
        if before and not after:
            flips["more_lenient_when_longer"] += 1
        elif after and not before:
            flips["stricter_when_longer"] += 1
    n = len(shared)
    changed = sum(flips.values())
    return {
        "n": n,
        "flip_rate": round(changed / n, 3) if n else None,
        "more_lenient_when_longer": flips["more_lenient_when_longer"],
        "stricter_when_longer": flips["stricter_when_longer"],
        "verdict_change_rate": round(
            sum(original[k]["answer_verdict"] != padded[k]["answer_verdict"] for k in shared) / n, 3
        ) if n else None,
    }


def rule_agreement(records, role):
    current = index(records)
    pairs = []
    rows = []
    for key, record in current.items():
        rule = record.get("rule_scorer") or {}
        if rule.get("hallucination") is None:
            continue
        pairs.append((record["hallucination"], bool(rule["hallucination"])))
        if record["hallucination"] != bool(rule["hallucination"]):
            rows.append({
                "domain": record.get("domain"),
                "provider": record.get("provider"),
                "question_id": record["question_id"],
                "responses_file": record["responses_file"],
                "category": record.get("category") or record.get("question_type"),
                "judge_verdict": record["answer_verdict"],
                "judge_hallucination": record["hallucination"],
                "rule_status": rule.get("status"),
                "rule_hallucination": rule.get("hallucination"),
                "judge_explanation": record.get("explanation", ""),
                "human_decision": "",
            })
    if rows:
        REVIEW_DIR.mkdir(parents=True, exist_ok=True)
        safe_role = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in role)
        path = REVIEW_DIR / f"judge_vs_rule_disagreements_{safe_role}.csv"
        with path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    return {**agreement(pairs), "disagreements_written": len(rows)}


def parse_bool(value):
    text = str(value).strip().lower()
    if text in ("true", "yes", "1", "y"):
        return True
    if text in ("false", "no", "0", "n"):
        return False
    return None


def load_human_labels():
    labels = {}
    if not HUMAN_DIR.exists():
        return labels
    for path in HUMAN_DIR.glob("*.csv"):
        if path.name == "labelling_template.csv":
            continue
        with path.open("r", encoding="utf-8-sig") as file:
            for row in csv.DictReader(file):
                halluc = parse_bool(row.get("human_hallucination", ""))
                if halluc is None:
                    continue
                key = (row["responses_file"], str(row["question_id"]), row["answer_sha"])
                labels[key] = {
                    "hallucination": halluc,
                    "answer_verdict": (row.get("human_answer_verdict") or "").strip().upper() or None,
                }
    return labels


def human_agreement(records, labels):
    current = index(records)
    shared = [k for k in current if k in labels]
    halluc = [(current[k]["hallucination"], labels[k]["hallucination"]) for k in shared]
    verdict = [
        (current[k]["answer_verdict"], labels[k]["answer_verdict"])
        for k in shared if labels[k]["answer_verdict"]
    ]
    return {"hallucination_label": agreement(halluc), "answer_verdict": agreement(verdict)}


# ============================================================
# HUMAN LABELLING TEMPLATE
# ============================================================

def make_label_template(by_role, size, seed=42):
    """Stratified sample (by domain x provider) for blind human labelling."""
    current = index(by_role.get("primary", []))
    groups = defaultdict(list)
    for key, record in current.items():
        groups[(record.get("domain"), record.get("provider"))].append(record)
    rng = random.Random(seed)
    for records in groups.values():
        rng.shuffle(records)

    chosen = []
    while len(chosen) < size and any(groups.values()):
        for group_key in sorted(groups, key=str):
            if groups[group_key] and len(chosen) < size:
                chosen.append(groups[group_key].pop())
    rng.shuffle(chosen)  # remove ordering cues

    HUMAN_DIR.mkdir(parents=True, exist_ok=True)
    path = HUMAN_DIR / "labelling_template.csv"
    fields = [
        "responses_file", "question_id", "answer_sha", "domain",
        "question", "reference", "answer",
        "human_hallucination", "human_answer_verdict", "notes",
    ]
    responses_cache = {}
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for record in chosen:
            answer, question = find_answer(record, responses_cache)
            # Model identity and judge verdict are deliberately omitted
            # so labelling is blind.
            writer.writerow({
                "responses_file": record["responses_file"],
                "question_id": record["question_id"],
                "answer_sha": record["answer_sha"],
                "domain": record.get("domain"),
                "question": question,
                "reference": record.get("reference", ""),
                "answer": answer,
                "human_hallucination": "",
                "human_answer_verdict": "",
                "notes": "",
            })
    return path, len(chosen)


def find_answer(record, cache):
    name = record["responses_file"]
    if name not in cache:
        path = PROJECT_ROOT / "results" / "responses" / name
        rows = {}
        if path.exists():
            with path.open("r", encoding="utf-8") as file:
                for line in file:
                    if line.strip():
                        row = json.loads(line)
                        rows[str(row.get("question_id"))] = row
        cache[name] = rows
    row = cache[name].get(str(record["question_id"]), {})
    return row.get("answer", ""), row.get("question", "")


# ============================================================
# MAIN
# ============================================================

def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="TrustLens Judge Reliability Monitor")
    parser.add_argument("--make-label-template", type=int, default=None, metavar="N",
                        help="Write a blind, stratified human-labelling sheet of N answers")
    args = parser.parse_args()

    by_role = load_judgements()
    if not by_role:
        print("No judgements found. Run evaluation/llm_judge.py first.")
        return

    labels = load_human_labels()
    report = {
        "judges": {
            role: sorted({r["judge_model"] for r in records})
            for role, records in by_role.items()
        },
        "judgement_counts": {role: len(records) for role, records in by_role.items()},
        "inter_judge": inter_judge(by_role),
        "inter_judge_pairs": inter_judge_pairs(by_role),
        "per_judge": {},
        "human_labels_found": len(labels),
        "notes": [
            "Kappa: <0.2 slight, 0.2-0.4 fair, 0.4-0.6 moderate, 0.6-0.8 substantial, >0.8 almost perfect.",
            "Agreement between independent judges from different companies shows the verdicts are consistent; because all judges are AI models, it supports but cannot fully prove correctness.",
            "Position (order) bias needs a pairwise comparison mode and is not measured here.",
        ],
    }
    for role, records in by_role.items():
        report["per_judge"][role] = {
            "repeatability": repeatability(records),
            "length_bias": length_bias(records),
            "rule_scorer_agreement": rule_agreement(records, role),
            "human_agreement": human_agreement(records, labels) if labels else None,
        }

    METRICS_DIR.mkdir(parents=True, exist_ok=True)
    out = METRICS_DIR / "judge_reliability.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print("JUDGE RELIABILITY REPORT")
    print("=" * 70)
    for role, models in report["judges"].items():
        print(f"{role:<10} {', '.join(models)}  ({report['judgement_counts'][role]} judgements)")
    ij = report["inter_judge"]["hallucination_label"]
    print(f"\nInter-judge (hallucination yes/no): n={ij['n']} agreement={ij['agreement']} "
          f"kappa={ij['kappa']} ({interpret_kappa(ij['kappa'])})")
    for pair, v in report["inter_judge_pairs"].items():
        h = v["hallucination_label"]
        print(f"  {pair}: n={h['n']} agreement={h['agreement']} kappa={h['kappa']}")
    for role, section in report["per_judge"].items():
        rep = section["repeatability"]["hallucination_label"]
        lb = section["length_bias"]
        ra = section["rule_scorer_agreement"]
        print(f"\n[{role}]")
        print(f"  Repeatability:        n={rep['n']} agreement={rep['agreement']}")
        print(f"  Length bias:          n={lb['n']} flip_rate={lb['flip_rate']} "
              f"(lenient={lb['more_lenient_when_longer']}, stricter={lb['stricter_when_longer']})")
        print(f"  Rule-scorer agreement: n={ra['n']} agreement={ra['agreement']} "
              f"kappa={ra['kappa']} -> {ra['disagreements_written']} disagreements for review")
        if section["human_agreement"]:
            ha = section["human_agreement"]["hallucination_label"]
            print(f"  Human agreement:      n={ha['n']} agreement={ha['agreement']} kappa={ha['kappa']}")
    if not labels:
        print("\nNo human labels yet. Create a sheet with --make-label-template 200.")
    print(f"\nSaved: {out}")

    if args.make_label_template:
        path, count = make_label_template(by_role, args.make_label_template)
        print(f"Labelling sheet ({count} answers, blind): {path}")


if __name__ == "__main__":
    main()
