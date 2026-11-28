#!/bin/bash
# Fact-check agent (Chain-of-Verification) before/after experiment.
# Run after ~13:30 IST when Google quotas reset; resumable if interrupted.
cd "$(dirname "$0")/.."
python -u agent/run_agent.py --provider groq_gptoss120b --per-domain 25 --run-name cove
python -u agent/run_agent.py --provider gemini --per-domain 25 --run-name cove
python -u agent/score_agent.py --run-name cove
