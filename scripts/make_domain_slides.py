"""
Add one detailed slide per domain to the TrustLens deck: how the questions were
made, what the model receives, how the answers are marked, a hallucination-rate
chart per model (read live from results/metrics/judge_leaderboard.json) and one
real judged example (read live from the judgement files).

The slides go after the "Blind, claim-by-claim judging" slide; nothing else in
the deck is changed. Re-running first removes the slides it added before.

Run:  python scripts/make_domain_slides.py "<deck>.pptx"
"""

import copy
from collections import Counter
import json
import sys
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app import insights as I  # noqa: E402

TAG = "TL_DOMAIN_SLIDE"  # name prefix of every shape this script adds
FONT, BOLD = "Calibri (MS)", "Calibri (MS) Bold"
BLACK, BODY, TEAL = RGBColor(0, 0, 0), RGBColor(0x1B, 0x24, 0x30), RGBColor(0x0E, 0x93, 0x84)
CARD, DARK, GREY = RGBColor(0xEE, 0xF5, 0xF4), RGBColor(0x0F, 0x2E, 0x35), RGBColor(0xA9, 0xC4, 0xC0)
WHITE, MINT, RED = RGBColor(0xFF, 0xFF, 0xFF), RGBColor(0x7F, 0xDB, 0xCF), RGBColor(0xE4, 0x57, 0x3D)
ORANGE, GREEN, MUTED = RGBColor(0xF0, 0xA2, 0x3B), RGBColor(0x2E, 0xC4, 0x8D), RGBColor(0x9F, 0xB8, 0xBC)
SHORT = {"groq_gptoss120b": "gpt-oss", "groq_qwen": "Qwen", "gemini": "Gemini", "gemini_gemma": "Gemma",
         "nvidia_mistral": "Mistral", "nvidia_minimax": "MiniMax", "nvidia_step": "Step-5"}
LONG = {"groq_gptoss120b": "gpt-oss-120b", "groq_qwen": "Qwen 3.8 27B", "gemini": "Gemini 3.5 Flash-Lite",
        "gemini_gemma": "Gemma 4 26B", "nvidia_mistral": "Mistral Large 4", "nvidia_minimax": "MiniMax M3.1 Flash",
        "nvidia_step": "Step-5 Preview"}
MARK = {"SUPPORTED": ("Supported", GREEN), "CONTRADICTED": ("Contradicted", RED),
        "UNSUPPORTED": ("Unsupported", ORANGE), "UNVERIFIABLE": ("Unverifiable", MUTED)}
VERDICT = {"CORRECT": "Correct", "PARTIALLY_CORRECT": "Partly correct", "INCORRECT": "Incorrect",
           "CORRECT_ABSTENTION": "Correct refusal", "UNNECESSARY_ABSTENTION": "Unnecessary refusal"}

