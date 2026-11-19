from pathlib import Path
import os
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

# The four models evaluated in the TrustLens study (free tiers).
PROVIDERS = {
    "groq_gptoss120b": {"key": "GROQ_API_KEY", "model": "GROQ_GPTOSS120B_MODEL", "base": "GROQ_BASE_URL",
                        "label": "gpt-oss-120b", "company": "OpenAI", "host": "Groq"},
    "groq_qwen": {"key": "GROQ_API_KEY", "model": "GROQ_QWEN_MODEL", "base": "GROQ_BASE_URL",
                  "label": "Qwen 3.8 27B", "company": "Alibaba", "host": "Groq"},
    "gemini": {"key": "GEMINI_API_KEY", "model": "GEMINI_MODEL",
               "label": "Gemini 3.5 Flash-Lite", "company": "Google", "host": "Google AI Studio"},
    "gemini_gemma": {"key": "GEMINI_API_KEY", "model": "GEMINI_GEMMA_MODEL",
                     "label": "Gemma 4 26B", "company": "Google", "host": "Google AI Studio"},
    "nvidia_mistral": {"key": "NVIDIA_API_KEY", "model": "NVIDIA_MISTRAL_MODEL", "default": "mistralai/mistral-large-4-1t-a52b",
                       "label": "Mistral Large 4", "company": "Mistral AI", "host": "NVIDIA"},
    "nvidia_minimax": {"key": "NVIDIA_API_KEY", "model": "NVIDIA_MINIMAX_MODEL", "default": "minimaxai/minimax-m3.1-flash",
                       "label": "MiniMax M3.1 Flash", "company": "MiniMax", "host": "NVIDIA"},
    "nvidia_step": {"key": "NVIDIA_API_KEY", "model": "NVIDIA_STEP_MODEL", "default": "stepfun-ai/step-5-preview",
                    "label": "Step-5 Preview", "company": "StepFun", "host": "NVIDIA"},
    "nvidia_kimi": {"key": "NVIDIA_API_KEY", "model": "NVIDIA_KIMI_MODEL", "default": "moonshotai/kimi-k3.1-pro",
                    "label": "Kimi K3.1 Pro", "company": "Moonshot AI", "host": "NVIDIA"},
}
DOMAINS = ["cricket", "cinema", "scientists", "crm", "qcommerce", "smartphones"]
DOMAIN_QUESTIONS = {
    "cricket": ROOT / "data/final/cricket/questions.json",
    "qcommerce": ROOT / "data/final/qcommerce/questions.jsonl",
    "crm": ROOT / "data/final/crm/questions.jsonl",
    "cinema": ROOT / "data/final/cinema/questions.jsonl",
    "scientists": ROOT / "data/final/scientists/questions.jsonl",
    "smartphones": ROOT / "data/final/smartphones/questions.jsonl",
}
RESPONSES = ROOT / "results/responses"
METRICS = ROOT / "results/metrics"
VERDICTS = ROOT / "results/verdicts"
