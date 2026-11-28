"""
Update a hand-edited copy of the TrustLens deck with the final results.

The first run keeps the user's version as <deck>.backup.pptx and every run starts
from it. The six domain slides are rebuilt (native charts, final numbers, real
judged examples); the cover, overall, per-domain table, judge, pressure,
forecasting and conclusion slides get the live numbers, and picture charts are
replaced by native charts. Everything else is left as the user made it.

Run:  python scripts/update_user_deck.py "<deck>.pptx"
"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_domain_slides as M  # noqa: E402
from pptx import Presentation  # noqa: E402


def slide_index(prs, start):
    for i, sl in enumerate(prs.slides):
        if any(sh.has_text_frame and sh.text_frame.text.strip().startswith(start) for sh in M.all_shapes(sl.shapes)):
            return i
    return None


def main():
    deck = Path(sys.argv[1])
    backup = deck.with_name(deck.stem + ".backup.pptx")
    if not backup.exists():
        shutil.copy2(deck, backup)
    prs = Presentation(str(backup))
    board = json.loads((M.ROOT / "results/metrics/judge_leaderboard.json").read_text(encoding="utf-8"))
    layout = next(l for l in prs.slide_layouts if l.name == "Blank")
    lst = prs.slides._sldIdLst
    # Build every new slide first (unique part names), then swap them in.
    swaps = []
    for spec in M.DOMAINS:
        idx = slide_index(prs, spec["title"].split(":")[0] + ":")
        if idx is not None:
            M.build_slide(prs, layout, spec, board)
            swaps.append((list(lst)[idx], list(lst)[-1]))
    for old, new in swaps:
        lst.remove(new)
        old.addprevious(new)
        prs.part.drop_rel(old.rId)
        lst.remove(old)
    M.update_overall(prs, board)
    M.update_domain_table(prs, board)
    M.update_other_slides(prs, board)
    prs.save(str(deck))
    print(f"updated {deck.name}")


if __name__ == "__main__":
    main()
