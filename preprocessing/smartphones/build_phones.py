"""
Build one clean record per smartphone model from raw Wikidata statements.

Rules (documented so results are reproducible):
- Preferred-rank statements win over normal-rank ones for the same field.
- Units are converted to: grams, millimetres, mAh, GB (decimal).
- Multi-valued numeric fields (e.g. several storage variants) are kept as
  sorted lists; questions only use single-valued fields as exact answers.
- Release year: commercialization date, else publication date (both at
  least year precision). Announcement year is kept separately. All
  candidate years are retained as accepted answers.
- Values whose label is a bare QID (no English label) are dropped.
- Prices are kept raw (mixed currencies, rarely dated) and are not used
  for questions.

Input:  data/raw/smartphones/{items,statements}.jsonl
Output: data/processed/smartphones/phones.jsonl, preprocessing_report.json
"""

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "smartphones"
OUT = ROOT / "data" / "processed" / "smartphones"

UNIT_FACTORS = {
    "mass": {"gram": 1.0, "kilogram": 1000.0, "ounce": 28.349523125},
    "width": {"millimetre": 1.0, "centimetre": 10.0, "inch": 25.4, "metre": 1000.0},
    "height": {"millimetre": 1.0, "centimetre": 10.0, "inch": 25.4, "metre": 1000.0},
    "thickness": {"millimetre": 1.0, "centimetre": 10.0, "inch": 25.4, "metre": 1000.0},
    "battery_capacity": {"milliampere hour": 1.0, "ampere-hour": 1000.0},
    "storage_capacity": {
        "gigabyte": 1.0, "megabyte": 0.001, "terabyte": 1000.0,
        "mebibyte": 1.048576 / 1000, "gibibyte": 1.073741824, "kilobyte": 1e-6,
    },
    "ram_capacity": {
        "gigabyte": 1.0, "megabyte": 0.001, "gibibyte": 1.073741824,
        "mebibyte": 1.048576 / 1000,
    },
}
TARGET_UNITS = {
    "mass": "g", "width": "mm", "height": "mm", "thickness": "mm",
    "battery_capacity": "mAh", "storage_capacity": "GB", "ram_capacity": "GB",
}
ENTITY_FIELDS = [
    "manufacturer", "brand", "operating_system", "cpu", "gpu", "series",
    "follows", "followed_by", "display_technology", "connector", "country",
]
QID_ONLY = re.compile(r"^Q\d+$")

# Physically plausible ranges for a handheld phone (after unit conversion).
# Values outside are Wikidata entry errors (e.g. 1446 mm height = 144.6 mm
# typed without the decimal) and are dropped. Kept identical to
# forecasting/smartphones/build_tasks.py.
PLAUSIBLE = {
    "mass": (50, 700),
    "thickness": (4, 35),
    "height": (80, 260),
    "width": (40, 200),
    "battery_capacity": (500, 12000),
    "storage_capacity": (0.001, 2048),
    "ram_capacity": (0.001, 64),
}