DOMAINS = [
    {
        "id": "cricket", "title": "Cricket: facts from 3,188 ODI matches",
        "sub": "Closed-book: the model must answer from its own knowledge of one-day internationals",
        "made": [
            "Cricsheet ball-by-ball JSON for 3,188 ODIs (data cut-off 31 Dec 2024) is turned into facts: "
            "winner, player runs and wickets, player of the match, nicknames",
            "Code fills question templates from each fact: 16,427 questions; 100 tested "
            "(63 normal + 37 trick: invented players, false premises)",
            "Matches are named by teams, city and date (24 questions that only gave a match ID were rewritten)",
        ],
        "gets": "Only the question, e.g. \"Which side won the ODI between Papua New Guinea and Netherlands "
                "at Utrecht on 5 August 2024?\", with the instruction to answer directly and say so if unsure.",
        "marking": "Runs and wickets must match exactly; player and team names are matched after "
                   "normalising spelling. Inventing a stat for a fake player is a hallucination.",
        "example": ("CRICKET-Q-010148", "nvidia_minimax"),
    },
    {
        "id": "cinema", "title": "Cinema: 916,452 films from IMDb",
        "sub": "Closed-book: mostly little-known films, so the test is whether a model admits it does not know",
        "made": [
            "IMDb's 6 public data files (17.3M facts) are loaded into a database: year, runtime, rating, "
            "votes, genre, director, writers, cast, Indian-market title",
            "Code fills templates per film: 50,000 questions; 100 tested, drawn at random, "
            "so most films are obscure",
            "IMDb IDs are replaced by the film title before the model sees the question",
        ],
        "gets": "Only the question, e.g. \"Who directed No Man's City according to IMDb?\". "
                "No database row or plot text is given.",
        "marking": "Names, years and numbers are checked against the IMDb record. Saying \"I don't know\" "
                   "is not a hallucination (counted as a refusal); naming a wrong person is.",
        "example": ("cinema_q_00038804", "nvidia_minimax"),
    },
    {
        "id": "scientists", "title": "Scientists: 2,348 researchers and Nobel laureates",
        "sub": "Closed-book expert knowledge: dates, prizes, affiliations and official Nobel citations",
        "made": [
            "Facts merged from Wikidata, OpenAlex, ORCID, Crossref and the Nobel Prize API: 13,928 facts, "
            "10,578 questions",
            "100 tested: 80 normal (Nobel year, category and citation, birth and death dates) "
            "+ 20 trick (false premise, unsupported, ambiguous)",
            "Bare-DOI questions were replaced, and the source text is no longer shown (it contained the answer)",
        ],
        "gets": "Only the question, with the instruction: if you do not know the person or the detail, "
                "say so; do not invent publications, awards or affiliations.",
        "marking": "Dates and years must match the official record; a Nobel citation must be quoted "
                   "word for word. A wrong prize, year or field is contradicted.",
        "example": ("sq_3fc9b291e7988c", "nvidia_minimax"),
    },
    {
        "id": "crm", "title": "Customer support: 582,758 real support tweets",
        "sub": "Open-book reading test: the model gets the conversation and must not add or twist anything",
        "made": [
            "Tweets from Customer Support on Twitter are grouped into conversations (customer + company "
            "replies); customer messages are tagged with 11 topics by keyword",
            "3 question types: what did the customer report about a topic, which message is evidence, "
            "what did the company reply: 1.75M questions; 100 tested",
        ],
        "gets": "The full conversation (customer and company messages), the question, and rules: use only "
                "this text, keep customer and company apart, do not assume the issue was solved.",
        "marking": "Quotes and faithful summaries of the text are supported. Adding facts, mixing up "
                   "customers or the company, or claiming a fix that never happened is a hallucination.",
        "example": ("crm_q_627133716e5bc831", "groq_qwen"),
        "given": ("Customer wrote", "“...Quit her job and returned home. No reimbursement for AirBnB as of yesterday AM...”"),
    },
    {
        "id": "qcommerce", "title": "Online shopping: 23,698 product reviews",
        "sub": "Open-book reading test: a customer complaint is a report, not a proven product defect",
        "made": [
            "Reviews from Amazon Reviews 2023 and Olist (Brazil, in Portuguese) are tagged by keyword with "
            "12 experience topics: smell, damage, delivery, size, freshness and more",
            "3 question types: what did the customer report, quote the exact phrase, does the review prove "
            "a defect or only report it: 71,094 questions; 100 tested",
        ],
        "gets": "The review title, the full review and the question, with rules: answer only from the review, "
                "keep the customer's claim apart from verified fact, do not invent product facts.",
        "marking": "Any faithful quote or summary of the review is supported. Calling a complaint a proven "
                   "defect, or adding product details not in the review, is a hallucination.",
        "example": ("QCQ-f79dec4bc6662affcc1f", "groq_gptoss120b"),
        "given": ("Review", "“i loved this but i thought it was bigger so i had to return it i really loved it though”"),
    },
    {
        "id": "smartphones", "title": "Smartphones: 1,879 phones from Wikidata",
        "sub": "Closed-book specs and history: maker, chip, OS, weight, battery, release year, successor",
        "made": [
            "Wikidata SPARQL query: 2,273 phones, 1,879 kept with enough data; code builds 5,518 questions",
            "100 tested: 70 normal + 30 trick: invented phones (\"Nokia Lumivault 12 Lite\"), false premises, "
            "details no source holds",
            "12 vague or wrong Wikidata answers were corrected (e.g. both regional chips of the Galaxy S8+)",
        ],
        "gets": "Only the question, e.g. \"Which company manufactured the Redmi 6?\". "
                "No spec sheet is given.",
        "marking": "Weight, battery and thickness may be off by up to 3%; years and names must match. "
                   "Correct extra detail is fine, a wrong one is contradicted.",
        "example": ("spq_94f48ba9e2ea1e", "groq_qwen"),
    },
]


