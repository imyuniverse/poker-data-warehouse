import argparse
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

if __package__:
    from .load_to_db import DEFAULT_DB, ROOT, DataValidationError, stage_csv
else:
    from load_to_db import DEFAULT_DB, ROOT, DataValidationError, stage_csv


SIMULATED_CSV = ROOT / "data" / "simulated_tournament_entries.csv"


def parse_utc_timestamp(value):
    try:
        instant = datetime.fromisoformat(value)
    except ValueError:
        instant = None
    if (
        instant is None
        or not value.endswith("Z")
        or instant.isoformat(timespec="seconds") != value[:-1] + "+00:00"
    ):
        raise DataValidationError("tournament_started_at_utc must use YYYY-MM-DDTHH:MM:SSZ")
    return value


ENTRY_FIELDS = {
    "entry_id": str,
    "data_origin": str,
    "tournament_id": str,
    "player_id": str,
    "entry_number": int,
    "tournament_started_at_utc": parse_utc_timestamp,
    "buy_in_cents": int,
    "fee_cents": int,
    "finish_position": int,
    "payout_cents": int,
}
ENTRY_COLUMNS = ", ".join(ENTRY_FIELDS)


def load_entries(csv_path=SIMULATED_CSV, db_path=DEFAULT_DB):
    csv_path = Path(csv_path).resolve()
    db_path = Path(db_path).resolve()
    sqlite_paths = {db_path, *(Path(f"{db_path}{suffix}") for suffix in ("-journal", "-shm", "-wal"))}
    if csv_path in sqlite_paths:
        raise ValueError("CSV must be separate from the database and SQLite sidecar files")
    if db_path.is_dir():
        raise ValueError("Database path must name a file")

    schema = (ROOT / "sql" / "entry_schema.sql").read_text(encoding="utf-8")
    query = (ROOT / "sql" / "entry_roi.sql").read_text(encoding="utf-8")
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.row_factory = sqlite3.Row
        with connection:
            connection.execute(schema.format(table="entry_stage"))
            count = stage_csv(
                connection, csv_path.read_bytes(), fields=ENTRY_FIELDS, table="entry_stage",
                nullable_fields=("finish_position",), record_label="tournament entries",
            )
            conflict = connection.execute(
                """SELECT tournament_id FROM entry_stage
                GROUP BY tournament_id
                HAVING MIN(tournament_started_at_utc) <> MAX(tournament_started_at_utc)
                ORDER BY tournament_id LIMIT 1"""
            ).fetchone()
            if conflict is not None:
                raise DataValidationError(f"Tournament {conflict['tournament_id']} has conflicting UTC start times")

        db_path.parent.mkdir(parents=True, exist_ok=True)
        connection.execute("ATTACH DATABASE ? AS warehouse", (str(db_path),))
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(schema.format(table="warehouse.fact_tournament_entry"))
            connection.execute("DELETE FROM warehouse.fact_tournament_entry")
            connection.execute(
                f"""INSERT INTO warehouse.fact_tournament_entry ({ENTRY_COLUMNS})
                SELECT {ENTRY_COLUMNS} FROM entry_stage"""
            )
            metrics = connection.execute(query).fetchall()
            if sum(row["entry_count"] for row in metrics if row["period"] == "Overall") != count:
                raise sqlite3.IntegrityError(f"Expected to publish {count} tournament entries")
    return metrics


def format_usd(cents):
    dollars, remainder = divmod(abs(cents), 100)
    sign = "-" if cents < 0 else ""
    return f"{sign}${dollars:,}.{remainder:02d}"


def main():
    parser = argparse.ArgumentParser(description="Import a simulated tournament-entry snapshot and show its ROI.")
    parser.add_argument("--csv", type=Path, default=SIMULATED_CSV, help="Simulated entry CSV path")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite warehouse path")
    args = parser.parse_args()
    if sqlite3.sqlite_version_info < (3, 37, 0):
        parser.exit(1, "Error: SQLite 3.37 or later is required.\n")
    try:
        metrics = load_entries(args.csv, args.db)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Error: {exc}\n")

    print("Simulated tournament entries (USD, months in UTC)")
    print("| Period | Entries | Invested | Payout | Net | ROI |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for row in metrics:
        invested, payout, profit = (
            format_usd(row[field]) for field in ("invested_cents", "payout_cents", "profit_cents")
        )
        print(
            f"| {row['period']} | {row['entry_count']:,} | "
            f"{invested} | {payout} | {profit} | {row['roi_pct']:+.2f}% |"
        )


if __name__ == "__main__":
    main()
