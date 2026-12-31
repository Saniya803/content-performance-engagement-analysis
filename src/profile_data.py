
import duckdb
import pandas as pd

from config import DB_PATH, REPORTS_DIR


def profile_data():

    if not DB_PATH.exists():
        raise FileNotFoundError(DB_PATH)

    con = duckdb.connect(
        str(DB_PATH),
        read_only=True
    )

    con.execute("SET memory_limit = '2GB'")
    con.execute("SET TimeZone = 'UTC'")

    print("=" * 60)
    print("DATA PROFILING AND QUALITY ASSESSMENT")
    print("=" * 60)

    try:

        # 1. Overall dataset summary

        total_records = con.execute(
            """
            SELECT COUNT(*)
            FROM raw_videos
            """
        ).fetchone()[0]

        print(f"\nTotal records: {total_records:,}")

        if total_records == 0:
            raise ValueError("Dataset is empty.")

        schema = con.execute(
            "DESCRIBE raw_videos"
        ).fetchdf()

        print("\nDataset schema:")
        print(schema.to_string(index=False))

        schema.to_csv(
            REPORTS_DIR / "schema_report.csv",
            index=False
        )

        # 2. Missing value analysis

        missing_expressions = []

        for column in schema["column_name"]:

            safe_column = column.replace('"', '""')

            missing_expressions.append(
                f"""
                COUNT(*) FILTER (
                    WHERE "{safe_column}" IS NULL

                    OR TRIM(
                        CAST("{safe_column}" AS VARCHAR)
                    ) = ''

                ) AS "{safe_column}"
                """
            )

        missing_query = (
            "SELECT "
            + ", ".join(missing_expressions)
            + " FROM raw_videos"
        )

        missing = con.execute(
            missing_query
        ).fetchdf().T

        missing.columns = ["missing_count"]

        missing["missing_percentage"] = (
            missing["missing_count"]
            / total_records * 100
        ).round(2)

        missing = missing.sort_values(
            "missing_count",
            ascending=False
        )

        print("\nMissing value analysis:")
        print(missing.to_string())

        missing.to_csv(
            REPORTS_DIR / "missing_values.csv",
            index_label="column"
        )

        # 3. Numerical quality analysis

        numeric_columns = [
            "view_count",
            "likes",
            "dislikes",
            "comment_count"
        ]

        numeric_results = []

        for column in numeric_columns:

            result = con.execute(
                f"""
                WITH typed_values AS (

                    SELECT
                        {column} AS raw_value,

                        CASE

                            WHEN REGEXP_FULL_MATCH(
                                TRIM({column}),
                                '[+-]?[0-9]+'
                            )

                            THEN TRY_CAST(
                                {column} AS BIGINT
                            )

                            ELSE NULL

                        END AS numeric_value

                    FROM raw_videos

                )

                SELECT

                    '{column}' AS column_name,

                    COUNT(*) FILTER (
                        WHERE raw_value IS NULL
                        OR TRIM(raw_value) = ''
                    ) AS missing_values,

                    COUNT(*) FILTER (
                        WHERE raw_value IS NOT NULL
                        AND TRIM(raw_value) <> ''
                        AND numeric_value IS NULL
                    ) AS invalid_values,

                    COUNT(*) FILTER (
                        WHERE numeric_value < 0
                    ) AS negative_values,

                    COUNT(*) FILTER (
                        WHERE numeric_value = 0
                    ) AS zero_values,

                    MIN(numeric_value) AS minimum,

                    MAX(numeric_value) AS maximum,

                    ROUND(
                        AVG(numeric_value), 2
                    ) AS mean,

                    MEDIAN(numeric_value) AS median

                FROM typed_values
                """
            ).fetchdf()

            numeric_results.append(result)

        numeric_report = pd.concat(
            numeric_results,
            ignore_index=True
        )

        print("\nNumerical quality analysis:")
        print(numeric_report.to_string(index=False))

        numeric_report.to_csv(
            REPORTS_DIR / "numerical_quality.csv",
            index=False
        )

        # 4. Timestamp quality analysis

        timestamp_report = con.execute(
            """
            WITH typed_dates AS (

                SELECT

                    TRY_CAST(
                        publishedAt AS TIMESTAMPTZ
                    ) AS published_at,

                    TRY_CAST(
                        trending_date AS TIMESTAMPTZ
                    ) AS observed_at

                FROM raw_videos

            )

            SELECT

                COUNT(*) FILTER (
                    WHERE published_at IS NULL
                ) AS invalid_publish_dates,

                COUNT(*) FILTER (
                    WHERE observed_at IS NULL
                ) AS invalid_observation_dates,

                COUNT(*) FILTER (
                    WHERE CAST(observed_at AS DATE)
                    < CAST(published_at AS DATE)
                ) AS observation_before_publication,

                COUNT(*) FILTER (
                    WHERE observed_at < published_at

                    AND CAST(observed_at AS DATE)
                    = CAST(published_at AS DATE)
                ) AS same_day_timestamp_difference,

                COUNT(*) FILTER (
                    WHERE observed_at
                    <> DATE_TRUNC('day', observed_at)
                ) AS non_midnight_observations,

                MIN(published_at)
                    AS earliest_publication,

                MAX(published_at)
                    AS latest_publication,

                MIN(observed_at)
                    AS earliest_observation,

                MAX(observed_at)
                    AS latest_observation

            FROM typed_dates
            """
        ).fetchdf()

        print("\nTimestamp quality analysis:")
        print(timestamp_report.to_string(index=False))

        timestamp_report.to_csv(
            REPORTS_DIR / "timestamp_quality.csv",
            index=False
        )

        # 5. Duplicate observation analysis

        duplicate_report = con.execute(
            """
            WITH observation_keys AS (

                SELECT

                    TRIM(video_id) AS video_id,

                    country_code,

                    TRY_CAST(
                        trending_date AS TIMESTAMPTZ
                    ) AS observed_at,

                    COUNT(*) AS occurrences

                FROM raw_videos

                GROUP BY
                    TRIM(video_id),
                    country_code,
                    TRY_CAST(
                        trending_date AS TIMESTAMPTZ
                    )

                HAVING COUNT(*) > 1

            )

            SELECT

                COUNT(*) AS duplicate_keys,

                COALESCE(
                    SUM(occurrences), 0
                ) AS records_with_duplicate_keys,

                COALESCE(
                    SUM(occurrences - 1), 0
                ) AS excess_records,

                COALESCE(
                    MAX(occurrences), 0
                ) AS maximum_occurrences

            FROM observation_keys
            """
        ).fetchdf()

        print("\nDuplicate observation analysis:")
        print(duplicate_report.to_string(index=False))

        duplicate_report.to_csv(
            REPORTS_DIR / "duplicate_summary.csv",
            index=False
        )

        # 6. Validate category relationships

        category_report = con.execute(
            """
            SELECT

                v.categoryId AS category_id,

                COALESCE(
                    c.category_name,
                    'Unmapped'
                ) AS category_name,

                COUNT(*) AS observations,

                COUNT(
                    DISTINCT TRIM(v.video_id)
                ) AS unique_videos

            FROM raw_videos v

            LEFT JOIN categories c

                ON TRIM(v.categoryId)
                    = c.category_id

                AND v.country_code
                    = c.country_code

            GROUP BY 1, 2

            ORDER BY observations DESC
            """
        ).fetchdf()

        print("\nCategory distribution:")
        print(category_report.to_string(index=False))

        category_report.to_csv(
            REPORTS_DIR / "category_distribution.csv",
            index=False
        )

        # 7. Engagement availability flags

        flag_report = con.execute(
            """
            SELECT

                COUNT(*) FILTER (
                    WHERE TRY_CAST(
                        comments_disabled AS BOOLEAN
                    ) = TRUE
                ) AS comments_disabled_count,

                COUNT(*) FILTER (
                    WHERE TRY_CAST(
                        ratings_disabled AS BOOLEAN
                    ) = TRUE
                ) AS ratings_disabled_count,

                COUNT(*) FILTER (
                    WHERE TRY_CAST(
                        comments_disabled AS BOOLEAN
                    ) IS NULL
                ) AS unknown_comments_status,

                COUNT(*) FILTER (
                    WHERE TRY_CAST(
                        ratings_disabled AS BOOLEAN
                    ) IS NULL
                ) AS unknown_ratings_status

            FROM raw_videos
            """
        ).fetchdf()

        print("\nEngagement availability:")
        print(flag_report.to_string(index=False))

        flag_report.to_csv(
            REPORTS_DIR / "engagement_flags.csv",
            index=False
        )

        # 8. Historical data coverage

        monthly_report = con.execute(
            """
            WITH observations AS (

                SELECT

                    TRIM(video_id) AS video_id,

                    CAST(
                        TRY_CAST(
                            trending_date AS TIMESTAMPTZ
                        ) AS DATE
                    ) AS observation_date

                FROM raw_videos

            )

            SELECT

                STRFTIME(
                    observation_date,
                    '%Y-%m'
                ) AS observation_month,

                COUNT(*) AS observations,

                COUNT(
                    DISTINCT video_id
                ) AS unique_videos,

                COUNT(
                    DISTINCT observation_date
                ) AS observed_days

            FROM observations

            WHERE observation_date IS NOT NULL

            GROUP BY 1

            ORDER BY 1
            """
        ).fetchdf()

        print("\nMonthly data coverage:")
        print(monthly_report.to_string(index=False))

        monthly_report.to_csv(
            REPORTS_DIR / "monthly_coverage.csv",
            index=False
        )

        print("\n" + "=" * 60)
        print("DATA PROFILING COMPLETED SUCCESSFULLY")
        print("=" * 60)

    finally:

        con.close()


if __name__ == "__main__":

    profile_data()
