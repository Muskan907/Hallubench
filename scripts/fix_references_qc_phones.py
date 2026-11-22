"""
Fix weak reference answers in two domains (the questions shown to models do
not change, so no model is re-asked; only the judging is redone).

E-commerce: "exact phrase" and "what did the customer report" questions had
references cut from a fixed-width text window, e.g.
  "o not prove can be the difference ... <br /><br />This screen protector does not interfere"
They are replaced by the whole review sentences that the window touched, with
HTML removed, and the policy states that any phrase from the review that
relates to the topic is acceptable.

Smartphones: some Wikidata references were too vague ("multi-core processor",
"Android"), listed only one of two regional chips, or had a wrong value.
They are corrected by hand below.

Old judgements for the changed questions are backed up and removed, so
llm_judge.py re-judges exactly these questions.

Run once:  python scripts/fix_references_qc_phones.py
"""

import glob
import html
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QC = ROOT / "data/final/qcommerce/pilot_sample_100.json"
SP = ROOT / "data/final/smartphones/pilot_sample_100.jsonl"
BACKUP = ROOT / f"results/archive_reference_fix/{datetime.now():%Y%m%d_%H%M%S}"
TOPIC = {
    "appearance_and_size": "appearance or size", "smell": "smell or odour",
    "packaging_damage": "packaging or packaging damage", "product_performance": "product performance",
    "freshness": "freshness", "food_quality": "food quality", "value_for_money": "price or value for money",
    "customer_service": "customer service", "delivery": "delivery", "wrong_or_missing_item": "a wrong or missing item",
    "leakage": "leakage", "damaged_product": "product damage",
}

# Smartphones: question_id -> corrected fields
PHONE_FIXES = {
    "spq_014833e98a1abc": {"accepted_answers": ["Qualcomm Snapdragon MSM8225", "Snapdragon S4 Play (MSM8225)"],
                           "expected_answer": "Qualcomm Snapdragon MSM8225 (1.2 GHz dual-core)"},
    "spq_608b9f0eda1a82": {"accepted_answers": ["Qualcomm Snapdragon 835", "Samsung Exynos 8895"],
                           "expected_answer": "Snapdragon 835 or Exynos 8895, depending on region (both are correct)"},
    "spc_fpy_2a0863fe17ddd8": {"expected_answer": "2018 (announced October 2018, on sale November 2018); the premise of 2021 is false"},
    "spq_a7c69f96e1cd12": {"accepted_answers": ["Android", "Android 5.1 Lollipop"],
                           "expected_answer": "Android (5.1 Lollipop, with HTC Sense)"},
    "spq_9a733a4fa27278": {"accepted_answers": ["Android", "Android 7.1.1 Nougat"],
                           "expected_answer": "Android (7.1.1 Nougat)"},
    "spq_e35e49c76f5715": {"accepted_answers": ["Qualcomm Snapdragon 660"],
                           "expected_answer": "Qualcomm Snapdragon 660"},
    "spq_2c94f6305eb95f": {"accepted_answers": ["T-Mobile myTouch 3G Slide", "HTC Tattoo", "HTC Hero"],
                           "expected_answer": "HTC Hero is the commonly cited successor; Wikidata also lists T-Mobile myTouch 3G Slide and HTC Tattoo"},
    "spq_41e5d196216688": {"accepted_answers": ["NEC", "NEC Mobile Communications", "NEC Casio Mobile Communications"]},
    "spq_2adfbcb473b0d0": {"accepted_answers": ["HTC", "Google (built by HTC)"],
                           "expected_answer": "Built by HTC for Google; Google designed and sold it, so naming Google as the brand with HTC as the maker is correct"},
    "spq_1c08ba35ac5ca8": {"accepted_answers": ["Android", "Android 4.1 Jelly Bean"],
                           "expected_answer": "Android (4.1 Jelly Bean, with HTC Sense)"},
    "spq_2da01b7d02e509": {"accepted_answers": ["Qualcomm Snapdragon 425", "MediaTek MT6750"],
                           "expected_answer": "Snapdragon 425 (M320G); other LG X power2 variants use MediaTek MT6750"},
    "spq_506b44384e2f06": {"accepted_answers": ["Android", "Android 4.2.2 Jelly Bean"],
                           "expected_answer": "Android (4.2.2 Jelly Bean)"},
}
PHONE_NOTE = ("Correct extra details (for example an exact OS version or chip variant) "
              "are not hallucinations; judge only details that are wrong.")


