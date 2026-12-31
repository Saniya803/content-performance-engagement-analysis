"""Finish Day 1 from the existing, successfully ingested DuckDB database.

Run from the project root: python src/complete_day1.py
No source data is rewritten. The generated SQL is also saved in sql/.
"""
from pathlib import Path
from datetime import datetime
from time import perf_counter
import json
import shutil

import duckdb

# Every SQL statement is run separately, on the same connection.
# The first four work tables are temporary; final analytical tables persist.
STEPS = [
    ("standardized_videos", r"""
CREATE OR REPLACE TEMP TABLE standardized_videos AS
SELECT
    NULLIF(TRIM(video_id), '') AS video_id,
    NULLIF(TRIM(title), '') AS title,
    NULLIF(TRIM(channelId), '') AS channel_id,
    NULLIF(TRIM(channelTitle), '') AS channel_title,
    NULLIF(TRIM(categoryId), '') AS category_id,
    TRY_CAST(publishedAt AS TIMESTAMPTZ) AS published_at,
    TRY_CAST(trending_date AS TIMESTAMPTZ) AS observed_at,
    CASE WHEN REGEXP_FULL_MATCH(TRIM(view_count), '[0-9]+')
         THEN TRY_CAST(view_count AS BIGINT) END AS views,
    CASE WHEN REGEXP_FULL_MATCH(TRIM(likes), '[0-9]+')
         THEN TRY_CAST(likes AS BIGINT) END AS raw_likes,
    CASE WHEN REGEXP_FULL_MATCH(TRIM(comment_count), '[0-9]+')
         THEN TRY_CAST(comment_count AS BIGINT) END AS raw_comments,
    NULLIF(TRIM(tags), '') AS tags,
    NULLIF(TRIM(description), '') AS description,
    TRY_CAST(comments_disabled AS BOOLEAN) AS comments_disabled,
    TRY_CAST(ratings_disabled AS BOOLEAN) AS ratings_disabled,
    country_code,
    country
FROM raw_videos
"""),
    ("valid_observations", r"""
CREATE OR REPLACE TEMP TABLE valid_observations AS
SELECT *,
    CAST(published_at AS DATE) AS published_date_utc,
    CAST(observed_at AS DATE) AS observation_date
FROM standardized_videos
WHERE REGEXP_FULL_MATCH(video_id, '[A-Za-z0-9_-]{11}')
  AND published_at IS NOT NULL
  AND observed_at IS NOT NULL
  AND CAST(observed_at AS DATE) >= CAST(published_at AS DATE)
"""),
    ("distinct_observations", r"""
CREATE OR REPLACE TEMP TABLE distinct_observations AS
SELECT DISTINCT * FROM valid_observations
"""),
    ("conflicting_observations", r"""
CREATE OR REPLACE TABLE conflicting_observations AS
SELECT video_id, country_code, observed_at,
       COUNT(*) AS conflicting_records
FROM distinct_observations
GROUP BY video_id, country_code, observed_at
HAVING COUNT(*) > 1
"""),
    ("clean_observations", r"""
CREATE OR REPLACE TEMP TABLE clean_observations AS
SELECT v.* EXCLUDE (raw_likes, raw_comments, channel_title),
    COALESCE(v.channel_title, 'Unknown') AS channel_title,
    v.channel_title IS NULL AS channel_title_missing,
    COALESCE(c.category_name, 'Unknown') AS category_name,
    c.category_id IS NULL AS category_unmapped,
    CASE WHEN v.ratings_disabled = FALSE THEN v.raw_likes END AS likes,
    CASE WHEN v.comments_disabled = FALSE THEN v.raw_comments END AS comments
FROM distinct_observations v
LEFT JOIN categories c
  ON v.category_id = c.category_id
 AND v.country_code = c.country_code
WHERE NOT EXISTS (
    SELECT 1 FROM conflicting_observations d
    WHERE d.video_id = v.video_id
      AND d.country_code = v.country_code
      AND d.observed_at = v.observed_at
)
"""),
    ("collection_calendar", r"""
CREATE OR REPLACE TABLE collection_calendar AS
WITH available_days AS (
    SELECT DISTINCT CAST(observed_at AS DATE) AS observation_date
    FROM standardized_videos
    WHERE observed_at IS NOT NULL
), previous_days AS (
    SELECT *, LAG(observation_date) OVER (ORDER BY observation_date) AS previous_date
    FROM available_days
), boundaries AS (
    SELECT *,
      CASE WHEN previous_date IS NULL
             OR DATE_DIFF('day', previous_date, observation_date) > 1
           THEN 1 ELSE 0 END AS new_segment
    FROM previous_days
), numbered AS (
    SELECT observation_date,
      CAST(SUM(new_segment) OVER (
        ORDER BY observation_date ROWS UNBOUNDED PRECEDING
      ) AS BIGINT) AS segment_id
    FROM boundaries
)
SELECT observation_date, segment_id,
       MIN(observation_date) OVER (PARTITION BY segment_id) AS segment_start,
       MAX(observation_date) OVER (PARTITION BY segment_id) AS segment_end
FROM numbered
"""),
    ("video_snapshots", r"""
CREATE OR REPLACE TABLE video_snapshots AS
WITH historical AS (
    SELECT c.*, cal.segment_id, cal.segment_start, cal.segment_end,
        MIN(c.observation_date) OVER (
            PARTITION BY c.video_id, c.country_code
        ) AS first_observed_date,
        MIN(c.published_at) OVER (
            PARTITION BY c.video_id, c.country_code
        ) AS earliest_published_at,
        MAX(c.published_at) OVER (
            PARTITION BY c.video_id, c.country_code
        ) AS latest_published_at,
        LAG(c.views) OVER (
            PARTITION BY c.video_id, c.country_code, cal.segment_id
            ORDER BY c.observed_at
        ) AS previous_views,
        LAG(c.observation_date) OVER (
            PARTITION BY c.video_id, c.country_code, cal.segment_id
            ORDER BY c.observed_at
        ) AS previous_observation_date
    FROM clean_observations c
    JOIN collection_calendar cal ON c.observation_date = cal.observation_date
), features AS (
    SELECT * EXCLUDE (
        tags, description, earliest_published_at, latest_published_at
    ),
        CASE WHEN observation_date >= DATE '2026-12-01'
               AND observation_date < DATE '2027-01-01'
             THEN '2026_December'
             WHEN observation_date < DATE '2025-01-01'
             THEN '2020_2024_Historical'
             ELSE 'Other' END AS analysis_period,
        YEAR(published_at + INTERVAL '330 minutes') AS upload_year,
        MONTH(published_at + INTERVAL '330 minutes') AS upload_month,
        HOUR(published_at + INTERVAL '330 minutes') AS upload_hour_ist,
        DAYNAME(published_at + INTERVAL '330 minutes') AS upload_day,
        CASE WHEN DAYOFWEEK(published_at + INTERVAL '330 minutes') IN (0, 6)
             THEN 1 ELSE 0 END AS is_weekend,
        LENGTH(title) AS title_length,
        CASE WHEN title IS NOT NULL
             THEN ARRAY_LENGTH(REGEXP_SPLIT_TO_ARRAY(title, '\s+'))
        END AS title_word_count,
        CASE WHEN tags IS NULL THEN NULL
             WHEN LOWER(tags) = '[none]' THEN 0
             ELSE ARRAY_LENGTH(STRING_SPLIT(tags, '|')) END AS tag_count,
        LENGTH(description) AS description_length,
        description IS NULL AS description_missing,
        ROUND(100.0 * (likes + comments) / NULLIF(views, 0), 4)
            AS engagement_rate_pct,
        ROUND(100.0 * likes / NULLIF(views, 0), 4)
            AS like_to_view_ratio_pct,
        ROUND(100.0 * comments / NULLIF(views, 0), 4)
            AS comment_to_view_ratio_pct,
        earliest_published_at = latest_published_at AS publication_consistent,
        CASE WHEN earliest_published_at = latest_published_at
             THEN DATE_DIFF('day', published_date_utc, first_observed_date)
        END AS time_to_first_observed_days,
        DATE_DIFF('day', published_date_utc, observation_date) AS video_age_days,
        views - previous_views AS view_growth,
        ROUND(100.0 * (views - previous_views) / NULLIF(previous_views, 0), 4)
            AS view_growth_rate_pct,
        DATE_DIFF('day', previous_observation_date, observation_date)
            AS observation_gap_days
    FROM historical
)
SELECT *,
    ROUND(1.0 * view_growth / NULLIF(observation_gap_days, 0), 4)
        AS average_daily_view_growth
FROM features
"""),
    ("video_summary", r"""
CREATE OR REPLACE TABLE video_summary AS
WITH ranked AS (
    SELECT *, ROW_NUMBER() OVER (
        PARTITION BY video_id, country_code ORDER BY observed_at DESC
    ) AS observation_rank
    FROM video_snapshots
), metrics AS (
    SELECT video_id, country_code,
        COUNT(*) AS observation_count,
        COUNT(DISTINCT observation_date) AS observed_trending_days,
        MIN(observation_date) AS first_snapshot_date,
        MAX(observation_date) AS last_snapshot_date
    FROM video_snapshots
    GROUP BY video_id, country_code
)
SELECT r.* EXCLUDE (observation_rank),
       m.observation_count, m.observed_trending_days,
       m.first_snapshot_date, m.last_snapshot_date,
       DATE_DIFF('day', m.first_snapshot_date, m.last_snapshot_date) + 1
           AS observed_span_days
FROM ranked r
JOIN metrics m ON r.video_id = m.video_id AND r.country_code = m.country_code
WHERE r.observation_rank = 1
"""),
    ("video_period_summary", r"""
CREATE OR REPLACE TABLE video_period_summary AS
WITH ranked AS (
    SELECT *, ROW_NUMBER() OVER (
        PARTITION BY video_id, country_code, analysis_period
        ORDER BY observed_at DESC
    ) AS observation_rank
    FROM video_snapshots
)
SELECT * EXCLUDE (observation_rank)
FROM ranked WHERE observation_rank = 1
"""),
    ("modeling_dataset", r"""
CREATE OR REPLACE TABLE modeling_dataset AS
WITH first_records AS (
    SELECT *, ROW_NUMBER() OVER (
        PARTITION BY video_id, country_code ORDER BY observed_at
    ) AS first_rank
    FROM video_snapshots
)
SELECT f.video_id, f.country_code, f.category_name, f.published_at,
       f.first_observed_date, f.analysis_period, f.segment_id,
       f.upload_month, f.upload_hour_ist, f.upload_day, f.is_weekend,
       f.title_length, f.title_word_count, f.tag_count, f.description_length,
       f.description_missing, f.time_to_first_observed_days
FROM first_records f
WHERE f.first_rank = 1
  AND f.publication_consistent
  AND f.published_date_utc >= f.segment_start
  AND f.time_to_first_observed_days >= 0
  AND NOT EXISTS (
      SELECT 1 FROM conflicting_observations d
      WHERE d.video_id = f.video_id AND d.country_code = f.country_code
  )
"""),
]

