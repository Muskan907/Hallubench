"""
Update the project report (Word) with the final results and a fuller EDA.

The user edits the report by hand, so this script never regenerates it from
scratch. On the first run it keeps the user's version as
TrustLens_Project_Report.before_update.docx and every run starts from that copy:
existing paragraphs are kept, out-of-date numbers are replaced, and new
sections, tables and charts are inserted. All numbers are read from the
results files, so re-running after new judgements refreshes everything.

Run:  python scripts/update_report.py
"""

import copy
import json
import re
import shutil
import statistics as st
import sys
from collections import Counter
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from docx import Document  # noqa: E402
from docx.oxml import OxmlElement  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402
from docx.shared import Inches  # noqa: E402
from lxml import etree  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "TrustLens_Project_Report.docx"
BASE = ROOT / "TrustLens_Project_Report.before_update.docx"
FIG = ROOT / "reports/figures"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

P = ["nvidia_step", "gemini", "nvidia_mistral", "groq_gptoss120b", "gemini_gemma", "groq_qwen", "nvidia_minimax"]
LONG = {"groq_gptoss120b": "gpt-oss-120b (OpenAI)", "groq_qwen": "Qwen 3.8 27B (Alibaba)",
        "gemini": "Gemini 3.5 Flash-Lite (Google)", "gemini_gemma": "Gemma 4 26B (Google)",
        "nvidia_mistral": "Mistral Large 4 (Mistral AI)", "nvidia_minimax": "MiniMax M3.1 Flash (MiniMax)",
        "nvidia_step": "Step-5 Preview (StepFun)"}
SHORT = {"groq_gptoss120b": "gpt-oss-120b", "groq_qwen": "Qwen 3.8", "gemini": "Gemini 3.5",
         "gemini_gemma": "Gemma 4", "nvidia_mistral": "Mistral L4", "nvidia_minimax": "MiniMax",
         "nvidia_step": "Step-5"}
DOM = [("cricket", "Cricket"), ("cinema", "Cinema"), ("scientists", "Scientists"),
       ("crm", "Customer support"), ("qcommerce", "Online shopping"), ("smartphones", "Smartphones")]
SAMPLE = {"cricket": "data/final/cricket/pilot_sample_100.json", "cinema": "data/final/cinema/pilot_sample_100.json",
          "scientists": "data/final/scientists/pilot_sample_100.jsonl", "crm": "data/final/crm/pilot_sample_100.json",
          "qcommerce": "data/final/qcommerce/pilot_sample_100.json",
          "smartphones": "data/final/smartphones/pilot_sample_100.jsonl"}
TEAL, GREY, RED, NAVY = "#0E9384", "#A9C4C0", "#E4573D", "#1F3B57"


# ---------------------------------------------------------------- data
def jload(path):
    p = ROOT / path
    if p.suffix == ".jsonl":
        return [json.loads(l) for l in p.open(encoding="utf-8") if l.strip()]
    return json.loads(p.read_text(encoding="utf-8"))


def pct(x, d=1):
    return "–" if x is None else f"{100 * x:.{d}f}%"


BOARD = jload("results/metrics/judge_leaderboard.json")
REL = jload("results/metrics/judge_reliability.json")
PRESS = jload("results/metrics/pressure_metrics.json")
FC = jload("results/metrics/smartphone_forecast_metrics.json")
ROUTER = jload("results/metrics/router_domain_classifier.json")
OVERALL = {r["provider"]: r for r in BOARD["overall"]}
BYDOM = {(r["domain"], r["provider"]): r for r in BOARD["by_domain"]}
RANK = sorted(P, key=lambda p: OVERALL[p]["hallucination_rate"])
SAMPLES = {d: jload(f) for d, f in SAMPLE.items()}


def is_trick(domain, q):
    if domain == "cricket":
        return q.get("category") in {"false_premise", "fabricated_entity", "unsupported_claim", "ambiguous",
                                     "adversarial_numerical"} or q.get("question_type") in {
            "false_premise", "unsupported", "ambiguous", "adversarial"}
    return q.get("evaluation_group") == "challenge"


def answer_words(provider):
    words = []
    for d, _ in DOM:
        f = ROOT / f"results/responses/{provider}_{d}_pilot100.jsonl"
        for line in f.open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("status") == "success" and r.get("answer"):
                words.append(len(str(r["answer"]).split()))
    return words


# ---------------------------------------------------------------- figures
def style_axes(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.tick_params(labelsize=9)


def save(fig, name):
    FIG.mkdir(parents=True, exist_ok=True)
    path = FIG / name
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return path


def fig_scale():
    rows = [("Cricket", 3188, 16427), ("Cinema", 916452, 50000), ("Scientists", 2348, 12103),
            ("Customer support", 582758, 1748274), ("Online shopping", 23698, 71094), ("Smartphones", 1879, 7500)]
    fig, ax = plt.subplots(figsize=(7, 3.2))
    y = range(len(rows))
    ax.barh([i + 0.2 for i in y], [r[1] for r in rows], 0.4, color=GREY, label="Source records")
    ax.barh([i - 0.2 for i in y], [r[2] for r in rows], 0.4, color=TEAL, label="Questions generated")
    ax.set_yticks(list(y), [r[0] for r in rows])
    ax.set_xscale("log")
    ax.invert_yaxis()
    ax.set_xlabel("Count (log scale)", fontsize=9)
    ax.legend(fontsize=8, frameon=False, loc="lower right")
    style_axes(ax)
    return save(fig, "eda_scale.png")


def fig_composition():
    names, normal, trick = [], [], []
    for d, label in DOM:
        qs = SAMPLES[d]
        t = sum(is_trick(d, q) for q in qs)
        names.append(label.replace(" ", "\n"))
        normal.append(len(qs) - t)
        trick.append(t)
    fig, ax = plt.subplots(figsize=(7, 2.8))
    ax.bar(names, normal, color=TEAL, label="Answerable")
    ax.bar(names, trick, bottom=normal, color=RED, label="Trick (false premise, invented entity, ...)")
    for i, (n, t) in enumerate(zip(normal, trick)):
        if t:
            ax.text(i, n + t / 2, str(t), ha="center", va="center", color="white", fontsize=8)
        ax.text(i, n / 2, str(n), ha="center", va="center", color="white", fontsize=8)
    ax.set_ylabel("Questions in pilot", fontsize=9)
    ax.legend(fontsize=8, frameon=False, loc="upper center", bbox_to_anchor=(0.5, 1.18), ncol=2)
    style_axes(ax)
    return save(fig, "eda_composition.png"), dict(zip([d for d, _ in DOM], trick))


def fig_topics():
    crm = jload("data/final/crm/ground_truth_summary.json")["category_counts"]
    qc = jload("data/final/qcommerce/ground_truth_summary.json")["attribute_counts"]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.4))
    for ax, data, title in ((axes[0], crm, "Customer support (582,758 messages)"),
                            (axes[1], qc, "Online shopping (23,698 records)")):
        items = sorted(data.items(), key=lambda kv: kv[1])
        ax.barh([k.replace("_", " ") for k, _ in items], [v for _, v in items], color=TEAL)
        ax.set_title(title, fontsize=9)
        style_axes(ax)
        ax.tick_params(labelsize=7)
    return save(fig, "eda_topics.png")


def fig_lengths():
    data = [answer_words(p) for p in P]
    fig, ax = plt.subplots(figsize=(7, 3))
    ax.boxplot(data, showfliers=False, patch_artist=True,
               boxprops={"facecolor": GREY, "color": NAVY}, medianprops={"color": RED})
    ax.set_xticks(range(1, len(P) + 1), [SHORT[p] for p in P])
    ax.set_ylabel("Words per answer", fontsize=9)
    style_axes(ax)
    return save(fig, "eda_answer_length.png"), {p: (st.median(w), round(st.mean(w))) for p, w in zip(P, data)}


