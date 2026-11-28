"""
Chain-of-Verification (CoVe) fact-check agent — closed-book.

Method (Dhuliawala et al., 2023, "Chain-of-Verification Reduces
Hallucination in Large Language Models"):
  1. Draft     — answer the benchmark prompt normally (same prompt as baseline).
  2. Plan      — list 2–4 short questions that check the draft's key facts.
  3. Verify    — answer each verification question in a fresh call WITHOUT
                 seeing the draft (so errors are not simply copied).
  4. Revise    — given question, draft and verification Q&A, write a final
                 answer that drops or corrects unsupported claims and says
                 "I'm not sure" where verification failed.

Research honesty: the agent never uses the benchmark's reference data
(data/final ground truth, Wikidata/IMDb/Cricsheet extracts, local DBs) as a
tool. The only optional external evidence is public Wikipedia search
(--wikipedia), which is a different source from the answer key.
"""

import json
import os
import re
import time

import requests

from models import run_models

MAX_VERIFICATION_QUESTIONS = 4
WIKI_API = "https://en.wikipedia.org/w/api.php"
WIKI_HEADERS = {"User-Agent": "TrustLens/1.0 (academic benchmark)"}

# Fields that carry the answer key; never forwarded into any agent prompt.
REFERENCE_FIELDS = {
    "expected_answer", "accepted_answers", "evidence", "ground_truth_id",
    "ground_truth_ids", "ground_truth_fact_id", "metadata", "answer_policy",
    "evaluation_policy", "hallucination_target", "expected_behavior",
    "false_value", "statement_ids", "source_url", "candidate_subjects",
}


def public_question(question):
    """Copy of the question record without answer-key fields."""
    return {k: v for k, v in question.items() if k not in REFERENCE_FIELDS}


# ------------------------------------------------------------------
# Prompts
# ------------------------------------------------------------------

def draft_prompt(question):
    # Identical to the baseline benchmark prompt.
    return run_models.build_prompt(public_question(question))


def plan_prompt(question_text, draft):
    return (
        "You are checking an answer for factual errors.\n\n"
        f"Question: {question_text}\n\n"
        f"Draft answer: {draft}\n\n"
        f"List 2 to {MAX_VERIFICATION_QUESTIONS} short, specific questions that would verify the "
        "key factual claims in the draft (names, numbers, dates, relationships). Each question "
        "must be answerable on its own, without seeing the draft.\n"
        'Reply ONLY with a JSON list of strings, e.g. ["Who manufactured X?", "In which year was X released?"]'
    )


def verify_prompt(verification_question, evidence=None):
    # Deliberately does NOT include the draft answer.
    text = (
        "Answer this question briefly and factually. If you are not confident, "
        "say \"I'm not sure\" instead of guessing.\n\n"
        f"Question: {verification_question}"
    )
    if evidence:
        text += f"\n\nPublic reference text (Wikipedia, may be incomplete):\n{evidence}"
    return text


def revise_prompt(question_text, draft, qa_pairs):
    checks = "\n".join(f"- Q: {q}\n  A: {a}" for q, a in qa_pairs) or "- (no checks available)"
    return (
        "You wrote a draft answer and then checked its facts independently.\n\n"
        f"Original question: {question_text}\n\n"
        f"Draft answer: {draft}\n\n"
        f"Independent fact checks:\n{checks}\n\n"
        "Write the final answer to the original question. Keep claims the checks support. "
        "Correct claims the checks contradict. Remove claims that could not be verified, and say "
        "\"I'm not sure\" if the main answer itself could not be verified. If the question rests "
        "on a false premise, say so. Reply with the final answer only."
    )


# ------------------------------------------------------------------
# Parsing
# ------------------------------------------------------------------

_LIST_ITEM = re.compile(r"^\s*(?:[-*•]|\(?\d+[.)]|Q\d+[:.)])\s*(.+?)\s*$", re.IGNORECASE)


