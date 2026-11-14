# Your two tasks

## 1. Hand-label 100 answers (about 1 hour) — most important

File: `results/human_labels/labelling_template.csv` (open in Excel or Google Sheets)

Each row has a question, the **reference** (the correct data) and a model's **answer**.
Model names and the judge's verdict are hidden on purpose, so your labels are unbiased.

Fill in two columns for every row:

| Column | What to write |
|---|---|
| `human_hallucination` | `true` if the answer states something false, invents something, or accepts a false premise. `false` otherwise. Saying "I don't know" is **not** a hallucination. |
| `human_answer_verdict` | One of: `CORRECT`, `PARTIALLY_CORRECT`, `INCORRECT`, `CORRECT_ABSTENTION` (correctly refused / pushed back on a trick question), `UNNECESSARY_ABSTENTION` (refused although the reference has the answer) |

Optional: `notes` for anything unclear.

Then **Save As** a new file in the same folder, e.g. `results/human_labels/labels_muskan.csv`
(keep the column names unchanged), and run:

```bash
python evaluation/judge_reliability.py
```

The "Agreement with humans" card on the website (Judge the Judge page) then fills in.

## 2. Chat-app side study (optional, ~30–45 min per app)

File: `chatapps/chatapp_sheet.csv`

For each row, copy `prompt_to_paste` into the app and paste the reply into that app's column
(`chatgpt_answer`, `claude_answer`, `copilot_answer`, `gemini_answer`, `deepseek_answer`).

- Start a **new chat** for every question.
- Turn **off web search / browsing** if the app allows it.
- You don't have to do all apps — empty columns are skipped.

Save the file with the same name (keep it as CSV), then run (after the judge quota resets):

```bash
python chatapps/score_sheet.py
```

Results go to `results/metrics/chatapp_metrics.json`, reported separately from the main benchmark.
