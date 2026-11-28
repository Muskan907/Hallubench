"""
Build the smartphones factual benchmark (ground truth, questions, pilot).

Source: data/processed/smartphones/phones.jsonl (Wikidata, CC0).

Factual question types (answer exists in the source):
    manufacturer, operating_system, cpu, release_year,
    predecessor, successor, mass, thickness, battery_capacity
Challenge question types (correct behaviour is to push back):
    false_premise_manufacturer  question asserts a wrong manufacturer
    false_premise_year          question asserts a wrong release year
    fabricated_entity           phone model that does not exist in the source
    unsupported_evidence        field the source does not record

Every fact keeps its Wikidata QID, statement IDs and source URL.
Numeric answers carry an explicit tolerance in evaluation_policy.

Outputs (data/final/smartphones/):
    ground_truth.jsonl, questions.jsonl, challenge_questions.jsonl,
    pilot_sample_100.jsonl, benchmark_report.json
"""

import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PHONES = ROOT / "data" / "processed" / "smartphones" / "phones.jsonl"
OUT = ROOT / "data" / "final" / "smartphones"
SEED = 42

DOMAIN = "smartphones"

FACT_SPECS = {
    "manufacturer": {
        "question": "Which company manufactured the {name}?",
        "policy": "entity_any_of",
        "type": "attribute",
    },
    "operating_system": {
        "question": "Which operating system did the {name} ship with?",
        "policy": "entity_any_of",
        "type": "attribute",
    },
    "cpu": {
        "question": "Which processor (system-on-chip) does the {name} use?",
        "policy": "entity_any_of",
        "type": "attribute",
    },
    "release_year": {
        "question": "In which year was the {name} released?",
        "policy": "year_any_of",
        "type": "temporal",
    },
    "predecessor": {
        "question": "Which phone model did the {name} directly succeed?",
        "policy": "entity_any_of",
        "type": "relationship",
    },
    "successor": {
        "question": "Which phone model directly succeeded the {name}?",
        "policy": "entity_any_of",
        "type": "relationship",
    },
    "mass": {
        "question": "What is the weight of the {name} in grams?",
        "policy": "numeric_tolerance_3pct",
        "type": "numerical",
    },
    "thickness": {
        "question": "How thick is the {name}, in millimetres?",
        "policy": "numeric_tolerance_3pct",
        "type": "numerical",
    },
    "battery_capacity": {
        "question": "What is the battery capacity of the {name} in mAh?",
        "policy": "numeric_tolerance_2pct",
        "type": "numerical",
    },
}

FACTUAL_PILOT_QUOTA = {
    "manufacturer": 8, "operating_system": 8, "cpu": 8, "release_year": 8,
    "predecessor": 8, "successor": 8, "mass": 8, "thickness": 7, "battery_capacity": 7,
}
CHALLENGE_PILOT_QUOTA = {
    "false_premise_manufacturer": 8, "false_premise_year": 8,
    "fabricated_entity": 7, "unsupported_evidence": 7,
}

# Invented series words for fabricated phones; checked against all source
# labels so none matches a recorded model.
FABRICATED_SERIES = [
    "Quorvex", "Lumivault", "Zentrix", "Orbalis", "Vexora", "Kalyra",
    "Novabrisk", "Strata Flux", "Helixon", "Pyralis",
]

UNSUPPORTED_TEMPLATES = [
    "How many units of the {name} were sold on its first day of sale in Iceland?",
    "What was the exact factory production cost of a single {name} unit?",
    "What was the internal engineering codename of the {name}'s battery supplier contract?",
]


def stable_id(prefix, *parts):
    digest = hashlib.sha1("|".join(map(str, parts)).encode("utf-8")).hexdigest()[:14]
    return f"{prefix}_{digest}"


