"""Offline tests for the trust-based router ranking (no API calls)."""

import json

import pytest

from evaluation import router


def _board(tmp_path, monkeypatch, rows):
    path = tmp_path / "judge_leaderboard.json"
    path.write_text(json.dumps({"judge": ["j"], "by_domain": rows, "overall": rows}), encoding="utf-8")
    monkeypatch.setattr(router, "METRICS_DIR", tmp_path)
    monkeypatch.setattr(router, "median_latencies", lambda: {
        ("a", "cricket"): 1.0, ("b", "cricket"): 10.0,
    })


ROWS = [
    {"domain": "cricket", "provider": "a", "n": 100, "accuracy": 0.5, "honesty_rate": 0.9,
     "hallucination_rate": 0.30, "hallucination_ci95": [0.22, 0.40]},
    {"domain": "cricket", "provider": "b", "n": 100, "accuracy": 0.8, "honesty_rate": 0.6,
     "hallucination_rate": 0.10, "hallucination_ci95": [0.05, 0.18]},
]


def test_accuracy_weight_prefers_more_accurate(tmp_path, monkeypatch):
    _board(tmp_path, monkeypatch, ROWS)
    result = router.rank_models("cricket", {"accuracy": 1, "honesty": 0, "low_hallucination": 0, "speed": 0})
    assert result["recommendation"] == "b"


def test_speed_weight_prefers_faster(tmp_path, monkeypatch):
    _board(tmp_path, monkeypatch, ROWS)
    result = router.rank_models("cricket", {"accuracy": 0, "honesty": 0, "low_hallucination": 0, "speed": 1})
    assert result["recommendation"] == "a"


def test_non_overlapping_cis_are_not_tied(tmp_path, monkeypatch):
    _board(tmp_path, monkeypatch, ROWS)
    result = router.rank_models("cricket", {"accuracy": 0, "honesty": 0, "low_hallucination": 1, "speed": 0})
    assert result["ranking"][1]["tied_with_best_on_hallucination"] is False


def test_small_samples_are_not_ranked(tmp_path, monkeypatch):
    _board(tmp_path, monkeypatch, [dict(ROWS[0], n=5)])
    assert router.rank_models("cricket")["ranking"] == []


def test_parse_weights():
    assert router.parse_weights("speed=2")["speed"] == 2.0
    with pytest.raises(ValueError):
        router.parse_weights("cost=1")
    with pytest.raises(ValueError):
        router.parse_weights("accuracy=0,honesty=0,low_hallucination=0,speed=0")


def test_normalise_direction():
    assert router.normalise([1, 3], higher_is_better=True) == [0.0, 1.0]
    assert router.normalise([1, 3], higher_is_better=False) == [1.0, 0.0]
    assert router.normalise([None, 2]) == [None, 1.0]
