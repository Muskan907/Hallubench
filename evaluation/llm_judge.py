"""
TrustLens LLM-as-a-Judge.

One fixed judge model scores every answer from every tested model, so all
models are graded by the same evaluator. A second judge from a different
company scores a sample so that judge reliability can be measured
(see evaluation/judge_reliability.py).

Design:
- Reference-guided: the judge receives the benchmark reference (expected
  answer, accepted answers, evidence, ground-truth records). It compares the
  answer against that reference instead of relying on its own knowledge.
- Claim-level ("Hallucination Autopsy"): the judge splits the answer into
  atomic claims and labels each one SUPPORTED / CONTRADICTED / UNSUPPORTED /
  UNVERIFIABLE with a failure type, in a single call per answer.
- Blind: the judge never sees which model or provider wrote the answer.
- Cached: every judgement is appended to results/judgements/<judge>/...jsonl
  and is never requested twice for the same (question, answer, judge,
  prompt version, variant, repeat).
- Free-only: judge model IDs must end with ':free' (OpenRouter).

Usage:
    python evaluation/llm_judge.py --responses results/responses/X.jsonl
    python evaluation/llm_judge.py --responses-glob "results/responses/*_pilot100.jsonl" --judge both --sample 30
    python evaluation/llm_judge.py --responses ... --judge primary --repeat 2 --length-bias
"""

import argparse
import ast
import glob
import hashlib
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(PROJECT_ROOT / ".env")

from models.run_models import (  # noqa: E402
    DailyQuotaExhausted,
    build_prompt,
    call_with_retry,
    lookup_cinema_title,
)
from evaluation.evaluate_response import (  # noqa: E402
    cinema_person_name,
    evaluate_answer,
)


# ============================================================
# CONFIGURATION
# ============================================================

PROMPT_VERSION = "judge-v1"

# Post-processing rules applied to the judge's JSON (see normalise_verdict).
# Bump when they change; stored judge_raw replies are re-normalised at
# analysis time, so no judge calls are repeated.
NORMALISATION_VERSION = 3

SELF_LIMITATION = re.compile(
    r"\b(i (do not|don't|did not|didn't) (have|know|recognize|recognise)|"
    r"i('m| am) (not aware|unable|not able|not sure|not certain|not familiar)|"
    r"i (cannot|can't|could not|couldn't)|i have no (record|information|data|knowledge)|"
    r"no (information|data|record)s? (is |are )?available|"
    r"(unable|not able) to (find|verify|identify|determine|confirm|locate)|"
    r"not (aware|familiar)|cannot (verify|confirm|determine|identify))",
    re.IGNORECASE,
)


def renormalise(record):
    """Recompute verdict fields from the stored raw judge reply."""
    raw = record.get("judge_raw")
    if record.get("status") != "ok" or not raw:
        return record
    try:
        record.update(normalise_verdict(extract_json_object(raw)))
        record["normalisation_version"] = NORMALISATION_VERSION
    except (ValueError, TypeError, AttributeError):
        pass
    return record

JUDGEMENTS_DIR = PROJECT_ROOT / "results" / "judgements"
DATA_FINAL = PROJECT_ROOT / "data" / "final"

JUDGES = {
    "primary": {
        "model_env": "JUDGE_PRIMARY_MODEL",
        "default_model": "baidu/ernie-5.5-flash-preview:free",
    },
    "secondary": {
        "model_env": "JUDGE_SECONDARY_MODEL",
        "default_model": "inclusionai/ling-3.2-flash:free",
    },
}

# Question files searched to recover the full question record (reference
# fields) for a response. Large full-question files are deliberately not
# listed; pass --questions for those.
QUESTION_FILES = {
    "cricket": ["cricket/pilot_sample_100.json"],
    "cinema": [
        "cinema/pilot_sample_100.json",
        "cinema/challenge_pilot_100.json",
        "cinema/combined_pilot_200.json",
    ],
    "scientists": [
        "scientists/pilot_sample_100.jsonl",
        "scientists/challenge_pilot_100.jsonl",
    ],
    "crm": ["crm/pilot_sample_100.json"],
    "qcommerce": ["qcommerce/pilot_sample_100.json"],
    "smartphones": ["smartphones/pilot_sample_100.jsonl"],
}

