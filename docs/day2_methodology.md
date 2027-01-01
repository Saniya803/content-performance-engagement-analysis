# Day 2: content performance and engagement analysis

Run `python src/complete_day2.py` after successful Day 1. The DuckDB database
is opened read-only. The script generates 25 SQL queries and their CSV outputs,
descriptive statistics, nine figures, Spearman correlations, five hypothesis
tests per cohort (where sufficient data exist), and a four-model comparison.

## Analytical grain and scope
- Latest snapshot per video and period for video performance; daily snapshots
  for longitudinal analysis; eligible first-observation rows for trending speed.
- Historical and December 2026 cohorts are separate; no interpolation across
  missing periods. Use calendar-day trending proxy, not hours.
- Engagement = (likes + comments) / views x 100 where all inputs are available.
  Disabled engagement and zero denominators are unavailable, not zero.
- Cumulative views refer to global video metrics at different snapshot ages.
  Category/publishing comparisons are descriptive, not age-adjusted or causal.
- Rank categories with at least 30 measured videos; small groups remain visible
  in raw SQL results. Negative view changes are retained as possible corrections.

## Statistics
Spearman for monotonic associations, Kruskal-Wallis for multi-group rank
comparisons (unequal distribution shapes can affect interpretation), and
Mann-Whitney U for two-group rank comparisons. Report sample sizes and effects,
with Holm correction across executed hypothesis tests. Significance does not
imply practical importance; shared channels and collection patterns may violate
independence. Treat tests as exploratory rather than causal or confirmatory.
Pairwise correlations are descriptive; unavailable metrics are not filled.

## Predictive modeling
Target: calendar days from publication to first observed trending, conditional
on being in the eligible trending dataset. Numeric and categorical metadata
are taken at first observed trending, potentially edited after publication.
This is retrospective prediction, not a proven upload-time forecasting tool.
No views, likes, comments, target-derived fields or post-observation growth in X.
Chronological publication-date train/validation/test splits with labels
available before each training cutoff; no overlapping video IDs. Fit all
preprocessing on training only; select by validation MAE and refit on historical
labels available before the test cutoff. Report historical holdout and separate
December external evaluation; never tune on either test. Compare median baseline,
Ridge linear regression, random forest and histogram gradient boosting.
Predictions clipped at zero; MAE and RMSE in days, R2 relative to test mean.
Censoring and selection bias remain; no claim about arbitrary YouTube uploads.
The model artifact and per-video predictions remain in ignored processed data.

## Outputs
- sql/02_content_analysis.sql
- reports/day2/sql/ (25 query outputs)
- reports/day2/charts/ (nine PNG charts)
- reports/day2/descriptive_statistics.csv
- reports/day2/spearman_correlations.csv
- reports/day2/hypothesis_tests.csv
- reports/day2/model_split.json
- reports/day2/model_metrics.csv
- reports/day2/day2_summary.json
- data/processed/day2/ (local model and predictions)
