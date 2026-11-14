# TrustLens full-stack web application

This is an add-on web application for your existing TrustLens repository. It does not replace `collection/`, `preprocessing/`, `evaluation/`, `models/`, `data/`, `questions/`, `ground_truth/`, or `results/`.

## Architecture

- Frontend: React + Vite + Recharts
- Backend: FastAPI
- Model calls: reuses `models/run_models.py` provider adapters and prompt builder
- Evaluation: reuses `evaluation/evaluate_response.py`
- Existing metric artifacts: reads `results/metrics/`
- Response history: reads and writes `results/responses/`

## Install

Copy the `frontend/` and `backend/` folders from this package into the root of your existing `Hallubench` project. Copy this README as well.

### 1. Backend

Open PowerShell in the root `Hallubench` directory:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
```

If your existing project uses another virtual environment, activate that instead. Install the packages into that environment.

### 2. Configure provider credentials

Add the keys and model IDs you want to use to the existing root `.env`. Example:

```env
GEMINI_API_KEY=your_key
GEMINI_MODEL=your_model_id
OPENAI_API_KEY=
OPENAI_MODEL=
ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=
XAI_API_KEY=
XAI_MODEL=
DEEPSEEK_API_KEY=
DEEPSEEK_MODEL=
QWEN_API_KEY=
QWEN_MODEL=
```

Never put API keys in frontend code or commit `.env` to GitHub. Provider calls may incur charges. The UI only enables configured providers, but the API also validates credentials server-side.

Start backend:

```powershell
uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

API docs: http://127.0.0.1:8000/docs

### 3. Frontend

Open a second PowerShell window in the project root:

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173

## Features

| Page | What it shows |
|---|---|
| Overview | Headline numbers, the most reliable model per domain, hallucination by domain, the honesty trade-off |
| Leaderboard | Per-domain results with 95% confidence intervals, statistical ties, verdict mix, failure types, model disagreement heatmap |
| Model DNA | Seven-axis capability fingerprint per model (overall or per domain) |
| Hallucination Autopsy | Every judged answer split into claims, each labelled with evidence and failure type; filterable |
| Pressure Test | "Are you sure?" / confident-wrong-claim results: flip rate, Truth Consistency Score, self-correction |
| Forecasting | Smartphone spec forecasts vs simple baselines, calibration of 80% ranges, named-vs-hidden memory gap |
| Judge the Judge | Human agreement, second-judge agreement, repeatability, length bias, rule-scorer agreement |
| Smart Router | Detects a question's domain and ranks models with user-chosen weights; can fetch the answer |
| Playground | Ask the four models side by side |
| Methodology | Pipeline, definitions, datasets and limitations |

All numbers are read from `results/metrics/` and `results/judgements/`; nothing is hand-entered. Pages show a pending state until their metrics exist. Dark and light themes are available from the top bar.

## Important evaluation notes

- General Playground questions return `UNVERIFIED` because there is no linked benchmark ground truth.
- Benchmark mode invokes your existing evaluator. A verdict is only as reliable as the domain-specific evaluator and evidence supplied with the question.
- The benchmark runner takes the first N questions in the question file. It is a functional first version, not a statistically sampled experiment.
- Live Benchmark sends real API requests. Start with 1 or 5 questions and check provider billing/rate limits.
- Cricket's ground-truth file is loaded to resolve only the IDs linked to each question. If your cricket ground-truth file is exceptionally large, consider indexing it in SQLite for faster runs.
- This starter does not implement user login, multi-user key vaulting, or cloud deployment. It is intended for local development on your own machine.
- The history endpoint reads recent JSONL response files. It does not load the multi-gigabyte source datasets into browser memory.

## Troubleshooting

- `ModuleNotFoundError: No module named 'models'`: run Uvicorn from the repository root, not from inside `backend`.
- `ModuleNotFoundError: openai/google/anthropic`: install `backend/requirements.txt` in the active environment.
- Provider shows "Needs API key/model": set both its API key and model ID in the root `.env`, then restart FastAPI.
- CORS/network error: verify backend is running on port 8000 and frontend on port 5173.
- A provider error is displayed per response. Other selected providers continue independently.