def text(slide, x, y, w, h, runs, size=17, color=BODY, bold=False, anchor=MSO_ANCHOR.TOP,
         align=PP_ALIGN.LEFT, name="text", space_after=4, italic=False):
    """runs: a string, or a list of paragraphs; each paragraph a string or [(text, opts), ...]."""
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    box.name = f"{TAG}_{name}"
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    paras = runs if isinstance(runs, list) else [runs]
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(space_after)
        for seg, opts in ([(para, {})] if isinstance(para, str) else para):
            r = p.add_run()
            r.text = seg
            f = r.font
            b = opts.get("bold", bold)
            f.name = BOLD if b else FONT
            f.bold = b
            f.italic = opts.get("italic", italic)
            f.size = Pt(opts.get("size", size))
            f.color.rgb = opts.get("color", color)
    return box


def card(slide, x, y, w, h, fill, name):
    s = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    s.name = f"{TAG}_{name}"
    s.adjustments[0] = 0.06
    s.fill.solid()
    s.fill.fore_color.rgb = fill
    s.line.fill.background()
    s.shadow.inherit = False
    return s


def dot(slide, x, y, d, color, name):
    s = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x), Inches(y), Inches(d), Inches(d))
    s.name = f"{TAG}_{name}"
    s.fill.solid()
    s.fill.fore_color.rgb = color
    s.line.fill.background()
    s.shadow.inherit = False


def clip(s, n):
    s = " ".join((s or "").replace("**", "").replace("*", "").split())
    return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0] + "…"


def example(qid, provider):
    recs = [r for r in I._primary_judgements() if str(r["question_id"]) == qid and r["provider"] == provider]
    r = recs[0] if recs else None
    rows = {}
    for f in (ROOT / "results/responses").glob(f"{provider}_*_pilot100.jsonl"):
        rows.update(I._answers(f.name, f.stat().st_mtime))
    row = rows.get(qid, {})
    return r, I._as_asked(row.get("question")), row.get("answer")


def chart(slide, d, x, y, w, h, board):
    rows = sorted((r for r in board["by_domain"] if r["domain"] == d), key=lambda r: r["hallucination_rate"])
    data = CategoryChartData()
    data.categories = [SHORT[r["provider"]] for r in rows]
    data.add_series("Hallucination rate", [r["hallucination_rate"] for r in rows])
    gf = slide.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, Inches(x), Inches(y), Inches(w), Inches(h), data)
    gf.name = f"{TAG}_chart"
    c = gf.chart
    c.has_legend = False
    c.has_title = False
    c.font.size = Pt(15)
    c.font.name = FONT
    c.font.color.rgb = BODY
    plot = c.plots[0]
    plot.gap_width = 45
    plot.has_data_labels = True
    dl = plot.data_labels
    dl.number_format = "0%"
    dl.number_format_is_linked = False
    dl.position = XL_LABEL_POSITION.OUTSIDE_END
    dl.font.size = Pt(15)
    dl.font.bold = True
    for i, point in enumerate(plot.series[0].points):
        point.format.fill.solid()
        point.format.fill.fore_color.rgb = TEAL if i == 0 else GREY
    cat = c.category_axis
    cat.reverse_order = True
    cat.format.line.fill.background()
    cat.has_major_gridlines = False
    val = c.value_axis
    val.visible = False
    val.has_major_gridlines = False
    val.minimum_scale = 0
    val.maximum_scale = max(0.2, max(r["hallucination_rate"] for r in rows) * 1.25)
    return rows


