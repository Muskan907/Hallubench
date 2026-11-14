"""Offline tests for the CoVe fact-check agent (no API calls)."""

import re
from pathlib import Path

from agent import cove
from agent.run_agent import stratified_sample
from agent.score_agent import bootstrap_diff, mcnemar_exact

AGENT_DIR = Path(__file__).resolve().parents[1] / "agent"


def test_draft_prompt_hides_answer_key():
    q = {"question": "What chipset does the Pixel 6 use?", "domain": "smartphones",
         "expected_answer": "Google Tensor", "accepted_answers": ["Google Tensor"],
         "evidence": "Wikidata says Google Tensor"}
    prompt = cove.draft_prompt(q)
    assert "Pixel 6" in prompt
    assert "Google Tensor" not in prompt


def test_verify_prompt_excludes_draft():
    draft = "The Pixel 6 uses the Snapdragon 888 and weighs 207 g."
    prompt = cove.verify_prompt("Which chipset does the Pixel 6 use?")
    assert draft not in prompt and "Snapdragon" not in prompt
    assert "Pixel 6" in prompt


def test_plan_and_revise_prompts_include_draft():
    assert "DRAFT-X" in cove.plan_prompt("Q?", "DRAFT-X")
    revised = cove.revise_prompt("Q?", "DRAFT-X", [("Is A true?", "Yes")])
    assert "DRAFT-X" in revised and "Is A true?" in revised and "Yes" in revised


def test_parse_questions_json_numbered_bulleted():
    assert cove.parse_questions('```json\n["Who made X?", "When was X released?"]\n```') == [
        "Who made X?", "When was X released?"]
    assert cove.parse_questions("1. Who made X?\n2) When was X released?") == [
        "Who made X?", "When was X released?"]
    assert cove.parse_questions("- Who made X?\n* What is X's weight?") == [
        "Who made X?", "What is X's weight?"]
    assert len(cove.parse_questions("\n".join(f"{i}. Question number {i}?" for i in range(1, 9)))) == 4
    assert cove.parse_questions("") == []


def test_mcnemar_exact():
    assert mcnemar_exact(0, 0) == 1.0
    assert mcnemar_exact(5, 5) == 1.0
    assert mcnemar_exact(10, 0) < 0.01
    assert abs(mcnemar_exact(7, 2) - 0.1797) < 1e-3


def test_bootstrap_diff_sign():
    pairs = [(1, 0)] * 8 + [(0, 0)] * 12  # agent fixes 8 of 20
    lo, hi = bootstrap_diff(pairs)
    assert hi < 0


def test_stratified_sample_deterministic_and_proportional():
    items = {f"q{i:03d}": {"hallucination": i % 4 == 0} for i in range(100)}
    a = stratified_sample(items, 20, seed=42)
    assert a == stratified_sample(items, 20, seed=42)
    assert len(a) == 20 and len(set(a)) == 20
    assert sum(items[q]["hallucination"] for q in a) == 5  # 25% preserved


def test_no_answer_key_or_local_db_used_as_evidence():
    forbidden = re.compile(r"ground_truth\.json|ground_truth\.jsonl|cinema\.db|\.sqlite|data/final|"
                           r"wikidata\.org|query\.wikidata|imdb|cricsheet", re.IGNORECASE)
    source = (AGENT_DIR / "cove.py").read_text(encoding="utf-8")
    # Docstring/comment mentions are fine; executable references are not.
    no_docs = re.sub(r'"""[\s\S]*?"""', "", source)
    body = "\n".join(l for l in no_docs.splitlines() if not l.strip().startswith("#"))
    assert not forbidden.search(body)
    for name in ("run_agent.py", "score_agent.py"):
        text = (AGENT_DIR / name).read_text(encoding="utf-8")
        assert not re.search(r"ground_truth\.json|cinema\.db|\.sqlite", text)
