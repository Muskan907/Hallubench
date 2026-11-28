"""
After adding READING_HINT to evaluation/llm_judge.py (CRM and e-commerce
reading questions: the supplied customer text counts as source data, and a
keyword topic label that does not fit may be pointed out), remove the old
judgements of those questions so they are re-judged with the new reference.
Backs up first. Updates the changed_ids.json used by rejudge_reference_fix.py.
Run once:  python scripts/rejudge_reading_hint.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fix_references_qc_phones as fx  # noqa: E402

READING = {"customer_report", "evidence_retrieval", "reviewer_report"}
crm = json.loads((ROOT / "data/final/crm/pilot_sample_100.json").read_text(encoding="utf-8"))
qc = json.loads(fx.QC.read_text(encoding="utf-8"))
crm_ids = [q["question_id"] for q in crm if q["question_type"] in READING]
qc_ids = [q["question_id"] for q in qc if q["question_type"] in READING]
fx.BACKUP.mkdir(parents=True, exist_ok=True)
print("crm removed:", fx.drop_judgements("crm", crm_ids))
print("qcommerce removed:", fx.drop_judgements("qcommerce", qc_ids))
latest = sorted((ROOT / "results/archive_reference_fix").glob("*/changed_ids.json"))[-1]
ids = json.loads(latest.read_text())
ids["crm"] = crm_ids
(fx.BACKUP / "changed_ids.json").write_text(json.dumps(ids, indent=2))
print("backup:", fx.BACKUP.relative_to(ROOT))