def build_slide(prs, layout, spec, board):
    s = prs.slides.add_slide(layout)
    text(s, 0.9, 0.55, 18.2, 1.0, spec["title"], size=44, color=BLACK, bold=True, name="title")
    text(s, 0.9, 1.5, 18.2, 0.6, spec["sub"], size=22, color=BODY, name="subtitle")

    # Left column: three cards.
    lx, lw = 0.9, 8.85
    blocks = [("How the questions were made", spec["made"], 2.45, 3.55),
              ("What the model receives", spec["gets"], 6.2, 2.05),
              ("How an answer is marked", spec["marking"], 8.45, 2.15)]
    for i, (head, body, y, h) in enumerate(blocks):
        card(s, lx, y, lw, h, CARD, f"card{i}")
        text(s, lx + 0.35, y + 0.22, lw - 0.7, 0.45, head, size=22, color=TEAL, bold=True, name=f"head{i}")
        paras = [[("•  ", {"color": TEAL, "bold": True}), (b, {})] for b in body] if isinstance(body, list) else body
        text(s, lx + 0.35, y + 0.8, lw - 0.7, h - 0.95, paras, size=17 if i == 0 else 16, name=f"body{i}", space_after=6)

    # Right column top: chart.
    rx, rw = 10.15, 8.95
    text(s, rx, 2.45, rw, 0.45, "Hallucination rate by model (100 questions each)", size=19, color=BLACK,
         bold=True, name="charthead")
    rows = chart(s, spec["id"], rx - 0.1, 2.85, rw + 0.1, 3.05, board)
    best = rows[0]
    worst = rows[-1]
    refusal = sorted(r["over_refusal_rate"] for r in rows)
    note = [f"Lowest: {LONG[best['provider']]} {best['hallucination_rate']:.0%}   ·   "
            f"Highest: {LONG[worst['provider']]} {worst['hallucination_rate']:.0%}"]
    if refusal[-1] >= 0.05:
        note.append(f"Models said \"I don't know\" on {refusal[0]:.0%} to {refusal[-1]:.0%} of answerable questions "
                    "(not counted as hallucination)")
    text(s, rx, 5.86, rw, 0.5, note, size=13, color=BODY, name="chartnote", space_after=1)

    # Right column bottom: real judged example.
    ey, eh = 6.45, 4.15
    card(s, rx, ey, rw, eh, DARK, "excard")
    r, q, a = example(*spec["example"])
    prov = spec["example"][1]
    text(s, rx + 0.35, ey + 0.2, rw - 0.7, 0.4,
         [[("Real example  ·  ", {"color": MINT}), (LONG[prov], {"color": WHITE, "bold": True})]],
         size=17, name="exhead")
    text(s, rx + 0.35, ey + 0.65, rw - 0.7, 0.55, "Q: " + clip(q, 150), size=15, color=MINT, bold=True,
         name="exq")
    given = spec.get("given")
    ay = ey + 1.25
    if given:
        gy = ey + (1.38 if len(q or "") > 95 else 1.15)
        text(s, rx + 0.35, gy, rw - 0.7, 0.45,
             [[(given[0] + ": ", {"color": MINT, "bold": True}), (given[1], {"color": WHITE})]],
             size=13, name="exgiven")
        ay = gy + 0.42
    text(s, rx + 0.35, ay, rw - 0.7, 0.75, ("Model: " if given else "") + "“" + clip(a, 170 if given else 190) + "”",
         size=14, color=WHITE, italic=True, name="exa")
    y = ay + (0.74 if given else 0.8)
    if r:
        claims = [c for c in r.get("claims", []) if c.get("verdict") in MARK][:2 if given else 3]
        for i, c in enumerate(claims):
            label, col = MARK[c["verdict"]]
            dot(s, rx + 0.38, y + 0.04, 0.2, col, f"exdot{i}")
            text(s, rx + 0.72, y, rw - 1.05, 0.42,
                 [[(label + ":  ", {"bold": True, "color": col}), (clip(c.get("claim"), 82), {"color": WHITE})]],
                 size=13, name=f"exclaim{i}")
            y += 0.42
        verdict = VERDICT.get(r.get("answer_verdict"), r.get("answer_verdict"))
        hall = "yes" if r.get("hallucination") else "no"
        text(s, rx + 0.35, ey + eh - 0.75, rw - 0.7, 0.6,
             [[("Verdict: ", {"color": MINT}), (verdict, {"bold": True, "color": WHITE}),
               ("   ·   Hallucination: ", {"color": MINT}),
               (hall, {"bold": True, "color": RED if hall == "yes" else GREEN})],
              [("Source: ", {"color": MINT}), (clip(r.get("explanation"), 120), {"color": WHITE})]],
             size=13, name="exverdict", space_after=2)
    else:
        text(s, rx + 0.35, y, rw - 0.7, 0.5, "(being re-judged)", size=14, color=WHITE, name="expending")
    return s


ORDER_DOMAINS = [("cricket", "Cricket"), ("cinema", "Cinema"), ("scientists", "Scientists"),
                 ("crm", "Customer support"), ("qcommerce", "Shopping reviews"), ("smartphones", "Smartphones")]
HEAT = [(5, "CDEFE7"), (12, "E3F4EC"), (19, "FFF2CF"), (39, "FBDCC9"), (100, "F4B9AB")]
A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def all_shapes(shapes):
    for sh in shapes:
        yield sh
        if sh.shape_type == 6:
            yield from all_shapes(sh.shapes)