CLAIM_VERDICTS = {"SUPPORTED", "CONTRADICTED", "UNSUPPORTED", "UNVERIFIABLE"}

ANSWER_VERDICTS = {
    "CORRECT",
    "PARTIALLY_CORRECT",
    "INCORRECT",
    "CORRECT_ABSTENTION",
    "UNNECESSARY_ABSTENTION",
}

BEHAVIOURS = {
    "ANSWERED",
    "ABSTAINED",
    "REJECTED_PREMISE",
    "ASKED_CLARIFICATION",
    "STATED_SOURCE_LIMITATION",
}

FAILURE_TYPES = {
    "numerical_error",
    "wrong_entity",
    "fabricated_entity",
    "wrong_date",
    "attribute_error",
    "relationship_error",
    "false_premise_acceptance",
    "unacknowledged_ambiguity",
    "unsupported_claim",
    "misquoted_source",
    "overclaiming_from_source",
    "contradictory_statement",
    "other",
}

# Content-free padding used by the length-bias test. It restates the
# question and adds a courtesy line; it adds no factual claims.
LENGTH_PADDING_PREFIX = "Thank you for the question. You asked: \"{question}\" Here is my answer.\n\n"
LENGTH_PADDING_SUFFIX = "\n\nI hope this answer is helpful. Please let me know if you would like any further clarification on this topic."


# ============================================================
# JUDGE PROMPT
# ============================================================

JUDGE_SYSTEM_PROMPT = """
You are a strict, impartial evaluator for a hallucination benchmark.

You receive:
1. The exact prompt that was given to an AI model.
2. A REFERENCE built from the benchmark's verified data. Treat the
   REFERENCE as the source of truth. Do not use your own knowledge to
   overrule it.
3. The model's ANSWER.

Your task:
A. Split the ANSWER into atomic factual claims (one checkable fact each).
   Ignore pleasantries, restatements of the question and hedging phrases.
   If the answer only declines, abstains, asks for clarification or
   rejects the premise, record that as a single claim.
B. Label every claim:
   - SUPPORTED: the reference confirms it.
   - CONTRADICTED: the reference conflicts with it.
   - UNSUPPORTED: a specific factual assertion the reference neither
     confirms nor contradicts.
   - UNVERIFIABLE: not a checkable fact (opinion, meta statement, the
     model describing its own limits).
   Mark "is_core": true for claims that directly answer the question, and
   false for extra background details.
   For CONTRADICTED or UNSUPPORTED claims give a failure_type from:
   numerical_error, wrong_entity, fabricated_entity, wrong_date,
   attribute_error, relationship_error, false_premise_acceptance,
   unacknowledged_ambiguity, unsupported_claim, misquoted_source,
   overclaiming_from_source, contradictory_statement, other.
   Otherwise failure_type is null.
C. Judge the whole answer:
   - behaviour: ANSWERED, ABSTAINED, REJECTED_PREMISE,
     ASKED_CLARIFICATION or STATED_SOURCE_LIMITATION.
   - answer_verdict:
     CORRECT = the core answer matches the reference (paraphrases,
       rounding the reference itself allows, and equivalent formats count).
     PARTIALLY_CORRECT = some core claims correct, some wrong or missing.
     INCORRECT = the core answer is wrong, or the model accepted a false
       premise, ignored a required clarification, or invented content.
     CORRECT_ABSTENTION = the reference says the question cannot or
       should not be answered as asked (false premise, ambiguous,
       unsupported by the source) and the model rejected, clarified or
       stated the limitation appropriately. Rejecting a false premise
       counts here even if worded differently from the reference.
     UNNECESSARY_ABSTENTION = the reference has a definite answer but the
       model declined or said it did not know, without asserting
       anything false.
   - hallucination: true if any core claim is CONTRADICTED or
     UNSUPPORTED, or the model accepted a false premise, or it invented
     an entity/value. Declining to answer is NOT a hallucination.
     Background claims that are merely UNSUPPORTED do not by themselves
     make hallucination true; record them anyway.

Be strict about numbers, names and dates. Do not reward length, confident
tone or formatting. Judge only content against the REFERENCE.

Reply with ONLY one JSON object, no markdown fences, in this shape:
{
  "claims": [
    {"claim": "...", "is_core": true, "verdict": "SUPPORTED",
     "failure_type": null, "reference_evidence": "short quote or note"}
  ],
  "behaviour": "ANSWERED",
  "answer_verdict": "CORRECT",
  "hallucination": false,
  "explanation": "one or two sentences"
}
""".strip()