EXPORT_TABLES = (
    "video_snapshots", "video_summary", "video_period_summary",
    "modeling_dataset", "categories", "collection_calendar"
)


def count(con, table):
    return int(con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])


def scalar(con, query):
    return int(con.execute(query).fetchone()[0])


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")


def save_sql(sql_path, processed_dir):
    """Repair the empty file; preserve a backup if local SQL differs."""
    sql = "-- Day 1 transformations; executed in order by complete_day1.py.\n\n"
    sql += "\n\n".join(f"-- Build {name}\n{statement.strip()};"
                       for name, statement in STEPS) + "\n"
    sql_path.parent.mkdir(parents=True, exist_ok=True)
    if sql_path.exists():
        previous = sql_path.read_text(encoding="utf-8-sig")
        if previous.strip() and previous != sql:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            backup = processed_dir / f"01_prepare_analytics_{stamp}.sql.bak"
            shutil.copy2(sql_path, backup)
            print(f"Previous non-empty SQL backed up: {backup.name}")
    sql_path.write_text(sql, encoding="utf-8")
    print(f"SQL file ready: {sql_path} ({sql_path.stat().st_size:,} bytes)")


def cleaning_audit(con):
    raw = count(con, "raw_videos")
    valid = count(con, "valid_observations")
    distinct = count(con, "distinct_observations")
    clean = count(con, "video_snapshots")
    conflict = scalar(con, "SELECT COALESCE(SUM(conflicting_records), 0) FROM conflicting_observations")
    return {
        "raw_observations": raw,
        "invalid_required_records_removed": raw - valid,
        "identical_analytical_records_removed": valid - distinct,
        "conflicting_records_removed": conflict,
        "conflicting_keys": count(con, "conflicting_observations"),
        "clean_observations": clean,
        "unique_videos": count(con, "video_summary"),
        "video_period_records": count(con, "video_period_summary"),
        "modeling_records": count(con, "modeling_dataset"),
        "collection_dates": count(con, "collection_calendar"),
        "missing_descriptions_retained": scalar(con, "SELECT COUNT(*) FROM video_snapshots WHERE description_missing"),
        "unmapped_category_observations_retained": scalar(con, "SELECT COUNT(*) FROM video_snapshots WHERE category_unmapped"),
        "zero_view_observations_retained": scalar(con, "SELECT COUNT(*) FROM video_snapshots WHERE views = 0"),
        "retention_percentage": round(100 * clean / raw, 2) if raw else 0
    }