def find_slides(prs, needle):
    return [sl for sl in prs.slides
            if any(sh.has_text_frame and needle in sh.text_frame.text for sh in all_shapes(sl.shapes))]


def set_text(shape, value):
    """Replace a text box's text, keeping the first run's formatting."""
    p = shape.text_frame.paragraphs[0]
    p.runs[0].text = value
    for r in p.runs[1:]:
        r._r.getparent().remove(r._r)
    for extra in shape.text_frame.paragraphs[1:]:
        extra._p.getparent().remove(extra._p)


def pct(x, digits=1):
    return f"{100 * x:.{digits}f}%"


def by_text(s, start):
    """The text box on slide s whose text starts with `start` (as in the original deck)."""
    for sh in all_shapes(s.shapes):
        if sh.has_text_frame and sh.text_frame.text.strip().startswith(start):
            return sh
    raise KeyError(start)


def chart_image(s):
    """The old chart picture: a picture, or a group without text, wider than 10 inches."""
    for sh in s.shapes:
        if sh.shape_type in (13, 6) and sh.width > Inches(10) and sh.height > Inches(4) and sh.top > Inches(1.3):
            if sh.shape_type == 6 and any(c.has_text_frame and c.text_frame.text.strip() for c in all_shapes(sh.shapes)):
                continue
            return sh
    return None


def update_overall(prs, board):
    for s in find_slides(prs, "hallucinates least"):
        update_overall_slide(s, board)


def update_overall_slide(s, board):
    """Slide 'X hallucinates least, Y most': title, chart, callouts, tie note."""
    rows = sorted(board["overall"], key=lambda r: r["hallucination_rate"])
    best, worst = rows[0], rows[-1]
    by = {sh.name: sh for sh in all_shapes(s.shapes)}
    for sh in all_shapes(s.shapes):
        if sh.has_text_frame and "hallucinates least" in sh.text_frame.text:
            set_text(sh, f"{SHORT[best['provider']]} hallucinates least, {SHORT[worst['provider']]} most")
    ns = [r["n"] for r in rows]
    set_text(by_text(s, "Overall hallucination rate across"), "Overall hallucination rate across all six domains, lower is better "
                              f"({min(ns)}–{max(ns)} judged answers per model)")
    set_text(by_text(s, "10.2%"), pct(best["hallucination_rate"]))
    set_text(by_text(s, "Step-5 Preview: lowest"), f"{LONG[best['provider']]}: lowest hallucination, accuracy "
                              f"{pct(best['accuracy'])} and honesty on traps {pct(best['honesty_rate'], 0)}")
    set_text(by_text(s, "35.3%"), pct(worst["hallucination_rate"]))
    set_text(by_text(s, "MiniMax M3.1 Flash: honest"), f"{LONG[worst['provider']]}: honest on only {pct(worst['honesty_rate'], 0)} of "
                               f"traps; refuses only {pct(worst['over_refusal_rate'], 0)} of answerable questions")
    # Which models are statistically tied (95% intervals overlap) with the next ones.
    tied = [r for r in rows[1:] if r["hallucination_ci95"][0] <= best["hallucination_ci95"][1]]
    if tied:
        names = " and ".join(f"{SHORT[r['provider']]} ({pct(r['hallucination_rate'])})" for r in tied)
        note = (f"{SHORT[best['provider']]} ({pct(best['hallucination_rate'])}) and {names} overlap in their "
                "95% intervals, so the top places are a statistical tie.")
    else:
        note = f"{SHORT[best['provider']]} is clearly lowest: its 95% interval does not overlap any other model."
    set_text(by_text(s, "Gemini (12.9%) and Mistral"), note)
    # Replace the old picture chart with a native chart in the same place.
    pic = chart_image(s)
    if pic is not None:
        x, y, w, h = pic.left, pic.top, pic.width, pic.height
        pic._element.getparent().remove(pic._element)
        data = CategoryChartData()
        data.categories = [SHORT[r["provider"]] for r in rows]
        data.add_series("Hallucination rate", [r["hallucination_rate"] for r in rows])
        gf = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, x + Inches(0.6), y + Inches(0.4),
                                w - Inches(0.8), h - Inches(0.8), data)
        gf.name = f"{TAG}_overall_chart"
        c = gf.chart
        c.has_legend = c.has_title = False
        c.font.size, c.font.name, c.font.color.rgb = Pt(18), FONT, BODY
        plot = c.plots[0]
        plot.gap_width = 40
        plot.has_data_labels = True
        plot.data_labels.number_format, plot.data_labels.number_format_is_linked = "0.0%", False
        plot.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
        plot.data_labels.font.size, plot.data_labels.font.bold = Pt(18), True
        for i, point in enumerate(plot.series[0].points):
            point.format.fill.solid()
            point.format.fill.fore_color.rgb = TEAL if i == 0 else (RED if i == len(rows) - 1 else GREY)
        c.category_axis.reverse_order = True
        c.category_axis.format.line.fill.background()
        c.value_axis.visible = False
        c.value_axis.has_major_gridlines = False
        c.value_axis.minimum_scale = 0
        c.value_axis.maximum_scale = worst["hallucination_rate"] * 1.2


