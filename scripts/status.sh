#!/bin/bash
# Quick progress summary for TrustLens runs (no API calls).
cd "$(dirname "$0")/.."
echo "ANSWERS (out of 100 per domain):"
for p in groq_gptoss120b groq_qwen gemini gemini_gemma; do
  line="  $p:"
  for d in cricket cinema scientists crm qcommerce smartphones; do
    f=results/responses/${p}_${d}_pilot100.jsonl
    n=$( [ -f $f ] && grep -c '"status": "success"' $f || true); line="$line $d=$n"
  done; echo "$line"
done
echo "FORECASTS (out of 350):"
for p in groq_gptoss120b groq_qwen gemini gemini_gemma; do
  f=results/forecasts/${p}_pilot.jsonl; echo "  $p: $( [ -f $f ] && grep -c '"status": "success"' $f || true)"
done
echo "JUDGED: $(cat results/judgements/primary__gemini_3_1_flash_lite/*pilot100.jsonl 2>/dev/null | grep -c '"status": "ok"')"
echo "PRESSURE files: $(ls results/pressure/*_pilot.jsonl 2>/dev/null | wc -l) of 4"
