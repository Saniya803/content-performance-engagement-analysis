"""Day 2: reproduce SQL analysis, EDA, statistical tests and regression.

Run from the project root: python src/complete_day2.py
Day 1 is read-only. All outputs are regenerated in dedicated folders.
"""
from pathlib import Path
import json
import math
import time

import duckdb
import joblib
import numpy as np
import pandas as pd
from scipy import stats
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import seaborn as sns
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import RandomForestRegressor, HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from threadpoolctl import threadpool_limits

from config import ROOT_DIR, DB_PATH, PROCESSED_DIR, REPORTS_DIR

OUT = REPORTS_DIR / "day2"
SQL_OUT = OUT / "sql"
CHART_OUT = OUT / "charts"
MODEL_OUT = PROCESSED_DIR / "day2"
SQL_PATH = ROOT_DIR / "sql" / "02_content_analysis.sql"
DOC = ROOT_DIR / "docs" / "day2_methodology.md"
HIST = "2020_2024_Historical"
RECENT = "2026_December"
SEED = 42
MIN_GROUP = 30

# Each query has an explicit analytical grain. Latest-per-period metrics
# are not lifetime totals or age-standardized measurements.
QUERIES = {
"01_data_coverage": """
SELECT analysis_period, MIN(observation_date) AS first_date,
 MAX(observation_date) AS last_date, COUNT(DISTINCT observation_date) AS observed_days,
 COUNT(*) AS observations, COUNT(DISTINCT video_id) AS unique_videos
FROM video_snapshots GROUP BY analysis_period ORDER BY first_date
""",
"02_monthly_observations": """
SELECT analysis_period, CAST(DATE_TRUNC('month', observation_date) AS DATE) AS month,
 COUNT(*) AS observations, COUNT(DISTINCT video_id) AS unique_videos,
 COUNT(DISTINCT observation_date) AS observed_days,
 ROUND(COUNT(*) * 1.0 / COUNT(DISTINCT observation_date), 2) AS observations_per_observed_day
FROM video_snapshots GROUP BY 1, 2 ORDER BY 2
""",
"03_video_level_overview": """
SELECT analysis_period, COUNT(*) AS unique_video_periods, COUNT(views) AS known_views,
 MEDIAN(views) AS median_views, MEDIAN(engagement_rate_pct) AS median_engagement_pct,
 COUNT(engagement_rate_pct) AS known_engagement, MEDIAN(video_age_days) AS median_video_age_days
FROM video_period_summary GROUP BY 1 ORDER BY 1
""",
"04_category_views": """
SELECT analysis_period, category_name, COUNT(*) AS videos,
 MEDIAN(views) AS median_views, AVG(views) AS mean_views,
 QUANTILE_CONT(views, 0.9) AS p90_views, MEDIAN(video_age_days) AS median_age_days
FROM video_period_summary GROUP BY 1, 2 ORDER BY 1, median_views DESC
""",
"05_category_engagement": """
SELECT analysis_period, category_name, COUNT(*) AS videos,
 COUNT(engagement_rate_pct) AS measured_videos,
 MEDIAN(engagement_rate_pct) AS median_engagement_pct,
 AVG(engagement_rate_pct) AS mean_engagement_pct
FROM video_period_summary GROUP BY 1, 2 ORDER BY 1, median_engagement_pct DESC
""",
"06_weighted_engagement": """
SELECT analysis_period, category_name, COUNT(*) AS measured_videos,
 100.0 * SUM(likes + comments) / NULLIF(SUM(views), 0) AS view_weighted_engagement_pct
FROM video_period_summary WHERE engagement_rate_pct IS NOT NULL
GROUP BY 1, 2 ORDER BY 1, view_weighted_engagement_pct DESC
""",
"07_first_observed_performance": """
WITH first_rows AS (
 SELECT *, ROW_NUMBER() OVER(PARTITION BY video_id, country_code, analysis_period
 ORDER BY observed_at) AS rn FROM video_snapshots
)
SELECT analysis_period, category_name, COUNT(*) AS videos,
 MEDIAN(views) AS median_first_snapshot_views,
 MEDIAN(engagement_rate_pct) AS median_first_snapshot_engagement_pct,
 MEDIAN(video_age_days) AS median_age_days
FROM first_rows WHERE rn=1 GROUP BY 1, 2 ORDER BY 1, median_first_snapshot_views DESC
""",
"08_trending_speed_category": """
SELECT analysis_period, category_name, COUNT(*) AS eligible_videos,
 MEDIAN(time_to_first_observed_days) AS median_days,
 QUANTILE_CONT(time_to_first_observed_days, 0.25) AS p25_days,
 QUANTILE_CONT(time_to_first_observed_days, 0.75) AS p75_days
FROM modeling_dataset GROUP BY 1, 2 ORDER BY 1, median_days, eligible_videos DESC
""",
"09_trending_speed_hour": """
SELECT analysis_period, upload_hour_ist, COUNT(*) AS eligible_videos,
 MEDIAN(time_to_first_observed_days) AS median_days
FROM modeling_dataset GROUP BY 1, 2 ORDER BY 1, 2
""",
"10_trending_speed_weekday": """
SELECT analysis_period, upload_day, COUNT(*) AS eligible_videos,
 MEDIAN(time_to_first_observed_days) AS median_days
FROM modeling_dataset GROUP BY 1, 2 ORDER BY 1, 2
""",
"11_engagement_by_hour": """
SELECT analysis_period, upload_hour_ist, COUNT(*) AS videos,
 COUNT(engagement_rate_pct) AS measured_videos,
 MEDIAN(engagement_rate_pct) AS median_engagement_pct, MEDIAN(views) AS median_views
FROM video_period_summary GROUP BY 1, 2 ORDER BY 1, 2
""",
"12_engagement_by_weekday": """
SELECT analysis_period, upload_day, COUNT(*) AS videos,
 COUNT(engagement_rate_pct) AS measured_videos, MEDIAN(engagement_rate_pct) AS median_engagement_pct
FROM video_period_summary GROUP BY 1, 2 ORDER BY 1, 2
""",
"13_weekend_comparison": """
SELECT analysis_period, CASE WHEN is_weekend=1 THEN 'Weekend' ELSE 'Weekday' END AS day_type,
 COUNT(*) AS videos, MEDIAN(views) AS median_views,
 COUNT(engagement_rate_pct) AS measured_videos, MEDIAN(engagement_rate_pct) AS median_engagement_pct
FROM video_period_summary GROUP BY 1, 2 ORDER BY 1, 2
""",
"14_title_length_bands": """
WITH bands AS (
 SELECT *, CASE WHEN title_length IS NULL THEN 'Unknown'
 WHEN title_length < 40 THEN '01: Under 40'
 WHEN title_length < 70 THEN '02: 40-69'
 ELSE '03: 70+' END AS title_band FROM video_period_summary
)
SELECT analysis_period, title_band, COUNT(*) AS videos, MEDIAN(views) AS median_views,
 MEDIAN(engagement_rate_pct) AS median_engagement_pct FROM bands GROUP BY 1, 2 ORDER BY 1, 2
""",
"15_tag_count_bands": """
WITH bands AS (
 SELECT *, CASE WHEN tag_count IS NULL THEN 'Unknown'
 WHEN tag_count=0 THEN '01: None' WHEN tag_count<=5 THEN '02: 1-5'
 WHEN tag_count<=15 THEN '03: 6-15' ELSE '04: 16+' END AS tag_band FROM video_period_summary
)
SELECT analysis_period, tag_band, COUNT(*) AS videos, MEDIAN(views) AS median_views,
 MEDIAN(engagement_rate_pct) AS median_engagement_pct FROM bands GROUP BY 1, 2 ORDER BY 1, 2
""",
"16_description_availability": """
SELECT analysis_period, description_missing, COUNT(*) AS videos,
 MEDIAN(views) AS median_views, MEDIAN(engagement_rate_pct) AS median_engagement_pct
FROM video_period_summary GROUP BY 1, 2 ORDER BY 1, 2
""",
"17_category_engagement_rank": """
WITH agg AS (
 SELECT analysis_period, category_name, COUNT(engagement_rate_pct) AS measured_videos,
 MEDIAN(engagement_rate_pct) AS median_engagement_pct
 FROM video_period_summary GROUP BY 1, 2 HAVING COUNT(engagement_rate_pct)>=30
)
SELECT *, DENSE_RANK() OVER(PARTITION BY analysis_period ORDER BY median_engagement_pct DESC) AS rank
FROM agg ORDER BY analysis_period, rank
""",
"18_category_video_share": """
WITH agg AS (
 SELECT analysis_period, category_name, COUNT(*) AS videos FROM video_period_summary GROUP BY 1, 2
)
SELECT *, ROUND(100.0 * videos / SUM(videos) OVER(PARTITION BY analysis_period), 2) AS share_pct
FROM agg ORDER BY analysis_period, share_pct DESC
""",
"19_active_channels": """
WITH agg AS (
 SELECT analysis_period, channel_id, MAX(channel_title) AS channel_title,
 COUNT(*) AS videos, MEDIAN(views) AS median_views
 FROM video_period_summary WHERE channel_id IS NOT NULL GROUP BY 1, 2
), ranked AS (
 SELECT *, ROW_NUMBER() OVER(PARTITION BY analysis_period ORDER BY videos DESC, channel_id) AS rank
 FROM agg
)
SELECT * FROM ranked WHERE rank<=10 ORDER BY analysis_period, rank
""",
"20_view_distribution": """
SELECT analysis_period, COUNT(views) AS measured_videos, MIN(views) AS min_views,
 QUANTILE_CONT(views, 0.25) AS p25_views, MEDIAN(views) AS median_views,
 QUANTILE_CONT(views, 0.75) AS p75_views, QUANTILE_CONT(views, 0.95) AS p95_views,
 MAX(views) AS max_views FROM video_period_summary GROUP BY 1 ORDER BY 1
""",
"21_observed_trending_days": """
WITH per_video AS (
 SELECT analysis_period, video_id, country_code, COUNT(DISTINCT observation_date) AS observed_days
 FROM video_snapshots GROUP BY 1, 2, 3
)
SELECT analysis_period, observed_days, COUNT(*) AS videos
FROM per_video GROUP BY 1, 2 ORDER BY 1, 2
""",
"22_consecutive_view_growth": """
WITH per_video AS (
 SELECT analysis_period, category_name, video_id, country_code,
 MEDIAN(view_growth) AS median_daily_change
 FROM video_snapshots WHERE observation_gap_days=1 AND view_growth IS NOT NULL
 GROUP BY 1, 2, 3, 4
)
SELECT analysis_period, category_name, COUNT(*) AS videos_with_pairs,
 MEDIAN(median_daily_change) AS median_video_daily_view_change
FROM per_video GROUP BY 1, 2 ORDER BY 1, median_video_daily_view_change DESC
""",
"23_negative_view_changes": """
SELECT analysis_period, COUNT(view_growth) AS measured_transitions,
 COUNT(*) FILTER(WHERE view_growth<0) AS negative_changes,
 100.0 * COUNT(*) FILTER(WHERE view_growth<0) / NULLIF(COUNT(view_growth),0) AS negative_change_pct
FROM video_snapshots GROUP BY 1 ORDER BY 1
""",
"24_collection_segment_coverage": """
SELECT segment_id, MIN(observation_date) AS segment_start, MAX(observation_date) AS segment_end,
 COUNT(*) AS observed_dates FROM collection_calendar GROUP BY 1 ORDER BY 2
""",
"25_period_category_comparison": """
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
ORDER BY d.videos DESC
"""
}

