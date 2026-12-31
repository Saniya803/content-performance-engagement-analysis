
import json
import duckdb

from config import (
    RECOVERED_CSV,
    CATEGORY_JSON,
    DB_PATH,
    REPORTS_DIR
)


def ingest_data():

    # Validate source files
    if not RECOVERED_CSV.exists():
        raise FileNotFoundError(RECOVERED_CSV)

    if not CATEGORY_JSON.exists():
        raise FileNotFoundError(CATEGORY_JSON)

    # Read the previous inspection report
    inspection_path = (
        REPORTS_DIR / "dataset_inspection.json"
    )

    with open(
        inspection_path,
        "r",
        encoding="utf-8"
    ) as file:

        inspection = json.load(file)

    expected_records = inspection[
        "accepted_records"
    ]

    # Connect to the analytical database
    con = duckdb.connect(str(DB_PATH))

    con.execute("SET memory_limit = '2GB'")
    con.execute("SET TimeZone = 'UTC'")

    print("=" * 60)
    print("DATA INGESTION PIPELINE")
    print("=" * 60)

    try:

        con.execute("BEGIN TRANSACTION")

        print("\nLoading recovered video dataset...")

        # Load recovered CSV into DuckDB
        con.execute(
            """
            CREATE OR REPLACE TABLE raw_videos AS

            SELECT
                *,
                'IN' AS country_code,
                'India' AS country

            FROM read_csv(
                ?,
                header = true,
                all_varchar = true,
                delim = ',',
                quote = '"',
                escape = '"',
                parallel = false
            )
            """,
            [str(RECOVERED_CSV)]
        )

        # Verify that all recovered records were loaded
        video_count = con.execute(
            """
            SELECT COUNT(*)
            FROM raw_videos
            """
        ).fetchone()[0]

        if video_count != expected_records:

            raise ValueError(
                f"Record count mismatch: "
                f"Expected {expected_records}, "
                f"loaded {video_count}"
            )

        print(
            f"Video observations loaded: "
            f"{video_count:,}"
        )

        print("Record reconciliation: PASS")

        # Load category metadata
        print("\nLoading category metadata...")

        with open(
            CATEGORY_JSON,
            "r",
            encoding="utf-8-sig"
        ) as file:

            category_data = json.load(file)

        category_records = []

        for item in category_data["items"]:

            category_records.append((
                "IN",
                str(item["id"]),
                item["snippet"]["title"]
            ))

        # Create category lookup table
        con.execute(
            """
            CREATE OR REPLACE TABLE categories (

                country_code VARCHAR,

                category_id VARCHAR,

                category_name VARCHAR NOT NULL,

                PRIMARY KEY (
                    country_code,
                    category_id
                )
            )
            """
        )

        # Insert category metadata
        con.executemany(
            """
            INSERT INTO categories
            VALUES (?, ?, ?)
            """,
            category_records
        )

        category_count = con.execute(
            """
            SELECT COUNT(*)
            FROM categories
            """
        ).fetchone()[0]

        if category_count != inspection[
            "available_categories"
        ]:

            raise ValueError(
                "Category count mismatch."
            )

        print(f"Categories loaded: {category_count}")

        # Generate ingestion summary
        summary = con.execute(
            """
            SELECT

                COUNT(*) AS total_observations,

                COUNT(
                    DISTINCT TRIM(video_id)
                ) AS unique_videos,

                MIN(
                    TRY_CAST(
                        trending_date AS TIMESTAMPTZ
                    )
                ) AS earliest_observation,

                MAX(
                    TRY_CAST(
                        trending_date AS TIMESTAMPTZ
                    )
                ) AS latest_observation

            FROM raw_videos
            """
        ).fetchdf()

        print("\nIngestion summary:")
        print(summary.to_string(index=False))

        print("\nAvailable database tables:")

        tables = con.execute(
            "SHOW TABLES"
        ).fetchdf()

        print(tables.to_string(index=False))

        # Commit database changes
        con.execute("COMMIT")

    except Exception:

        con.execute("ROLLBACK")

        raise

    finally:

        con.close()

    # Save ingestion report
    report = {
        "country": "India",
        "expected_records": expected_records,
        "ingested_records": video_count,
        "category_count": category_count,
        "record_reconciliation": "PASS"
    }

    report_path = (
        REPORTS_DIR / "ingestion_report.json"
    )

    with open(
        report_path,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(report, file, indent=4)

    print("\nDatabase created successfully.")

    print(f"Database location: {DB_PATH}")

    print(f"Ingestion report: {report_path}")


if __name__ == "__main__":
    ingest_data()