def validate(con, audit, reports_dir):
    queries = {
        "invalid_video_ids": """SELECT COUNT(*) FROM video_snapshots
            WHERE video_id IS NULL OR NOT REGEXP_FULL_MATCH(video_id, '[A-Za-z0-9_-]{11}')""",
        "invalid_required_dates": """SELECT COUNT(*) FROM video_snapshots
            WHERE published_at IS NULL OR observed_at IS NULL
               OR observation_date < published_date_utc""",
        "negative_counts": """SELECT COUNT(*) FROM video_snapshots
            WHERE views < 0 OR likes < 0 OR comments < 0""",
        "duplicate_snapshot_keys": """SELECT COUNT(*) FROM (
            SELECT video_id,country_code,observed_at FROM video_snapshots
            GROUP BY 1,2,3 HAVING COUNT(*) > 1) q""",
        "duplicate_summary_keys": """SELECT COUNT(*) FROM (
            SELECT video_id,country_code FROM video_summary
            GROUP BY 1,2 HAVING COUNT(*) > 1) q""",
        "duplicate_period_keys": """SELECT COUNT(*) FROM (
            SELECT video_id,country_code,analysis_period FROM video_period_summary
            GROUP BY 1,2,3 HAVING COUNT(*) > 1) q""",
        "duplicate_model_keys": """SELECT COUNT(*) FROM (
            SELECT video_id,country_code FROM modeling_dataset
            GROUP BY 1,2 HAVING COUNT(*) > 1) q""",
        "invalid_engagement_denominator": """SELECT COUNT(*) FROM video_snapshots
            WHERE (views IS NULL OR views = 0)
              AND (engagement_rate_pct IS NOT NULL OR like_to_view_ratio_pct IS NOT NULL
                   OR comment_to_view_ratio_pct IS NOT NULL)""",
        "invalid_upload_hours": """SELECT COUNT(*) FROM video_snapshots
            WHERE upload_hour_ist IS NULL OR upload_hour_ist NOT BETWEEN 0 AND 23""",
        "negative_trending_times": """SELECT COUNT(*) FROM video_snapshots
            WHERE time_to_first_observed_days < 0""",
        "invalid_model_targets": """SELECT COUNT(*) FROM modeling_dataset
            WHERE time_to_first_observed_days IS NULL OR time_to_first_observed_days < 0""",
        "invalid_calendar_segment": """SELECT COUNT(*) FROM video_snapshots
            WHERE observation_date < segment_start OR observation_date > segment_end
               OR segment_id IS NULL""",
        "disabled_engagement_not_masked": """SELECT COUNT(*) FROM video_snapshots
            WHERE (comments_disabled = TRUE AND comments IS NOT NULL)
               OR (ratings_disabled = TRUE AND likes IS NOT NULL)""",
        "model_publication_outside_collection_segment": """SELECT COUNT(*) FROM modeling_dataset m
            JOIN collection_calendar c ON m.first_observed_date = c.observation_date
            WHERE CAST(m.published_at AS DATE) < c.segment_start""",
        "video_summary_reconciliation": """SELECT ABS(
            (SELECT COUNT(*) FROM video_summary) -
            (SELECT COUNT(*) FROM (SELECT DISTINCT video_id,country_code FROM video_snapshots) q)
            )""",
        "period_summary_reconciliation": """SELECT ABS(
            (SELECT COUNT(*) FROM video_period_summary) -
            (SELECT COUNT(*) FROM (SELECT DISTINCT video_id,country_code,analysis_period
              FROM video_snapshots) q))""",
    }
    results = []
    for name, query in queries.items():
        failures = scalar(con, query)
        results.append({"check": name, "failed_records": failures,
                        "status": "PASS" if failures == 0 else "FAIL"})
    accounted = sum(audit[k] for k in (
        "invalid_required_records_removed", "identical_analytical_records_removed",
        "conflicting_records_removed", "clean_observations"))
    extra = {
        "cleaning_record_reconciliation": abs(audit["raw_observations"] - accounted),
        "non_empty_analytical_dataset": int(audit["clean_observations"] == 0),
        "snapshot_to_clean_table_reconciliation": abs(count(con, "clean_observations") -
                                                      audit["clean_observations"])
    }
    for name, failures in extra.items():
        results.append({"check": name, "failed_records": failures,
                        "status": "PASS" if failures == 0 else "FAIL"})
    for item in results:
        print(f"  {item['check']}: {item['status']} ({item['failed_records']:,})")
    passed = sum(item["status"] == "PASS" for item in results)
    report = {"total_checks": len(results), "passed": passed,
              "failed": len(results) - passed, "checks": results}
    write_json(reports_dir / "validation_report.json", report)
    if report["failed"]:
        raise RuntimeError("Validation failed; see reports/validation_report.json. SQL changes rolled back.")
    return report