def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False, default=str), encoding="utf-8")

def finite(x):
    return float(x) if pd.notna(x) and np.isfinite(x) else None

def stage(n, label):
    print(f"\n[{n}/6] {label}", flush=True)

def verify(con):
    report = json.loads((REPORTS_DIR / "day1_summary.json").read_text(encoding="utf-8-sig"))
    audit = report["cleaning_audit"]
    expected = {
        "video_snapshots": audit["clean_observations"],
        "video_summary": audit["unique_videos"],
        "video_period_summary": audit["video_period_records"],
        "modeling_dataset": audit["modeling_records"],
        "collection_calendar": audit["collection_dates"]
    }
    if report["validation"]["failed"] != 0:
        raise RuntimeError("Day 1 validation had failures. Stop before Day 2.")
    actual = {}
    for table, count in expected.items():
        actual[table] = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        if actual[table] != count:
            raise RuntimeError(f"{table}: expected {count}, found {actual[table]}.")
        print(f"  {table}: {count:,} | PASS")
    return actual

def run_sql(con):
    chunks = ["-- Day 2 analytical SQL. Run against the Day 1 DuckDB database.\n"]
    results = {}
    for name, query in QUERIES.items():
        q = query.strip()
        result = con.execute(q).fetchdf()
        result.to_csv(SQL_OUT / f"{name}.csv", index=False)
        results[name] = result
        chunks.append(f"-- {name}\n{q};\n")
        print(f"  {name}: {len(result):,} result rows")
    SQL_PATH.write_text("\n".join(chunks), encoding="utf-8")
    return results

