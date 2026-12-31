
import csv
import io
import re
import json

from collections import Counter
from datetime import datetime, timezone

from config import (
    RAW_CSV,
    CATEGORY_JSON,
    RECOVERED_CSV,
    PROCESSED_DIR,
    REPORTS_DIR
)


# Expected source columns
EXPECTED_COLUMNS = [
    "video_id",
    "title",
    "publishedAt",
    "channelId",
    "channelTitle",
    "categoryId",
    "trending_date",
    "tags",
    "view_count",
    "likes",
    "dislikes",
    "comment_count",
    "thumbnail_link",
    "comments_disabled",
    "ratings_disabled",
    "description"
]


# Identify the beginning of a YouTube video record
RECORD_START = re.compile(
    r'^(?:"[A-Za-z0-9_-]{11}"|[A-Za-z0-9_-]{11}),'
)

VIDEO_ID_PATTERN = re.compile(
    r"[A-Za-z0-9_-]{11}"
)


# Allow large description fields
csv.field_size_limit(10_000_000)


def parse_record(lines):

    # Parse one candidate CSV record
    text = "".join(lines)

    records = list(
        csv.reader(
            io.StringIO(text, newline=""),
            strict=True
        )
    )

    if len(records) != 1:
        raise ValueError(
            "Expected one CSV record"
        )

    row = records[0]

    if len(row) != len(EXPECTED_COLUMNS):
        raise ValueError(
            f"Expected 16 columns, found {len(row)}"
        )

    if not VIDEO_ID_PATTERN.fullmatch(
        row[0].strip()
    ):
        raise ValueError("Invalid video ID")

    return row


def is_complete_record(lines):

    try:
        parse_record(lines)
        return True

    except (csv.Error, ValueError):
        return False


def parse_date(value):

    try:

        timestamp = datetime.fromisoformat(
            value.strip().replace("Z", "+00:00")
        )

        if timestamp.tzinfo is not None:
            timestamp = timestamp.astimezone(
                timezone.utc
            )

        return timestamp.date()

    except (ValueError, AttributeError):
        return None