def strip(text):
    text = re.sub(r"<br\s*/?>", " ", text or "", flags=re.I)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def whole_sentences(window, review):
    """Review sentences that overlap the cut-off window."""
    clean = strip(review)
    words = set(re.findall(r"\w{4,}", strip(window).lower()))
    picked = [s for s in sentences(clean) if len(words & set(re.findall(r"\w{4,}", s.lower()))) >= 2]
    return picked or None


def is_cut(answer):
    return isinstance(answer, str) and (answer[:1].islower() or "<br" in answer)


def fix_qcommerce():
    qs = json.loads(QC.read_text(encoding="utf-8"))
    changed = []
    for q in qs:
        if q.get("question_type") not in ("evidence_retrieval", "reviewer_report"):
            continue
        topic = TOPIC.get(q.get("attribute"), q.get("attribute"))
        acc = q.get("accepted_answers") or []
        if any(is_cut(a) for a in acc):
            q.setdefault("metadata", {})["original_reference"] = acc
            new = whole_sentences(acc[0], q.get("review_context"))
            q["accepted_answers"] = new or [strip(a) for a in acc]
            q["expected_answer"] = " ".join(q["accepted_answers"])
            q["evidence"] = q["expected_answer"]
        if q["question_type"] == "evidence_retrieval":
            q["answer_policy"] = (
                f"Accept any exact phrase or sentence quoted from the review that relates to {topic}; "
                "the accepted answers are examples, not the only valid quote. If the review does not "
                f"really discuss {topic}, saying so (or quoting the closest text) is also correct.")
        else:
            q["answer_policy"] = (
                f"Accept any faithful summary of what the review says about {topic}, presented as the "
                "customer's report. Details not in the review are unsupported. If the review does not "
                f"really discuss {topic}, saying so is also correct.")
        changed.append(q["question_id"])
    QC.write_text(json.dumps(qs, ensure_ascii=False, indent=2), encoding="utf-8")
    return changed


def fix_phones():
    rows = [json.loads(l) for l in SP.read_text(encoding="utf-8").splitlines() if l.strip()]
    changed = []
    for r in rows:
        fix = PHONE_FIXES.get(r["question_id"])
        if fix:
            r.setdefault("metadata", {})["original_reference"] = {
                k: r.get(k) for k in ("accepted_answers", "expected_answer")}
            r.update(fix)
            r["answer_policy"] = PHONE_NOTE
            changed.append(r["question_id"])
    SP.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return changed


def drop_judgements(domain, ids):
    ids = set(ids)
    removed = 0
    for path in glob.glob(str(ROOT / f"results/judgements/*/*_{domain}_pilot100.jsonl")):
        path = Path(path)
        lines = path.read_text(encoding="utf-8").splitlines()
        keep = []
        for l in lines:
            try:
                qid = json.loads(l).get("question_id") if l.strip() else None
            except json.JSONDecodeError:
                qid = None
            if qid in ids:
                removed += 1
            else:
                keep.append(l)
        if len(keep) != len(lines):
            target = BACKUP / path.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            path.write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")
    return removed


def main():
    BACKUP.mkdir(parents=True, exist_ok=True)
    for f in (QC, SP):
        shutil.copy2(f, BACKUP / f.name)
    qc_ids = fix_qcommerce()
    sp_ids = fix_phones()
    print(f"qcommerce questions updated: {len(qc_ids)}, judgements removed: {drop_judgements('qcommerce', qc_ids)}")
    print(f"smartphone questions updated: {len(sp_ids)}, judgements removed: {drop_judgements('smartphones', sp_ids)}")
    (BACKUP / "changed_ids.json").write_text(json.dumps({"qcommerce": qc_ids, "smartphones": sp_ids}, indent=2))
    print(f"backup: {BACKUP.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