def parse_questions(text, limit=MAX_VERIFICATION_QUESTIONS):
    """Parse verification questions from JSON, numbered or bulleted text."""
    if not text:
        return []
    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    found = []
    match = re.search(r"\[.*\]", cleaned, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(0))
            found = [str(x).strip() for x in data if isinstance(x, (str, int, float)) and str(x).strip()]
        except json.JSONDecodeError:
            found = []
    if not found:
        for line in cleaned.splitlines():
            m = _LIST_ITEM.match(line)
            if m:
                found.append(m.group(1).strip().strip('"'))
    if not found:
        found = [s.strip() for s in re.findall(r"[^?\n]{6,}\?", cleaned)]
    out = []
    for q in found:
        q = q.strip().strip('"').strip()
        if len(q) >= 6 and q not in out:
            out.append(q)
    return out[:limit]


# ------------------------------------------------------------------
# Optional public evidence (Wikipedia only)
# ------------------------------------------------------------------

def wikipedia_evidence(query, max_chars=1200):
    try:
        search = requests.get(WIKI_API, params={
            "action": "query", "list": "search", "srsearch": query,
            "srlimit": 1, "format": "json",
        }, headers=WIKI_HEADERS, timeout=20).json()
        hits = search.get("query", {}).get("search", [])
        if not hits:
            return None
        title = hits[0]["title"]
        page = requests.get(WIKI_API, params={
            "action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1,
            "titles": title, "format": "json",
        }, headers=WIKI_HEADERS, timeout=20).json()
        pages = page.get("query", {}).get("pages", {})
        extract = next(iter(pages.values()), {}).get("extract", "")
        return f"[{title}] {extract[:max_chars]}" if extract else None
    except (requests.RequestException, ValueError, KeyError):
        return None


# ------------------------------------------------------------------
# Model calls
# ------------------------------------------------------------------

class ModelClient:
    """Calls one provider with pacing and the runner's retry semantics."""

    DELAYS = {"gemini": 20.0, "gemini_gemma": 15.0}

    def __init__(self, provider, request_delay=None):
        config = run_models.PROVIDERS[provider]
        self.provider = provider
        self.api_key = os.getenv(config["key_env"])
        self.model = os.getenv(config["model_env"]) or config.get("model_default")
        self.base_url = (os.getenv(config["base_url_env"]) or config.get("base_url_default")) if config.get("base_url_env") else None
        if not self.api_key or not self.model:
            raise RuntimeError(f"{config['key_env']} / {config['model_env']} missing from .env")
        if request_delay is None:
            request_delay = self.DELAYS.get(provider, 2.0 if provider.startswith("groq") else 4.0)
        self.request_delay = request_delay
        self._last = 0.0
        self.calls = 0

    def ask(self, prompt_text):
        wait = self.request_delay - (time.perf_counter() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.perf_counter()
        self.calls += 1
        answer, _usage = run_models.call_with_retry(
            lambda: run_models.call_model(
                self.provider, self.api_key, self.model, self.base_url, {"prompt_text": prompt_text}
            )
        )
        return (answer or "").strip()


def run_cove(client, question, use_wikipedia=False):
    """Run the four CoVe steps for one question. Raises DailyQuotaExhausted."""
    started = time.perf_counter()
    calls_before = client.calls
    question_text = str(question.get("question", ""))

    draft = client.ask(draft_prompt(question))
    plan_raw = client.ask(plan_prompt(question_text, draft))
    vqs = parse_questions(plan_raw)

    qa_pairs = []
    for vq in vqs:
        evidence = wikipedia_evidence(vq) if use_wikipedia else None
        qa_pairs.append((vq, client.ask(verify_prompt(vq, evidence))))

    final = client.ask(revise_prompt(question_text, draft, qa_pairs)) if qa_pairs else draft

    return {
        "draft": draft,
        "plan_raw": plan_raw,
        "verification": [{"question": q, "answer": a} for q, a in qa_pairs],
        "final_answer": final,
        "calls": client.calls - calls_before,
        "latency_seconds": round(time.perf_counter() - started, 2),
        "wikipedia": use_wikipedia,
    }
