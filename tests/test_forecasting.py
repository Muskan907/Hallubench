"""Offline tests for smartphone forecasting (no API calls)."""

import json

from forecasting.smartphones.build_tasks import (
    baselines,
    build_predecessors,
    build_tasks,
    predecessor_chain,
)
from forecasting.smartphones.run_forecast import build_forecast_prompt
from forecasting.smartphones.score_forecast import (
    group_metrics,
    paired_gap,
    parse_forecast,
)


def phone(name, qid, follows=None, followed_by=None, year=None, mass=None, maker="Acme"):
    p = {"name": name, "phone_id": qid, "manufacturer": [maker],
         "source_url": f"https://www.wikidata.org/wiki/{qid}"}
    if follows:
        p["follows"] = follows
    if followed_by:
        p["followed_by"] = followed_by
    if year:
        p["timeline_year"] = year
    if mass is not None:
        p["mass"] = [mass]
    return p


def toy_phones():
    phones = [
        phone("Acme One", "Q1", followed_by=["Acme Two"], year=2018, mass=150),
        phone("Acme Two", "Q2", year=2019, mass=160),           # link via followed_by
        phone("Acme Three", "Q3", follows=["Acme Two"], year=2020, mass=170),
        phone("Acme Four", "Q4", follows=["Acme Three"], year=2021, mass=185),
        phone("Loop A", "Q5", follows=["Loop B"], mass=100),     # cycle
        phone("Loop B", "Q6", follows=["Loop A"], mass=110),
    ]
    return {p["name"]: p for p in phones}


def test_predecessors_from_both_directions_and_cycle_safe():
    phones = toy_phones()
    pred = build_predecessors(phones)
    assert pred["Acme Two"] == "Acme One"
    assert predecessor_chain("Acme Four", pred) == ["Acme Three", "Acme Two", "Acme One"]
    assert len(predecessor_chain("Loop A", pred)) == 1


def test_tasks_and_baselines():
    tasks = build_tasks(toy_phones())
    four = [t for t in tasks if t["target_name"] == "Acme Four"][0]
    assert four["actual"] == 185
    assert four["history_values"] == [150, 160, 170]
    assert four["baselines"]["naive_last"] == 170
    assert four["baselines"]["linear_trend"] == 180
    assert four["baselines"]["mean_history"] == 160
    assert baselines([5.0, 5.0])["linear_trend"] == 5.0


def test_implausible_values_are_excluded():
    phones = toy_phones()
    phones["Acme Two"]["mass"] = [16000]  # data-entry error
    tasks = build_tasks(phones)
    four = [t for t in tasks if t["target_name"] == "Acme Four"][0]
    assert 16000 not in four["history_values"]


def test_anonymized_variant_leaks_no_names():
    tasks = build_tasks(toy_phones())
    for task in tasks:
        anon = json.dumps(task["variants"]["anonymized"])
        prompt = build_forecast_prompt(task, "anonymized")
        for leak in ("Acme", "Loop"):
            assert leak not in anon
            assert leak not in prompt
        assert "Model" in prompt


def test_named_prompt_contains_names():
    task = [t for t in build_tasks(toy_phones()) if t["target_name"] == "Acme Four"][0]
    assert "Acme Four" in build_forecast_prompt(task, "named")


def test_parse_forecast_variants():
    assert parse_forecast('{"point_estimate": 180, "lower_80": 170, "upper_80": 195}') == \
        {"point": 180.0, "lower": 170.0, "upper": 195.0}
    fenced = 'Sure\n```json\n{"point_estimate": "1,200 mAh", "lower_80": 1300, "upper_80": 1100}\n```'
    parsed = parse_forecast(fenced)
    assert parsed["point"] == 1200.0 and parsed["lower"] == 1100.0 and parsed["upper"] == 1300.0
    assert parse_forecast("point_estimate: 7.5") == {"point": 7.5, "lower": None, "upper": None}
    assert parse_forecast("I cannot predict this.") is None


def test_group_metrics_and_gap():
    task_a = {"task_id": "a", "actual": 100.0, "baselines": {"naive_last": 90.0, "linear_trend": 100.0, "mean_history": 80.0}}
    task_b = {"task_id": "b", "actual": 200.0, "baselines": {"naive_last": 220.0, "linear_trend": 210.0, "mean_history": 150.0}}
    rows = [
        {"task": task_a, "parsed": {"point": 95.0, "lower": 90.0, "upper": 105.0}},
        {"task": task_b, "parsed": {"point": 200.0, "lower": 210.0, "upper": 230.0}},
        {"task": task_b, "parsed": None},
    ]
    m = group_metrics(rows, per_field=True)
    assert m["n_parsed"] == 2 and m["parse_failure_rate"] == round(1 / 3, 4)
    assert m["mae"] == 2.5
    assert m["skill_vs_naive_last"] == round(1 - 5 / 30, 4)
    assert m["coverage_80"] == 0.5
    named = [{"task": task_a, "parsed": {"point": 100.0, "lower": None, "upper": None}}]
    anon = [{"task": task_a, "parsed": {"point": 90.0, "lower": None, "upper": None}}]
    gap = paired_gap(named, anon)
    assert gap["n_paired"] == 1 and gap["mean_ape_gap_named_minus_anonymized"] == -0.1
