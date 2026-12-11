import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory

if __package__:
    from .load_to_db import DEFAULT_DB, ROOT
else:
    from load_to_db import DEFAULT_DB, ROOT


DEFAULT_OUTPUT = ROOT / "reports" / "player-dashboard.html"
DASHBOARD_ASSETS = ROOT / "dashboard"

# Each band has an exclusive upper bound. The final band is open-ended.
GROUPINGS = (
    (
        "Tournament volume",
        "Tournaments played",
        "tournaments_played",
        ((50, "Under 50"), (100, "50–99"), (250, "100–249"), (500, "250–499"), (None, "500+")),
    ),
    (
        "Average buy-in",
        "Average buy-in (USD)",
        "avg_buyin",
        ((10, "Under $10"), (25, "$10–<$25"), (50, "$25–<$50"), (100, "$50–<$100"), (None, "$100+")),
    ),
    (
        "Starting bankroll",
        "Starting bankroll (buy-ins)",
        "bankroll_buyins",
        ((20, "Under 20"), (50, "20–49"), (100, "50–99"), (None, "100+")),
    ),
    (
        "Skill",
        "Skill score (0–10)",
        "skill",
        ((3, "Under 3"), (5, "3–<5"), (7, "5–<7"), (None, "7+")),
    ),
    (
        "Tilt control",
        "Tilt control score (0–10)",
        "tilt_control",
        ((3, "Under 3"), (5, "3–<5"), (7, "5–<7"), (None, "7+")),
    ),
)
ROI_BANDS = (
    (-100, "Below −100%"),
    (-75, "−100 to −75%"),
    (-50, "−75 to −50%"),
    (-25, "−50 to −25%"),
    (0, "−25 to 0%"),
    (25, "0 to 25%"),
    (50, "25 to 50%"),
    (75, "50 to 75%"),
    (100, "75 to 100%"),
    (200, "100 to 200%"),
    (None, "200% and above"),
)


def bucket_expression(column, bands):
    bounds = tuple(upper for upper, _ in bands[:-1])
    # Column names are fixed in this module. Bounds are bound SQL parameters.
    branches = " ".join(f"WHEN {column} < ? THEN {index}" for index in range(len(bounds)))
    return f"CASE {branches} ELSE {len(bounds)} END", bounds


def query_cohorts(connection, query, column=None, bands=((None, "All players"),)):
    roi_band, roi_bounds = bucket_expression("realized_roi", ROI_BANDS)
    cohort, cohort_bounds = bucket_expression(column, bands) if column else ("0", ())
    groups = [
        {"label": label, "players": 0, "median_roi": None, "profitable_players": 0, "bins": [0] * len(ROI_BANDS)}
        for _, label in bands
    ]
    sql = query.format(cohort=cohort, roi_band=roi_band)
    for group_id, players, median_roi, profitable, band_id, band_players in connection.execute(
        sql, cohort_bounds + roi_bounds
    ):
        groups[group_id].update(players=players, median_roi=median_roi, profitable_players=profitable)
        groups[group_id]["bins"][band_id] = band_players
    return groups


def read_dashboard(db_path):
    db_path = Path(db_path).resolve()
    if not db_path.is_file():
        raise ValueError(f"Database not found at {db_path}. Run python3 src/load_to_db.py first.")

    query = (ROOT / "sql" / "dashboard_cohorts.sql").read_text(encoding="utf-8")
    required_columns = ("realized_roi", "profitable", *(column for _, _, column, _ in GROUPINGS))
    null_check = " OR ".join(f"{column} IS NULL" for column in required_columns)
    with closing(sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)) as connection, connection:
        # All cohort queries describe the same SQLite read snapshot.
        connection.execute("BEGIN")
        if connection.execute(f"SELECT 1 FROM poker_raw WHERE {null_check} LIMIT 1").fetchone():
            raise ValueError(
                "Database contains NULL values in required dashboard columns. "
                "Re-import with python3 src/load_to_db.py."
            )
        overall, = query_cohorts(connection, query)
        groupings = [
            {"label": name, "column_label": column_label, "groups": query_cohorts(connection, query, column, bands)}
            for name, column_label, column, bands in GROUPINGS
        ]
    return {
        "overall": overall,
        "groupings": groupings,
        "roi_bands": [
            {"label": label, "negative": upper is not None and upper <= 0} for upper, label in ROI_BANDS
        ],
    }


def write_dashboard(db_path, output_path):
    output_path = Path(output_path).resolve()
    if output_path.suffix.lower() != ".html" or output_path == Path(db_path).resolve():
        raise ValueError("Dashboard output must be an .html file separate from the database.")
    data = read_dashboard(db_path)
    template = Template((DASHBOARD_ASSETS / "index.html").read_text(encoding="utf-8"))
    html = template.substitute(
        styles=(DASHBOARD_ASSETS / "dashboard.css").read_text(encoding="utf-8"),
        scripts=(DASHBOARD_ASSETS / "dashboard.js").read_text(encoding="utf-8"),
        data=json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c"),
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".poker-dashboard-", dir=output_path.parent) as directory:
        pending = Path(directory) / "dashboard.html"
        pending.write_text(html, encoding="utf-8")
        pending.replace(output_path)
    return data["overall"]["players"]


def main():
    parser = argparse.ArgumentParser(description="Generate a self-contained poker performance dashboard.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="Path to the imported SQLite database")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Output HTML path")
    args = parser.parse_args()
    try:
        players = write_dashboard(args.db, args.output)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Error: {exc}\n")
    print(f"Dashboard written to {args.output} ({players:,} player records).")


if __name__ == "__main__":
    main()