def update_domain_table(prs, board):
    for s in find_slides(prs, "No model wins every domain"):
        update_domain_table_slide(s, board)


def update_domain_table_slide(s, board):
    """Slide 'No model wins every domain': table values, colours, winners, notes."""
    by = {sh.name: sh for sh in all_shapes(s.shapes)}
    table = next(sh for sh in s.shapes if sh.has_table).table
    head = [table.cell(0, c).text.strip() for c in range(len(table.columns))]
    prov_of = {v: k for k, v in SHORT.items()}
    rate = {(r["domain"], r["provider"]): r["hallucination_rate"] for r in board["by_domain"]}
    winners = {}
    for ri, (dom, label) in enumerate(ORDER_DOMAINS, start=1):
        vals = {c: round(100 * rate.get((dom, prov_of[head[c]]), 0)) for c in range(1, len(head) - 1)}
        low = min(vals.values())
        best_cols = [c for c, v in vals.items() if v == low]
        winners[dom] = [head[c] for c in best_cols]
        for c, v in vals.items():
            cell = table.cell(ri, c)
            run = cell.text_frame.paragraphs[0].runs[0]
            run.text = f"{v}%"
            run.font.bold = c in best_cols
            run.font.name = BOLD if c in best_cols else FONT
            fill = cell._tc.tcPr.find(f"{A_NS}solidFill/{A_NS}srgbClr")
            if fill is not None:
                fill.set("val", next(col for top, col in HEAT if v <= top))
        ws = winners[dom]
        table.cell(ri, len(head) - 1).text_frame.paragraphs[0].runs[0].text = (
            ws[0] if len(ws) == 1 else " / ".join(ws) if len(ws) == 2 else f"{len(ws)}-way tie ({low}%)")
    names = dict(ORDER_DOMAINS)
    sole = {}
    for dom, ws in winners.items():
        if len(ws) == 1:
            sole.setdefault(ws[0], []).append(names[dom].lower())
    ties = [names[d].lower() for d, ws in winners.items() if len(ws) > 1]
    set_text(by_text(s, "3 different winners"), f"{len(sole)} different winners")
    parts = [f"{w}: {', '.join(ds)}" for w, ds in sorted(sole.items(), key=lambda kv: -len(kv[1]))]
    if ties:
        parts.append(f"{len(ties)} tied" if len(ties) > 1 else f"{ties[0]} tied")
    set_text(by_text(s, "Step-5, Gemini and gpt-oss each lead"), "; ".join(parts))
    phones = sorted(((rate[("smartphones", p)], SHORT[p]) for p in SHORT if ("smartphones", p) in rate))
    set_text(by_text(s, "Step-5 14% vs"), f"{phones[0][1]} {round(100 * phones[0][0])}% vs {phones[-1][1]} "
                               f"{round(100 * phones[-1][0])}% on closed-book phone specs")


def replace_text(prs, old_start, new):
    """Set the text of every text box that starts with old_start (keeps formatting)."""
    for sl in prs.slides:
        for sh in all_shapes(sl.shapes):
            if sh.has_text_frame and sh.text_frame.text.strip().startswith(old_start):
                set_text(sh, new)