def fetch_data(con):
    # Select only the columns used by analysis or modeling; no raw text.
    videos = con.execute("""
        SELECT video_id, country_code, analysis_period, category_name, views, likes, comments,
            engagement_rate_pct, title_length, title_word_count, tag_count, description_length,
            description_missing, upload_hour_ist, upload_day, is_weekend, video_age_days
        FROM video_period_summary
    """).fetchdf()
    models = con.execute("SELECT * FROM modeling_dataset").fetchdf()
    return videos, models

def save_fig(fig, name):
    fig.tight_layout()
    fig.savefig(CHART_OUT / f"{name}.png", dpi=160, bbox_inches="tight")
    plt.close(fig)

def cohort_chart(frame, x, y, title, name, min_col=None, top=None):
    fig, axes = plt.subplots(1, 2, figsize=(13, 5), squeeze=False)
    for ax, period, label in zip(axes[0], [HIST, RECENT], ["Historical", "December 2026"]):
        d = frame[frame.analysis_period == period].copy()
        if min_col:
            d = d[d[min_col] >= MIN_GROUP]
        d = d.dropna(subset=[x, y])
        if top:
            d = d.sort_values(y, ascending=False).head(top).sort_values(y)
            ax.barh(d[x].astype(str), d[y], color="#247a82")
            ax.set_xlabel(y.replace("_", " "))
        else:
            d = d.sort_values(x)
            ax.bar(d[x].astype(str), d[y], color="#247a82")
            ax.tick_params(axis="x", rotation=60)
            ax.set_ylabel(y.replace("_", " "))
        if d.empty:
            ax.text(.5, .5, "Insufficient observations", ha="center", transform=ax.transAxes)
        ax.set_title(label)
    fig.suptitle(title, fontsize=14)
    save_fig(fig, name)

