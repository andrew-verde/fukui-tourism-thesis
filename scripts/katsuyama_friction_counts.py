#!/usr/bin/env python3
"""Katsuyama friction tag counts from FTAS and Google reviews (descriptive only).

Counts keyword friction tags for Katsuyama (勝山市) in two sources, using the
existing taggers unchanged:

  FTAS            output/official_fukui/ftas_tagged_survey.csv (make build-ftas),
                  rows with municipality == 勝山市, first response per
                  respondent_id within Katsuyama, text-writers only (_has_text).
                  Tags come from the build step (official Japanese codebook).
  Google reviews  Apify pull archives (compass/Google-Maps-Reviews-Scraper) in
                  data/operator_supplied/google_reviews_apify/, read in place
                  (reviews.csv and places.csv inside each zip). Kept to
                  placeIds whose address in a places.csv contains 勝山市. Deduplicated by reviewId; only
                  reviews with non-empty text, published inside the FTAS
                  response date range (UTC dates, inclusive) unless --window is
                  given. originalLanguage ja is tagged with the same Japanese
                  codebook as FTAS (tag_ftas_dataframe); en (and en-GB etc.) with
                  config/friction_codebook.yaml (tag_dataframe). Other
                  languages have no codebook and are only counted.

This is a descriptive count for a seminar slide. No tests, no weighting, no
causal reading. Review text is read in place and never written out; outputs
are aggregate counts only.

Writes output/katsuyama_friction/{katsuyama_friction_counts.csv,
katsuyama_friction_keyword_hits.csv, katsuyama_friction_results.json}.

Usage:
    python3 scripts/katsuyama_friction_counts.py [--apify-zips ZIP ...] [--window START END]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.statistical_validation_official import _dedup_respondents, _has_text
from src.friction.tagger import load_codebook, tag_dataframe
from src.official_fukui.ftas import load_japanese_codebook, mask_excluded, tag_ftas_dataframe

FTAS_TAGGED = ROOT / "output" / "official_fukui" / "ftas_tagged_survey.csv"
JA_CODEBOOK = ROOT / "config" / "official_japanese_friction_codebook.yaml"
EN_CODEBOOK = ROOT / "config" / "friction_codebook.yaml"
OUT_DIR = ROOT / "output" / "katsuyama_friction"
APIFY_DIR = ROOT / "data" / "operator_supplied" / "google_reviews_apify"
# Pulls used for the 2026-12-08 seminar slide. Checksums in APIFY_DIR/SHA256SUMS.
APIFY_ZIPS = [
    APIFY_DIR / "katsuyama_google_reviews_2026-12-07.zip",
    APIFY_DIR / "paper_e_google_reviews_2026-11-06.zip",  # Dinosaur Museum (plus non-Katsuyama places)
    APIFY_DIR / "katsuyama_dinosaur_forest_google_reviews_2026-11-06.zip",
]

FTAS_MUNICIPALITY = "勝山市"
GOOGLE_ADDRESS_MATCH = "勝山市"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _date_range(series: pd.Series) -> list[str]:
    dt = pd.to_datetime(series, errors="coerce", utc=True).dropna()
    return [dt.min().date().isoformat(), dt.max().date().isoformat()]


def _count_rows(df: pd.DataFrame, codes: list[str], labels: dict, source: str, language: str) -> list[dict]:
    """One row per friction code: tagged count over n texts in df."""
    n = len(df)
    return [{
        "source": source,
        "language": language,
        "friction_code": code,
        "label": labels[code],
        "count": int(df[code].astype(bool).sum()),
        "n": n,
        "pct": round(100 * df[code].astype(bool).sum() / n, 2) if n else None,
    } for code in codes]


def _ja_keyword_hits(df: pd.DataFrame, text_col: str, codebook: dict, codes: list[str], source: str) -> list[dict]:
    """Texts containing each Japanese keyword, for manual audit of tag validity.

    A text can hit several keywords of one code, so hits can sum above the code count.
    Each code's exclude phrases are masked first, as in tagging.
    """
    texts = df[text_col].fillna("").astype(str)
    rows = []
    for code in codes:
        masked = texts.apply(mask_excluded, exclude=codebook[code]["exclude"])
        rows += [{"source": source, "friction_code": code, "keyword": kw,
                  "texts_hit": int(masked.str.contains(kw, regex=False).sum())}
                 for kw in codebook[code]["keywords"]]
    return rows


def ftas_counts(ja_codes: list[str], labels: dict) -> tuple[list[dict], dict, pd.DataFrame]:
    df = pd.read_csv(FTAS_TAGGED, low_memory=False)
    kat = df[df["municipality"] == FTAS_MUNICIPALITY]
    deduped, audit = _dedup_respondents(kat)
    writers = deduped[_has_text(deduped)]
    meta = {
        "input": str(FTAS_TAGGED.relative_to(ROOT)),
        "input_sha256": _sha256(FTAS_TAGGED),
        "filter": f"municipality == {FTAS_MUNICIPALITY}",
        "n_response_rows": int(len(kat)),
        "dedup": audit,
        "n_respondents": int(len(deduped)),
        "n_text_writers": int(len(writers)),
        "denominator": "text-writers (non-empty friction_source_text)",
        "response_date_range_utc": _date_range(writers["response_datetime"]),
        "response_areas": {k: int(v) for k, v in writers["response_area"].value_counts().items()},
    }
    return _count_rows(writers, ja_codes, labels, "ftas", "japanese"), meta, writers


def _rel(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def _read_zips(zips: list[Path], name: str) -> tuple[pd.DataFrame, list[dict]]:
    """Concatenate every */<name> member (Apify CSV, UTF-8 with BOM) in the zips, all columns as strings.

    Returns the frame and one {zip, zip_sha256, member, member_sha256} record per member read.
    """
    frames, records = [], []
    for z in zips:
        with zipfile.ZipFile(z) as zf:
            for member in sorted(m for m in zf.namelist() if m.endswith("/" + name)):
                raw = zf.read(member)
                frames.append(pd.read_csv(io.BytesIO(raw), dtype=str, encoding="utf-8-sig"))
                records.append({"zip": _rel(z), "zip_sha256": _sha256(z), "member": member,
                                "member_sha256": hashlib.sha256(raw).hexdigest()})
    return pd.concat(frames, ignore_index=True), records


def google_counts(zips: list[Path], window: list[str], ja_codebook: dict,
                  en_codebook: dict, ja_codes: list[str], labels: dict) -> tuple[list[dict], dict, pd.DataFrame]:
    """Tag Katsuyama Google reviews from Apify pull zips; window is [start, end] as ISO dates, inclusive."""
    places, place_inputs = _read_zips(zips, "places.csv")
    places = places[places["address"].str.contains(GOOGLE_ADDRESS_MATCH, na=False)].drop_duplicates("placeId")

    reviews, review_inputs = _read_zips(zips, "reviews.csv")
    deduped = reviews.drop_duplicates("reviewId")
    kat = deduped[deduped["placeId"].isin(places["placeId"])]
    has_text = kat["text"].fillna("").str.strip() != ""
    day = pd.to_datetime(kat["publishedAtDate"], utc=True).dt.date.astype(str)
    in_window = (day >= window[0]) & (day <= window[1])
    texts = kat[has_text & in_window]

    lang = texts["originalLanguage"].fillna("")
    ja = tag_ftas_dataframe(texts[lang == "ja"], "text", ja_codebook)
    en = tag_dataframe(texts[lang.str.split("-").str[0] == "en"], "text", en_codebook)  # en, en-GB, ...
    rows = (_count_rows(ja, ja_codes, labels, "google_reviews", "japanese")
            + _count_rows(en, ja_codes, labels, "google_reviews", "english"))
    meta = {
        "inputs": review_inputs + place_inputs,
        "filter": f"placeId in places.csv rows whose address contains {GOOGLE_ADDRESS_MATCH}",
        "n_duplicate_review_ids_dropped": int(len(reviews) - len(deduped)),
        "n_reviews_all": int(len(kat)),
        "n_reviews_with_text": int(has_text.sum()),
        "window_utc": window,
        "n_text_reviews_outside_window_dropped": int((has_text & ~in_window).sum()),
        "places": [{
            "placeId": pid,
            "title": title,
            "n_reviews_all": int((kat["placeId"] == pid).sum()),
            "n_reviews_with_text": int(((kat["placeId"] == pid) & has_text).sum()),
            "n_text_in_window": int((texts["placeId"] == pid).sum()),
        } for pid, title in zip(places["placeId"], places["title"]) if (kat["placeId"] == pid).any()],
        "n_reviews": int(len(texts)),
        "n_by_language_group": {"japanese": int(len(ja)), "english": int(len(en)),
                                "other": int(len(texts) - len(ja) - len(en))},
        "n_by_original_language": {k: int(v) for k, v in lang.value_counts().items()},
        "review_date_range_utc": _date_range(texts["publishedAtDate"]),
        "untagged_language_groups": "originalLanguage other than ja and en has no codebook",
    }
    return rows, meta, ja


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apify-zips", type=Path, nargs="+", default=APIFY_ZIPS,
                        help="Apify pull zips holding */reviews.csv and */places.csv (default: APIFY_ZIPS)")
    parser.add_argument("--window", nargs=2, metavar=("START", "END"),
                        help="Review date window, ISO dates inclusive (default: FTAS response date range)")
    args = parser.parse_args()

    ja_codebook = load_japanese_codebook(JA_CODEBOOK)
    en_codebook = load_codebook(EN_CODEBOOK)
    ja_codes = [c for c, a in ja_codebook.items() if a.get("type") == "friction"]
    missing = set(ja_codes) - set(en_codebook)
    if missing:
        raise SystemExit(f"English codebook lacks codes: {sorted(missing)}")
    labels = {c: ja_codebook[c]["label"] for c in ja_codes}

    ftas_rows, ftas_meta, ftas_texts = ftas_counts(ja_codes, labels)
    window = args.window or ftas_meta["response_date_range_utc"]
    google_rows, google_meta, google_ja = google_counts(
        [p.resolve() for p in args.apify_zips], window,
        ja_codebook, en_codebook, ja_codes, labels)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    counts_path = OUT_DIR / "katsuyama_friction_counts.csv"
    pd.DataFrame(ftas_rows + google_rows).to_csv(counts_path, index=False)
    hits_path = OUT_DIR / "katsuyama_friction_keyword_hits.csv"
    pd.DataFrame(_ja_keyword_hits(ftas_texts, "friction_source_text", ja_codebook, ja_codes, "ftas")
                 + _ja_keyword_hits(google_ja, "text", ja_codebook, ja_codes, "google_reviews_japanese")
                 ).to_csv(hits_path, index=False)
    results = {
        "script": "scripts/katsuyama_friction_counts.py",
        "command": " ".join(["python3"] + sys.argv),
        "codebooks": {
            "japanese": {"path": str(JA_CODEBOOK.relative_to(ROOT)), "sha256": _sha256(JA_CODEBOOK)},
            "english": {"path": str(EN_CODEBOOK.relative_to(ROOT)), "sha256": _sha256(EN_CODEBOOK)},
        },
        "ftas": ftas_meta,
        "google_reviews": google_meta,
        "counts_csv": str(counts_path.relative_to(ROOT)),
        "keyword_hits_csv": str(hits_path.relative_to(ROOT)),
    }
    (OUT_DIR / "katsuyama_friction_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print(pd.DataFrame(ftas_rows + google_rows).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