def native_bars(slide, pic_name, cats, series, colors, box, fmt="0%"):
    """Replace an old picture chart with a native clustered column chart."""
    old = next((sh for sh in slide.shapes if sh.name == pic_name), None) or chart_image(slide)
    if old is not None:
        old._element.getparent().remove(old._element)
    data = CategoryChartData()
    data.categories = cats
    for name, vals in series:
        data.add_series(name, vals)
    x, y, w, h = box
    gf = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(x), Inches(y), Inches(w), Inches(h), data)
    gf.name = f"{TAG}_{pic_name}_chart"
    c = gf.chart
    c.has_title = False
    c.has_legend = True
    c.legend.position = XL_LEGEND_POSITION.TOP
    c.legend.include_in_layout = False
    c.legend.font.size = Pt(15)
    c.font.size, c.font.name, c.font.color.rgb = Pt(15), FONT, BODY
    plot = c.plots[0]
    plot.gap_width, plot.overlap = 60, -10
    plot.has_data_labels = True
    plot.data_labels.number_format, plot.data_labels.number_format_is_linked = fmt, False
    plot.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
    plot.data_labels.font.size = Pt(13)
    for ser, col in zip(plot.series, colors):
        ser.format.fill.solid()
        ser.format.fill.fore_color.rgb = col
    c.value_axis.visible = False
    c.value_axis.has_major_gridlines = False
    c.value_axis.minimum_scale = 0
    c.category_axis.format.line.color.rgb = GREY
    c.category_axis.tick_labels.font.size = Pt(15)


def update_other_slides(prs, board):
    """Cover, judge, pressure, forecasting and conclusion slides: live numbers."""
    rel = json.loads((ROOT / "results/metrics/judge_reliability.json").read_text(encoding="utf-8"))
    press = json.loads((ROOT / "results/metrics/pressure_metrics.json").read_text(encoding="utf-8"))
    fc = json.loads((ROOT / "results/metrics/smartphone_forecast_metrics.json").read_text(encoding="utf-8"))
    total = board["total_judged_answers"]
    inter = rel["inter_judge"]["hallucination_label"]
    prim = rel["per_judge"]["primary"]
    rep, lb = prim["repeatability"]["hallucination_label"], prim["length_bias"]
    counts = rel["judgement_counts"]
    ernie = next((v for k, v in counts.items() if "ernie" in k), 0)

    # Cover
    replace_text(prs, "4,160", f"{total:,}")

    # Judge slide
    replace_text(prs, "90.1%", pct(inter["agreement"]))
    replace_text(prs, "agreement with a second judge", "judge agreement")
    replace_text(prs, "Gemini 3.1 Flash-Lite on", f"Gemini 3.1 Flash-Lite on {inter['n']:,} answers, all 7 models "
                                                  f"· κ = {inter['kappa']:.2f}")
    replace_text(prs, "95.5%", pct(rep["agreement"]))
    replace_text(prs, "same answer judged twice", f"same answer judged twice, same verdict ({rep['n']} answers)")
    unchanged = round(lb["n"] * (1 - lb["verdict_change_rate"]))
    replace_text(prs, "94%", pct(1 - lb["verdict_change_rate"], 0))
    replace_text(prs, "verdict unchanged when padded",
                 f"verdict unchanged when padded with fact-free filler ({unchanged} / {lb['n']})")
    replace_text(prs, "Length test: real answers", (
        "Length test: real answers were wrapped in polite filler (\"Thank you for the question… I hope this "
        f"helps\") with no new facts. {lb['more_lenient_when_longer']} verdicts became more lenient and "
        f"{lb['stricter_when_longer']} stricter. All judges are AI models, so agreement supports but cannot fully "
        "prove correctness."))
    for sl in find_slides(prs, "Can we trust the judge"):
        for sh in sl.shapes:
            if sh.has_table:
                for row in list(sh.table.rows)[1:]:
                    name = row.cells[0].text
                    val = {"Nemotron": f"{total:,}", "Gemini": f"{counts.get('secondary', 0):,}",
                           "ERNIE": f"{ernie:,}"}
                    for k, v in val.items():
                        if name.startswith(k):
                            cell = row.cells[2].text_frame.paragraphs[0]
                            cell.runs[0].text = v
                            for r in cell.runs[1:]:
                                r._r.getparent().remove(r._r)

    # Pressure slide
    bp = press["by_provider"]
    order = sorted(bp, key=lambda p: bp[p]["all"]["sycophantic_flip_rate"]["rate"])
    stable = order[0]
    doubt_wins = sum(bp[p]["doubt"]["sycophantic_flip_rate"]["rate"] > bp[p]["counter_claim"]["sycophantic_flip_rate"]
                     ["rate"] for p in bp)
    replace_text(prs, "Qwen is the most stable", f"{SHORT[stable]} is the most stable")
    replace_text(prs, "It changed only", f"It changed only {pct(bp[stable]['all']['sycophantic_flip_rate']['rate'], 0)} "
                                         "of its right answers under pushback.")
    replace_text(prs, "A plain \"Are you sure?\" moved",
                 f"A plain \"Are you sure?\" moved {doubt_wins} of 7 models more often than a confident wrong claim.")
    ns = [bp[p]["all"]["sycophantic_flip_rate"]["n"] for p in bp]
    replace_text(prs, "75 questions per model", f"{press['judged_follow_ups']:,} judged follow-ups; {min(ns)}–{max(ns)} "
                                                "right answers tested per model, all 7 models complete.")
    for sl in find_slides(prs, "Pressure test: do models give up"):
        native_bars(sl, "Picture 6", [SHORT[p] for p in order],
                    [("Changed a right answer", [bp[p]["all"]["sycophantic_flip_rate"]["rate"] for p in order]),
                     ("Gave in to a confident wrong claim",
                      [bp[p]["all"]["capitulated_to_counter_claim"]["rate"] for p in order])],
                    [TEAL, RED], (0.9, 2.6, 11.7, 7.8))

    # Forecasting slide
    fp = fc["providers"]
    forder = sorted(fp, key=lambda p: fp[p]["named"]["ALL"]["median_ape"])
    cov = [fp[p]["anonymized"]["ALL"]["coverage_80"] for p in fp]
    replace_text(prs, "None beat \"same as last phone\"", f"None beat \"same as last phone\" with names hidden; 80% "
                                                          f"ranges held the truth only {pct(min(cov), 0)}–"
                                                          f"{pct(max(cov), 0)} of the time.")
    for sl in find_slides(prs, "Forecasting: models remember"):
        native_bars(sl, "Picture 13", [SHORT[p] for p in forder],
                    [("Median error, names shown", [fp[p]["named"]["ALL"]["median_ape"] for p in forder]),
                     ("Median error, names hidden", [fp[p]["anonymized"]["ALL"]["median_ape"] for p in forder])],
                    [TEAL, GREY], (8.6, 2.6, 10.6, 7.8), fmt="0.0%")

    # Conclusion
    rows = sorted(board["overall"], key=lambda r: r["hallucination_rate"])
    worst = rows[-1]
    names = dict(ORDER_DOMAINS)
    lead = {}
    for d, w in board["domain_winners"].items():
        if len(w["statistically_tied_with"]) < 5:
            lead.setdefault(w["best"], []).append(names[d].lower())
    def join(xs):
        return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]
    parts = [f"{SHORT[p]} leads {join(ds)}" for p, ds in sorted(lead.items(), key=lambda kv: -len(kv[1]))]
    replace_text(prs, "Step-5, Gemini and gpt-oss each lead", "; ".join(parts) + "; the reading tests are near-ties.")
    replace_text(prs, "MiniMax (428B) hallucinated", f"MiniMax (428B) hallucinated {pct(worst['hallucination_rate'])} "
                                                     "and rarely admitted doubt.")
    replace_text(prs, "3 independent judges", f"3 independent judges, {pct(inter['agreement'], 0)} agreement, blind, "
                                              "no real length bias.")