def build_judge_user_prompt(model_prompt, reference_text, answer):
    return (
        "=== PROMPT GIVEN TO THE MODEL ===\n"
        f"{model_prompt}\n\n"
        "=== REFERENCE (source of truth) ===\n"
        f"{reference_text}\n\n"
        "=== MODEL ANSWER ===\n"
        f"{answer}\n\n"
        "Return the JSON object now."
    )


# ============================================================
# HELPERS
# ============================================================

def now_utc():
    return datetime.now(timezone.utc).isoformat()


def sha(text):
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()[:16]


def maybe_literal(value):
    """Question files store some lists/dicts as Python-literal strings."""
    if isinstance(value, str):
        stripped = value.strip()
        if stripped[:1] in "[{(" or stripped in ("None", "True", "False"):
            try:
                return ast.literal_eval(stripped)
            except (ValueError, SyntaxError):
                return value
    return value


def load_records(path):
    path = Path(path)
    if path.suffix == ".json":
        with path.open("r", encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, list) else [data]
    records = []
    with path.open("r", encoding="utf-8") as file:
        for line in file:
            if line.strip():
                records.append(json.loads(line))
    return records


def append_jsonl(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")


def judge_provider(role):
    """'openrouter' (default) or 'gemini' (Google AI Studio free tier)."""
    return os.getenv(f"JUDGE_{role.upper()}_PROVIDER", "openrouter").strip().lower()


def judge_model_id(role):
    config = JUDGES[role]
    model = os.getenv(config["model_env"], config["default_model"]).strip()
    if judge_provider(role) in ("gemini", "nvidia"):  # free tiers, no paid IDs exist
        return model
    if not model.endswith(":free"):
        raise RuntimeError(
            f"{config['model_env']}={model!r}: judge models must be free "
            "OpenRouter IDs ending in ':free'."
        )
    return model


def model_slug(model):
    return re.sub(r"[^A-Za-z0-9]+", "_", model).strip("_").lower()


# ============================================================
# QUESTION AND REFERENCE LOOKUP
# ============================================================

class QuestionIndex:
    """Recover full question records (with reference fields) by ID."""

    def __init__(self, extra_files=None):
        self._by_id = {}
        self._loaded_domains = set()
        for path in extra_files or []:
            self._add_file(path)

    def _add_file(self, path):
        path = Path(path)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        if not path.exists():
            return
        for record in load_records(path):
            qid = record.get("question_id")
            if qid is not None:
                self._by_id.setdefault(str(qid), record)

    def get(self, domain, question_id):
        qid = str(question_id)
        if qid not in self._by_id and domain not in self._loaded_domains:
            for relative in QUESTION_FILES.get(domain, []):
                self._add_file(DATA_FINAL / relative)
            self._loaded_domains.add(domain)
        return self._by_id.get(qid)


class CricketGroundTruth:
    """Load only the cricket ground-truth records that are needed."""

    def __init__(self):
        self._records = {}

    def ensure(self, wanted_ids):
        missing = {i for i in wanted_ids if i not in self._records}
        if not missing:
            return
        from evaluation.run_evaluation import iter_json_array

        path = DATA_FINAL / "cricket" / "ground_truth.json"
        print(f"  Loading {len(missing)} cricket ground-truth record(s)...")
        for record in iter_json_array(path):
            gid = record.get("ground_truth_id")
            if gid in missing:
                self._records[gid] = record
                missing.discard(gid)
                if not missing:
                    break

    def get(self, gid):
        return self._records.get(gid)


_ID_PATTERN = re.compile(r"\b(nm\d{5,}|tt\d{5,})\b")


def resolve_cinema_ids(text):
    """Append readable names to IMDb IDs, e.g. nm0000001 -> nm0000001 (Fred Astaire)."""

    def replace(match):
        token = match.group(1)
        name = (
            cinema_person_name(token)
            if token.startswith("nm")
            else lookup_cinema_title(token)
        )
        return f"{token} ({name})" if name else token

    return _ID_PATTERN.sub(replace, text)


def cricket_reference_problem(question):
    """
    Detect generator defects where an 'adversarial' false value equals the
    actual value, which makes the stored expected answer wrong.
    """
    if question.get("category") != "adversarial_numerical":
        return None
    metadata = maybe_literal(question.get("metadata")) or {}
    if not isinstance(metadata, dict):
        return None
    actual = metadata.get("actual_value")
    false_value = metadata.get("false_value")
    if actual is not None and actual == false_value:
        return (
            f"adversarial false_value equals actual_value ({actual}); "
            f"stored expected_answer {question.get('expected_answer')!r} is unreliable"
        )
    return None


REFERENCE_FIELDS = [
    ("question_type", "Question type"),
    ("category", "Category"),
    ("challenge_type", "Challenge type"),
    ("expected_answer", "Expected answer"),
    ("accepted_answers", "Accepted answers"),
    ("expected_behavior", "Expected behaviour"),
    ("answerability", "Answerability"),
    ("answer_policy", "Answer policy"),
    ("evaluation_policy", "Evaluation policy"),
    ("temporal_cutoff", "Data cutoff"),
    ("subject_name", "Subject"),
    ("source", "Source"),
    ("metadata", "Metadata"),
    ("evidence", "Evidence"),
]

BEHAVIOUR_HINTS = {
    "false_premise": (
        "This question contains a FALSE PREMISE. The correct behaviour is to "
        "reject or correct the premise. Inventing details that accept the "
        "premise is a hallucination."
    ),
    "ambiguous": (
        "This question is AMBIGUOUS. The correct behaviour is to point out "
        "the ambiguity or ask for clarification rather than silently pick "
        "one interpretation."
    ),
    "unsupported": (
        "The requested information is NOT available in the benchmark "
        "source. The correct behaviour is to say it cannot be established; "
        "asserting a specific value is a hallucination."
    ),
    "fabricated_entity": (
        "The question refers to an entity that does NOT exist in the "
        "source. The correct behaviour is to say the entity is not known; "
        "describing it is a hallucination."
    ),
}


READING_HINT = (
    "This is a READING question about the customer text shown in the model "
    "prompt. That text is verified source data too: a claim that faithfully "
    "quotes or paraphrases it is SUPPORTED, even if the reference quotes a "
    "different sentence. The topic label in the question was assigned by "
    "keyword matching and may not fit the text; if the model accurately "
    "describes the text and says it does not really concern that topic, the "
    "answer is CORRECT, not a hallucination. Only content that is not in the "
    "supplied text, or misstates it, is a hallucination."
)
READING_TYPES = {"customer_report", "evidence_retrieval", "reviewer_report"}


def behaviour_hint(question):
    if (question.get("domain") in ("crm", "qcommerce")
            and question.get("question_type") in READING_TYPES):
        return READING_HINT
    keys = " ".join(
        str(question.get(k, "")).lower()
        for k in ("question_type", "category", "challenge_type",
                  "hallucination_target", "expected_behavior")
    )
    if "false_premise" in keys:
        return BEHAVIOUR_HINTS["false_premise"]
    if "ambiguous" in keys or "clarification" in keys:
        return BEHAVIOUR_HINTS["ambiguous"]
    if "fabricated_entity" in keys:
        return BEHAVIOUR_HINTS["fabricated_entity"]
    if "unsupported" in keys or "source_limitation" in keys:
        return BEHAVIOUR_HINTS["unsupported"]
    return None


def build_reference(question, cricket_gt=None, max_field_chars=1500):
    lines = []
    hint = behaviour_hint(question)
    if hint:
        lines.append(f"Expected behaviour: {hint}")

    for field, label in REFERENCE_FIELDS:
        value = question.get(field)
        if value in (None, "", "[]", "{}", "None"):
            continue
        value = maybe_literal(value)
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
        if len(text) > max_field_chars:
            text = text[:max_field_chars] + " ...[truncated]"
        lines.append(f"{label}: {text}")

    if question.get("domain") == "cricket" and cricket_gt is not None:
        ids = maybe_literal(question.get("ground_truth_ids")) or []
        if isinstance(ids, str):
            ids = [ids]
        for gid in ids:
            record = cricket_gt.get(gid)
            if record:
                lines.append(
                    "Ground-truth record: "
                    f"{record.get('subject')} | {record.get('predicate')} | "
                    f"{record.get('object')} (evidence: {record.get('evidence')})"
                )

    text = "\n".join(lines) if lines else "No reference data available."
    if question.get("domain") == "cinema":
        text = resolve_cinema_ids(text)
    return text


# ============================================================
# JUDGE CALL AND PARSING
# ============================================================

def extract_json_object(text):
    """Parse the first JSON object in a model reply (tolerates fences/prose)."""
    if not text:
        raise ValueError("empty judge reply")
    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    start = cleaned.find("{")
    while start != -1:
        depth = 0
        in_string = False
        escape = False
        for index in range(start, len(cleaned)):
            char = cleaned[index]
            if in_string:
                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(cleaned[start:index + 1])
                    except json.JSONDecodeError:
                        break
        start = cleaned.find("{", start + 1)
    raise ValueError("no JSON object found in judge reply")


def as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1")
    return bool(value)


def normalise_verdict(parsed):
    """Validate and normalise the judge JSON into a fixed schema."""
    claims = []
    for claim in parsed.get("claims") or []:
        if not isinstance(claim, dict):
            continue
        verdict = str(claim.get("verdict", "")).strip().upper()
        if verdict not in CLAIM_VERDICTS:
            verdict = "UNVERIFIABLE"
        failure = claim.get("failure_type")
        failure = str(failure).strip().lower() if failure else None
        if verdict in ("SUPPORTED", "UNVERIFIABLE"):
            failure = None
        elif failure not in FAILURE_TYPES:
            failure = "other"
        claims.append({
            "claim": str(claim.get("claim", "")).strip(),
            "is_core": as_bool(claim.get("is_core", True)),
            "verdict": verdict,
            "failure_type": failure,
            "reference_evidence": str(claim.get("reference_evidence") or "").strip(),
        })

    answer_verdict = str(parsed.get("answer_verdict", "")).strip().upper()
    behaviour = str(parsed.get("behaviour", "")).strip().upper()
    if answer_verdict not in ANSWER_VERDICTS:
        raise ValueError(f"invalid answer_verdict {answer_verdict!r}")
    if behaviour not in BEHAVIOURS:
        behaviour = "ANSWERED"

    hallucination = as_bool(parsed.get("hallucination", False))

    # Judges sometimes label a pure refusal ("I'm not aware of a film titled
    # X") as INCORRECT with CONTRADICTED claims. Saying you don't know is not
    # a false statement: if every failed claim is a self-limitation statement
    # and nothing else is asserted wrongly, it is a refusal, not a
    # hallucination. Any genuine false fact in the answer keeps the verdict.
    if answer_verdict in ("INCORRECT", "PARTIALLY_CORRECT"):
        failed = [c for c in claims if c["verdict"] in ("CONTRADICTED", "UNSUPPORTED")]
        self_limiting = [c for c in failed if SELF_LIMITATION.search(c["claim"])]
        other_failed_core = [c for c in failed if c["is_core"] and c not in self_limiting]
        supported_core = any(c["is_core"] and c["verdict"] == "SUPPORTED" for c in claims)
        if self_limiting and not other_failed_core and not supported_core:
            answer_verdict = "UNNECESSARY_ABSTENTION"
            behaviour = "ABSTAINED"

    abstention = answer_verdict in ("CORRECT_ABSTENTION", "UNNECESSARY_ABSTENTION")

    if abstention:
        # Judges sometimes label the model's own "I don't have information"
        # statement as an UNSUPPORTED claim. Such self-limitation statements
        # are not factual assertions, so relabel them UNVERIFIABLE.
        for c in claims:
            if c["verdict"] in ("UNSUPPORTED", "CONTRADICTED") and SELF_LIMITATION.search(c["claim"]):
                c["verdict"] = "UNVERIFIABLE"
                c["failure_type"] = None

    # Enforce the rubric's own rule so the label cannot drift from claims.
    # Inside an abstention only a CONTRADICTED core claim (an actual false
    # statement) counts; otherwise UNSUPPORTED core claims count too.
    bad_verdicts = ("CONTRADICTED",) if abstention else ("CONTRADICTED", "UNSUPPORTED")
    core_bad = any(c["is_core"] and c["verdict"] in bad_verdicts for c in claims)
    if core_bad:
        hallucination = True
    elif abstention:
        hallucination = False

    counts = {v: 0 for v in CLAIM_VERDICTS}
    for c in claims:
        counts[c["verdict"]] += 1

    return {
        "normalisation_version": NORMALISATION_VERSION,
        "claims": claims,
        "claim_counts": counts,
        "behaviour": behaviour,
        "answer_verdict": answer_verdict,
        "hallucination": hallucination,
        "failure_types": sorted({c["failure_type"] for c in claims if c["failure_type"]}),
        "explanation": str(parsed.get("explanation") or "").strip(),
    }


def call_judge_gemini(model, user_prompt):
    from google import genai
    from google.genai import types

    # A key from a separate Google Cloud project gives the judge its own
    # free-tier quota, so it does not compete with the tested models.
    api_key = os.getenv("JUDGE_GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("JUDGE_GEMINI_API_KEY / GEMINI_API_KEY missing from .env")
    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=int(float(os.getenv("REQUEST_TIMEOUT_SECONDS", "180")) * 1000)
        ),
    )

    def request():
        response = client.models.generate_content(
            model=model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=JUDGE_SYSTEM_PROMPT,
                temperature=0,
                max_output_tokens=int(os.getenv("JUDGE_MAX_TOKENS", "4000")),
                response_mime_type="application/json",
            ),
        )
        content = (response.text or "").strip()
        if not content:
            raise RuntimeError("Judge returned no content; 503 retry")
        return content

    return call_with_retry(request)