def exploratory(videos, models, sql):
    sns.set_theme(style="whitegrid")
    metrics = ["views", "likes", "comments", "engagement_rate_pct", "title_length",
               "title_word_count", "tag_count", "description_length", "video_age_days"]
    rows = []
    for period, group in videos.groupby("analysis_period"):
        for col in metrics:
            s = pd.to_numeric(group[col], errors="coerce").dropna()
            rows.append({"analysis_period": period, "metric": col, "total": len(group),
                         "available": len(s), "missing": len(group)-len(s),
                         "mean": s.mean(), "median": s.median(), "std": s.std(),
                         "p25": s.quantile(.25), "p75": s.quantile(.75),
                         "p95": s.quantile(.95), "min": s.min(), "max": s.max()})
    pd.DataFrame(rows).to_csv(OUT / "descriptive_statistics.csv", index=False)

    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    for ax, period, label in zip(axes, [HIST, RECENT], ["Historical", "December 2026"]):
        s = videos.loc[videos.analysis_period == period, "views"].dropna().astype(float)
        if len(s):
            ax.hist(np.log1p(s[s>=0]), bins=35, color="#247a82")
        ax.set(title=label, xlabel="log(1 + views)", ylabel="Videos")
    fig.suptitle("Distribution of latest observed views by cohort")
    save_fig(fig, "01_views_distribution")

    cohort_chart(sql["04_category_views"], "category_name", "median_views",
                 "Category median views (at latest snapshot)", "02_category_views", "videos", 10)
    cohort_chart(sql["05_category_engagement"], "category_name", "median_engagement_pct",
                 "Category median engagement", "03_category_engagement", "measured_videos", 10)
    cohort_chart(sql["09_trending_speed_hour"], "upload_hour_ist", "median_days",
                 "Median time to first observed trending by publication hour (IST)",
                 "04_trending_speed_hour", "eligible_videos")
    cohort_chart(sql["11_engagement_by_hour"], "upload_hour_ist", "median_engagement_pct",
                 "Median engagement by publishing hour (IST)", "05_hour_engagement", "measured_videos")
    cohort_chart(sql["14_title_length_bands"], "title_band", "median_views",
                 "Title length and median views", "06_title_length", "videos")

    fig, axes = plt.subplots(1, 2, figsize=(12,4))
    for ax, period, label in zip(axes, [HIST,RECENT], ["Historical","December 2026"]):
        d = models.loc[models.analysis_period == period, "time_to_first_observed_days"].dropna()
        if len(d):
            ax.hist(np.log1p(d.astype(float)), bins=30, color="#247a82")
        ax.set(title=label, xlabel="log(1 + calendar days)", ylabel="Eligible videos")
    fig.suptitle("Trending-speed target distribution")
    save_fig(fig, "07_target_distribution")

    cols = ["views","engagement_rate_pct","title_length","title_word_count","tag_count",
            "description_length","video_age_days"]
    correlation_rows = []
    fig, axes = plt.subplots(1, 2, figsize=(15,6))
    for ax, period, label in zip(axes, [HIST, RECENT], ["Historical","December 2026"]):
        d = videos.loc[videos.analysis_period == period, cols].astype(float)
        matrix = d.corr(method="spearman", min_periods=MIN_GROUP)
        for i, a in enumerate(cols):
            for b in cols[i+1:]:
                pair = d[[a,b]].dropna()
                rho = matrix.loc[a,b]
                correlation_rows.append({"analysis_period": period, "feature_1": a, "feature_2": b,
                                         "paired_n": len(pair), "spearman_rho": finite(rho)})
        if matrix.notna().any().any():
            sns.heatmap(matrix, vmin=-1, vmax=1, center=0, cmap="vlag", annot=True,
                        fmt=".2f", ax=ax, cbar=True, square=False)
        else:
            ax.text(.5,.5,"Insufficient observations",ha="center",transform=ax.transAxes)
        ax.set_title(label)
    fig.suptitle("Spearman rank correlation (pairwise available observations)")
    save_fig(fig, "08_spearman_correlation")
    pd.DataFrame(correlation_rows).to_csv(OUT / "spearman_correlations.csv", index=False)

