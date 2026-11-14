#!/bin/bash
# Single low-memory loop: answers + forecasts (<=4 jobs), judge (3 workers),
# then pressure test when ready. Skips anything already running. Every 20 min.
cd /c/Users/muska/Desktop/Hallubench
S=/c/Users/muska/Desktop/Hallubench
declare -A QF=(
  [cricket]=data/final/cricket/pilot_sample_100.json
  [cinema]=data/final/cinema/pilot_sample_100.json
  [scientists]=data/final/scientists/pilot_sample_100.jsonl
  [crm]=data/final/crm/pilot_sample_100.json
  [qcommerce]=data/final/qcommerce/pilot_sample_100.json
  [smartphones]=data/final/smartphones/pilot_sample_100.jsonl
)
declare -A DELAY=([groq_gptoss120b]=2 [groq_qwen]=2 [gemini]=20 [gemini_gemma]=15)
PROVIDERS="groq_gptoss120b groq_qwen gemini gemini_gemma"
DOMAINS="cricket cinema scientists crm qcommerce smartphones"
is_running() {
  n=$(powershell -NoProfile -Command "(Get-CimInstance Win32_Process -Filter \"name='python.exe'\" | Where-Object { \$_.CommandLine -match '$1' } | Measure-Object).Count" | tr -d '\r')
  [ "${n:-0}" -gt 0 ]
}
done_count() { [ -f "$1" ] && grep -c '"status": "success"' "$1" || echo 0; }

for pass in $(seq 1 72); do
  # 1) Answers and forecasts: one sequential job chain per provider.
  for p in $PROVIDERS; do
    (
      for d in $DOMAINS; do
        f=results/responses/${p}_${d}_pilot100.jsonl
        if [ "$(done_count $f)" -lt 100 ] && ! is_running "provider $p .*run-name ${d}_pilot100"; then
          python -u models/run_models.py --domain $d --provider $p --questions-file ${QF[$d]} --limit 100 --run-name ${d}_pilot100 --request-delay ${DELAY[$p]} >> logs/main_${p}.log 2>&1
        fi
      done
      if [ "$(done_count results/forecasts/${p}_pilot.jsonl)" -lt 350 ] && ! is_running "run_forecast.py --provider $p "; then
        python -u forecasting/smartphones/run_forecast.py --provider $p --variant both --run-name pilot >> logs/main_forecast_$p.log 2>&1
      fi
    ) &
  done
  # 2) Judge: 3 workers, two domains each.
  for group in "cricket cinema" "scientists crm" "qcommerce smartphones"; do
    (
      for d in $group; do
        for p in $PROVIDERS; do
          f=results/responses/${p}_${d}_pilot100.jsonl
          [ -f $f ] || continue
          is_running "llm_judge.py --responses $f" && continue
          python -u evaluation/llm_judge.py --responses $f --judge primary --request-delay 6 >> logs/main_judge.log 2>&1
        done
      done
    ) &
  done
  wait
  # 3) Pressure test for each model whose factual answers are judged.
  for p in $PROVIDERS; do
    if python scripts/pressure_ready.py $p >> logs/pressure_ready.log 2>&1 && ! is_running "run_pressure.py --provider $p "; then
      python -u pressure/run_pressure.py --provider $p --run-name pilot >> logs/pressure_$p.log 2>&1
    fi
  done
  # 3b) Judge reliability checks (cached, so repeated passes cost nothing):
  #     primary judge repeatability + length bias on a stratified sample,
  #     and an independent second judge (ERNIE) on the same sample.
  if ! is_running "llm_judge.py .*--repeat 2"; then
    python -u evaluation/llm_judge.py --responses $(ls results/responses/*_{cricket,cinema,scientists,smartphones}_pilot100.jsonl 2>/dev/null) \
      --judge primary --sample 4 --seed 7 --repeat 2 --length-bias --request-delay 6 >> logs/reliability_primary.log 2>&1
  fi
  if ! is_running "llm_judge.py .*--judge secondary"; then
    python -u evaluation/llm_judge.py --responses $(ls results/responses/*_{cricket,cinema,smartphones}_pilot100.jsonl 2>/dev/null) \
      --judge secondary --sample 4 --seed 7 --request-delay 5 >> logs/reliability_secondary.log 2>&1
  fi
  python evaluation/judge_reliability.py > logs/reliability_report.txt 2>&1
  # 4) Refresh reports.
  python evaluation/judge_leaderboard.py > logs/leaderboard_latest.txt 2>&1
  python forecasting/smartphones/score_forecast.py --glob "results/forecasts/*_pilot.jsonl" > logs/forecast_score.log 2>&1
  [ -n "$(ls results/pressure/*_pilot.jsonl 2>/dev/null)" ] && python -u pressure/score_pressure.py --run-name pilot >> logs/pressure_score.log 2>&1
  echo "pass $pass done $(date +%T)"
  sleep 1200
done