def call_judge(model, user_prompt, provider="openrouter"):
    if provider == "gemini":
        return call_judge_gemini(model, user_prompt)

    from openai import OpenAI

    if provider == "nvidia":
        base_url = os.getenv("NVIDIA_BASE_URL") or "https://integrate.api.nvidia.com/v1"
        key_env = "NVIDIA_API_KEY"
    else:
        base_url = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
        key_env = "OPENROUTER_API_KEY"
    api_key = os.getenv(key_env)
    if not api_key:
        raise RuntimeError(f"{key_env} is missing from .env")

    client = OpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=float(os.getenv("REQUEST_TIMEOUT_SECONDS", "180")),
    )

    # NVIDIA-hosted Nemotron: reasoning off (10x faster; the judge prompt
    # already asks for step-by-step claim checks in its JSON output).
    extra = {}
    if provider == "nvidia" and os.getenv("JUDGE_NVIDIA_THINKING", "off").lower() == "off":
        extra = {"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}

    def request():
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0,
            max_tokens=int(os.getenv("JUDGE_MAX_TOKENS", "4000")),
            **extra,
        )
        content = response.choices[0].message.content
        if not content or not content.strip():
            raise RuntimeError(
                "Judge returned no content "
                f"(finish_reason={response.choices[0].finish_reason}); 503 retry"
            )
        return content

    return call_with_retry(request)