def statistical_tests(videos, models):
    rows = []
    def record(period, name, method, n, effect_name=None, effect=None, p=None, note=""):
        rows.append({"analysis_period":period,"hypothesis":name,"test":method,"n":n,
                     "effect_size_name":effect_name,"effect_size":finite(effect),
                     "p_value":finite(p),"note":note})
    def kruskal(period, frame, group, value, label):
        samples = [g[value].dropna().astype(float).to_numpy()
                   for _, g in frame.groupby(group)]
        samples = [s for s in samples if len(s)>=MIN_GROUP]
        n = sum(map(len,samples)); k = len(samples)
        if k<2 or np.unique(np.concatenate(samples)).size<2:
            record(period,label,"Kruskal-Wallis",n,note="Skipped: insufficient groups or no variation")
            return
        stat,p = stats.kruskal(*samples)
        effect = max(0.,(stat-k+1)/(n-k)) if n>k else None
        record(period,label,"Kruskal-Wallis",n,"epsilon_squared",effect,p,f"{k} groups, each n>=30")
    for period in [HIST,RECENT]:
        v = videos[videos.analysis_period==period]
        m = models[models.analysis_period==period]
        kruskal(period,m,"category_name","time_to_first_observed_days","Category and trending speed")
        kruskal(period,v,"category_name","engagement_rate_pct","Category and engagement")
        a = v.loc[v.is_weekend==1,"engagement_rate_pct"].dropna().astype(float).to_numpy()
        b = v.loc[v.is_weekend==0,"engagement_rate_pct"].dropna().astype(float).to_numpy()
        if min(len(a),len(b))>=MIN_GROUP and np.unique(np.r_[a,b]).size>1:
            u,p=stats.mannwhitneyu(a,b,alternative="two-sided",method="asymptotic")
            record(period,"Weekend vs weekday engagement","Mann-Whitney U",len(a)+len(b),
                   "rank_biserial_weekend_vs_weekday",2*u/(len(a)*len(b))-1,p,
                   f"Weekend n={len(a)}; weekday n={len(b)}")
        else:
            record(period,"Weekend vs weekday engagement","Mann-Whitney U",len(a)+len(b),note="Skipped: insufficient data")
        for frame,x,y,label in [(v,"title_length","views","Title length and views"),
                                (m,"tag_count","time_to_first_observed_days","Tag count and trending speed")]:
            pair=frame[[x,y]].dropna().astype(float)
            if len(pair)>=MIN_GROUP and pair[x].nunique()>1 and pair[y].nunique()>1:
                rho,p=stats.spearmanr(pair[x],pair[y])
                record(period,label,"Spearman",len(pair),"spearman_rho",rho,p)
            else:
                record(period,label,"Spearman",len(pair),note="Skipped: insufficient variation")
    # Holm family-wise adjustment across all successfully executed tests.
    df=pd.DataFrame(rows)
    df["p_holm"]=np.nan
    indexes=df["p_value"].dropna().sort_values().index.tolist()
    running=0.
    for i,idx in enumerate(indexes):
        running=max(running,min(1.,(len(indexes)-i)*float(df.loc[idx,"p_value"])))
        df.loc[idx,"p_holm"]=running
    df["significant_at_0_05"]=df["p_holm"].apply(lambda p: "Not tested" if pd.isna(p) else ("Yes" if p<.05 else "No"))
    df.to_csv(OUT / "hypothesis_tests.csv",index=False)
    return df

