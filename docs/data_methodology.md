# Data processing methodology

## Source and scope
YouTube Trending Video Dataset, Rishav Sharma (Kaggle).
https://www.kaggle.com/datasets/rsrishav/youtube-trending-video-dataset

India regional list. Recovered source observations: 256,239.
Observed date range: 2020-08-12
to 2026-12-29.
The collection has gaps, including 2025 and most of 2026. Historical and
December 2026 observations are labeled separately.

## Processing
- Recover CSV records and audit parsing failures; leave source files unchanged.
- Ingest recovered observations and JSON category mappings into DuckDB.
- Profile missing values, numerical validity, repeated keys and temporal coverage.
- Standardize types, remove identical analytical records, and quarantine unresolved
  conflicting observation keys. Dislikes and image URLs are not core analysis metrics.
- Retain missing optional metadata, unavailable engagement, zero-view observations
  and legitimate outliers. Unmapped categories are labeled Unknown.
- Create temporal, text, engagement and longitudinal features using SQL queries,
  CTEs and window functions.
- Keep observed record, unique-video and period-level analytical tables separate.
- Validate data and export compressed Parquet files with record reconciliation.

Clean observations: 249,985.
Unique videos after analytical cleaning: 81,449.
Eligible retrospective modeling records: 78,496.

## Limitations
Observation timestamps are daily UTC labels, not exact trending-entry times.
Publishing hour is shown in IST. Cumulative engagement is global video-level
information, not India-specific viewer counts. Collection gaps do not imply
a lack of platform activity. First observed appearance is a proxy for actual
trending entry; metadata may have changed after publication. The modeling
dataset is conditional on observed trending content and cannot predict whether
an arbitrary upload will go viral. Growth is not calculated across gaps in
observed collection days. Observed spans do not imply continuous trending.

## Reproduce Day 1
After recovery, ingestion and profiling, run:

`python src/complete_day1.py`

The SQL file and final audit, validation, export and summary reports are generated
automatically. Raw/processed data and database files remain local.