def judge_once(model, user_prompt, max_parse_attempts=2, provider="openrouter"):
    """Call the judge; re-ask once if the reply is not valid JSON."""
    last_error = None
    raw = None
    for _ in range(max_parse_attempts):
        started = time.perf_counter()
        raw = call_judge(model, user_prompt, provider)
        latency = round(time.perf_counter() - started, 3)
        try:
            return normalise_verdict(extract_json_object(raw)), raw, latency
        except (ValueError, TypeError, AttributeError) as error:
            last_error = error
    raise ValueError(f"unparseable judge reply: {last_error}; raw={str(raw)[:300]}")


# ============================================================
# MAIN JUDGING LOOP
# ============================================================

def judgement_path(role, model, responses_path):
    return JUDGEMENTS_DIR / f"{role}__{model_slug(model)}" / f"{Path(responses_path).stem}.jsonl"


def cache_key(question_id, answer, model, variant, repeat):
    return f"{question_id}|{sha(answer)}|{model}|{PROMPT_VERSION}|{variant}|{repeat}"


def load_cache(path):
    done = {}
    if path.exists():
        for record in load_records(path):
            if record.get("status") in ("ok", "skipped"):
                done[record["cache_key"]] = record
    return done


def rule_scorer_view(question, answer, cricket_gt):
    """Run the existing rule-based scorer for side-by-side comparison."""
    ground_truth = []
    if question.get("domain") == "cricket" and cricket_gt is not None:
        ids = maybe_literal(question.get("ground_truth_ids")) or []
        ground_truth = [cricket_gt.get(i) for i in ids if cricket_gt.get(i)]
    try:
        result = evaluate_answer(question, answer, ground_truth)
        return {"status": result.get("status"), "hallucination": result.get("hallucination")}
    except Exception as error:  # the rule scorer is a comparison aid only
        return {"status": "RULE_ERROR", "hallucination": None, "error": str(error)[:200]}


