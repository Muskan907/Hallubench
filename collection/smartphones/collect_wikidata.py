"""
Collect smartphone-model facts from Wikidata (CC0).

Scope: every item that is an instance of "smartphone model" (Q19723451).

One SPARQL query is issued per property and the results are stored as
statement-level records, so every fact keeps its Wikidata statement ID,
rank, reference status, unit and (for dates) precision. Nothing is
inferred or filled in here; cleaning happens in preprocessing.

Output: data/raw/smartphones/
    items.jsonl            one row per phone model (label, description, ids)
    statements.jsonl       one row per (item, property, value) statement
    collection_manifest.json
"""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "data" / "raw" / "smartphones"

URL = "https://query.wikidata.org/sparql"
HEADERS = {
    "Accept": "application/sparql-results+json",
    "User-Agent": "TrustLens/1.0 (academic hallucination benchmark)",
}

SCOPE = "?item wdt:P31 wd:Q19723451 ."  # smartphone model

ENTITY_PROPERTIES = {
    "P176": "manufacturer",
    "P1716": "brand",
    "P306": "operating_system",
    "P880": "cpu",
    "P2560": "gpu",
    "P179": "series",
    "P155": "follows",
    "P156": "followed_by",
    "P5307": "display_technology",
    "P2935": "connector",
    "P17": "country",
}

TIME_PROPERTIES = {
    "P577": "publication_date",
    "P571": "inception",
    "P5204": "commercialization_date",
    "P6949": "announcement_date",
    "P2669": "discontinued_date",
}

QUANTITY_PROPERTIES = {
    "P2067": "mass",
    "P2049": "width",
    "P2048": "height",
    "P2610": "thickness",
    "P4140": "battery_capacity",
    "P2928": "storage_capacity",
    "P13525": "ram_capacity",
    "P2284": "price",
}


def run_query(query, label):
    for attempt in range(4):
        try:
            response = requests.get(URL, params={"query": query}, headers=HEADERS, timeout=300)
            if response.status_code == 429:
                wait = int(response.headers.get("Retry-After", "30"))
                print(f"  {label}: rate limited, waiting {wait}s")
                time.sleep(wait)
                continue
            response.raise_for_status()
            return response.json()["results"]["bindings"]
        except requests.RequestException as error:
            print(f"  {label}: attempt {attempt + 1}/4 failed: {error}")
            time.sleep(15 * (attempt + 1))
    raise RuntimeError(f"query failed: {label}")


def value(binding, key):
    entry = binding.get(key)
    return entry["value"] if entry else None


def qid(uri):
    return uri.rsplit("/", 1)[-1] if uri else None


def items_query():
    return f"""
SELECT ?item ?label ?description ?gsmarena WHERE {{
  {SCOPE}
  OPTIONAL {{ ?item rdfs:label ?label . FILTER(LANG(?label) = "en") }}
  OPTIONAL {{ ?item schema:description ?description . FILTER(LANG(?description) = "en") }}
  OPTIONAL {{ ?item wdt:P4723 ?gsmarena . }}
}}"""


def entity_query(pid):
    return f"""
SELECT ?item ?st ?v ?vLabel ?rank ?hasRef WHERE {{
  {SCOPE}
  ?item p:{pid} ?st .
  ?st ps:{pid} ?v ; wikibase:rank ?rank .
  FILTER(?rank != wikibase:DeprecatedRank)
  BIND(EXISTS {{ ?st prov:wasDerivedFrom ?ref }} AS ?hasRef)
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
}}"""


def time_query(pid):
    return f"""
SELECT ?item ?st ?t ?precision ?rank ?hasRef ?place WHERE {{
  {SCOPE}
  ?item p:{pid} ?st .
  ?st psv:{pid} ?tv ; wikibase:rank ?rank .
  ?tv wikibase:timeValue ?t ; wikibase:timePrecision ?precision .
  FILTER(?rank != wikibase:DeprecatedRank)
  OPTIONAL {{ ?st pq:P291 ?placeItem . ?placeItem rdfs:label ?place . FILTER(LANG(?place) = "en") }}
  BIND(EXISTS {{ ?st prov:wasDerivedFrom ?ref }} AS ?hasRef)
}}"""


