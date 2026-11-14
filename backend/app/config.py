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