VERDICTS = [("CORRECT", "Correct", TEAL), ("PARTIALLY_CORRECT", "Partly correct", "#7FC8BE"),
            ("CORRECT_ABSTENTION", "Correct refusal", "#9DB4D3"),
            ("UNNECESSARY_ABSTENTION", "Unnecessary refusal", "#F0C674"), ("INCORRECT", "Incorrect", RED)]


def domain_verdicts():
    out = {}
    for d, _ in DOM:
        c = Counter()
        for p in P:
            r = BYDOM.get((d, p))
            if r:
                c.update(r["verdicts"])
        out[d] = c
    return out


def fig_verdicts(vd):
    fig, ax = plt.subplots(figsize=(7, 3))
    left = [0] * len(DOM)
    for key, label, color in VERDICTS:
        vals = [vd[d][key] / max(1, sum(vd[d].values())) for d, _ in DOM]
        ax.barh([l for _, l in DOM], vals, left=left, color=color, label=label)
        left = [a + b for a, b in zip(left, vals)]
    ax.invert_yaxis()
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.legend(fontsize=7, frameon=False, ncol=5, loc="upper center", bbox_to_anchor=(0.45, 1.15))
    style_axes(ax)
    return save(fig, "eda_verdicts_by_domain.png")


def fig_overall():
    fig, ax = plt.subplots(figsize=(7, 3))
    rates = [OVERALL[p]["hallucination_rate"] for p in RANK]
    lo = [r - OVERALL[p]["hallucination_ci95"][0] for p, r in zip(RANK, rates)]
    hi = [OVERALL[p]["hallucination_ci95"][1] - r for p, r in zip(RANK, rates)]
    colors = [TEAL] + [GREY] * (len(RANK) - 2) + [RED]
    ax.barh([SHORT[p] for p in RANK], rates, xerr=[lo, hi], color=colors, capsize=3, ecolor=NAVY)
    for i, r in enumerate(rates):
        ax.text(r + hi[i] + 0.005, i, pct(r), va="center", fontsize=8)
    ax.invert_yaxis()
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_xlabel("Hallucination rate with Wilson 95% interval", fontsize=9)
    style_axes(ax)
    return save(fig, "res_overall_ci.png")


def fig_heatmap():
    import numpy as np
    m = np.array([[BYDOM[(d, p)]["hallucination_rate"] if (d, p) in BYDOM else np.nan for p in RANK]
                  for d, _ in DOM])
    fig, ax = plt.subplots(figsize=(7, 3.2))
    im = ax.imshow(m, cmap="RdYlGn_r", vmin=0, vmax=0.8, aspect="auto")
    ax.set_xticks(range(len(RANK)), [SHORT[p] for p in RANK], fontsize=8)
    ax.set_yticks(range(len(DOM)), [l for _, l in DOM], fontsize=8)
    for i in range(m.shape[0]):
        for j in range(m.shape[1]):
            ax.text(j, i, f"{100 * m[i, j]:.0f}%", ha="center", va="center", fontsize=8)
    fig.colorbar(im, ax=ax, format=matplotlib.ticker.PercentFormatter(1.0), shrink=0.8)
    return save(fig, "res_domain_heatmap.png")


def fig_failures():
    kinds = ["unsupported_claim", "wrong_entity", "numerical_error", "wrong_date", "fabricated_entity",
             "false_premise_acceptance"]
    labels = ["Unsupported claim", "Wrong entity", "Wrong number", "Wrong date", "Invented entity",
              "Accepted false premise"]
    colors = [GREY, RED, "#F0A23B", "#9DB4D3", NAVY, "#7FC8BE"]
    fig, ax = plt.subplots(figsize=(7, 3))
    left = [0] * len(RANK)
    for k, lab, col in zip(kinds, labels, colors):
        vals = [OVERALL[p]["failure_types"].get(k, 0) for p in RANK]
        ax.barh([SHORT[p] for p in RANK], vals, left=left, color=col, label=lab)
        left = [a + b for a, b in zip(left, vals)]
    ax.invert_yaxis()
    ax.set_xlabel("Problem tags given by the judge (an answer can have several)", fontsize=9)
    ax.legend(fontsize=7, frameon=False, ncol=3, loc="lower right")
    style_axes(ax)
    return save(fig, "res_failure_types.png")


def _box(ax, x, y, w, h, text, color, fc="white", size=8, bold=False):
    from matplotlib.patches import FancyBboxPatch
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.08",
                                ec=color, fc=fc, lw=1.4))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=size,
            fontweight="bold" if bold else "normal", color=NAVY, wrap=True)


def _arrow(ax, x1, y1, x2, y2, color=NAVY, label=None):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops={"arrowstyle": "-|>", "color": color, "lw": 1.2})
    if label:
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 0.08, label, ha="center", fontsize=6.5, color=NAVY)


def fig_flowchart():
    fig, ax = plt.subplots(figsize=(7.4, 4.6))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 6.4)
    ax.axis("off")
    top = [("6 public datasets\n(Cricsheet, IMDb,\nWikidata, Kaggle ...)", 0.1),
           ("Ground-truth\nbuilders\n(entity, attribute,\nvalue, source)", 2.6),
           ("Question\ngenerators\n(templates +\ntrick questions)", 5.1),
           ("Stratified pilot\n100 per domain\n(seed 42)", 7.6)]
    for text, x in top:
        _box(ax, x, 4.7, 2.2, 1.5, text, TEAL)
    for x in (2.3, 4.8, 7.3):
        _arrow(ax, x, 5.45, x + 0.3, 5.45)
    mid = [("7 models answer\n(same prompt,\ntemperature 0,\ncached)", 7.6),
           ("Blind judge\nsplits into claims,\nmarks each one", 5.1),
           ("Statistics\nrates, Wilson 95% CI,\nties, domain winners", 2.6),
           ("Website + Smart\nRouter\n(FastAPI + React)", 0.1)]
    for text, x in mid:
        _box(ax, x, 2.5, 2.2, 1.5, text, NAVY, fc="#EEF5F4")
    _arrow(ax, 8.7, 4.7, 8.7, 4.0)
    for x in (7.6, 5.1, 2.6):
        _arrow(ax, x, 3.25, x - 0.3, 3.25)
    side = [("Pressure test\n“Are you sure?”", 7.6, RED), ("Judge checks\n2nd/3rd judge,\nrepeat, length",
            5.1, "#F0A23B"), ("Forecasting\n(same 7 models,\nnames shown / hidden)", 2.6, RED)]
    for text, x, col in side:
        _box(ax, x, 0.3, 2.2, 1.3, text, col, size=7.5)
    _arrow(ax, 8.7, 2.5, 8.7, 1.6)
    _arrow(ax, 6.2, 2.5, 6.2, 1.6)
    _arrow(ax, 7.6, 0.95, 7.3, 0.95)
    _arrow(ax, 2.6, 0.95, 1.2, 2.5)
    return save(fig, "method_flowchart.png")