NUM = ["upload_month","upload_hour_ist","is_weekend","title_length","title_word_count",
       "tag_count","description_length","description_missing"]
CAT = ["category_name","upload_day"]
FEATURES = NUM + CAT
TARGET = "time_to_first_observed_days"

def design(frame):
    x=frame[FEATURES].copy()
    for c in NUM:
        x[c]=pd.to_numeric(x[c],errors="coerce").astype(float)
    for c in CAT:
        x[c]=x[c].astype(object).where(x[c].notna(),np.nan)
    return x

def pipelines():
    def prep():
        return ColumnTransformer([
            ("numeric",Pipeline([("impute",SimpleImputer(strategy="median",keep_empty_features=True)),
                                  ("scale",StandardScaler())]),NUM),
            ("category",Pipeline([("impute",SimpleImputer(strategy="constant",fill_value="Unknown")),
                                   ("encode",OneHotEncoder(handle_unknown="ignore",sparse_output=False))]),CAT)
        ],remainder="drop")
    estimators={
        "Median baseline":DummyRegressor(strategy="median"),
        "Ridge linear regression":Ridge(alpha=1.0),
        "Random forest":RandomForestRegressor(n_estimators=100,max_depth=16,min_samples_leaf=10,
                                             max_features=.8,n_jobs=2,random_state=SEED),
        "Histogram gradient boosting":HistGradientBoostingRegressor(max_iter=120,max_leaf_nodes=24,
                                            min_samples_leaf=30,learning_rate=.08,random_state=SEED,
                                            early_stopping=False)
    }
    return {name:Pipeline([("prepare",prep()),("model",est)]) for name,est in estimators.items()}

def evaluate(model, name, split, data):
    y=data[TARGET].astype(float).to_numpy()
    pred=np.maximum(0.,model.predict(design(data)))
    row={"model":name,"split":split,"n":len(data),
         "mae_days":mean_absolute_error(y,pred),
         "rmse_days":math.sqrt(mean_squared_error(y,pred)),
         "r2":float(r2_score(y,pred)) if len(y)>1 and np.ptp(y)>0 else None}
    return row,pred