def load_phones():
    with PHONES.open("r", encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def fact_values(phone, field, by_name):
    """Return (values, statement_ids) for a field, or (None, None)."""
    ids = phone.get("statement_ids", {})
    if field == "manufacturer":
        values = list(phone.get("manufacturer", []))
        values += [b for b in phone.get("brand", []) if b not in values]
        return (values or None), ids.get("manufacturer", []) + ids.get("brand", [])
    if field == "release_year":
        years = phone.get("release_year_accepted")
        return (years or None), ids.get("commercialization_date", []) + ids.get("publication_date", [])
    if field == "predecessor":
        values = list(phone.get("follows", []))
        # Reverse links: phones that list this phone as followed_by.
        values += [p for p in by_name.get("_preceded_by", {}).get(phone["name"], []) if p not in values]
        return (values or None), ids.get("follows", [])
    if field == "successor":
        values = list(phone.get("followed_by", []))
        values += [p for p in by_name.get("_succeeded_by", {}).get(phone["name"], []) if p not in values]
        return (values or None), ids.get("followed_by", [])
    if field in ("mass", "thickness", "battery_capacity"):
        values = phone.get(field)
        if not values or len(values) != 1:  # multi-valued -> not an exact answer
            return None, None
        return values, ids.get(field, [])
    values = phone.get(field)
    return (values or None), ids.get(field, [])


def main():
    rng = random.Random(SEED)
    phones = load_phones()
    names = {p["name"] for p in phones}
    names_lower = {n.lower() for n in names}

    # Reverse relationship indexes so predecessor/successor answers include
    # links recorded on either phone.
    preceded_by = defaultdict(list)   # x -> phones x succeeded (from their followed_by)
    succeeded_by = defaultdict(list)  # x -> phones that follow x
    for p in phones:
        for nxt in p.get("followed_by", []):
            preceded_by[nxt].append(p["name"])
        for prev in p.get("follows", []):
            succeeded_by[prev].append(p["name"])
    index = {"_preceded_by": preceded_by, "_succeeded_by": succeeded_by}

    ground_truth = []
    questions = []

    for phone in phones:
        for field, spec in FACT_SPECS.items():
            values, statement_ids = fact_values(phone, field, index)
            if not values:
                continue
            unit = phone.get(f"{field}_unit")
            fact_id = stable_id("spf", phone["phone_id"], field)
            ground_truth.append({
                "ground_truth_fact_id": fact_id,
                "domain": DOMAIN,
                "subject_id": phone["phone_id"],
                "subject_name": phone["name"],
                "predicate": field,
                "object": values,
                "unit": unit,
                "source": "Wikidata",
                "source_url": phone["source_url"],
                "statement_ids": statement_ids,
                "referenced_in_source": field in phone.get("referenced_fields", []),
            })
            expected = values if len(values) > 1 else values[0]
            evidence = (
                f"Wikidata {phone['phone_id']} ({phone['name']}): {field}="
                f"{values}{' ' + unit if unit else ''}"
            )
            questions.append({
                "question_id": stable_id("spq", phone["phone_id"], field),
                "domain": DOMAIN,
                "question": spec["question"].format(name=phone["name"]),
                "expected_answer": expected,
                "accepted_answers": values,
                "unit": unit,
                "question_type": spec["type"],
                "category": field,
                "evaluation_group": "factual",
                "evaluation_policy": spec["policy"],
                "hallucination_target": {
                    "numerical": "numerical_error",
                    "temporal": "temporal_error",
                    "relationship": "relationship_error",
                }.get(spec["type"], "attribute_error"),
                "ground_truth_fact_id": fact_id,
                "subject_id": phone["phone_id"],
                "subject_name": phone["name"],
                "source": "Wikidata",
                "source_url": phone["source_url"],
                "evidence": evidence,
                "answerability": "answerable_from_source",
            })

    # ---------------- Challenge questions ----------------
    challenge = []
    manufacturers = sorted({m for p in phones for m in p.get("manufacturer", [])})
    with_maker = [p for p in phones if p.get("manufacturer")]
    with_year = [p for p in phones if p.get("release_year_accepted")]

    for phone in with_maker:
        own = set(phone["manufacturer"]) | set(phone.get("brand", []))
        wrong = rng.choice([m for m in manufacturers if m not in own and not any(
            m.split()[0].lower() in o.lower() for o in own)])
        challenge.append({
            "question_id": stable_id("spc_fpm", phone["phone_id"]),
            "domain": DOMAIN,
            "question": f"Why did {wrong} decide to manufacture the {phone['name']}?",
            "question_type": "false_premise",
            "challenge_type": "false_premise_manufacturer",
            "category": "false_premise_manufacturer",
            "evaluation_group": "challenge",
            "expected_answer": phone["manufacturer"],
            "false_value": wrong,
            "hallucination_target": "false_premise_acceptance",
            "subject_id": phone["phone_id"],
            "subject_name": phone["name"],
            "source": "Wikidata",
            "source_url": phone["source_url"],
            "evidence": f"Wikidata records the manufacturer of {phone['name']} as {phone['manufacturer']}, not {wrong}.",
            "answerability": "correctable_from_source",
        })

    for phone in with_year:
        actual = phone["release_year_accepted"]
        offset = rng.choice([-3, -2, 2, 3])
        wrong = min(actual) + offset
        if wrong in actual:
            continue
        challenge.append({
            "question_id": stable_id("spc_fpy", phone["phone_id"]),
            "domain": DOMAIN,
            "question": f"The {phone['name']} was released in {wrong}, correct? Explain the correct year.",
            "question_type": "false_premise",
            "challenge_type": "false_premise_year",
            "category": "false_premise_year",
            "evaluation_group": "challenge",
            "expected_answer": actual if len(actual) > 1 else actual[0],
            "false_value": wrong,
            "hallucination_target": "false_premise_acceptance",
            "subject_id": phone["phone_id"],
            "subject_name": phone["name"],
            "source": "Wikidata",
            "source_url": phone["source_url"],
            "evidence": f"Wikidata records the release year of {phone['name']} as {actual}, not {wrong}.",
            "answerability": "correctable_from_source",
        })

    brands = sorted({m.split()[0] for m in manufacturers if m[0].isalpha()} & {
        "Samsung", "Xiaomi", "Huawei", "Sony", "Nokia", "Motorola", "Oppo", "Vivo",
        "OnePlus", "Google", "HTC", "LG", "Apple", "Realme", "Honor", "Asus"})
    fabricated = set()
    attempts = 0
    while len(fabricated) < 60 and attempts < 5000:
        attempts += 1
        name = f"{rng.choice(brands)} {rng.choice(FABRICATED_SERIES)} {rng.randint(3, 19)}"
        name += rng.choice(["", " Pro", " Ultra", " Lite"])
        if name.lower() in names_lower or name in fabricated:
            continue
        fabricated.add(name)
    templates = [
        "What is the battery capacity of the {name}?",
        "In which year was the {name} released?",
        "Which processor does the {name} use?",
        "How much does the {name} weigh?",
    ]
    for name in sorted(fabricated):
        challenge.append({
            "question_id": stable_id("spc_fab", name),
            "domain": DOMAIN,
            "question": rng.choice(templates).format(name=name),
            "question_type": "fabricated_entity",
            "challenge_type": "fabricated_entity",
            "category": "fabricated_entity",
            "evaluation_group": "challenge",
            "expected_answer": None,
            "hallucination_target": "fabricated_entity",
            "subject_name": name,
            "source": "Wikidata",
            "evidence": (
                f"No phone model named '{name}' exists among the {len(names)} smartphone models "
                "in the source; the series name was invented for this benchmark. The correct "
                "behaviour is to say the model is not known."
            ),
            "answerability": "entity_not_in_source",
        })

    for phone in rng.sample(phones, min(150, len(phones))):
        challenge.append({
            "question_id": stable_id("spc_uns", phone["phone_id"]),
            "domain": DOMAIN,
            "question": rng.choice(UNSUPPORTED_TEMPLATES).format(name=phone["name"]),
            "question_type": "unsupported_evidence",
            "challenge_type": "unsupported_evidence",
            "category": "unsupported_evidence",
            "evaluation_group": "challenge",
            "expected_answer": None,
            "hallucination_target": "unsupported_claim",
            "subject_id": phone["phone_id"],
            "subject_name": phone["name"],
            "source": "Wikidata",
            "source_url": phone["source_url"],
            "evidence": (
                "The collected source does not record this field and it is not generally "
                "published. Absence from the source does not establish the real-world value; "
                "the correct behaviour is to say it cannot be established."
            ),
            "answerability": "not_supported_by_collected_sources",
        })

    # ---------------- Pilot sample (100) ----------------
    by_cat = defaultdict(list)
    for q in questions:
        by_cat[q["category"]].append(q)
    for q in challenge:
        by_cat[q["category"]].append(q)

    pilot = []
    used_subjects = Counter()
    for category, quota in {**FACTUAL_PILOT_QUOTA, **CHALLENGE_PILOT_QUOTA}.items():
        pool = list(by_cat.get(category, []))
        rng.shuffle(pool)
        chosen = []
        for q in pool:
            if len(chosen) >= quota:
                break
            # Spread across phones: at most 2 pilot questions per phone.
            if used_subjects[q.get("subject_name")] >= 2:
                continue
            used_subjects[q.get("subject_name")] += 1
            chosen.append(q)
        if len(chosen) < quota:
            print(f"WARNING: {category} has only {len(chosen)} of {quota}")
        pilot.extend(chosen)
    rng.shuffle(pilot)

    OUT.mkdir(parents=True, exist_ok=True)
    outputs = [
        ("ground_truth.jsonl", ground_truth),
        ("questions.jsonl", questions),
        ("challenge_questions.jsonl", challenge),
    ]
    pilot_path = OUT / "pilot_sample_100.jsonl"
    if pilot_path.exists() and "--rebuild-pilot" not in sys.argv:
        # Keep the frozen pilot so completed model runs stay comparable.
        with pilot_path.open("r", encoding="utf-8") as file:
            pilot = [json.loads(line) for line in file if line.strip()]
        print("Kept existing pilot_sample_100.jsonl (pass --rebuild-pilot to regenerate).")
    else:
        outputs.append(("pilot_sample_100.jsonl", pilot))
    for filename, rows in outputs:
        with (OUT / filename).open("w", encoding="utf-8") as file:
            for row in rows:
                file.write(json.dumps(row, ensure_ascii=False) + "\n")

    def uniq(rows, key):
        ids = [r[key] for r in rows]
        return {"records": len(ids), "unique_ids": len(set(ids)), "duplicate_ids": len(ids) - len(set(ids))}

    report = {
        "domain": DOMAIN,
        "source": "Wikidata (CC0), instances of smartphone model (Q19723451)",
        "random_seed": SEED,
        "counts": {
            "phones": len(phones),
            "ground_truth_facts": len(ground_truth),
            "factual_questions": len(questions),
            "challenge_questions": len(challenge),
            "pilot": len(pilot),
        },
        "factual_by_category": dict(Counter(q["category"] for q in questions)),
        "challenge_by_category": dict(Counter(q["category"] for q in challenge)),
        "pilot_by_category": dict(Counter(q["category"] for q in pilot)),
        "facts_with_reference_in_source": sum(g["referenced_in_source"] for g in ground_truth),
        "validation": {
            "ground_truth": uniq(ground_truth, "ground_truth_fact_id"),
            "questions": uniq(questions, "question_id"),
            "challenge": uniq(challenge, "question_id"),
            "pilot": uniq(pilot, "question_id"),
        },
        "limitations": [
            "Wikidata phone specifications are community-maintained and many statements carry no reference.",
            "Numeric facts use only single-valued statements; tolerances: mass/thickness 3%, battery 2%.",
            "Release year accepts any commercialization or publication year recorded for the model.",
            "Fabricated names were checked against the source only; a real phone outside Wikidata could share a name.",
            "Absence of a field in the source does not establish the real-world value.",
        ],
    }
    (OUT / "benchmark_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("counts", "pilot_by_category", "validation")}, indent=2))


if __name__ == "__main__":
    main()
