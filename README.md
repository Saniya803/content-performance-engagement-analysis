# Content Performance & Engagement Analysis

![Python](https://img.shields.io/badge/Python-3776AB?style=flat&logo=python&logoColor=white)
![SQL](https://img.shields.io/badge/SQL-336791?style=flat)
![DuckDB](https://img.shields.io/badge/DuckDB-FFF000?style=flat&logo=duckdb&logoColor=black)
![Pandas](https://img.shields.io/badge/Pandas-150458?style=flat&logo=pandas&logoColor=white)
![SciPy](https://img.shields.io/badge/SciPy-175E9C?style=flat&logo=scipy&logoColor=white)
![Scikit-learn](https://img.shields.io/badge/Scikit--learn-F7931E?style=flat&logo=scikitlearn&logoColor=white)

Analyze YouTube content performance, audience engagement,
publishing patterns, and trending speed using SQL, Python,
statistical analysis, machine learning, and Power BI.

## Project Objectives

- Analyze content performance across video categories.
- Identify publishing patterns associated with engagement.
- Evaluate relationships between content features and performance.
- Apply statistical tests to evaluate performance differences.
- Develop predictive models for time to first observed trending.
- Build an interactive Power BI dashboard.

## Dataset

Source: [YouTube Trending Video Dataset - Kaggle](https://www.kaggle.com/datasets/rsrishav/youtube-trending-video-dataset)

- Region: India
- Observation range: August 2020 to December 2026
- Original observations: 256,239
- Cleaned observations: 249,985
- Unique videos after cleaning: 81,449
- Category metadata entries: 31
- Machine learning records: 78,496

Historical and December 2026 observations are analyzed
separately because of gaps in data collection.

## Technologies

Python, SQL, DuckDB, Pandas, NumPy, SciPy,
Scikit-learn, Matplotlib, Seaborn, Power BI, Git.

## Project Workflow

### 1. Data Preparation - Completed

- CSV recovery and schema inspection
- DuckDB data ingestion
- Data profiling and quality assessment
- SQL-based data cleaning and deduplication
- Temporal, text, engagement and growth feature engineering
- Analytical table creation
- Data validation and Parquet exports

### 2. Data Analysis and Predictive Modeling - Planned

- Advanced SQL analysis
- Exploratory data analysis
- Correlation analysis
- Statistical hypothesis testing
- Machine learning model development and evaluation

### 3. Data Visualization - Planned

- Interactive Power BI dashboard
- Performance and engagement visualization
- Publishing pattern analysis
- Final findings and documentation

## Data Preparation Results

| Metric | Result |
|---|---:|
| Raw observations | 256,239 |
| Cleaned observations | 249,985 |
| Unique videos | 81,449 |
| Identical analytical records removed | 78 |
| Conflicting records excluded | 6,176 |
| Data retention | 97.56% |
| Modeling records | 78,496 |
| Validation checks passed | 19/19 |
| Parquet exports verified | 6/6 |

## Repository Structure

```text
content-performance-engagement-analysis/
├── dashboard/
├── data/
│   ├── raw/
│   └── processed/
├── docs/
├── notebooks/
├── reports/
├── sql/
│   └── 01_prepare_analytics.sql
├── src/
│   ├── config.py
│   ├── inspect_data.py
│   ├── ingest_data.py
│   ├── profile_data.py
│   └── complete_day1.py
├── .gitignore
├── README.md
└── requirements.txt
```

## Reproduce Data Preparation

Download the dataset from Kaggle and place these files
inside `data/raw/`:

- `IN_youtube_trending_data.csv`
- `IN_category_id.json`

Create the virtual environment and install dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Run the data preparation pipeline:

```powershell
python src/inspect_data.py
python src/ingest_data.py
python src/profile_data.py
python src/complete_day1.py
```

Generated datasets and database files are excluded from
version control.

## Documentation

- [Data Processing Methodology](docs/data_methodology.md)
- [Dataset Inspection](reports/dataset_inspection.json)
- [Cleaning Audit](reports/cleaning_audit.json)
- [Validation Report](reports/validation_report.json)
- [Data Preparation Summary](reports/day1_summary.json)

## Limitations

The dataset contains observed trending videos rather than
all YouTube uploads. Trending dates represent daily
observations, not exact trending-entry timestamps.
Engagement metrics represent global video-level activity.
Data collection gaps limit continuous temporal comparisons.