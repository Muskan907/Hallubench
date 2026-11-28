"""
Replace the 20 scientists pilot questions that ask about a bare DOI number
(e.g. "What is the title of the publication with DOI 10.2310/7900.1006?").
No model can know what an arbitrary DOI points to, and the papers are too
obscure to rename fairly, so they are swapped for 20 trick questions from the
existing scientists challenge set (false premise, unsupported, ambiguous), in
the same proportions as that set. The scientists sample had no trick questions
before, unlike the other domains.

Old answers and judgements for the DOI questions are backed up and removed, so
the normal runner asks the 20 new questions and judges them.

Run once:  python scripts/replace_scientists_doi.py
"""

import glob
import json
import random
import shutil
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PILOT = ROOT / "data/final/scientists/pilot_sample_100.jsonl"
CHALLENGE = ROOT / "data/final/scientists/challenge_pilot_100.jsonl"
BACKUP = ROOT / f"results/archive_scientists_doi/{datetime.now():%Y%m%d_%H%M%S}"
QUOTA = {"false_premise": 9, "unsupported_evidence": 7, "ambiguous": 4}
SEED = 42


def read(path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def drop_ids(path, ids):
    lines = path.read_text(encoding="utf-8").splitlines()
    keep = []
    for line in lines:
        try:
            if json.loads(line).get("question_id") in ids:
                continue
        except json.JSONDecodeError:
            pass
        keep.append(line)
    if len(keep) != len(lines):
        target = BACKUP / path.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        path.write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")
    return len(lines) - len(keep)


def main():
    pilot = read(PILOT)
    doi = [q for q in pilot if "DOI" in q["question"]]
    if not doi:
        print("Nothing to replace (already done).")
        return
    by_type = defaultdict(list)
    for q in read(CHALLENGE):
        by_type[q["question_type"]].append(q)
    rng = random.Random(SEED)
    new = [q for t, n in QUOTA.items() for q in rng.sample(by_type[t], n)]
    assert len(new) == len(doi) == 20, (len(new), len(doi))

    BACKUP.mkdir(parents=True, exist_ok=True)
    shutil.copy2(PILOT, BACKUP / PILOT.name)
    doi_ids = {q["question_id"] for q in doi}
    out = [q for q in pilot if q["question_id"] not in doi_ids] + new
    PILOT.write_text("\n".join(json.dumps(q, ensure_ascii=False) for q in out) + "\n", encoding="utf-8")
    print(f"Replaced {len(doi)} DOI questions with {len(new)} trick questions:")
    for q in new:
        print(f"  [{q['question_type']}] {q['question']}")

    files = glob.glob(str(ROOT / "results/responses/*_scientists_pilot100.jsonl"))
    files += glob.glob(str(ROOT / "results/judgements/*/*_scientists_pilot100.jsonl"))
    for f in sorted(files):
        n = drop_ids(Path(f), doi_ids)
        print(f"  removed {n:3d} old records from {Path(f).relative_to(ROOT)}")
    print(f"Backups in {BACKUP.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
