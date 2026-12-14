# ADR 0042: Katsuyama friction tags, descriptive counts from FTAS and Google reviews

Date: 2026-12-06
Status: **Proposed.** Drafted by an agent for the 2026-12-08 seminar slide; the author has
not reviewed it yet. Numbering follows 0041.

## Context

The thesis now scopes the measurement part to Katsuyama (勝山市). The seminar deck needs a
first count of friction tags there. The FTAS keyword tagger already writes per-municipality
tables, but those use all response rows as the denominator. Google reviews come from Apify
pulls (`compass/Google-Maps-Reviews-Scraper`), stored unchanged as dated zips in
`data/operator_supplied/google_reviews_apify/` (checksums in `SHA256SUMS`). The script reads
`reviews.csv` and `places.csv` inside the zips, so the count reruns from the repository alone.
Reviews change on Google, so a new pull would not reproduce these numbers.

## Decision

`scripts/katsuyama_friction_counts.py` counts tags for one descriptive slide. It runs the
existing taggers without changes. No model, test or weighting is involved.

- **FTAS scope.** `municipality == 勝山市` in `output/official_fukui/ftas_tagged_survey.csv`.
  The first response per `respondent_id` within Katsuyama is kept, using `_dedup_respondents`.
  The denominator is text-writers (`_has_text`), as in `statistical_validation_official.py`.
- **Google scope.** Places whose address in the pull's `places.csv` contains `勝山市`. The script
  joins on `placeId` and does not use a hand-typed list of names. Reviews are deduplicated by
  `reviewId`, and only reviews with text are counted. By default only reviews published inside
  the FTAS response date range are kept, so both sources cover the same period.
- **Codebooks.** Japanese reviews (`originalLanguage` ja) use `config/official_japanese_friction_codebook.yaml`
  through `tag_ftas_dataframe`, the same path as FTAS. English reviews use
  `config/friction_codebook.yaml` through `tag_dataframe`. Other languages are counted but
  not tagged. This is the same split as last semester's `build_multilingual_review_dataset.py`
  (removed in the archive's commit `b5ecc7e`).
- **Disclosure.** The script reads review text where it is and writes only aggregate counts.
- **Audit aid.** It also writes keyword-level hit counts so tag validity can be checked by hand.

## Outputs

`output/katsuyama_friction/` (gitignored, like the rest of `output/`):
`katsuyama_friction_counts.csv`, `katsuyama_friction_keyword_hits.csv`, and
`katsuyama_friction_results.json`. The JSON holds input paths, SHA256 hashes, the dedup audit,
date ranges, the review date window and the exact command.

## Codebook change, 2026-12-07

A keyword-context check on the Katsuyama texts found short stems matching non-complaints:
休み in 夏休み / お盆休み, 滑り in 滑り台 (the 恐竜の森 playground slide), 坂 in place names,
negated 混雑 / 混んで, and 休憩 mostly in neutral mentions of rest areas. The author approved
adding a per-code `exclude` list to `config/official_japanese_friction_codebook.yaml`
(masked before matching, `mask_excluded` in `src/official_fukui/ftas.py`) and narrowing 休憩 to
complaint phrases. The PBL keyword review (青山, `hokuriku-tourist-sentiment-analysis`
`config/reviewed_jp_en_codebook.yaml`) marked 休憩 "no change", so the narrowing departs from it.
The exclusion phrases were chosen from aggregate context counts and are not hand-validated.
The change reaches every script that reads this codebook, not only this ADR's counts.

The 18 "FIX" edits from the PBL review are not applied. Most replace a stem with one inflected
form (混んで to 混んでいた, 並ん to 並んでいた, 閉まって to 閉まってる), which drops other forms
such as 混んでいました, and 予約でき to 予約できる matches the positive form. Pending a decision
with the reviewer.

## Bounds

The output describes tag counts. It is not evidence about causes, and it is not
prevalence. Tags have not been checked by hand. The FTAS and Google samples differ in sites and
who writes. Google covers the places that were pulled, which are not the same set as the FTAS
response areas.