def modeling(models):
    m=models.copy()
    m["publication_date"]=pd.to_datetime(m.published_at,utc=True).dt.tz_localize(None).dt.normalize()
    m["label_date"]=pd.to_datetime(m.first_observed_date).dt.normalize()
    m[TARGET]=pd.to_numeric(m[TARGET],errors="coerce")
    m=m.dropna(subset=["publication_date","label_date",TARGET])
    m=m[m[TARGET]>=0].sort_values(["publication_date","video_id"]).copy()
    if m.duplicated(["video_id","country_code"]).any():
        raise RuntimeError("Duplicate model keys; stop to avoid leakage.")
    historical=m[m.analysis_period==HIST].copy()
    recent=m[m.analysis_period==RECENT].copy()
    if len(historical)<300:
        raise RuntimeError("Too few historical modeling rows for a reliable split.")
    # Chronological publication-date boundaries. All labels used in training
    # must have been observed before the next evaluation era starts.
    dates=historical.publication_date.reset_index(drop=True)
    cut1=dates.iloc[int(len(dates)*.60)]
    cut2=dates.iloc[int(len(dates)*.80)]
    train=historical[(historical.publication_date<cut1)&(historical.label_date<cut1)]
    val=historical[(historical.publication_date>=cut1)&(historical.publication_date<cut2)&(historical.label_date<cut2)]
    test=historical[historical.publication_date>=cut2]
    fit_final=historical[(historical.publication_date<cut2)&(historical.label_date<cut2)]
    recent=recent[recent.publication_date>=cut2]
    if not cut1<cut2 or min(len(train),len(val),len(test))<30:
        raise RuntimeError("Chronological partitions are too small; inspect coverage.")
    sets=[set(zip(d.video_id,d.country_code)) for d in [train,val,test,recent]]
    if any(sets[i]&sets[j] for i in range(4) for j in range(i+1,4)):
        raise RuntimeError("Overlap between model partitions.")
    if set(zip(fit_final.video_id,fit_final.country_code)) & (sets[2]|sets[3]):
        raise RuntimeError("Final training data overlaps test.")
    if not train.label_date.max()<cut1 or not fit_final.label_date.max()<cut2:
        raise RuntimeError("Future labels found in training.")
    split_report={"validation_start":str(cut1.date()),"historical_test_start":str(cut2.date()),
                  "historical_eligible_records":len(historical),"train":len(train),
                  "validation":len(val),"historical_test":len(test),"final_training":len(fit_final),
                  "december_external_test":len(recent),
                  "historical_boundary_exclusions":len(historical)-len(train)-len(val)-len(test),
                  "overlap_check":"PASS","future_label_check":"PASS"}
    write_json(OUT/"model_split.json",split_report)
    print("  Split:",split_report,flush=True)
    results=[]
    for name,model in pipelines().items():
        model.fit(design(train),train[TARGET].astype(float))
        score,_=evaluate(model,name,"historical_validation",val)
        results.append(score)
        print(f"  Validation: {name}: MAE {score['mae_days']:.3f} days",flush=True)
    selected=min(results,key=lambda r:r["mae_days"])["model"]
    # Refit all declared models on labels available at the test cutoff.
    # Validation alone selects the champion; test scores are not used for selection.
    predictions=[]
    for name,model in pipelines().items():
        model.fit(design(fit_final),fit_final[TARGET].astype(float))
        for split,data in [("historical_test",test),("december_external_test",recent)]:
            if len(data)<2:
                continue
            row,pred=evaluate(model,name,split,data)
            results.append(row)
            print(f"  {split}: {name}: MAE {row['mae_days']:.3f} days",flush=True)
            if name==selected:
                p=data[["video_id","country_code","analysis_period","publication_date",TARGET]].copy()
                p["split"]=split
                p["prediction_days"]=pred
                predictions.append(p)
        if name==selected:
            joblib.dump({"pipeline":model,"features":FEATURES,"target":TARGET,
                         "training_cutoff":str(cut2.date()),"selected_model":selected},
                        MODEL_OUT/"selected_model.joblib")
    df=pd.DataFrame(results)
    df["validation_selected"]=df.model.eq(selected)
    df.to_csv(OUT/"model_metrics.csv",index=False)
    pred=pd.concat(predictions,ignore_index=True)
    pred.to_csv(MODEL_OUT/"selected_model_predictions.csv",index=False)
    fig,axes=plt.subplots(1,2,figsize=(13,5))
    for ax,split,title in zip(axes,["historical_test","december_external_test"],["Historical holdout","December external test"]):
        d=df[df.split==split].sort_values("mae_days",ascending=False)
        ax.barh(d.model,d.mae_days,color=["#247a82" if n==selected else "#aebcc4" for n in d.model])
        ax.set(title=title,xlabel="MAE (calendar days; lower is better)")
        if d.empty: ax.text(.5,.5,"Insufficient observations",ha="center",transform=ax.transAxes)
    fig.suptitle("Predictive modeling — held-out evaluation")
    save_fig(fig,"09_model_comparison")
    return df,selected,split_report

