from pathlib import Path


# Project directories
ROOT_DIR = Path(__file__).resolve().parents[1]

DATA_DIR = ROOT_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
REPORTS_DIR = ROOT_DIR / "reports"


# Source dataset
RAW_CSV = RAW_DIR / "IN_youtube_trending_data.csv"

CATEGORY_JSON = RAW_DIR / "IN_category_id.json"


# Recovered dataset
RECOVERED_CSV = PROCESSED_DIR / "IN_recovered.csv"


# Analytical database
DB_PATH = PROCESSED_DIR / "youtube_analytics.duckdb"


# Geographic scope
COUNTRIES = {
    "IN": "India"
}


# Preferred analysis period
START_DATE = "2025-01-01"
END_DATE = "2027-01-01"


# Create required directories
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

REPORTS_DIR.mkdir(parents=True, exist_ok=True)