def quantity_query(pid):
    return f"""
SELECT ?item ?st ?amount ?unit ?unitLabel ?normAmount ?normUnit ?pointInTime ?rank ?hasRef WHERE {{
  {SCOPE}
  ?item p:{pid} ?st .
  ?st psv:{pid} ?qv ; wikibase:rank ?rank .
  ?qv wikibase:quantityAmount ?amount ; wikibase:quantityUnit ?unit .
  FILTER(?rank != wikibase:DeprecatedRank)
  OPTIONAL {{ ?st psn:{pid} ?nv . ?nv wikibase:quantityAmount ?normAmount ; wikibase:quantityUnit ?normUnit . }}
  OPTIONAL {{ ?st pq:P585 ?pointInTime . }}
  BIND(EXISTS {{ ?st prov:wasDerivedFrom ?ref }} AS ?hasRef)
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
}}"""


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat()

    print("Collecting smartphone items...")
    items = {}
    for b in run_query(items_query(), "items"):
        item = qid(value(b, "item"))
        record = items.setdefault(item, {
            "qid": item,
            "label": value(b, "label"),
            "description": value(b, "description"),
            "gsmarena_ids": [],
            "source_url": f"https://www.wikidata.org/wiki/{item}",
        })
        gsm = value(b, "gsmarena")
        if gsm and gsm not in record["gsmarena_ids"]:
            record["gsmarena_ids"].append(gsm)

    statements = []
    counts = {}

    for pid, name in ENTITY_PROPERTIES.items():
        rows = run_query(entity_query(pid), name)
        for b in rows:
            statements.append({
                "qid": qid(value(b, "item")), "property": pid, "field": name, "kind": "entity",
                "statement_id": value(b, "st").rsplit("/", 1)[-1],
                "value_qid": qid(value(b, "v")), "value_label": value(b, "vLabel"),
                "rank": qid(value(b, "rank")), "has_reference": value(b, "hasRef") == "true",
            })
        counts[name] = len(rows)
        print(f"  {name:<22} {len(rows):>5} statements")
        time.sleep(2)

    for pid, name in TIME_PROPERTIES.items():
        rows = run_query(time_query(pid), name)
        for b in rows:
            statements.append({
                "qid": qid(value(b, "item")), "property": pid, "field": name, "kind": "time",
                "statement_id": value(b, "st").rsplit("/", 1)[-1],
                "time": value(b, "t"), "precision": int(value(b, "precision")),
                "place": value(b, "place"),
                "rank": qid(value(b, "rank")), "has_reference": value(b, "hasRef") == "true",
            })
        counts[name] = len(rows)
        print(f"  {name:<22} {len(rows):>5} statements")
        time.sleep(2)

    for pid, name in QUANTITY_PROPERTIES.items():
        rows = run_query(quantity_query(pid), name)
        for b in rows:
            norm = value(b, "normAmount")
            statements.append({
                "qid": qid(value(b, "item")), "property": pid, "field": name, "kind": "quantity",
                "statement_id": value(b, "st").rsplit("/", 1)[-1],
                "amount": float(value(b, "amount")),
                "unit_qid": qid(value(b, "unit")), "unit_label": value(b, "unitLabel"),
                "normalized_amount": float(norm) if norm is not None else None,
                "normalized_unit_qid": qid(value(b, "normUnit")),
                "point_in_time": value(b, "pointInTime"),
                "rank": qid(value(b, "rank")), "has_reference": value(b, "hasRef") == "true",
            })
        counts[name] = len(rows)
        print(f"  {name:<22} {len(rows):>5} statements")
        time.sleep(2)

    with (OUT_DIR / "items.jsonl").open("w", encoding="utf-8") as file:
        for record in items.values():
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
    with (OUT_DIR / "statements.jsonl").open("w", encoding="utf-8") as file:
        for record in statements:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")

    manifest = {
        "source": "Wikidata Query Service",
        "license": "CC0 1.0",
        "scope": "instances of smartphone model (Q19723451)",
        "collected_at": started,
        "items": len(items),
        "statements": len(statements),
        "statement_counts": counts,
    }
    (OUT_DIR / "collection_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\nItems: {len(items)}  Statements: {len(statements)}  -> {OUT_DIR}")


if __name__ == "__main__":
    main()