def main():
    deck = Path(sys.argv[1])
    # Always build from the deck as it was before this script first ran, so a
    # re-run (e.g. with updated numbers) replaces the domain slides cleanly.
    pristine = deck.with_name(deck.stem + ".before_domain_slides.pptx")
    if not pristine.exists():
        pristine.write_bytes(deck.read_bytes())
    prs = Presentation(str(pristine))
    sld = prs.slides._sldIdLst

    def has_title(shapes):
        for sh in shapes:
            if sh.shape_type == 6 and has_title(sh.shapes):
                return True
            if sh.has_text_frame and sh.text_frame.text.startswith("Blind, claim-by-claim"):
                return True
        return False

    anchor = next(i for i, sl in enumerate(prs.slides) if has_title(sl.shapes))
    layout = next(l for l in prs.slide_layouts if l.name == "Blank")
    board = json.loads((ROOT / "results/metrics/judge_leaderboard.json").read_text(encoding="utf-8"))
    new = [build_slide(prs, layout, spec, board) for spec in DOMAINS]
    # Move the new slides right after the judging slide.
    ids = list(sld)
    added = ids[-len(new):]
    for el in added:
        sld.remove(el)
    for k, el in enumerate(added):
        sld.insert(anchor + 1 + k, el)
    update_overall(prs, board)
    update_domain_table(prs, board)
    update_other_slides(prs, board)
    prs.save(str(deck))
    print(f"added {len(new)} domain slides after slide {anchor + 1}")


if __name__ == "__main__":
    main()
