"""Checks the shop codebook tags known phrasings and skips known false positives."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.katsuyama_shop_codes import CODEBOOK, TEXT_COL, load_codebook, tag


def _codes(text: str) -> set[str]:
    codebook = load_codebook(CODEBOOK)
    row = tag(pd.DataFrame({TEXT_COL: [text]}), codebook).iloc[0]
    return {c for c in codebook if row[c]}


def test_codebook_entries_are_well_formed():
    for code, a in load_codebook(CODEBOOK).items():
        assert a["type"] in {"complaint", "mention"}, code
        assert a["keywords"], code


def test_tags_real_style_complaints():
    assert "shop_space_queue" in _codes("ショップ内の通路がもう少し広いと便利。")
    assert "cafe_want" in _codes("美味しいコーヒーがあれば良かった。")
    assert "payment" in _codes("現金のみだったのでPayPayが使えると嬉しい")
    assert "assortment_gap" in _codes("特に野菜物の品揃えがもう少しあれば")


def test_skips_known_false_positives():
    # 高い in altitude or praise must not count as a price complaint.
    assert "price_high" not in _codes("標高が高いので景色が良い。評価が高いのも納得。")
    # Describing a meal is a mention, not a food-options complaint.
    assert _codes("ランチの食事が美味しかった") == {"food_mention"}
