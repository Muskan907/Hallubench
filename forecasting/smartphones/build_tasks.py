"""
Build smartphone spec-forecasting tasks.

A task asks: given the ordered history of earlier phones in a product line
(predecessor chain), predict a numeric spec of the next phone.

- Predecessor links come from both Wikidata "follows" and "followed by".
- Targets: single-valued numeric fields of the target phone.
- History: up to 8 predecessors that have the field, oldest first.
- Variants: "named" (real names) and "anonymized" (Model 1..N,
  Manufacturer A) to separate forecasting from memorisation.
- Baselines (computed here, from history only): naive_last, linear_trend
  (OLS on predecessor index), mean_history.

Input:  data/processed/smartphones/phones.jsonl
Output: data/final/smartphones_forecast/tasks.jsonl, tasks_summary.json
"""

import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INPUT = ROOT / "data" / "processed" / "smartphones" / "phones.jsonl"
OUT_DIR = ROOT / "data" / "final" / "smartphones_forecast"

FIELDS = {
    "mass": ("weight", "g"),
    "thickness": ("thickness", "mm"),
    "height": ("height", "mm"),
    "width": ("width", "mm"),
    "battery_capacity": ("battery capacity", "mAh"),
    "storage_capacity": ("storage capacity", "GB"),
}
CONTEXT_FIELDS = list(FIELDS)

# Physically plausible ranges for a handheld phone. Values outside are
# treated as Wikidata entry errors (e.g. 1446 mm height = 144.6 mm typed
# without the decimal) and excluded from targets, history and context.
PLAUSIBLE = {
    "mass": (50, 700),
    "thickness": (4, 35),
    "height": (80, 260),
    "width": (40, 200),
    "battery_capacity": (500, 12000),
    "storage_capacity": (0.001, 2048),
}


def plausible_values(phone, field):
    low, high = PLAUSIBLE[field]
    return [v for v in (phone.get(field) or []) if low <= float(v) <= high]
MAX_HISTORY = 8
MIN_HISTORY = 2


def load_phones(path=INPUT):
    phones = {}
    with Path(path).open("r", encoding="utf-8") as file:
        for line in file:
            if line.strip():
                phone = json.loads(line)
                phones[phone["name"]] = phone
    return phones


def build_predecessors(phones):
    """pred[x] = immediate predecessor name, from follows and followed_by."""
    pred = {}
    for phone in phones.values():
        for before in phone.get("follows", []):
            if before in phones and before != phone["name"]:
                pred.setdefault(phone["name"], before)
    for phone in phones.values():
        for after in phone.get("followed_by", []):
            if after in phones and after != phone["name"]:
                pred.setdefault(after, phone["name"])
    return pred


def predecessor_chain(name, pred, limit=50):
    """Predecessors of `name`, nearest first, cycle-safe."""
    chain, seen, current = [], {name}, name
    while current in pred and len(chain) < limit:
        current = pred[current]
        if current in seen:
            break
        seen.add(current)
        chain.append(current)
    return chain


def single(phone, field):
    values = phone.get(field)
    if isinstance(values, list) and len(values) == 1:
        clean = plausible_values(phone, field)
        return float(clean[0]) if clean else None
    return None


def baselines(history_values):
    n = len(history_values)
    naive = history_values[-1]
    mean = sum(history_values) / n
    xs = list(range(n))
    x_mean = sum(xs) / n
    sxx = sum((x - x_mean) ** 2 for x in xs)
    if n >= 2 and sxx > 0:
        slope = sum((x - x_mean) * (y - mean) for x, y in zip(xs, history_values)) / sxx
        trend = mean + slope * (n - x_mean)
    else:
        trend = naive
    return {
        "naive_last": round(naive, 4),
        "linear_trend": round(trend, 4),
        "mean_history": round(mean, 4),
    }


def describe_phone(phone, label, manufacturer_label, include_year=True):
    specs = {}
    for field in CONTEXT_FIELDS:
        values = plausible_values(phone, field)
        if values:
            name, unit = FIELDS[field]
            specs[name] = f"{'/'.join(str(v) for v in values)} {unit}"
    entry = {"label": label, "manufacturer": manufacturer_label, "specs": specs}
    if include_year and phone.get("timeline_year"):
        entry["year"] = phone["timeline_year"]
    return entry


def task_id(target_id, field):
    digest = hashlib.sha256(f"{target_id}|{field}".encode("utf-8")).hexdigest()[:12]
    return f"SPF-{digest}"


def make_variant(target, field, history, variant):
    manufacturers = target.get("manufacturer") or ["unknown"]
    if variant == "named":
        maker = manufacturers[0]
        rows = [describe_phone(p, p["name"], (p.get("manufacturer") or [maker])[0]) for p in history]
        target_label = target["name"]
    else:
        maker = "Manufacturer A"
        rows = [describe_phone(p, f"Model {i + 1}", maker) for i, p in enumerate(history)]
        target_label = f"Model {len(history) + 1}"
    return {
        "target_label": target_label,
        "manufacturer": maker,
        "target_year": target.get("timeline_year"),
        "history": rows,
    }


def count_implausible(phones):
    counts = Counter()
    for phone in phones.values():
        for field in FIELDS:
            values = phone.get(field) or []
            counts[field] += len(values) - len(plausible_values(phone, field))
    return {k: v for k, v in counts.items() if v}


def build_tasks(phones):
    pred = build_predecessors(phones)
    tasks = []
    for target in sorted(phones.values(), key=lambda p: p["phone_id"]):
        for field in FIELDS:
            actual = single(target, field)
            if actual is None:
                continue
            chain = predecessor_chain(target["name"], pred)
            with_field = [phones[n] for n in chain if plausible_values(phones[n], field)][:MAX_HISTORY]
            if len(with_field) < MIN_HISTORY:
                continue
            history = list(reversed(with_field))  # oldest first
            # Multi-valued history entries use their median for baselines.
            hist_values = []
            for p in history:
                vals = sorted(float(v) for v in plausible_values(p, field))
                hist_values.append(vals[len(vals) // 2])
            name, unit = FIELDS[field]
            tasks.append({
                "task_id": task_id(target["phone_id"], field),
                "domain": "smartphones_forecast",
                "field": field,
                "field_name": name,
                "unit": unit,
                "target_phone_id": target["phone_id"],
                "target_name": target["name"],
                "target_source_url": target.get("source_url"),
                "actual": actual,
                "history_values": hist_values,
                "history_length": len(history),
                "history_phone_ids": [p["phone_id"] for p in history],
                "baselines": baselines(hist_values),
                "variants": {
                    "named": make_variant(target, field, history, "named"),
                    "anonymized": make_variant(target, field, history, "anonymized"),
                },
            })
    return tasks


def main():
    phones = load_phones()
    tasks = build_tasks(phones)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with (OUT_DIR / "tasks.jsonl").open("w", encoding="utf-8") as file:
        for task in tasks:
            file.write(json.dumps(task, ensure_ascii=False) + "\n")
    summary = {
        "tasks": len(tasks),
        "variants_per_task": 2,
        "by_field": dict(Counter(t["field"] for t in tasks)),
        "history_length": dict(sorted(Counter(t["history_length"] for t in tasks).items())),
        "target_year_known": sum(1 for t in tasks if t["variants"]["named"]["target_year"]),
        "source": "Wikidata (CC0) via data/processed/smartphones/phones.jsonl",
        "min_history": MIN_HISTORY,
        "max_history": MAX_HISTORY,
        "plausible_ranges": PLAUSIBLE,
        "implausible_values_excluded": count_implausible(phones),
    }
    (OUT_DIR / "tasks_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