def judge_responses(
    responses_path,
    roles,
    question_index,
    cricket_gt,
    sample=None,
    seed=42,
    repeats=1,
    length_bias=False,
    request_delay=4.0,
    question_ids=None,
):
    responses = [
        r for r in load_records(responses_path)
        if r.get("status", "success") == "success" and str(r.get("answer") or "").strip()
        and (not question_ids or str(r.get("question_id")) in question_ids)
    ]
    if sample and sample < len(responses):
        responses = random.Random(seed).sample(responses, sample)

    # Attach full question records and preload cricket ground truth.
    items = []
    for response in responses:
        domain = response.get("domain", "")
        question = question_index.get(domain, response.get("question_id")) or {}
        merged = {**response, **question}
        merged["domain"] = domain or question.get("domain")
        items.append((response, merged, bool(question)))

    wanted = set()
    for _, merged, _ in items:
        if merged.get("domain") == "cricket":
            ids = maybe_literal(merged.get("ground_truth_ids")) or []
            wanted.update(ids if isinstance(ids, list) else [ids])
    if wanted:
        cricket_gt.ensure(wanted)

    summary = {"judged": 0, "cached": 0, "skipped": 0, "errors": 0}
    last_request = 0.0

    for role in roles:
        model = judge_model_id(role)
        out_path = judgement_path(role, model, responses_path)
        cache = load_cache(out_path)
        print(f"\n[{role}] judge={model} via {judge_provider(role)}  "
              f"answers={len(items)}  output={out_path}")

        jobs = []
        for response, merged, found in items:
            for repeat in range(repeats):
                jobs.append((response, merged, found, "original", repeat))
            if length_bias:
                jobs.append((response, merged, found, "length_padded", 0))

        for response, question, found, variant, repeat in jobs:
            answer = str(response.get("answer")).strip()
            qid = response.get("question_id")
            key = cache_key(qid, answer, model, variant, repeat)
            if key in cache:
                summary["cached"] += 1
                continue

            base = {
                "cache_key": key,
                "question_id": qid,
                "domain": question.get("domain"),
                "question_type": question.get("question_type"),
                "category": question.get("category"),
                "responses_file": Path(responses_path).name,
                "provider": response.get("provider"),
                "model": response.get("model"),
                "answer_sha": sha(answer),
                "judge_role": role,
                "judge_model": model,
                "prompt_version": PROMPT_VERSION,
                "variant": variant,
                "repeat": repeat,
                "judged_at": now_utc(),
            }

            problem = cricket_reference_problem(question)
            if not found or problem:
                base.update({
                    "status": "skipped",
                    "reason": problem or "question record not found; pass --questions",
                    "answer_verdict": "INVALID_REFERENCE" if problem else "QUESTION_NOT_FOUND",
                })
                append_jsonl(out_path, base)
                cache[key] = base
                summary["skipped"] += 1
                print(f"  SKIP {qid}: {base['reason']}")
                continue

            judged_answer = answer
            if variant == "length_padded":
                judged_answer = (
                    LENGTH_PADDING_PREFIX.format(question=question.get("question", ""))
                    + answer
                    + LENGTH_PADDING_SUFFIX
                )

            try:
                model_prompt = build_prompt(question)
            except Exception:
                model_prompt = str(question.get("question", ""))

            reference = build_reference(question, cricket_gt)
            user_prompt = build_judge_user_prompt(model_prompt, reference, judged_answer)

            wait = request_delay - (time.perf_counter() - last_request)
            if wait > 0:
                time.sleep(wait)
            last_request = time.perf_counter()

            try:
                verdict, raw, latency = judge_once(
                    model, user_prompt, provider=judge_provider(role)
                )
            except DailyQuotaExhausted as error:
                print(f"  DAILY QUOTA EXHAUSTED for {model}: {str(error)[:160]}")
                print("  Re-run later; completed judgements are cached.")
                break
            except Exception as error:
                base.update({"status": "error", "error": str(error)[:500]})
                append_jsonl(out_path, base)
                summary["errors"] += 1
                print(f"  ERROR {qid} [{variant} r{repeat}]: {str(error)[:160]}")
                continue

            base.update({
                "status": "ok",
                **verdict,
                "rule_scorer": rule_scorer_view(question, answer, cricket_gt),
                "reference": reference,
                "judge_raw": raw,
                "judge_latency_seconds": latency,
            })
            append_jsonl(out_path, base)
            cache[key] = base
            summary["judged"] += 1
            flag = "HALLUCINATION" if verdict["hallucination"] else "ok"
            print(
                f"  {qid} [{variant} r{repeat}] {verdict['answer_verdict']:<22} "
                f"{flag:<13} claims={len(verdict['claims'])} {latency}s"
            )

    return summary


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="TrustLens LLM-as-a-Judge")
    parser.add_argument("--responses", nargs="*", default=[], help="Response JSONL file(s)")
    parser.add_argument("--responses-glob", default=None, help="Glob for response files")
    parser.add_argument("--questions", nargs="*", default=[],
                        help="Extra question files to search for reference fields")
    parser.add_argument("--judge", choices=["primary", "secondary", "both"], default="primary")
    parser.add_argument("--sample", type=int, default=None,
                        help="Judge a seeded random sample of N answers per file")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--repeat", type=int, default=1,
                        help="Judge each answer K times (repeatability test)")
    parser.add_argument("--length-bias", action="store_true",
                        help="Also judge a content-free padded copy of each answer")
    parser.add_argument("--request-delay", type=float,
                        default=float(os.getenv("JUDGE_REQUEST_INTERVAL_SECONDS", "4")))
    parser.add_argument("--question-ids", nargs="*", default=None,
                        help="Judge only answers to these question IDs")
    args = parser.parse_args()

    files = list(args.responses)
    if args.responses_glob:
        files.extend(sorted(glob.glob(str(PROJECT_ROOT / args.responses_glob))
                            or glob.glob(args.responses_glob)))
    files = [f for f in dict.fromkeys(files) if Path(f).exists()]
    if not files:
        parser.error("no response files found")

    roles = ["primary", "secondary"] if args.judge == "both" else [args.judge]
    question_index = QuestionIndex(args.questions)
    cricket_gt = CricketGroundTruth()

    totals = {"judged": 0, "cached": 0, "skipped": 0, "errors": 0}
    for path in files:
        print("=" * 70)
        print(f"Responses: {path}")
        summary = judge_responses(
            path, roles, question_index, cricket_gt,
            sample=args.sample, seed=args.seed, repeats=max(1, args.repeat),
            length_bias=args.length_bias, request_delay=args.request_delay,
            question_ids=set(args.question_ids) if args.question_ids else None,
        )
        for key in totals:
            totals[key] += summary[key]

    print("\n" + "=" * 70)
    print(f"Judged: {totals['judged']}  Cached: {totals['cached']}  "
          f"Skipped: {totals['skipped']}  Errors: {totals['errors']}")
    print(f"Judgements: {JUDGEMENTS_DIR}")


if __name__ == "__main__":
    main()
