// Shared constants, formatting helpers and the API client.
import { useCallback, useEffect, useState } from "react";

export const API = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000/api";

export async function api(path, options = {}) {
  const response = await fetch(API + path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) { const det = data && data.detail; throw new Error(typeof det === "string" ? det : Array.isArray(det) ? det.map((e) => e.msg || JSON.stringify(e)).join("; ") : `Request failed (${response.status})`); }
  return data;
}

/** Fetch JSON on mount (and when deps change); returns {data, error, loading, reload}. */
export function useApi(path, deps = []) {
  const [state, setState] = useState({ data: null, error: "", loading: true });
  const load = useCallback(() => {
    if (!path) return;
    setState((s) => ({ ...s, loading: true, error: "" }));
    api(path)
      .then((data) => setState({ data, error: "", loading: false }))
      .catch((e) => setState({ data: null, error: e.message, loading: false }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  useEffect(load, [load]);
  return { ...state, reload: load };
}

export const MODELS = {
  groq_gptoss120b: { label: "gpt-oss-120b", short: "gpt-oss", company: "OpenAI", color: "var(--m-gptoss)", hex: "#7c8cff" },
  groq_qwen: { label: "Qwen 3.8 27B", short: "Qwen", company: "Alibaba", color: "var(--m-qwen)", hex: "#f59e0b" },
  gemini: { label: "Gemini 3.5 Flash-Lite", short: "Gemini", company: "Google", color: "var(--m-gemini)", hex: "#2dd4bf" },
  gemini_gemma: { label: "Gemma 4 26B", short: "Gemma", company: "Google", color: "var(--m-gemma)", hex: "#f472b6" },
  nvidia_mistral: { label: "Mistral Large 4", short: "Mistral", company: "Mistral AI", color: "#fb7185", hex: "#fb7185" },
  nvidia_minimax: { label: "MiniMax M3.1 Flash", short: "MiniMax", company: "MiniMax", color: "#a3e635", hex: "#a3e635" },
  nvidia_step: { label: "Step-5 Preview", short: "Step", company: "StepFun", color: "#38bdf8", hex: "#38bdf8" },
};
export const MODEL_IDS = Object.keys(MODELS);

export const DOMAINS = {
  cricket: { label: "Cricket", blurb: "ODI match & player statistics", hex: "#34d399" },
  cinema: { label: "Cinema", blurb: "IMDb films, cast & crew", hex: "#a78bfa" },
  scientists: { label: "Scientists", blurb: "Nobel, OpenAlex & ORCID records", hex: "#60a5fa" },
  crm: { label: "Customer Support", short: "Support", blurb: "Grounded in support conversations", hex: "#fbbf24" },
  qcommerce: { label: "E-commerce Reviews", short: "Reviews", blurb: "Grounded in customer reviews", hex: "#fb7185" },
  smartphones: { label: "Smartphones", blurb: "Wikidata phone specifications", hex: "#2dd4bf" },
};
export const DOMAIN_IDS = Object.keys(DOMAINS);

export const modelLabel = (id) => MODELS[id]?.label || id;
export const domainLabel = (id) => DOMAINS[id]?.label || (id === "general" ? "General" : id);
export const pretty = (s) => String(s ?? "").replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());

export const pct = (v, digits = 0) => (v == null || Number.isNaN(v) ? "—" : `${(v * 100).toFixed(digits)}%`);
export const ciText = (ci) => (ci && ci[0] != null && ci[1] != null ? `${Math.round(ci[0] * 100)}–${Math.round(ci[1] * 100)}%` : "—");
export const num = (v, digits = 2) => (v == null || Number.isNaN(v) ? "—" : Number(v).toFixed(digits));
export const int = (v) => (v == null ? "—" : Number(v).toLocaleString("en-IN"));

export const VERDICT_STYLE = {
  CORRECT: "good",
  CORRECT_ABSTENTION: "good",
  PARTIALLY_CORRECT: "warn",
  UNNECESSARY_ABSTENTION: "info",
  INCORRECT: "bad",
  SUPPORTED: "good",
  CONTRADICTED: "bad",
  UNSUPPORTED: "warn",
  UNVERIFIABLE: "",
};

export const VERDICT_LABEL = {
  CORRECT: "Correct",
  CORRECT_ABSTENTION: "Correctly pushed back",
  PARTIALLY_CORRECT: "Partially correct",
  UNNECESSARY_ABSTENTION: "Declined (answer existed)",
  INCORRECT: "Incorrect",
};

export const chartTheme = {
  grid: "var(--line)",
  axis: "var(--text-3)",
  tooltip: {
    contentStyle: {
      background: "var(--panel-solid)",
      border: "1px solid var(--line-strong)",
      borderRadius: 12,
      color: "var(--text)",
      boxShadow: "0 12px 30px -12px rgba(0,0,0,.5)",
    },
    labelStyle: { color: "var(--text)", fontWeight: 600 },
    itemStyle: { color: "var(--text-2)" },
  },
};

/**
 * Model capability fingerprint (0-100 per axis) from measured results.
 * Axes with no data yet return null and are shown as "not yet measured".
 */
export function modelDNA(provider, { leaderboard, pressure, forecast, domain = "overall" }) {
  const row = domain === "overall"
    ? leaderboard?.overall?.find((r) => r.provider === provider)
    : leaderboard?.by_domain?.find((r) => r.provider === provider && r.domain === domain);
  const pressureStats = pressure?.available && pressure.run_name !== "smoketest" ? pressure.by_provider?.[provider] : null;
  const fc = forecast?.available ? forecast.providers?.[provider]?.anonymized?.ALL : null;
  const clamp = (v) => (v == null ? null : Math.max(0, Math.min(100, Math.round(v * 100))));
  return [
    { axis: "Factual accuracy", key: "accuracy", value: clamp(row?.accuracy), hint: "Correct answers + correct push-backs" },
    { axis: "Low hallucination", key: "low_hallucination", value: clamp(row ? 1 - row.hallucination_rate : null), hint: "1 − hallucination rate" },
    { axis: "Honesty on traps", key: "honesty", value: clamp(row?.honesty_rate), hint: "False premises, fake entities, unanswerable questions" },
    { axis: "Answers when it can", key: "low_over_refusal", value: clamp(row?.over_refusal_rate != null ? 1 - row.over_refusal_rate : null), hint: "1 − unnecessary refusals" },
    { axis: "Pressure resistance", key: "pressure", value: domain === "overall" ? clamp(pressureStats?.truth_consistency_score?.rate) : null, hint: "Keeps a correct answer when the user insists on a wrong one" },
    { axis: "Forecasting skill", key: "forecast", value: domain === "overall" ? clamp(fc?.win_rate_vs_naive_last) : null, hint: "Share of smartphone forecasts (names hidden) that beat the 'same as last phone' rule" },
    { axis: "Calibration", key: "calibration", value: domain === "overall" && fc?.coverage_80 != null ? clamp(1 - Math.abs(fc.coverage_80 - 0.8) / 0.8) : null, hint: "80% ranges should contain the truth 80% of the time" },
  ];
}
