#!/usr/bin/env python3
"""Katsuyama shop and cafe pain-point counts from FTAS free text (descriptive only).

Tags FTAS free text with config/katsuyama_shop_codebook.yaml to see which
point-of-sale pain points a spending nudge could target.

Scope       output/official_fukui/ftas_tagged_survey.csv (make build-ftas),
            rows with municipality == 勝山市.
Grouping    response_area (where the respondent answered). The shop group is
            SHOP_AREAS. registered_facility is the member's home facility, so it
            is not used.
Dedup       first response per respondent within each response_area.
Denominator text-writers (_has_text) in each group.

No tests of significance, no weighting, no causal reading. Freeze the codebook
before running on real data; its SHA256 goes into the results JSON.

Writes output/katsuyama_shop_codes/:
  shop_code_counts.csv     count and % per code, for shop / other and per area
  shop_keyword_hits.csv    texts hit per keyword, to see which stem drives a code
  shop_audit_sample.csv    up to --sample-per-code tagged texts per code (seeded),
                           with an empty is_valid column for hand-checking
  shop_codes_results.json  inputs, hashes, dedup audit, n per group, command

Usage:
    python3 scripts/katsuyama_shop_codes.py [--sample-per-code 20] [--seed 0]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.statistical_validation_official import _dedup_respondents, _has_text
from src.official_fukui.ftas import tag_ftas_dataframe

FTAS_TAGGED = ROOT / "output" / "official_fukui" / "ftas_tagged_survey.csv"
CODEBOOK = ROOT / "config" / "katsuyama_shop_codebook.yaml"
OUT_DIR = ROOT / "output" / "katsuyama_shop_codes"

MUNICIPALITY = "勝山市"
TEXT_COL = "friction_source_text"
# FTAS response areas that are shops. 恐竜渓谷かつやま is the DMO's roadside station.
SHOP_AREAS = [
    "道の駅「恐竜渓谷かつやま」 エリア",
    "スーベニアショップ ラプトル エリア",
    "スーベニアショップふらぷとる エリア",
]


def load_codebook(path: Path) -> dict:
    """Read the shop codebook into {code: {label, type, keywords}}."""
    raw = yaml.safe_load(path.read_text())["codes"]
    return {code: {"label": a["label"], "type": a["type"], "keywords": [str(k) for k in a["keywords"]]}
            for code, a in raw.items()}


def tag(df: pd.DataFrame, codebook: dict) -> pd.DataFrame:
    """Add one boolean column per code, using the FTAS substring tagger."""
    return tag_ftas_dataframe(df, TEXT_COL, codebook)


def count_rows(df: pd.DataFrame, codebook: dict, group: str) -> list[dict]:
    """One row per code: texts tagged over text-writers in df."""
    n = len(df)
    return [{
        "group": group,
        "code": code,
        "label": a["label"],
        "type": a["type"],
        "count": int(df[code].sum()),
        "n": n,
        "pct": round(100 * df[code].sum() / n, 2) if n else None,
    } for code, a in codebook.items()]


def keyword_hits(df: pd.DataFrame, codebook: dict, group: str) -> list[dict]:
    texts = df[TEXT_COL].fillna("").astype(str)
    return [{"group": group, "code": code, "keyword": kw, "texts_hit": int(texts.str.contains(kw, regex=False).sum())}
            for code, a in codebook.items() for kw in a["keywords"]]


def audit_sample(df: pd.DataFrame, codebook: dict, per_code: int, seed: int) -> pd.DataFrame:
    """Seeded sample of tagged texts per code for hand-checking tag validity."""
    parts = []
    for code in codebook:
        hit = df[df[code]]
        s = hit.sample(n=min(per_code, len(hit)), random_state=seed)
        parts.append(pd.DataFrame({
            "code": code,
            "response_area": s["response_area"],
            "response_month": s["response_month"],
            "text": s[TEXT_COL],
            "is_valid": "",
        }))
    return pd.concat(parts, ignore_index=True)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sample-per-code", type=int, default=20)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()

    codebook = load_codebook(CODEBOOK)
    df = pd.read_csv(FTAS_TAGGED, low_memory=False)
    kat = df[df["municipality"] == MUNICIPALITY]
    deduped, dedup_audit = _dedup_respondents(kat, scope_cols=["response_area"])
    writers = tag(deduped[_has_text(deduped)], codebook)

    unknown = set(SHOP_AREAS) - set(writers["response_area"])
    if unknown:
        raise SystemExit(f"Shop areas not found in data: {sorted(unknown)}")
    is_shop = writers["response_area"].isin(SHOP_AREAS)
    groups = {"shop": writers[is_shop], "other": writers[~is_shop]}
    groups |= {area: writers[writers["response_area"] == area] for area in sorted(writers["response_area"].unique())}

    rows = [r for g, d in groups.items() for r in count_rows(d, codebook, g)]
    hits = [r for g in ("shop", "other") for r in keyword_hits(groups[g], codebook, g)]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(OUT_DIR / "shop_code_counts.csv", index=False)
    pd.DataFrame(hits).to_csv(OUT_DIR / "shop_keyword_hits.csv", index=False)
    audit_sample(writers[is_shop], codebook, args.sample_per_code, args.seed).to_csv(
        OUT_DIR / "shop_audit_sample.csv", index=False)
    results = {
        "script": "scripts/katsuyama_shop_codes.py",
        "command": " ".join(["python3"] + sys.argv),
        "codebook": {"path": str(CODEBOOK.relative_to(ROOT)), "sha256": _sha256(CODEBOOK)},
        "input": str(FTAS_TAGGED.relative_to(ROOT)),
        "input_sha256": _sha256(FTAS_TAGGED),
        "filter": f"municipality == {MUNICIPALITY}",
        "shop_areas": SHOP_AREAS,
        "dedup": dedup_audit,
        "n_text_writers": {g: int(len(d)) for g, d in groups.items()},
        "audit_sample": {"per_code": args.sample_per_code, "seed": args.seed, "group": "shop"},
    }
    (OUT_DIR / "shop_codes_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
    summary = pd.DataFrame(rows)
    summary = summary[summary["group"].isin(["shop", "other"])].pivot(index="code", columns="group", values="pct")
    print(summary.to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