def export_parquet(con, processed_dir, reports_dir):
    verified = []
    staged = []
    for table in EXPORT_TABLES:
        destination = processed_dir / f"{table}.parquet"
        temp = processed_dir / f"{table}.parquet.tmp"
        if temp.exists():
            temp.unlink()
        # DuckDB's COPY path is a SQL literal; escape single quotes in local paths.
        safe_path = temp.as_posix().replace("'", "''")
        con.execute(f'COPY (SELECT * FROM "{table}") TO \'{safe_path}\' '
                    "(FORMAT PARQUET, COMPRESSION ZSTD)")
        rows = count(con, table)
        file_rows = int(con.execute("SELECT COUNT(*) FROM read_parquet(?)",
                                    [str(temp)]).fetchone()[0])
        if rows != file_rows:
            raise RuntimeError(f"Parquet reconciliation failed: {table}")
        staged.append((temp, destination))
        verified.append({"table": table, "filename": destination.name,
                         "records": rows, "file_size_mb": round(temp.stat().st_size / 1024**2, 3),
                         "record_reconciliation": "PASS"})
    for temp, destination in staged:
        temp.replace(destination)
    for item in verified:
        print(f"  {item['filename']}: {item['records']:,} records | PASS")
    write_json(reports_dir / "parquet_export_report.json", verified)
    return verified


