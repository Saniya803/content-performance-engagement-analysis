-- Day 2 analytical SQL. Run against the Day 1 DuckDB database.

-- 01_data_coverage
SELECT analysis_period, MIN(observation_date) AS first_date,
 MAX(observation_date) AS last_date, COUNT(DISTINCT observation_date) AS observed_days,
 COUNT(*) AS observations, COUNT(DISTINCT video_id) AS unique_videos
FROM video_snapshots GROUP BY analysis_period ORDER BY first_date;

-- 02_monthly_observations
SELECT analysis_period, CAST(DATE_TRUNC('month', observation_date) AS DATE) AS month,
 COUNT(*) AS observations, COUNT(DISTINCT video_id) AS unique_videos,
 COUNT(DISTINCT observation_date) AS observed_days,
 ROUND(COUNT(*) * 1.0 / COUNT(DISTINCT observation_date), 2) AS observations_per_observed_day
FROM video_snapshots GROUP BY 1, 2 ORDER BY 2;

-- 03_video_level_overview
SELECT analysis_period, COUNT(*) AS unique_video_periods, COUNT(views) AS known_views,
 MEDIAN(views) AS median_views, MEDIAN(engagement_rate_pct) AS median_engagement_pct,
 COUNT(engagement_rate_pct) AS known_engagement, MEDIAN(video_age_days) AS median_video_age_days
FROM video_period_summary GROUP BY 1 ORDER BY 1;

-- 04_category_views
SELECT analysis_period, category_name, COUNT(*) AS videos,
 MEDIAN(views) AS median_views, AVG(views) AS mean_views,
 QUANTILE_CONT(views, 0.9) AS p90_views, MEDIAN(video_age_days) AS median_age_days
FROM video_period_summary GROUP BY 1, 2 ORDER BY 1, median_views DESC;

-- 05_category_engagement
SELECT analysis_period, category_name, COUNT(*) AS videos,
 COUNT(engagement_rate_pct) AS measured_videos,
 MEDIAN(engagement_rate_pct) AS median_engagement_pct,
 AVG(engagement_rate_pct) AS mean_engagement_pct
FROM video_period_summary GROUP BY 1, 2 ORDER BY 1, median_engagement_pct DESC;

-- 06_weighted_engagement
SELECT analysis_period, category_name, COUNT(*) AS measured_videos,
 100.0 * SUM(likes + comments) / NULLIF(SUM(views), 0) AS view_weighted_engagement_pct
FROM video_period_summary WHERE engagement_rate_pct IS NOT NULL
GROUP BY 1, 2 ORDER BY 1, view_weighted_engagement_pct DESC;

-- 07_first_observed_performance
WITH first_rows AS (
 SELECT *, ROW_NUMBER() OVER(PARTITION BY video_id, country_code, analysis_period
 ORDER BY observed_at) AS rn FROM video_snapshots
)
SELECT analysis_period, category_name, COUNT(*) AS videos,
 MEDIAN(views) AS median_first_snapshot_views,
 MEDIAN(engagement_rate_pct) AS median_first_snapshot_engagement_pct,
 MEDIAN(video_age_days) AS median_age_days
FROM first_rows WHERE rn=1 GROUP BY 1, 2 ORDER BY 1, median_first_snapshot_views DESC;

-- 08_trending_speed_category
SELECT analysis_period, category_name, COUNT(*) AS eligible_videos,
 MEDIAN(time_to_first_observed_days) AS median_days,
 QUANTILE_CONT(time_to_first_observed_days, 0.25) AS p25_days,
 QUANTILE_CONT(time_to_first_observed_days, 0.75) AS p75_days
FROM modeling_dataset GROUP BY 1, 2 ORDER BY 1, median_days, eligible_videos DESC;

-- 09_trending_speed_hour
SELECT analysis_period, upload_hour_ist, COUNT(*) AS eligible_videos,
 MEDIAN(time_to_first_observed_days) AS median_days
FROM modeling_dataset GROUP BY 1, 2 ORDER BY 1, 2;

-- 10_trending_speed_weekday
SELECT analysis_period, upload_day, COUNT(*) AS eligible_videos,
 MEDIAN(time_to_first_observed_days) AS median_days
FROM modeling_dataset GROUP BY 1, 2 ORDER BY 1, 2;

-- 11_engagement_by_hour
SELECT analysis_period, upload_hour_ist, COUNT(*) AS videos,
 COUNT(engagement_rate_pct) AS measured_videos,
 MEDIAN(engagement_rate_pct) AS median_engagement_pct, MEDIAN(views) AS median_views
FROM video_period_summary GROUP BY 1, 2 ORDER BY 1, 2;

-- 12_engagement_by_weekday
SELECT analysis_period, upload_day, COUNT(*) AS videos,
 COUNT(engagement_rate_pct) AS measured_videos, MEDIAN(engagement_rate_pct) AS median_engagement_pct
FROM video_period_summary GROUP BY 1, 2 ORDER BY 1, 2;

-- 13_weekend_comparison
SELECT analysis_period, CASE WHEN is_weekend=1 THEN 'Weekend' ELSE 'Weekday' END AS day_type,
 COUNT(*) AS videos, MEDIAN(views) AS median_views,
 COUNT(engagement_rate_pct) AS measured_videos, MEDIAN(engagement_rate_pct) AS median_engagement_pct
FROM video_period_summary GROUP BY 1, 2 ORDER BY 1, 2;