def documentation():
    DOC.write_text("""# Day 2: content performance and engagement analysis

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
""",encoding="utf-8")

def main():
    started=time.perf_counter()
    for p in [OUT,SQL_OUT,CHART_OUT,MODEL_OUT,SQL_PATH.parent,DOC.parent]:
        p.mkdir(parents=True,exist_ok=True)
    # A failed rerun must not leave an earlier success summary in place.
    summary_path=OUT/"day2_summary.json"
    if summary_path.exists(): summary_path.unlink()
    if not DB_PATH.is_file(): raise FileNotFoundError(f"Day 1 database missing: {DB_PATH}")
    print("="*65+"\nDAY 2: CONTENT PERFORMANCE, STATISTICS AND MODELING\n"+"="*65)
    con=duckdb.connect(str(DB_PATH),read_only=True)
    try:
        con.execute("SET TimeZone='UTC'")
        con.execute("SET memory_limit='2GB'")
        con.execute("SET threads=2")
        stage(1,"Verify Day 1 inputs")
        counts=verify(con)
        stage(2,"Execute SQL analytical queries")
        sql=run_sql(con)
        videos,models=fetch_data(con)
    finally:
        con.close()
    stage(3,"Exploratory analysis and visualizations")
    exploratory(videos,models,sql)
    stage(4,"Statistical hypothesis tests")
    tests=statistical_tests(videos,models)
    print(tests[["analysis_period","hypothesis","n","p_holm","significant_at_0_05"]].to_string(index=False))
    stage(5,"Chronological regression model training and evaluation")
    with threadpool_limits(limits=2):
        metrics,selected,splits=modeling(models)
    stage(6,"Generate final summary and methodology")
    documentation()
    # Verify expected outputs, never silently mark skipped tests as executed.
    query_paths=[SQL_OUT/f"{name}.csv" for name in QUERIES]
    chart_paths=list(CHART_OUT.glob("0[1-9]_*.png"))
    if len(chart_paths)!=9 or not all(p.is_file() and p.stat().st_size for p in query_paths+chart_paths):
        raise RuntimeError("Output completeness check failed.")
    if not (MODEL_OUT/"selected_model.joblib").is_file(): raise RuntimeError("Model export missing.")
    summary={"status":"Completed","day1_counts":counts,"sql_queries":len(QUERIES),
             "charts":len(chart_paths),"hypotheses_planned":len(tests),
             "hypotheses_executed":int(tests.p_value.notna().sum()),
             "holm_significant":int((tests["significant_at_0_05"]=="Yes").sum()),
             "models_compared":int(metrics.model.nunique()),"selected_model":selected,
             "split":splits,"metrics":json.loads(metrics.to_json(orient="records")),
             "runtime_seconds":round(time.perf_counter()-started,2)}
    write_json(summary_path,summary)
    print("\nDAY 2 ANALYSIS COMPLETED")
    print(f"SQL queries: {len(QUERIES)}/25")
    print(f"Charts: {len(chart_paths)}/9")
    print(f"Hypotheses executed: {summary['hypotheses_executed']}/{len(tests)}")
    print(f"Models compared: {summary['models_compared']}/4")
    print(f"Selected by validation MAE: {selected}")
    print(f"Summary: {summary_path}")
    print(f"Runtime: {summary['runtime_seconds']} seconds")

if __name__=="__main__":
    main()