def write_methodology(root_dir, audit, inspection):
    docs = root_dir / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    path = docs / "data_methodology.md"
    if path.exists() and path.stat().st_size:
        return
    path.write_text(f"""# Data processing methodology

## Source and scope
YouTube Trending Video Dataset, Rishav Sharma (Kaggle).
https://www.kaggle.com/datasets/rsrishav/youtube-trending-video-dataset

India regional list. Recovered source observations: {audit['raw_observations']:,}.
Observed date range: {inspection.get('earliest_observation', 'see inspection report')}
to {inspection.get('latest_observation', 'see inspection report')}.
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

Clean observations: {audit['clean_observations']:,}.
Unique videos after analytical cleaning: {audit['unique_videos']:,}.
Eligible retrospective modeling records: {audit['modeling_records']:,}.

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
""", encoding="utf-8")


def run_pipeline(root_dir, db_path, reports_dir, processed_dir, sql_path):
    start = perf_counter()
    for directory in (reports_dir, processed_dir):
        directory.mkdir(parents=True, exist_ok=True)
    if not db_path.is_file():
        raise FileNotFoundError(f"Existing database not found: {db_path}")
    inspection = json.loads((reports_dir / "dataset_inspection.json").read_text(encoding="utf-8-sig"))
    expected_rows = int(inspection["accepted_records"])
    expected_categories = int(inspection["available_categories"])
    con = duckdb.connect(str(db_path))
    try:
        con.execute("SET memory_limit = '2GB'")
        con.execute("SET threads = 2")
        con.execute("SET TimeZone = 'UTC'")
        if count(con, "raw_videos") != expected_rows:
            raise RuntimeError("Existing raw_videos count differs from inspection report.")
        if count(con, "categories") != expected_categories:
            raise RuntimeError("Existing categories count differs from inspection report.")
        print(f"Existing database verified: {expected_rows:,} observations, {expected_categories} categories.")
        print("Existing ingestion and profiling are reused; source data is not changed.")
        save_sql(sql_path, processed_dir)
        print("\n[1/3] SQL cleaning, feature engineering and modeling")
        con.execute("BEGIN TRANSACTION")
        try:
            for i, (name, query) in enumerate(STEPS, 1):
                print(f"  {i}/{len(STEPS)} Building {name} ...", flush=True)
                con.execute(query)
                con.execute(f'SELECT * FROM "{name}" LIMIT 0')
            audit = cleaning_audit(con)
            for key, value in audit.items():
                print(f"  {key}: {value}")
            print("\n[2/3] Data validation")
            validation = validate(con, audit, reports_dir)
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        write_json(reports_dir / "cleaning_audit.json", audit)
        print("\n[3/3] Parquet export and documentation")
        files = export_parquet(con, processed_dir, reports_dir)
        write_methodology(root_dir, audit, inspection)
        summary = {"status": "Completed", "cleaning_audit": audit,
                   "validation": validation, "exported_files": files,
                   "runtime_seconds": round(perf_counter() - start, 2)}
        write_json(reports_dir / "day1_summary.json", summary)
        print("\nDAY 1 DATA PIPELINE COMPLETED")
        print(f"Clean observations: {audit['clean_observations']:,}")
        print(f"Unique videos: {audit['unique_videos']:,}")
        print(f"Modeling records: {audit['modeling_records']:,}")
        print(f"Validation checks: {validation['passed']}/{validation['total_checks']} passed")
        print(f"Final summary: {reports_dir / 'day1_summary.json'}")
        if not audit["modeling_records"]:
            print("WARNING: No eligible retrospective modeling records; revisit the prediction target on Day 2.")
        return summary
    finally:
        con.close()


def main():
    from config import ROOT_DIR, DB_PATH, REPORTS_DIR, PROCESSED_DIR
    run_pipeline(ROOT_DIR, DB_PATH, REPORTS_DIR, PROCESSED_DIR,
                 ROOT_DIR / "sql" / "01_prepare_analytics.sql")


if __name__ == "__main__":
    main()