-- 14_title_length_bands
WITH bands AS (
 SELECT *, CASE WHEN title_length IS NULL THEN 'Unknown'
 WHEN title_length < 40 THEN '01: Under 40'
 WHEN title_length < 70 THEN '02: 40-69'
 ELSE '03: 70+' END AS title_band FROM video_period_summary
)
SELECT analysis_period, title_band, COUNT(*) AS videos, MEDIAN(views) AS median_views,
 MEDIAN(engagement_rate_pct) AS median_engagement_pct FROM bands GROUP BY 1, 2 ORDER BY 1, 2;

-- 15_tag_count_bands
WITH bands AS (
 SELECT *, CASE WHEN tag_count IS NULL THEN 'Unknown'
 WHEN tag_count=0 THEN '01: None' WHEN tag_count<=5 THEN '02: 1-5'
 WHEN tag_count<=15 THEN '03: 6-15' ELSE '04: 16+' END AS tag_band FROM video_period_summary
)
SELECT analysis_period, tag_band, COUNT(*) AS videos, MEDIAN(views) AS median_views,
 MEDIAN(engagement_rate_pct) AS median_engagement_pct FROM bands GROUP BY 1, 2 ORDER BY 1, 2;

-- 16_description_availability
SELECT analysis_period, description_missing, COUNT(*) AS videos,
 MEDIAN(views) AS median_views, MEDIAN(engagement_rate_pct) AS median_engagement_pct
FROM video_period_summary GROUP BY 1, 2 ORDER BY 1, 2;

-- 17_category_engagement_rank
WITH agg AS (
 SELECT analysis_period, category_name, COUNT(engagement_rate_pct) AS measured_videos,
 MEDIAN(engagement_rate_pct) AS median_engagement_pct
 FROM video_period_summary GROUP BY 1, 2 HAVING COUNT(engagement_rate_pct)>=30
)
SELECT *, DENSE_RANK() OVER(PARTITION BY analysis_period ORDER BY median_engagement_pct DESC) AS rank
FROM agg ORDER BY analysis_period, rank;

-- 18_category_video_share
WITH agg AS (
 SELECT analysis_period, category_name, COUNT(*) AS videos FROM video_period_summary GROUP BY 1, 2
)
SELECT *, ROUND(100.0 * videos / SUM(videos) OVER(PARTITION BY analysis_period), 2) AS share_pct
FROM agg ORDER BY analysis_period, share_pct DESC;

-- 19_active_channels
WITH agg AS (
 SELECT analysis_period, channel_id, MAX(channel_title) AS channel_title,
 COUNT(*) AS videos, MEDIAN(views) AS median_views
 FROM video_period_summary WHERE channel_id IS NOT NULL GROUP BY 1, 2
), ranked AS (
 SELECT *, ROW_NUMBER() OVER(PARTITION BY analysis_period ORDER BY videos DESC, channel_id) AS rank
 FROM agg
)
SELECT * FROM ranked WHERE rank<=10 ORDER BY analysis_period, rank;

-- 20_view_distribution
SELECT analysis_period, COUNT(views) AS measured_videos, MIN(views) AS min_views,
 QUANTILE_CONT(views, 0.25) AS p25_views, MEDIAN(views) AS median_views,
 QUANTILE_CONT(views, 0.75) AS p75_views, QUANTILE_CONT(views, 0.95) AS p95_views,
 MAX(views) AS max_views FROM video_period_summary GROUP BY 1 ORDER BY 1;

-- 21_observed_trending_days
WITH per_video AS (
 SELECT analysis_period, video_id, country_code, COUNT(DISTINCT observation_date) AS observed_days
 FROM video_snapshots GROUP BY 1, 2, 3
)
SELECT analysis_period, observed_days, COUNT(*) AS videos
FROM per_video GROUP BY 1, 2 ORDER BY 1, 2;

-- 22_consecutive_view_growth
WITH per_video AS (
 SELECT analysis_period, category_name, video_id, country_code,
 MEDIAN(view_growth) AS median_daily_change
 FROM video_snapshots WHERE observation_gap_days=1 AND view_growth IS NOT NULL
 GROUP BY 1, 2, 3, 4
)
SELECT analysis_period, category_name, COUNT(*) AS videos_with_pairs,
 MEDIAN(median_daily_change) AS median_video_daily_view_change
FROM per_video GROUP BY 1, 2 ORDER BY 1, median_video_daily_view_change DESC;

-- 23_negative_view_changes
SELECT analysis_period, COUNT(view_growth) AS measured_transitions,
 COUNT(*) FILTER(WHERE view_growth<0) AS negative_changes,
 100.0 * COUNT(*) FILTER(WHERE view_growth<0) / NULLIF(COUNT(view_growth),0) AS negative_change_pct
FROM video_snapshots GROUP BY 1 ORDER BY 1;

-- 24_collection_segment_coverage
SELECT segment_id, MIN(observation_date) AS segment_start, MAX(observation_date) AS segment_end,
 COUNT(*) AS observed_dates FROM collection_calendar GROUP BY 1 ORDER BY 2;

-- 25_period_category_comparison
WITH grp AS (
 SELECT analysis_period, category_name, COUNT(*) AS videos, MEDIAN(views) AS median_views,
 MEDIAN(engagement_rate_pct) AS median_engagement_pct FROM video_period_summary GROUP BY 1, 2
)
SELECT h.category_name, h.videos AS historical_videos, d.videos AS december_videos,
 h.median_views AS historical_median_views, d.median_views AS december_median_views,
 h.median_engagement_pct AS historical_median_engagement_pct,
 d.median_engagement_pct AS december_median_engagement_pct
FROM grp h JOIN grp d ON h.category_name=d.category_name
WHERE h.analysis_period='2020_2024_Historical' AND d.analysis_period='2026_December'
ORDER BY d.videos DESC;
