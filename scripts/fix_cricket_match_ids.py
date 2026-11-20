"""
Fix cricket pilot questions that named a match only by its Cricsheet ID
(e.g. "Which side won ODI 1444543?"). No model can know what that internal ID
means, so the ID is replaced with the match context from the Cricsheet file:
teams, city and date. Example:
  "Which side won the ODI between Nepal and Papua New Guinea at Kirtipur on 26 March 2022?"

The question IDs and expected answers stay the same. Old answers and
judgements for these questions are backed up and removed, so the normal
runner re-asks all models and re-judges only these questions.

Run once:  python scripts/fix_cricket_match_ids.py
"""

import glob
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PILOT = ROOT / "data/final/cricket/pilot_sample_100.json"
RAW = ROOT / "data/raw/cricket/odis_json"
BACKUP = ROOT / f"results/archive_cricket_match_ids/{datetime.now():%Y%m%d_%H%M%S}"
ID_RE = re.compile(r"ODI (?:match )?(\d{5,})")


def context(match_id):
    info = json.loads((RAW / f"{match_id}.json").read_text(encoding="utf-8"))["info"]
    t1, t2 = info["teams"]
    place = info.get("city") or info.get("venue", "").split(",")[0]
    day = datetime.strptime(info["dates"][0], "%Y-%m-%d")
    return f"the ODI between {t1} and {t2} at {place} on {day.day} {day:%B %Y}"


def rewrite_jsonl(path, drop_ids):
    lines = path.read_text(encoding="utf-8").splitlines()
    keep = [l for l in lines if not l.strip() or json.loads(l).get("question_id") not in drop_ids]
    if len(keep) != len(lines):
        target = BACKUP / path.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        path.write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")
    return len(lines) - len(keep)


def main():
    questions = json.loads(PILOT.read_text(encoding="utf-8"))
    fixed = {}
    for q in questions:
        m = ID_RE.search(q["question"])
        if not m:
            continue
        new = ID_RE.sub(context(m.group(1)), q["question"])
        q.setdefault("metadata", {})["original_question"] = q["question"]
        q["question"] = new
        fixed[q["question_id"]] = new
    if not fixed:
        print("Nothing to fix (already done).")
        return

    BACKUP.mkdir(parents=True, exist_ok=True)
    shutil.copy2(PILOT, BACKUP / PILOT.name)
    PILOT.write_text(json.dumps(questions, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Rewrote {len(fixed)} questions:")
    for qid, text in fixed.items():
        print(f"  {qid}: {text}")

    ids = set(fixed)
    files = glob.glob(str(ROOT / "results/responses/*_cricket_pilot100.jsonl"))
    files += glob.glob(str(ROOT / "results/judgements/*/*_cricket_pilot100.jsonl"))
    for f in sorted(files):
        n = rewrite_jsonl(Path(f), ids)
        print(f"  removed {n:3d} old records from {Path(f).relative_to(ROOT)}")
    print(f"Backups in {BACKUP.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
