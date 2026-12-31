-- Day 1 transformations; executed in order by complete_day1.py.

-- Build standardized_videos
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
FROM raw_videos;

-- Build valid_observations
CREATE OR REPLACE TEMP TABLE valid_observations AS
SELECT *,
    CAST(published_at AS DATE) AS published_date_utc,
    CAST(observed_at AS DATE) AS observation_date
FROM standardized_videos
WHERE REGEXP_FULL_MATCH(video_id, '[A-Za-z0-9_-]{11}')
  AND published_at IS NOT NULL
  AND observed_at IS NOT NULL
  AND CAST(observed_at AS DATE) >= CAST(published_at AS DATE);

-- Build distinct_observations
CREATE OR REPLACE TEMP TABLE distinct_observations AS
SELECT DISTINCT * FROM valid_observations;

-- Build conflicting_observations
CREATE OR REPLACE TABLE conflicting_observations AS
SELECT video_id, country_code, observed_at,
       COUNT(*) AS conflicting_records
FROM distinct_observations
GROUP BY video_id, country_code, observed_at
HAVING COUNT(*) > 1;

-- Build clean_observations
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
);

-- Build collection_calendar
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
FROM numbered;

-- Build video_snapshots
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
FROM features;

-- Build video_summary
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
WHERE r.observation_rank = 1;

-- Build video_period_summary
CREATE OR REPLACE TABLE video_period_summary AS
WITH ranked AS (
    SELECT *, ROW_NUMBER() OVER (
        PARTITION BY video_id, country_code, analysis_period
        ORDER BY observed_at DESC
    ) AS observation_rank
    FROM video_snapshots
)
SELECT * EXCLUDE (observation_rank)
FROM ranked WHERE observation_rank = 1;

-- Build modeling_dataset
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
  );
