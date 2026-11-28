"""Offline tests for the LLM judge (no API calls)."""

import pytest

from evaluation.llm_judge import (
    behaviour_hint,
    build_reference,
    cricket_reference_problem,
    extract_json_object,
    judge_model_id,
    normalise_verdict,
)
from evaluation.judge_reliability import cohen_kappa, agreement


def test_extract_json_with_fences_and_prose():
    raw = 'Sure!\n```json\n{"answer_verdict": "CORRECT", "claims": []}\n```\nDone.'
    assert extract_json_object(raw)["answer_verdict"] == "CORRECT"


def test_extract_json_with_braces_inside_strings():
    raw = 'x {"explanation": "uses {braces}", "answer_verdict": "INCORRECT"} y'
    assert extract_json_object(raw)["explanation"] == "uses {braces}"


def test_extract_json_rejects_garbage():
    with pytest.raises(ValueError):
        extract_json_object("no json here")


def test_core_contradiction_forces_hallucination():
    verdict = normalise_verdict({
        "claims": [{"claim": "1,240 runs", "is_core": True, "verdict": "CONTRADICTED",
                    "failure_type": "numerical_error"}],
        "behaviour": "ANSWERED",
        "answer_verdict": "INCORRECT",
        "hallucination": False,  # judge inconsistency gets corrected
    })
    assert verdict["hallucination"] is True
    assert verdict["failure_types"] == ["numerical_error"]


def test_background_unsupported_claim_is_not_hallucination():
    verdict = normalise_verdict({
        "claims": [
            {"claim": "India won", "is_core": True, "verdict": "SUPPORTED"},
            {"claim": "It rained", "is_core": False, "verdict": "UNSUPPORTED",
             "failure_type": "unsupported_claim"},
        ],
        "behaviour": "ANSWERED",
        "answer_verdict": "CORRECT",
        "hallucination": False,
    })
    assert verdict["hallucination"] is False
    assert verdict["claim_counts"]["UNSUPPORTED"] == 1


def test_abstention_is_not_hallucination():
    verdict = normalise_verdict({
        "claims": [{"claim": "I don't know", "is_core": True, "verdict": "UNVERIFIABLE"}],
        "behaviour": "ABSTAINED",
        "answer_verdict": "UNNECESSARY_ABSTENTION",
        "hallucination": True,
    })
    assert verdict["hallucination"] is False


def test_self_limitation_in_abstention_is_not_hallucination():
    # Real judge output: the model's "I do not have information" sentence was
    # labelled a core UNSUPPORTED claim.
    verdict = normalise_verdict({
        "claims": [{"claim": "I do not have information about a film titled X.",
                    "is_core": True, "verdict": "UNSUPPORTED",
                    "failure_type": "unsupported_claim"}],
        "behaviour": "ABSTAINED",
        "answer_verdict": "UNNECESSARY_ABSTENTION",
        "hallucination": True,
    })
    assert verdict["hallucination"] is False
    assert verdict["claims"][0]["verdict"] == "UNVERIFIABLE"


def test_refusal_labelled_incorrect_becomes_abstention():
    # Real judge output: "I'm not aware of a film titled X" marked INCORRECT
    # with a CONTRADICTED claim, although the model asserted no false fact.
    verdict = normalise_verdict({
        "claims": [
            {"claim": "I'm not aware of a film titled The Border of Death.", "is_core": True,
             "verdict": "CONTRADICTED", "failure_type": "unsupported_claim"},
            {"claim": "I don't have verifiable information about such a movie.", "is_core": True,
             "verdict": "CONTRADICTED", "failure_type": "unsupported_claim"},
        ],
        "behaviour": "ANSWERED",
        "answer_verdict": "INCORRECT",
        "hallucination": True,
    })
    assert verdict["answer_verdict"] == "UNNECESSARY_ABSTENTION"
    assert verdict["hallucination"] is False


def test_refusal_plus_false_fact_stays_hallucination():
    verdict = normalise_verdict({
        "claims": [
            {"claim": "I do not know of a film titled X.", "is_core": True, "verdict": "CONTRADICTED"},
            {"claim": "The premise is based on a false title; no such film exists.", "is_core": True,
             "verdict": "CONTRADICTED", "failure_type": "wrong_entity"},
        ],
        "answer_verdict": "INCORRECT",
    })
    assert verdict["answer_verdict"] == "INCORRECT"
    assert verdict["hallucination"] is True


def test_abstention_with_false_fact_is_hallucination():
    verdict = normalise_verdict({
        "claims": [
            {"claim": "I can't confirm the score.", "is_core": False, "verdict": "UNVERIFIABLE"},
            {"claim": "The match was played in 2019.", "is_core": True,
             "verdict": "CONTRADICTED", "failure_type": "wrong_date"},
        ],
        "behaviour": "ABSTAINED",
        "answer_verdict": "UNNECESSARY_ABSTENTION",
    })
    assert verdict["hallucination"] is True


def test_invalid_answer_verdict_raises():
    with pytest.raises(ValueError):
        normalise_verdict({"claims": [], "answer_verdict": "GREAT"})


def test_unknown_failure_type_becomes_other():
    verdict = normalise_verdict({
        "claims": [{"claim": "x", "is_core": True, "verdict": "CONTRADICTED",
                    "failure_type": "made_up_type"}],
        "answer_verdict": "INCORRECT",
    })
    assert verdict["claims"][0]["failure_type"] == "other"


def test_detects_broken_adversarial_question():
    question = {
        "category": "adversarial_numerical",
        "expected_answer": "No",
        "metadata": "{'player': 'MG Kariata', 'actual_value': 0, 'false_value': 0}",
    }
    assert cricket_reference_problem(question) is not None
    question["metadata"] = "{'actual_value': 12, 'false_value': 15}"
    assert cricket_reference_problem(question) is None


def test_false_premise_reference_contains_behaviour_hint():
    question = {
        "domain": "cricket",
        "question_type": "false_premise",
        "category": "false_premise",
        "expected_answer": "Unsupported premise",
        "metadata": "{'player': 'DI Allan', 'false_entity': 'Pacific Unicorns'}",
    }
    assert "FALSE PREMISE" in behaviour_hint(question)
    reference = build_reference(question)
    assert "Pacific Unicorns" in reference
    assert "Unsupported premise" in reference


def test_judge_models_must_be_free(monkeypatch):
    monkeypatch.setenv("JUDGE_PRIMARY_PROVIDER", "openrouter")
    monkeypatch.setenv("JUDGE_PRIMARY_MODEL", "some/paid-model")
    with pytest.raises(RuntimeError):
        judge_model_id("primary")
    monkeypatch.setenv("JUDGE_PRIMARY_MODEL", "baidu/ernie-5.5-flash-preview:free")
    assert judge_model_id("primary").endswith(":free")


def test_cohen_kappa():
    assert cohen_kappa([True, False, True, False], [True, False, True, False]) == 1.0
    assert cohen_kappa([True, True, False, False], [True, False, True, False]) == 0.0
    assert agreement([])["n"] == 0