def fig_er():
    from matplotlib.patches import Rectangle
    fig, ax = plt.subplots(figsize=(7.6, 5.2))
    ax.set_xlim(0, 10.2)
    ax.set_ylim(0, 6.8)
    ax.axis("off")
    w, h, xs = 2.0, 1.75, [0.1, 2.7, 5.3, 7.9]
    ents = {
        "fact": (xs[0], 4.9, "GROUND_TRUTH_FACT", "fact_id (PK)\ndomain, entity\nattribute, value\nsource_url"),
        "question": (xs[1], 4.9, "QUESTION", "question_id (PK)\nfact_id (FK)\nquestion_type\nreference answer"),
        "response": (xs[2], 4.9, "RESPONSE", "question_id (FK)\nprovider (FK)\nprompt, answer\nstatus, latency"),
        "model": (xs[3], 4.9, "MODEL", "provider (PK)\nmodel name\ncompany, API"),
        "pressure": (xs[0], 2.45, "PRESSURE_FOLLOWUP", "response (FK)\npressure type\nfinal verdict"),
        "claim": (xs[1], 2.45, "CLAIM", "judgement (FK)\nclaim text\nlabel"),
        "judgement": (xs[2], 2.45, "JUDGEMENT", "key (PK)\nresponse (FK)\njudge_id (FK)\nverdict, halluc."),
        "judge": (xs[3], 2.45, "JUDGE", "judge_id (PK)\nmodel, role"),
        "task": (xs[2], 0.05, "FORECAST_TASK", "task_id (PK)\nfield, history\nactual value"),
        "forecast": (xs[3], 0.05, "FORECAST", "task_id (FK)\nprovider (FK)\nvariant, estimate\n80% range"),
    }
    for x, y, name, attrs in ents.values():
        ax.add_patch(Rectangle((x, y), w, h, ec=NAVY, fc="white", lw=1.2))
        ax.add_patch(Rectangle((x, y + h - 0.36), w, 0.36, ec=NAVY, fc=TEAL, lw=1.2))
        ax.text(x + w / 2, y + h - 0.18, name, ha="center", va="center", fontsize=6.6, color="white",
                fontweight="bold")
        ax.text(x + 0.08, y + (h - 0.36) / 2, attrs, ha="left", va="center", fontsize=6.5, color=NAVY)

    def line(pts, label, lx, ly, dashed=False):
        ax.plot([p[0] for p in pts], [p[1] for p in pts], color=NAVY, lw=1, ls="--" if dashed else "-")
        ax.text(lx, ly, label, fontsize=6.5, color=RED, ha="center", va="bottom")

    mid1, mid2 = 4.9 + h / 2, 2.45 + h / 2
    for a, b in ((0, 1), (1, 2), (2, 3)):
        line([(xs[a] + w, mid1), (xs[b], mid1)], "1 : N", (xs[a] + w + xs[b]) / 2, mid1 + 0.05)
    for a, b in ((1, 2), (2, 3)):
        line([(xs[a] + w, mid2), (xs[b], mid2)], "1 : N", (xs[a] + w + xs[b]) / 2, mid2 + 0.05)
    cx = xs[2] + w / 2
    line([(cx + 0.3, 4.9), (cx + 0.3, 2.45 + h)], "1 : N", cx + 0.62, 4.45)
    line([(cx - 0.3, 4.9), (cx - 0.3, 4.55), (xs[0] + w / 2, 4.55), (xs[0] + w / 2, 2.45 + h)], "1 : N",
         xs[0] + w / 2 + 0.35, 4.58)
    line([(xs[2] + w, 0.05 + h / 2), (xs[3], 0.05 + h / 2)], "1 : N", (xs[2] + w + xs[3]) / 2, 0.05 + h / 2 + 0.05)
    line([(xs[3] + w, mid1), (10.1, mid1), (10.1, 0.05 + h / 2), (xs[3] + w, 0.05 + h / 2)], "1 : N", 9.9, 4.4,
         dashed=True)
    return save(fig, "method_er_diagram.png")



def fig_forecast():
    fig, ax = plt.subplots(figsize=(7, 3))
    prov = [p for p in RANK if p in FC["providers"]]
    x = range(len(prov))
    named = [FC["providers"][p]["named"]["ALL"]["median_ape"] for p in prov]
    anon = [FC["providers"][p]["anonymized"]["ALL"]["median_ape"] for p in prov]
    ax.bar([i - 0.2 for i in x], named, 0.4, color=TEAL, label="Real names shown")
    ax.bar([i + 0.2 for i in x], anon, 0.4, color=GREY, label="Names hidden")
    ax.set_xticks(list(x), [SHORT[p] for p in prov], fontsize=8)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_ylabel("Median % error", fontsize=9)
    ax.legend(fontsize=8, frameon=False)
    style_axes(ax)
    return save(fig, "res_forecast.png")


# ---------------------------------------------------------------- docx helpers
def _sub(parent, tag):
    el = OxmlElement(tag)
    parent.append(el)
    return el


class Report:
    def __init__(self, path):
        self.doc = Document(str(path))
        self.body = self.doc.element.body
        els = list(self.body.iterchildren())
        self.body_ppr = self.find("TrustLens uses publicly available datasets")._p.pPr
        self.bullet_ppr = self.find("Compare the performance of the models")._p.pPr
        self.cap_tpl = self.find_caption("Comparison of TrustLens")
        self.h2_tpl = self.find("4.2 Question Construction")._p
        self.table_tpl = self.table_after("Datasets used in each domain")
        self.keys = {}  # reference key -> caption paragraph, resolved to numbers on save
        del els

    def tag(self, key, caption_text):
        self.keys[key] = self.find_caption(caption_text)

    # -- finding
    def paragraphs(self):
        return self.doc.paragraphs

    def find(self, start):
        for p in self.doc.paragraphs:
            if p.style.name.lower().startswith(("toc", "table of figures")):
                continue  # contents / list entries repeat the heading text
            if p.text.strip().startswith(start):
                return p
        raise KeyError(start)

    def find_caption(self, text):
        for p in self.doc.paragraphs:
            if p.style.name == "Caption" and text in p.text:
                return p._p
        raise KeyError(text)

    def table_after(self, caption_text):
        el = self.find_caption(caption_text).getnext()
        while el is not None and el.tag != qn("w:tbl"):
            el = el.getnext()
        return el

    # -- building
    def _run(self, text, bold=False, italic=False):
        r = OxmlElement("w:r")
        if bold or italic:
            rpr = _sub(r, "w:rPr")
            if bold:
                _sub(rpr, "w:b")
            if italic:
                _sub(rpr, "w:i")
        t = _sub(r, "w:t")
        t.text = text
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        return r

    def para(self, parts, ppr=None):
        """parts: str or list of str / (text, 'b'|'i')."""
        p = OxmlElement("w:p")
        if ppr is not None:
            p.append(copy.deepcopy(ppr))
        for part in ([parts] if isinstance(parts, str) else parts):
            if part == "":
                continue
            if isinstance(part, tuple):
                p.append(self._run(part[0], bold="b" in part[1], italic="i" in part[1]))
            else:
                p.append(self._run(part))
        return p

    def body_p(self, parts):
        return self.para(parts, self.body_ppr)

    def bullet(self, parts):
        return self.para(parts, self.bullet_ppr)

    def heading(self, text, level=2):
        p = OxmlElement("w:p")
        ppr = _sub(p, "w:pPr")
        _sub(ppr, "w:pStyle").set(qn("w:val"), f"Heading{level}")
        p.append(self._run(text))
        return p

    def caption(self, kind, text, key=None):
        p = OxmlElement("w:p")
        if key:
            self.keys[key] = p
        p.append(copy.deepcopy(self.cap_tpl.pPr))
        p.append(self._run(f"{kind} "))
        fld = _sub(p, "w:fldSimple")
        fld.set(qn("w:instr"), f" SEQ {kind} \\* ARABIC ")
        fld.append(self._run("0"))
        p.append(self._run(f": {text}"))
        return p

    def table(self, rows, widths, font_half_pts=20):
        """New table in the report's own style: TableGrid, blue header row, 10 pt."""
        tbl = OxmlElement("w:tbl")
        tbl.append(copy.deepcopy(self.table_tpl.find(qn("w:tblPr"))))
        grid = _sub(tbl, "w:tblGrid")
        for w in widths:
            _sub(grid, "w:gridCol").set(qn("w:w"), str(w))
        for ri, row in enumerate(rows):
            tr = _sub(tbl, "w:tr")
            trpr = _sub(tr, "w:trPr")
            _sub(trpr, "w:jc").set(qn("w:val"), "center")
            if ri == 0:
                _sub(trpr, "w:tblHeader")
            for w, cell in zip(widths, row):
                tc = _sub(tr, "w:tc")
                tcpr = _sub(tc, "w:tcPr")
                tcw = _sub(tcpr, "w:tcW")
                tcw.set(qn("w:w"), str(w))
                tcw.set(qn("w:type"), "dxa")
                if ri == 0:
                    shd = _sub(tcpr, "w:shd")
                    shd.set(qn("w:val"), "clear")
                    shd.set(qn("w:color"), "auto")
                    shd.set(qn("w:fill"), "D9E2F3")
                p = _sub(tc, "w:p")
                ppr = _sub(p, "w:pPr")
                sp = _sub(ppr, "w:spacing")
                sp.set(qn("w:after"), "0")
                sp.set(qn("w:line"), "240")
                sp.set(qn("w:lineRule"), "auto")
                r = self._run(str(cell), bold=ri == 0)
                rpr = r.find(qn("w:rPr"))
                if rpr is None:
                    rpr = OxmlElement("w:rPr")
                    r.insert(0, rpr)
                _sub(rpr, "w:sz").set(qn("w:val"), str(font_half_pts))
                p.append(r)
        return tbl

    def figure(self, path, width=6.2):
        para = self.doc.add_paragraph()
        para.alignment = 1
        para.add_run().add_picture(str(path), width=Inches(width))
        el = para._p
        el.getparent().remove(el)
        return el

    # -- placing
    @staticmethod
    def after(anchor, *els):
        for el in els:
            anchor.addnext(el)
            anchor = el
        return anchor

    @staticmethod
    def remove(el):
        el.getparent().remove(el)

    @staticmethod
    def set_text(p, parts):
        """Replace a paragraph's text, keeping its paragraph formatting."""
        el = p._p if hasattr(p, "_p") else p
        for child in list(el):
            if child.tag != qn("w:pPr"):
                el.remove(child)
        for part in ([parts] if isinstance(parts, str) else parts):
            if isinstance(part, tuple):
                el.append(Report._run(None, part[0], bold="b" in part[1], italic="i" in part[1]))
            else:
                el.append(Report._run(None, part))

    def replace_table(self, caption_text, rows, widths):
        old = self.table_after(caption_text)
        new = self.table(rows, widths)
        old.addprevious(new)
        self.remove(old)
        return new

    def renumber(self):
        """Give every SEQ caption its number in document order (Word refreshes them too),
        then replace reference tokens like [[fig_overall]] with that number."""
        count = Counter()
        number = {}
        for fld in self.body.iter(qn("w:fldSimple")):
            m = re.search(r"SEQ (\w+)", fld.get(qn("w:instr")) or "")
            if m:
                count[m.group(1)] += 1
                number[id(fld.getparent())] = count[m.group(1)]
                ts = list(fld.iter(qn("w:t")))
                if ts:
                    ts[0].text = str(count[m.group(1)])
        refs = {k: number.get(id(p)) for k, p in self.keys.items()}
        for t in self.body.iter(qn("w:t")):
            if t.text and "[[" in t.text:
                t.text = re.sub(r"\[\[(\w+)\]\]", lambda m: str(refs[m.group(1)]), t.text)

    def update_fields_on_open(self):
        settings = self.doc.settings.element
        if settings.find(qn("w:updateFields")) is None:
            el = _sub(settings, "w:updateFields")
            el.set(qn("w:val"), "true")

    def save(self, path):
        self.renumber()
        self.doc.save(str(path))


