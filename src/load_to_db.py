import argparse
import csv
import hashlib
import io
import math
import sqlite3
from contextlib import closing, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from .report import render_report
else:
    from report import render_report


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CSV = ROOT / "data" / "poker_tournament_survival.csv"
DEFAULT_DB = ROOT / "poker.db"
DEFAULT_REPORT = ROOT / "reports" / "summary.md"
FIELDS = {
    "player_id": str,
    "skill": float,
    "bankroll_mgmt": float,
    "tilt_control": float,
    "study_hours_week": float,
    "tournaments_played": int,
    "avg_field_size": int,
    "avg_buyin": float,
    "bankroll_buyins": int,
    "itm_rate": float,
    "final_table_rate": float,
    "win_rate": float,
    "biggest_cash_x": float,
    "final_bankroll_bi": float,
    "realized_roi": float,
    "went_broke": int,
    "profitable": int,
}
COLUMN_LIST = ", ".join(FIELDS)


class DataValidationError(ValueError):
    pass


def parse_field(field, raw_value, convert, nullable):
    value = raw_value.strip()
    if not value:
        if nullable:
            return None
        raise DataValidationError(f"{field} is required")

    try:
        parsed = convert(value)
    except DataValidationError:
        raise
    except ValueError as exc:
        raise DataValidationError(f"{field} must be a valid {convert.__name__}") from exc
    if convert is float and not math.isfinite(parsed):
        raise DataValidationError(f"{field} must be finite")
    return parsed


def stage_csv(
    connection, source_bytes, *, fields=FIELDS, table="poker_stage",
    nullable_fields=(), record_label="player records",
):
    try:
        source = source_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        source = source_bytes.decode("latin-1")

    reader = csv.reader(io.StringIO(source, newline=""), strict=True)
    try:
        header = next(reader, [])
        if len(header) != len(set(header)):
            raise DataValidationError("CSV header contains duplicate columns")
        missing = sorted(fields.keys() - set(header))
        extra = sorted(set(header) - fields.keys())
        if missing or extra:
            raise DataValidationError(f"Invalid CSV header (missing: {missing}, unexpected: {extra})")

        positions = [header.index(field) for field in fields]
        columns = ", ".join(fields)
        placeholders = ", ".join("?" for _ in fields)
        insert = f"INSERT INTO {table} ({columns}) VALUES ({placeholders})"
        count = 0
        for row in reader:
            if not row:
                continue
            try:
                if len(row) != len(header):
                    raise DataValidationError(f"expected {len(header)} fields, found {len(row)}")
                values = tuple(
                    parse_field(field, row[index], fields[field], field in nullable_fields)
                    for field, index in zip(fields, positions)
                )
                connection.execute(insert, values)
            except (DataValidationError, sqlite3.IntegrityError, OverflowError) as exc:
                raise DataValidationError(f"CSV line {reader.line_num}: {exc}") from exc
            count += 1
    except csv.Error as exc:
        raise DataValidationError(f"CSV line {reader.line_num}: {exc}") from exc

    if count == 0:
        raise DataValidationError(f"CSV contains no {record_label}")
    return count


def publish_report(connection, pending_report, report_path, snapshot_version):
    try:
        with connection:
            # Hold the write lock from the version check through the file replacement.
            connection.execute("BEGIN IMMEDIATE")
            current_version = connection.execute("PRAGMA warehouse.data_version").fetchone()[0]
            if current_version != snapshot_version:
                raise OSError("another connection updated the database after this import")
            pending_report.replace(report_path)
    except (OSError, sqlite3.Error) as exc:
        raise OSError(f"Import committed, but its report could not be published: {exc}") from exc


def load_to_sqlite(csv_path=DEFAULT_CSV, db_path=DEFAULT_DB, report_path=None):
    csv_path = Path(csv_path).resolve()
    db_path = Path(db_path).resolve()
    if csv_path == db_path:
        raise ValueError("CSV and database paths must be different")
    if db_path.is_dir():
        raise ValueError("Database path must name a file")
    if report_path is not None:
        report_path = Path(report_path).resolve()
        sqlite_paths = {db_path, *(Path(f"{db_path}{suffix}") for suffix in ("-journal", "-shm", "-wal"))}
        if report_path == csv_path or report_path in sqlite_paths:
            raise ValueError("Report path must differ from the CSV, database and SQLite sidecar paths")
        if report_path.is_dir():
            raise ValueError("Report path must name a file")

    source_bytes = csv_path.read_bytes()
    schema = (ROOT / "sql" / "schema.sql").read_text(encoding="utf-8")
    with closing(sqlite3.connect(":memory:")) as connection:
        with connection:
            connection.execute(schema.format(table="poker_stage"))
            count = stage_csv(connection, source_bytes)

        db_path.parent.mkdir(parents=True, exist_ok=True)
        report_workspace = nullcontext()
        if report_path is not None:
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_workspace = TemporaryDirectory(prefix=".poker-report-", dir=report_path.parent)

        with report_workspace as directory:
            connection.execute("ATTACH DATABASE ? AS warehouse", (str(db_path),))
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(schema.format(table="warehouse.poker_raw"))
                connection.execute("DELETE FROM warehouse.poker_raw")
                connection.execute(
                    f"""INSERT INTO warehouse.poker_raw ({COLUMN_LIST})
                    SELECT {COLUMN_LIST} FROM poker_stage"""
                )
                stored_count = connection.execute("SELECT COUNT(*) FROM warehouse.poker_raw").fetchone()[0]
                if stored_count != count:
                    raise sqlite3.IntegrityError(
                        f"Expected to publish {count} player records, found {stored_count}"
                    )
                if directory is not None:
                    snapshot_version = connection.execute("PRAGMA warehouse.data_version").fetchone()[0]
                    report_text = render_report(connection, hashlib.sha256(source_bytes).hexdigest())
                    pending_report = Path(directory) / "summary.md"
                    pending_report.write_text(report_text, encoding="utf-8")
            if directory is not None:
                publish_report(connection, pending_report, report_path, snapshot_version)
    return count


def main():
    parser = argparse.ArgumentParser(description="Validate and load a poker player CSV into SQLite.")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV, help="Input CSV path")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite database path")
    parser.add_argument(
        "--report", type=Path, nargs="?", const=DEFAULT_REPORT, help="Generate a Markdown report at this path"
    )
    args = parser.parse_args()
    if sqlite3.sqlite_version_info < (3, 37, 0):
        parser.exit(1, "Error: SQLite 3.37 or later is required.\n")
    try:
        count = load_to_sqlite(args.csv, args.db, args.report)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Error: {exc}\n")
    print(f"Loaded {count:,} player records into poker_raw ({args.db}).")
    if args.report is not None:
        print(f"Report written to {args.report}.")


if __name__ == "__main__":
    main()