def load_jsonl(path):
    with path.open("r", encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def parse_year(time_value):
    match = re.match(r"^\+?(-?\d{1,4})-", time_value or "")
    return int(match.group(1)) if match else None


def parse_date(time_value, precision):
    match = re.match(r"^\+?(\d{4})-(\d{2})-(\d{2})", time_value or "")
    if not match:
        return None
    year, month, day = match.groups()
    if precision >= 11:
        return f"{year}-{month}-{day}"
    if precision == 10:
        return f"{year}-{month}"
    return year


def preferred(statements):
    """Keep preferred-rank statements if any exist, else all."""
    best = [s for s in statements if s.get("rank") == "PreferredRank"]
    return best or statements


def round_value(field, value):
    if field in ("mass", "battery_capacity"):
        return round(value, 1) if value % 1 else int(value)
    if field in ("storage_capacity", "ram_capacity"):
        return round(value, 3)
    return round(value, 2)


def main():
    items = {r["qid"]: r for r in load_jsonl(RAW / "items.jsonl")}
    statements = load_jsonl(RAW / "statements.jsonl")

    grouped = defaultdict(lambda: defaultdict(list))
    for s in statements:
        grouped[s["qid"]][s["field"]].append(s)

    report = Counter()
    unknown_units = Counter()
    phones = []

    for qid, item in items.items():
        label = item.get("label")
        if not label or QID_ONLY.match(label):
            report["dropped_no_english_label"] += 1
            continue

        fields = grouped.get(qid, {})
        phone = {
            "phone_id": qid,
            "name": label,
            "description": item.get("description"),
            "source": "Wikidata",
            "source_url": item["source_url"],
            "statement_ids": {},
            "referenced_fields": [],
        }

        for field in ENTITY_FIELDS:
            values = []
            ids = []
            for s in preferred(fields.get(field, [])):
                name = s.get("value_label")
                if not name or QID_ONLY.match(name):
                    report[f"dropped_unlabelled_{field}"] += 1
                    continue
                if name not in values:
                    values.append(name)
                    ids.append(s["statement_id"])
                if s.get("has_reference"):
                    phone["referenced_fields"].append(field)
            if values:
                phone[field] = values
                phone["statement_ids"][field] = ids

        # Dates
        years = {}
        for field in ("commercialization_date", "publication_date",
                      "announcement_date", "inception", "discontinued_date"):
            candidates = [s for s in preferred(fields.get(field, [])) if s["precision"] >= 9]
            if not candidates:
                continue
            ys = sorted({parse_year(s["time"]) for s in candidates if parse_year(s["time"])})
            if not ys:
                continue
            years[field] = ys
            phone[field] = sorted({parse_date(s["time"], s["precision"]) for s in candidates})
            phone["statement_ids"][field] = [s["statement_id"] for s in candidates]
            if any(s.get("has_reference") for s in candidates):
                phone["referenced_fields"].append(field)

        release = years.get("commercialization_date") or years.get("publication_date")
        if release:
            phone["release_year"] = min(release)
            phone["release_year_accepted"] = sorted(
                set(years.get("commercialization_date", [])) | set(years.get("publication_date", []))
            )
        if years.get("announcement_date"):
            phone["announcement_year"] = min(years["announcement_date"])
        # Ordering-only year for forecasting timelines (never a question answer):
        # release year, else announcement year, else inception year.
        timeline = (release or years.get("announcement_date") or years.get("inception"))
        if timeline:
            phone["timeline_year"] = min(timeline)

        # Quantities
        for field, factors in UNIT_FACTORS.items():
            converted = []
            ids = []
            for s in preferred(fields.get(field, [])):
                factor = factors.get(s.get("unit_label"))
                if factor is None:
                    unknown_units[(field, s.get("unit_label"))] += 1
                    continue
                v = round_value(field, s["amount"] * factor)
                low, high = PLAUSIBLE[field]
                if not low <= v <= high:
                    report[f"dropped_implausible_{field}"] += 1
                    continue
                if v not in converted:
                    converted.append(v)
                    ids.append(s["statement_id"])
                if s.get("has_reference"):
                    phone["referenced_fields"].append(field)
            if converted:
                phone[field] = sorted(converted)
                phone[f"{field}_unit"] = TARGET_UNITS[field]
                phone["statement_ids"][field] = ids

        prices = [
            {"amount": s["amount"], "currency": s.get("unit_label"),
             "point_in_time": s.get("point_in_time"), "statement_id": s["statement_id"]}
            for s in fields.get("price", [])
        ]
        if prices:
            phone["price_raw"] = prices

        phone["referenced_fields"] = sorted(set(phone["referenced_fields"]))
        phones.append(phone)

    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "phones.jsonl").open("w", encoding="utf-8") as file:
        for phone in phones:
            file.write(json.dumps(phone, ensure_ascii=False) + "\n")

    coverage = Counter()
    for phone in phones:
        for key in phone:
            coverage[key] += 1
    summary = {
        "phones": len(phones),
        "dropped": dict(report),
        "unknown_units": {f"{k[0]}:{k[1]}": v for k, v in unknown_units.items()},
        "field_coverage": dict(sorted(coverage.items(), key=lambda x: -x[1])),
        "rules": __doc__.strip().splitlines()[2:13],
    }
    (OUT / "preprocessing_report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("phones", "dropped", "unknown_units")}, indent=2))
    print("coverage:", {k: v for k, v in summary["field_coverage"].items()
                        if k in ("manufacturer", "operating_system", "cpu", "release_year",
                                 "follows", "followed_by", "mass", "thickness",
                                 "battery_capacity", "storage_capacity", "series")})


if __name__ == "__main__":
    main()