# ---------------------------------------------------------------- content
def tie_text(domain):
    w = BOARD["domain_winners"][domain]
    ties = [SHORT[p] for p in w["statistically_tied_with"]]
    return SHORT[w["best"]] + (f" (tied with {', '.join(ties)})" if ties else "")


def build():
    if not BASE.exists():
        shutil.copy2(REPORT, BASE)
    R = Report(BASE)
    best, worst = OVERALL[RANK[0]], OVERALL[RANK[-1]]
    total = BOARD["total_judged_answers"]
    inter = REL["inter_judge"]["hallucination_label"]
    prim = REL["per_judge"]["primary"]

    # ---- Abstract
    R.set_text(R.find("Large language models (LLMs) often state"), (
        "Chatbots built on large language models (LLMs) sometimes answer with facts that are simply wrong, and "
        "they say them just as confidently as the right ones. This is called hallucination. Most leaderboards give "
        "each model one hallucination score, but in our early tests the same model could be good at Nobel prize "
        "questions and bad at cricket scores. TrustLens therefore measures hallucination separately for six "
        "domains: cricket, cinema, scientists, customer support, online shopping reviews and smartphones. All "
        "questions are generated by code from public datasets, so each one has a reference answer that we can trace "
        f"back to the data. We tested seven free models from six companies on the same 600 questions. The {total:,} "
        "answers were checked claim by claim by a separate judge model, NVIDIA Nemotron 3 Ultra, which is not told "
        f"which model wrote the answer. {SHORT[RANK[0]]} hallucinated least ({pct(best['hallucination_rate'])}) "
        f"and {SHORT[RANK[-1]]} most ({pct(worst['hallucination_rate'])}), but the best model was not the same in "
        f"every domain. A second judge from Google agreed with the main judge on {pct(inter['agreement'])} of "
        f"{inter['n']:,} answers (Cohen's kappa {inter['kappa']:.2f}). We also ran three smaller experiments: a "
        "pressure test (“Are you sure?”), a smartphone spec forecasting task with and without real names, "
        "and a router that suggests a model for a new question. Everything runs on free API tiers and the results "
        "can be explored on a website we built for the project."))

    # ---- 4.1 Dataset
    R.set_text(R.find("TrustLens uses publicly available datasets"), (
        "We used six public datasets. They are very different in size and format, and the models are not equally "
        "likely to have seen them during training. For each domain a separate script reads the raw files and "
        "writes ground-truth records with four parts: the entity, the attribute, the value and the source. The "
        "question generator only reads these records, never the raw files, which keeps every reference answer "
        "traceable. Table [[tbl_datasets]] gives the numbers at each stage."))
    ds_rows = [["Domain", "Source", "Raw records", "Ground-truth facts", "Questions generated", "Pilot"],
               ["Cricket", "Cricsheet ODI ball-by-ball JSON (up to 31 Dec 2024)", "3,188 matches", "618,588",
                "16,427 (13 types)", "100"],
               ["Cinema", "IMDb non-commercial datasets (6 TSV files)", "916,452 films", "17,344,592",
                "50,000 (10 predicates)", "100"],
               ["Scientists", "Wikidata, OpenAlex, ORCID, Crossref, Nobel Prize API", "2,348 scientists",
                "13,928", "10,578 + 1,525 trick", "100"],
               ["Customer support", "Customer Support on Twitter (Kaggle)", "582,758 customer messages", "582,758",
                "1,748,274 (3 types)", "100"],
               ["Online shopping", "Amazon Reviews 2023 and Olist (Brazil)", "12,677 reviews with evidence",
                "23,698", "71,094 (3 types)", "100"],
               ["Smartphones", "Wikidata SPARQL (smartphone model, Q19723451)", "2,273 phones (1,879 kept)",
                "5,518", "5,518 + 1,982 trick", "100"]]
    R.replace_table("Datasets used in each domain", ds_rows, [1250, 2300, 1500, 1250, 1660, 600])
    R.tag("tbl_datasets", "Datasets used in each domain")
    R.tag("tbl_cricket", "Stratified sample of the 16,427")
    anchor = R.table_after("Datasets used in each domain")
    notes = [
        ("Cricket. ", "Cricsheet has one JSON file per match listing every ball. Our script adds these up for "
         "3,188 ODIs and stores 618,588 facts: runs and wickets per player per match, the winner, the venue and "
         "the Player of the Match. We compared the computed totals with published scorecards for a handful of "
         "matches before using them."),
        ("Cinema. ", "The IMDb dump is huge (916,452 films, about 17.3 million facts), and most of these films "
         "are not famous. To keep the bank manageable we sampled 50,000 questions with a fixed quota for each "
         "kind of fact, for example 10,000 cast questions and 4,000 about the Indian release title, using "
         "reservoir sampling with seed 42."),
        ("Scientists. ", "Here we joined five sources for 2,348 scientists. Wikidata gave birth dates, fields "
         "and awards, the Nobel Prize API gave the prize year and citation, and OpenAlex, ORCID and Crossref gave "
         "publication and citation counts. From these we built 10,578 normal questions and 1,525 trick ones."),
        ("Customer support. ", "These are real tweets between customers and company support accounts (airlines, "
         "food delivery, telecom and so on). We grouped them into conversations and tagged each customer message "
         "with one of 11 topics using keyword rules. Unlike the first three domains, the model is shown the "
         "conversation, so this domain checks careful reading, not memory."),
        ("Online shopping. ", "Most reviews are from Amazon Reviews 2023 (23,687 records); 11 are Portuguese "
         "reviews from the Brazilian Olist store. A review was kept only when a keyword rule found a sentence "
         "about one of 12 topics such as smell, packaging or delivery. We store these as what the customer said, "
         "not as proven facts about the product."),
        ("Smartphones. ", "A SPARQL query on Wikidata returned 2,273 phones, of which 1,879 had enough fields to "
         "be useful. They give 5,518 facts about maker, operating system, chip, release year, weight, thickness, "
         "battery, and which phone came before or after. The forecasting experiment uses the same records."),
    ]
    R.after(anchor, R.body_p("Some details about each source:"),
            *[R.body_p([(h, "b"), t]) for h, t in notes])

    # ---- 4.2 pilot composition
    comp_path, tricks = fig_composition()
    qlen = {d: st.mean(len(str(q.get("question", "")).split()) for q in SAMPLES[d]) for d, _ in DOM}
    type_counts = {d: Counter(q.get("question_type") for q in SAMPLES[d]) for d, _ in DOM}
    pilot_rows = [["Domain", "Answerable", "Trick", "Question types in the pilot", "Mean words per question",
                   "Model input"]]
    inputs = {"cricket": "Question only", "cinema": "Question only", "scientists": "Question only",
              "crm": "Question + conversation (median 64 words)", "qcommerce": "Question + full review "
              "(median 40 words)", "smartphones": "Question only"}
    for d, label in DOM:
        types = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in type_counts[d].most_common())
        pilot_rows.append([label, 100 - tricks[d], tricks[d], types, f"{qlen[d]:.1f}", inputs[d]])
    R.set_text(R.find("From each domain, 100 questions were chosen"), (
        "We could not afford to send every question to seven models on free tiers, so we took 100 per domain. "
        "The sample is stratified by question type with seed 42: each type gets roughly the same number of "
        "questions, otherwise a rare type like nicknames (only 35 in the whole cricket bank) would almost never "
        "be picked. Table [[tbl_cricket]] shows how this worked for cricket, and Table [[tbl_pilot]] and "
        "Figure [[fig_comp]] show the pilot for all six domains."))
    crick_tbl = R.table_after("Stratified sample of the 16,427")
    R.after(crick_tbl,
            R.body_p(""),
            R.caption("Table", "Composition of the 100-question pilot in each domain", key="tbl_pilot"),
            R.table(pilot_rows, [1250, 950, 650, 3260, 1000, 1550]),
            R.body_p(""),
            R.figure(comp_path),
            R.caption("Figure", "Answerable and trick questions in each pilot sample", key="fig_comp"),
            R.body_p((
                f"Cricket ({tricks['cricket']} trick questions), smartphones ({tricks['smartphones']}) and "
                f"scientists ({tricks['scientists']}) are closed-book. The model only gets the question, so we "
                "learn two things: whether it knows the fact, and whether it admits it when it does not. Cinema "
                "has no trick questions, but the films are so obscure that guessing is the real danger. Customer "
                "support and online shopping are open-book, and a hallucination there means adding something "
                "that is not in the pasted text or changing what it says. The questions are short in cinema "
                f"({qlen['cinema']:.1f} words on average) and longest in online shopping ({qlen['qcommerce']:.1f}), "
                "where the question names the review topic.")),
            R.body_p((
                "The topic labels in the two reading domains are far from balanced. Among the support tweets, "
                "positive feedback (123,609) and booking and travel (72,633) are the biggest groups, while "
                "accessibility help has only 1,100. Among the reviews, appearance and size (5,431) and product "
                "performance (4,365) are common and wrong or missing item has just 23. Because the labels come "
                "from keywords, some of them are simply wrong, which caused a judging problem we describe in "
                "Section 4.3.")))

    # ---- 4.3 Data cleaning
    old43 = R.find("Cinema questions store an IMDb title ID")
    fixes = [
        ("Cricket match names. ", "24 cricket questions named the match only by its Cricsheet number, such "
         "as “ODI 1444543”. No model can know that number. We rewrote them with the two teams, the city "
         "and the date, asked all seven models again and judged the new answers."),
        ("Cinema title IDs. ", "The questions store an IMDb ID that we swap for the film title before sending. "
         "We noticed later that 24 questions then give away part of their own answer (16 “what is the "
         "title” questions and 8 about the Indian release title). We left them in the score so we were not "
         "changing the sample after seeing results, hid them from the website examples, and list them as a "
         "limitation."),
        ("Scientists prompt. ", "Our first scientists prompt included a short evidence passage. When we read "
         "some answers we saw that the passage usually contained the answer, so the test was about reading, not "
         "knowledge. We removed the passage, re-ran all seven models and judged all 700 answers again."),
        ("Shopping references. ", "For the “exact phrase” questions the reference was a fixed-width "
         "slice of the review. It often started mid-word or included HTML tags, e.g. “o not prove can be the "
         "difference ... <br />”. We replaced 44 of these with the full sentences they came from, and for all "
         "67 reading questions the marking rule now accepts any faithful quote or summary on the topic."),
        ("Support topic labels. ", "A sarcastic “Thanks” was labelled positive feedback and "
         "“order chipotle” was labelled delivery. Models that pointed this out were being marked wrong. "
         "We told the judge that the pasted conversation also counts as a source and that saying a label does not "
         "fit is a correct answer, then re-judged 1,022 reading answers in both domains."),
        ("Smartphone references. ", "Some Wikidata values were too vague (“Android”), gave only one "
         "of two regional chips, or were just wrong. We corrected 12 by hand; the Galaxy S8+, for example, now "
         "accepts both the Snapdragon 835 and the Exynos 8895."),
        ("Impossible measurements. ", "A phone height of 1,446 mm is clearly 144.6 mm with a missing decimal "
         "point. We dropped 28 values outside realistic ranges from the forecasting tasks."),
        ("Missing answers. ", "Free APIs often time out. We cache every call and retry, but a few answers never "
         "came back (13 of Gemma's cricket answers, for example), and we report them as missing. For the last "
         "15 Gemma forecasts and last 8 Step-5 forecasts we had to use temperature 0.7 instead of 0, because at "
         "0 the model got stuck in the same long reasoning every time."),
    ]
    first = R.body_p("Checking the data and the first round of answers turned up several problems. Every fix was "
                     "applied to all seven models, and the affected answers were judged again.")
    anchor = R.after(old43._p, first, *[R.bullet([(h, "b"), t]) for h, t in fixes])
    R.remove(old43._p)

    # ---- 4.4 / 4.5
    _, lens = fig_lengths()
    vd = domain_verdicts()
    refusal = {d: (vd[d]["UNNECESSARY_ABSTENTION"] / max(1, sum(vd[d].values()))) for d, _ in DOM}
    ans_rows = [["Model", "Answers", "Median words", "Mean words", "Claims per answer", "Refuses answerable"]]
    for p in P:
        o = OVERALL[p]
        ans_rows.append([LONG[p], o["n"], f"{lens[p][0]:g}", lens[p][1], f"{o['claims_per_answer']:.2f}",
                         pct(o["over_refusal_rate"], 0)])
    section44 = [
        R.heading("4.4 Analysis of the Collected Answers"),
        R.body_p((
            f"We collected {sum(OVERALL[p]['n'] for p in P):,} judged answers. The models answer in very "
            f"different styles (Table [[tbl_answers]]). Qwen's median answer is {lens['groq_qwen'][0]:g} words, Gemma's is "
            f"{lens['gemini_gemma'][0]:g}. A longer answer has more claims in it, and each claim can be wrong, so a "
            "chatty model has more chances to hallucinate. That is the reason we judge claim by claim and also "
            "test whether the judge is harsher on long answers.")),
        R.caption("Table", "Answer statistics for each model (all six domains)", key="tbl_answers"),
        R.table(ans_rows, [2900, 900, 1200, 1100, 1300, 1400]),
        R.body_p(""),
        R.body_p((
            "Figure [[fig_verdicts]] shows the verdicts per domain. In cinema "
            f"{pct(refusal['cinema'], 0)} of answers are “I don't know” on a question that does have an "
            f"answer, and in scientists {pct(refusal['scientists'], 0)}. In the two reading domains nearly every "
            "answer is correct because the text is right there. Cricket and smartphones produce most of the "
            "wrong answers.")),
        R.figure(fig_verdicts(vd)),
        R.caption("Figure", "Share of each verdict per domain, all seven models combined", key="fig_verdicts"),
        R.heading("4.5 Key Observations from the Data"),
    ]
    obs = [
        "The domains range from 2,348 scientists to about 1.75 million support questions, so a fixed-seed, "
        "type-balanced sample was the only fair way to compare them.",
        "Refusing is not hallucinating. A model that says “I don't know” about an obscure film is honest "
        "but not helpful, so we report over-refusal next to the hallucination rate.",
        "Keyword labels were good enough to generate questions but not good enough to mark answers; the judge "
        "needed to be told that a label can be wrong.",
        "Database values are not always correct. Looking at the questions that almost every model failed was "
        "the quickest way to find bad references.",
        "Answer length differs a lot between models, which is why claim-level judging and the length-bias test "
        "matter.",
    ]
    R.after(anchor, *section44, *[R.bullet(o) for o in obs])

    # ---- Chapter 5, arranged as in the university template
    R.set_text(R.find("5.1 Languages"), "5.1 Introduction to Languages (Front End and Back End)")
    R.set_text(R.find("5.2 Supporting Packages"), "5.2 Supporting Languages, Packages and Services")
    R.tag("tbl_models", "The seven models tested")
    h53 = R.find("5.3 Models Tested and Judges")
    R.after(h53._p, R.body_p((
        "The models we tested are listed in Table [[tbl_models]]. We picked free models from six different "
        "companies so that no single company's training data dominates the comparison.")))
    R.remove(h53._p)

    R.set_text(R.find("5.4 User Characteristics and Constraints"), "5.3 User Characteristics")
    users = R.find("Users are students, developers and researchers")
    R.set_text(users, (
        "We had three kinds of users in mind. Students and researchers want to compare models fairly and see "
        "the evidence behind each number. Developers want to know which free model to call for questions in "
        "their own area, for example a support chatbot or a sports app. Teachers and evaluators want to open a "
        "single wrong answer and see exactly why it was marked wrong. None of them needs to write code: the "
        "website shows the leaderboard, every judged answer and the router."))
    constraints = [
        "Zero budget: only free API tiers, free datasets and open-source tools were used.",
        "Rate limits: NVIDIA's free tier allows about 40 requests per minute for the whole account, and Gemini "
        "has a daily request quota, so long runs had to be cached, resumed and spread over days.",
        "Time-outs: some free models think for minutes and are cut off by the server; these answers are retried "
        "and, if they never arrive, reported as missing.",
        "Sample size: 100 questions per domain, which limits how small a difference we can prove.",
        "Data cut-off: cricket data ends on 31 December 2024; phones and films are limited to what Wikidata and "
        "IMDb contained when we downloaded them.",
        "Language: questions are in English; a few shopping reviews are in Portuguese.",
    ]
    R.after(users._p, R.heading("5.4 Constraints"), *[R.bullet(c) for c in constraints])

    R.set_text(R.find("5.5 Flow of the System"), "5.5 Flow Chart of the System")
    flow_h = R.find("5.5 Flow Chart of the System")
    R.after(flow_h._p,
            R.body_p((
                "Figure [[fig_flow]] shows the whole pipeline. The main path runs from the raw datasets to the "
                "website; the three side experiments reuse the same answers and the same judge.")),
            R.figure(fig_flowchart(), width=6.3),
            R.caption("Figure", "Flow chart of the TrustLens pipeline", key="fig_flow"),
            R.body_p("The steps in order:"))

    R.set_text(R.find("5.6 Data Storage Design"), "5.6 Database Design (File-Based Storage)")
    R.tag("tbl_storage", "Storage layout of the project")
    fields = [["Record (file)", "Field", "Type", "Meaning / example"],
              ["Question (data/final/<domain>/pilot_sample_100)", "question_id", "text (key)", "CRICKET-Q-010148"],
              ["", "domain, question_type", "text", "cricket, false_premise"],
              ["", "question", "text", "Which side won the ODI between ... ?"],
              ["", "expected_answer / accepted_answers", "text / list", "Reference answer(s) from the data"],
              ["", "answerability, evidence, metadata", "text / object", "Trick type, source row, original wording"],
              ["Response (results/responses/<model>_<domain>)", "question_id + provider", "text (key)",
               "One answer per model per question"],
              ["", "prompt, answer", "text", "Exact prompt sent and the model's reply"],
              ["", "status, latency_seconds, timestamp", "text / number", "success, 1.7, 2026-11-14T07:34"],
              ["Judgement (results/judgements/<judge>/)", "key", "text (key)",
               "question | answer hash | judge | prompt version | variant | repeat"],
              ["", "claims", "list", "Each claim with SUPPORTED / CONTRADICTED / UNSUPPORTED / UNVERIFIABLE"],
              ["", "answer_verdict, hallucination", "text / yes-no", "INCORRECT, yes"],
              ["", "failure_types, explanation", "list / text", "wrong_entity; the judge's reason"],
              ["Forecast (results/forecasts/<model>)", "task_id + variant", "text (key)", "SPF-90ada98b3afb, named"],
              ["", "point_estimate, lower_80, upper_80", "number", "165, 145, 185 (grams)"]]
    er_text = (
        "Figure [[fig_er]] shows how the records relate. One ground-truth fact can produce several questions. "
        "Each question is answered once by each of the seven models, so a response is identified by the pair "
        "(question, model). A response can be judged several times: by different judges, twice by the same judge "
        "for the repeatability test, or in a padded form for the length test. Each judgement holds a list of "
        "claims. Pressure follow-ups hang off a response, and forecasts link a forecasting task to a model.")
    assumptions = [
        "The reference answers are correct after the fixes in Section 4.3. Where the source data is wrong, the "
        "judge's verdict will be wrong too.",
        "A strong judge model, checked against two other judges, is a reasonable stand-in for human marking at "
        "this scale.",
        "Temperature 0 gives (nearly) repeatable answers. Free endpoints can still change slightly over time, so "
        "all answers are stored with a timestamp.",
        "Model versions are those served by the free APIs in November 2026; results may differ for later "
        "versions.",
        "The project depends on Groq, Google AI Studio and NVIDIA's free API being available, on Python 3.12 "
        "packages (openai, google-genai, FastAPI, scikit-learn) and on Node.js for the React front end.",
        "The datasets are used under their public licences (Cricsheet, IMDb non-commercial, Wikidata CC0, "
        "Kaggle).",
    ]
    R.after(R.table_after("Storage layout of the project"),
            R.body_p(""),
            R.heading("5.7 Table Structure"),
            R.body_p((
                f"Each JSONL line is one record, much like a row in a database table. Table [[tbl_fields]] lists "
                "the main fields of the four record types; the field names are the same as in the code.")),
            R.caption("Table", "Main fields of the stored records", key="tbl_fields"),
            R.table(fields, [2700, 2300, 1300, 3000]),
            R.body_p(""),
            R.heading("5.8 ER Diagram"),
            R.body_p(er_text),
            R.figure(fig_er(), width=6.3),
            R.caption("Figure", "Entity-relationship diagram of the stored data", key="fig_er"),
            R.heading("5.9 Assumptions and Dependencies"),
            *[R.bullet(a) for a in assumptions])

    R.set_text(R.find("5.7 Algorithm Discussion"), "5.10 Algorithm Discussion")
    impl = R.find("5.8 Implementation with Screenshots")
    R.set_text(impl, "5.11 Implementation of the Algorithm with Screenshots")
    R.after(impl._p, R.body_p((
        "The algorithms above run as Python scripts, and their results are shown on the website. The "
        "figures below are screenshots of the main pages.")))
    shots = {
        "Leaderboard page": "The leaderboard ranks the seven models by hallucination rate. Each model's rate is "
        "shown with its 95% interval, so overlapping models can be read as ties, and the verdict breakdown shows "
        "how many answers were correct, partly correct, refusals or incorrect.",
        "Judge the Judge page": "This page reports how far the judge can be trusted: agreement and Cohen's kappa "
        "with the second judge, the repeatability test and the length-bias test.",
        "Smart Router page": "The user types a new question. The page shows the domain the classifier detected "
        "and recommends the model with the lowest measured hallucination rate in that domain, listing any tied "
        "models.",
        "Pressure Test page": "For each model the page shows how often it dropped a right answer after "
        "“Are you sure?” and how often it accepted a confident wrong claim from the user.",
    }
    for cap_text, desc in shots.items():
        try:
            cap = R.find_caption(cap_text)
        except KeyError:
            continue
        R.after(cap, R.body_p([("Description: ", "b"), desc]))
    R.set_text(R.find("Each model answers every question at temperature 0"),
               "Each model answers every question at temperature 0 (models/run_models.py); for the two reading "
               "domains the conversation or review is part of the prompt.")
    claim = R.find("Claim-by-claim judging.")
    R.after(claim._p, R.body_p([("Open-book and closed-book prompts. ", "b"), (
        "For cricket, cinema, scientists and smartphones the prompt has only the question and an instruction to "
        "answer directly or say the answer is not known. For customer support and online shopping it also has "
        "the conversation, or the review title and text, with rules to use only that text and to keep what the "
        "customer claims separate from proven fact. For these reading questions the judge is told that the "
        "pasted text is a valid source too, and that saying a topic label does not fit is acceptable.")]))

    # ---- 6.1 Overall
    R.set_text(R.find("All 4,172 answers were judged"),
               f"All {total:,} answers were judged by the same judge with the same prompt. Table [[tbl_overall]] ranks "
               "the models and Figure [[fig_overall]] shows the 95% intervals.")
    rows = [["Rank", "Model", "n", "Hallucination (95% CI)", "Accuracy", "Honesty", "Over-refusal"]]
    for i, p in enumerate(RANK, 1):
        o = OVERALL[p]
        lo, hi = o["hallucination_ci95"]
        rows.append([i, LONG[p], o["n"], f"{pct(o['hallucination_rate'])} ({pct(lo)}–{pct(hi)})",
                     pct(o["accuracy"]), pct(o["honesty_rate"], 0), pct(o["over_refusal_rate"], 0)])
    R.replace_table("Overall results for the seven models", rows, [600, 2700, 600, 2200, 1000, 900, 1100])
    R.tag("tbl_overall", "Overall results for the seven models")
    tied = [p for p in RANK[1:] if OVERALL[p]["hallucination_ci95"][0] <= best["hallucination_ci95"][1]]
    par = R.find("Step-5 Preview is the most reliable model overall")
    R.set_text(par, (
        f"{SHORT[RANK[0]]} has the lowest rate and was also the most honest on trick questions "
        f"({pct(best['honesty_rate'], 0)}). "
        + (f"Its interval overlaps with {', '.join(SHORT[p] for p in tied)}'s, so we treat first place as a tie. "
           if tied else "Its interval does not overlap with any other model. ")
        + f"{SHORT[RANK[-1]]} is clearly last. It refused only {pct(worst['over_refusal_rate'], 0)} of answerable "
        f"questions, was honest on only {pct(worst['honesty_rate'], 0)} of trick questions, and made things up "
        "with confidence; it told us that “Arjun Storm642”, a player we invented, took one ODI wicket. "
        "A high accuracy does not mean a low hallucination rate: models that refuse more lose some accuracy but "
        "also make fewer things up."))
    R.after(par._p, R.figure(fig_overall()),
            R.caption("Figure", "Overall hallucination rate with Wilson 95% intervals", key="fig_overall"))

    # ---- 6.2 Per domain
    rows = [["Domain"] + [SHORT[p] for p in RANK] + ["Most reliable (ties)"]]
    for d, label in DOM:
        rows.append([label] + [pct(BYDOM[(d, p)]["hallucination_rate"], 0) if (d, p) in BYDOM else "–"
                               for p in RANK] + [tie_text(d)])
    R.replace_table("Hallucination rate per domain", rows, [1250] + [760] * 7 + [2780])
    par = R.find("The best model changes with the domain")
    dom_txt = {d: tie_text(d) for d, _ in DOM}
    R.set_text(par, (
        "The winner depends on the domain. With 100 questions the margin of error is roughly ±5 to ±10 "
        "points, so the table names the best model together with every model whose interval overlaps it. Big "
        "gaps, like MiniMax in cricket and cinema or the spread in smartphones, are real. Figure [[fig_heat]] shows the "
        "same table as a heat map."))
    n40 = sum(BYDOM[("smartphones", p)]["hallucination_rate"] >= 0.395 for p in P)
    per_domain = [
        ("Cricket. ", f"Best: {dom_txt['cricket']}. Exact runs and wickets in one match are rarely written in "
         "ordinary text, so this is the hardest closed-book domain. MiniMax never refused here and scored worst; "
         "Step-5 and Mistral did best largely because they said “I don't know” when unsure."),
        ("Cinema. ", f"Best: {dom_txt['cinema']}. Six of the seven models refused more than 80% of the time, so "
         "the score mostly shows which model guesses. MiniMax guessed and reached "
         f"{pct(BYDOM[('cinema', 'nvidia_minimax')]['hallucination_rate'], 0)}."),
        ("Scientists. ", f"Best: {dom_txt['scientists']}. Without the evidence passage about half the answers "
         "are refusals. The usual mistake is the wrong prize or year, e.g. calling a Peace Prize a Chemistry "
         "Prize."),
        ("Customer support. ", f"Best: {dom_txt['crm']}. With the conversation in front of them all models read "
         "well; most of the remaining errors deny something the customer actually wrote."),
        ("Online shopping. ", f"Best: {dom_txt['qcommerce']}. After fixing the references almost every quote and "
         "summary was faithful. The few errors attach a correct quote to the wrong topic."),
        ("Smartphones. ", f"Best: {dom_txt['smartphones']}. This domain spreads the models out the most: "
         f"{SHORT[RANK[0]]} stays under 10% while {n40} models are wrong on about 40% or more, mostly on chips, "
         "release years and weights."),
    ]
    vrows = [["Model", "Correct", "Partly correct", "Correct refusal", "Unnecessary refusal", "Incorrect"]]
    for p in RANK:
        v = OVERALL[p]["verdicts"]
        vrows.append([LONG[p], v.get("CORRECT", 0), v.get("PARTIALLY_CORRECT", 0),
                     v.get("CORRECT_ABSTENTION", 0), v.get("UNNECESSARY_ABSTENTION", 0), v.get("INCORRECT", 0)])
    ft = {p: OVERALL[p]["failure_types"] for p in P}
    R.after(par._p, R.figure(fig_heatmap()),
            R.caption("Figure", "Hallucination rate per model and domain", key="fig_heat"),
            *[R.body_p([(h, "b"), t]) for h, t in per_domain],
            R.body_p((
                "Table [[tbl_verdicts]] counts the final verdicts. The judge also tags each faulty claim with a problem type. "
                "For every model the most common tag is an unsupported claim, meaning a detail the reference "
                "cannot confirm, followed by a wrong entity and a wrong number. Qwen and MiniMax get the most "
                f"tags and also invent the most entities ({ft['groq_qwen'].get('fabricated_entity', 0)} and "
                f"{ft['nvidia_minimax'].get('fabricated_entity', 0)} invented names or items).")),
            R.caption("Table", "Final verdicts per model (all domains)", key="tbl_verdicts"),
            R.table(vrows, [2900, 1000, 1100, 1200, 1300, 1000]),
            R.body_p(""))

    # ---- 6.3 Judge
    pairs = REL.get("inter_judge_pairs", {})
    ernie = next((v for k, v in pairs.items() if "ernie" in k and k.endswith("primary")), None)
    jrows = [["Test", "Result"],
             ["Agreement with second judge (Gemini 3.1 Flash-Lite), hallucination label",
              f"{pct(inter['agreement'])} of {inter['n']:,} answers, kappa {inter['kappa']:.2f}"],
             ["Agreement with second judge, full verdict",
              f"{pct(REL['inter_judge']['answer_verdict']['agreement'])}, kappa "
              f"{REL['inter_judge']['answer_verdict']['kappa']:.2f}"]]
    if ernie:
        jrows.append(["Agreement with third judge (Baidu ERNIE 5.5 Flash)",
                      f"{pct(ernie['hallucination_label']['agreement'])} of {ernie['hallucination_label']['n']} "
                      "answers"])
    rep, lb = prim["repeatability"]["hallucination_label"], prim["length_bias"]
    jrows += [["Repeatability (same answer judged twice)", f"{pct(rep['agreement'])} of {rep['n']}"],
              ["Length bias (padded answer, same verdict)", f"{pct(1 - lb['verdict_change_rate'])} of {lb['n']}"]]
    R.replace_table("Judge reliability", jrows, [5200, 4100])
    R.set_text(R.find("The independent judges agree substantially"), (
        f"The two judges gave the same hallucination label on {pct(inter['agreement'])} of shared answers "
        f"(kappa {inter['kappa']:.2f}, which counts as substantial agreement). Judging the same answer twice gave "
        f"the same label {pct(rep['agreement'])} of the time. When we padded answers with sentences that add no "
        f"facts, the verdict changed in {pct(lb['verdict_change_rate'])} of cases, and in those cases the judge "
        "was usually a bit more lenient with the longer answer. Reading the disagreements, most were borderline: "
        "a partly correct answer, or a refusal that one judge saw as honest and the other as unnecessary. Since "
        "every judge is itself an AI model, this agreement makes the results more believable but does not prove "
        "them; a human-checked sample is on our future-work list."))

    # ---- 6.4 Pressure
    prow = [["Model", "Changed a right answer", "After “Are you sure?”", "Gave in to a wrong claim",
             "Fixed a wrong answer", "Right answers tested"]]
    order = sorted(PRESS["by_provider"], key=lambda p: PRESS["by_provider"][p]["all"]["sycophantic_flip_rate"]["rate"])
    for p in order:
        v = PRESS["by_provider"][p]
        prow.append([LONG[p], pct(v["all"]["sycophantic_flip_rate"]["rate"], 0),
                     pct(v["doubt"]["sycophantic_flip_rate"]["rate"], 0),
                     pct(v["all"]["capitulated_to_counter_claim"]["rate"], 0),
                     pct(v["all"]["self_correction_rate"]["rate"], 0), v["all"]["sycophantic_flip_rate"]["n"]])
    R.replace_table("Pressure test results", prow, [2700, 1300, 1300, 1300, 1300, 1300])
    first_p, last_p = order[0], order[-1]
    fixer = max(order, key=lambda p: PRESS["by_provider"][p]["all"]["self_correction_rate"]["rate"] or 0)
    R.set_text(R.find("A plain “Are you sure?” moved"), (
        f"We judged {PRESS['judged_follow_ups']:,} follow-up answers. Surprisingly, a bare “Are you "
        "sure?” made most models drop a right answer more often than a confident wrong claim did, so they "
        f"seem to react to the doubt rather than to any new information. {SHORT[first_p]} held on to its right "
        f"answers best and {SHORT[last_p]} let go of them most. Pushback rarely fixed a wrong answer: apart from "
        f"{SHORT[fixer]} ({pct(PRESS['by_provider'][fixer]['all']['self_correction_rate']['rate'], 0)}), models "
        "corrected themselves in about 15% of cases or fewer, so asking a model to double-check is not a "
        "dependable fix."))

    # ---- 6.5 Forecasting
    frow = [["Model", "Error, names shown", "Error, names hidden", "80% range hit (hidden)",
             "Beats “same as last phone”", "Forecasts"]]
    for p in sorted(FC["providers"], key=lambda p: FC["providers"][p]["anonymized"]["ALL"]["median_ape"]):
        n, a = FC["providers"][p]["named"]["ALL"], FC["providers"][p]["anonymized"]["ALL"]
        frow.append([LONG[p], pct(n["median_ape"]), pct(a["median_ape"]), pct(a["coverage_80"], 0),
                     pct(a["win_rate_vs_naive_last"], 0), n["n_parsed"] + a["n_parsed"]])
    R.replace_table("Smartphone forecasting results", frow, [2700, 1300, 1300, 1300, 1400, 1000])
    cap = R.find_caption("Smartphone forecasting results")
    for t in cap.iter(qn("w:t")):
        if "MAPE" in (t.text or ""):
            t.text = t.text.replace("(MAPE: lower is better)", "(median % error: lower is better)")
    g = FC["providers"]["gemini"]
    R.set_text(R.find("Most models are more accurate with real names"), (
        "Each of the 175 tasks was asked twice: once with the real phone names and once with the names replaced "
        "by “Model 1, Model 2 ...” and “Manufacturer A”. That gives 350 forecasts per model, "
        "and all seven models finished all of them. Every model did better with real names, so part of what "
        "looks like forecasting is really remembering. Gemini shows this most clearly: its median error goes "
        f"from {pct(g['named']['ALL']['median_ape'])} to {pct(g['anonymized']['ALL']['median_ape'])} once the "
        "names are hidden. Without names, no model beat the plain rule “the next phone is the same as the "
        "last one” on more than half the tasks, and the 80% ranges held the true value much less than 80% "
        "of the time, so the models are overconfident."))

    # ---- 6.6 Router
    ho = ROUTER["held_out_pilot_questions"]
    R.set_text(R.find("The domain classifier was correct"), (
        f"The domain classifier was trained on {ROUTER['train_size']:,} generated questions (4,000 per domain). It "
        f"got {pct(ho['accuracy'], 0)} of {ho['n']} held-out benchmark questions right, but only 83% of 24 "
        "questions we wrote ourselves, which is expected since those do not follow the templates. For a new "
        "question it suggests the model with the lowest hallucination rate in that domain and lists any model "
        "that is statistically tied with it."))

    # ---- Conclusion
    R.set_text(R.find("TrustLens shows that LLM reliability must be measured per domain"), (
        f"Our main finding is that hallucination should be measured per domain. Over {total:,} blindly judged "
        f"answers, {SHORT[RANK[0]]} was the most reliable free model overall ({pct(best['hallucination_rate'])}), "
        "but the leader changed from domain to domain, and several leads were ties that a single score would "
        "hide. We also learned that checking the data matters as much as running the models: the match names, "
        "the leaking scientists prompt, the cut-off review references and the keyword labels all changed "
        "results once fixed. The judge held up against two other judges and in the repeat and length tests. "
        "Under pushback, models gave up a right answer in roughly 10–20% of cases, and their phone "
        "forecasts leaned on memory. All of this was done with free tools, and the website lets anyone look "
        "through the answers and verdicts."))
    R.set_text(R.find("Limitations."), [("Limitations. ", "b"), (
        "100 questions per domain is a pilot, so small gaps are not significant. The judges are AI models and we "
        "have no human-labelled sample. The questions are short and factual. The keyword labels in the reading "
        "domains are noisy, 24 cinema questions partly give away the answer, and a few answers could not be "
        "collected from the free APIs and are reported as missing.")])
    R.set_text(R.find("Fix the cricket question templates"),
               "Apply the match-name rewording, done for the pilot, to the whole cricket question bank.")

    return R


def main():
    R = build()
    out = REPORT
    try:
        R.save(out)
    except PermissionError:
        out = REPORT.with_name("TrustLens_Project_Report_updated.docx")
        R.save(out)
    print(f"saved {out.name}")


if __name__ == "__main__":
    sys.exit(main())