def inspect_dataset():

    if not RAW_CSV.exists():
        raise FileNotFoundError(RAW_CSV)

    if not CATEGORY_JSON.exists():
        raise FileNotFoundError(CATEGORY_JSON)

    print("=" * 60)
    print("YOUTUBE DATASET RECOVERY AND INSPECTION")
    print("=" * 60)

    print(f"Source file: {RAW_CSV.name}")

    print(
        f"File size: "
        f"{RAW_CSV.stat().st_size / 1024**2:.2f} MB"
    )

    stats = {
        "accepted_records": 0,
        "rejected_blocks": 0,
        "accepted_physical_lines": 0,
        "rejected_physical_lines": 0,
        "invalid_observation_dates": 0
    }

    unique_videos = set()

    yearly_counts = Counter()
    monthly_counts = Counter()

    earliest_date = None
    latest_date = None

    rejected_path = (
        PROCESSED_DIR /
        "csv_parsing_errors.csv"
    )

    temporary_path = RECOVERED_CSV.with_suffix(
        ".csv.tmp"
    )

    with open(
        RAW_CSV,
        "r",
        encoding="utf-8-sig",
        newline=""
    ) as source, open(
        temporary_path,
        "w",
        encoding="utf-8",
        newline=""
    ) as recovered, open(
        rejected_path,
        "w",
        encoding="utf-8",
        newline=""
    ) as rejected:

        header_line = source.readline()

        header = next(
            csv.reader([header_line])
        )

        if header != EXPECTED_COLUMNS:
            raise ValueError(
                f"Unexpected CSV header: {header}"
            )

        print("\nSchema validated: 16 columns")

        recovered_writer = csv.writer(
            recovered,
            quoting=csv.QUOTE_ALL
        )

        rejected_writer = csv.writer(rejected)

        recovered_writer.writerow(header)

        rejected_writer.writerow([
            "start_line",
            "end_line",
            "error"
        ])

        def process_block(lines, start, end):

            nonlocal earliest_date, latest_date

            try:

                row = parse_record(lines)

            except (csv.Error, ValueError) as error:

                stats["rejected_blocks"] += 1

                stats["rejected_physical_lines"] += (
                    len(lines)
                )

                rejected_writer.writerow([
                    start,
                    end,
                    str(error)
                ])

                return

            # Write successfully recovered data
            recovered_writer.writerow(row)

            stats["accepted_records"] += 1

            stats["accepted_physical_lines"] += (
                len(lines)
            )

            unique_videos.add(row[0].strip())

            observation_date = parse_date(row[6])

            if observation_date is None:

                stats["invalid_observation_dates"] += 1

            else:

                yearly_counts[
                    observation_date.year
                ] += 1

                monthly_counts[
                    observation_date.strftime("%Y-%m")
                ] += 1

                if (
                    earliest_date is None
                    or observation_date < earliest_date
                ):
                    earliest_date = observation_date

                if (
                    latest_date is None
                    or observation_date > latest_date
                ):
                    latest_date = observation_date

        block = []
        block_start = 2
        line_number = 1

        # Process the source file sequentially
        for line_number, line in enumerate(
            source,
            start=2
        ):

            if block and (
                RECORD_START.match(line)
                or is_complete_record(block)
            ):

                process_block(
                    block,
                    block_start,
                    line_number - 1
                )

                block = []
                block_start = line_number

            if not block:
                block_start = line_number

            block.append(line)

            if line_number % 100000 == 0:

                print(
                    f"Scanned {line_number:,} physical lines | "
                    f"Recovered {stats['accepted_records']:,} records"
                )

        # Process the final candidate record
        if block:

            process_block(
                block,
                block_start,
                line_number
            )

    # Replace only the generated file
    temporary_path.replace(RECOVERED_CSV)

    # Read JSON category metadata
    with open(
        CATEGORY_JSON,
        "r",
        encoding="utf-8-sig"
    ) as file:

        category_data = json.load(file)

    category_count = len(
        category_data.get("items", [])
    )

    report = {
        "country": "India",
        "source_file": RAW_CSV.name,
        "source_file_size_bytes": RAW_CSV.stat().st_size,
        "original_columns": len(EXPECTED_COLUMNS),
        "physical_data_lines": line_number - 1,
        **stats,
        "unique_videos": len(unique_videos),
        "earliest_observation": str(earliest_date),
        "latest_observation": str(latest_date),
        "available_categories": category_count,
        "records_by_year": dict(
            sorted(yearly_counts.items())
        ),
        "records_by_month": dict(
            sorted(monthly_counts.items())
        )
    }

    report_path = (
        REPORTS_DIR /
        "dataset_inspection.json"
    )

    with open(
        report_path,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(report, file, indent=4)

    print("\n" + "=" * 60)
    print("DATASET INSPECTION SUMMARY")
    print("=" * 60)

    print(
        f"Accepted records: "
        f"{stats['accepted_records']:,}"
    )

    print(
        f"Rejected blocks: "
        f"{stats['rejected_blocks']:,}"
    )

    print(f"Unique videos: {len(unique_videos):,}")

    print(f"Earliest observation: {earliest_date}")
    print(f"Latest observation: {latest_date}")
    print(f"Available categories: {category_count}")

    print(
        f"Invalid observation dates: "
        f"{stats['invalid_observation_dates']:,}"
    )

    print("\nRecords by year:")

    for year, count in sorted(
        yearly_counts.items()
    ):
        print(f"{year}: {count:,}")

    print("\n2026 monthly coverage:")

    for month in range(1, 13):

        key = f"2026-{month:02d}"

        print(
            f"{key}: "
            f"{monthly_counts.get(key, 0):,}"
        )

    accounted_lines = (
        stats["accepted_physical_lines"]
        + stats["rejected_physical_lines"]
    )

    if accounted_lines != line_number - 1:

        raise RuntimeError(
            "Physical line reconciliation failed."
        )

    print("\nPhysical line reconciliation: PASS")

    if stats["accepted_records"] == 0:

        raise RuntimeError(
            "No records were recovered."
        )

    print("\nGenerated files:")

    print(RECOVERED_CSV)
    print(rejected_path)
    print(report_path)

    if yearly_counts.get(2026, 0) == 0:

        print(
            "\nWARNING: No 2026 observations recovered."
        )

    print("\nDataset inspection completed.")


if __name__ == "__main__":
    inspect_dataset()
