import json
from pathlib import Path

folder = Path("results/responses")

for file in sorted(folder.glob("*.jsonl")):
    rows = []

    with file.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))

    print("\n" + "=" * 55)
    print("FILE:", file.name)
    print("TOTAL:", len(rows))

    for field in ["domain", "provider", "status"]:
        counts = {}
        for row in rows:
            value = row.get(field, "missing")
            counts[value] = counts.get(value, 0) + 1

        print(field.upper() + ":", counts)