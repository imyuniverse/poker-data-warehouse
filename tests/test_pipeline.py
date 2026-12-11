import csv
import hashlib
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.load_to_db import DEFAULT_CSV, FIELDS, ROOT, DataValidationError, load_to_sqlite, publish_report
from src.report import render_report


def player(player_id, **overrides):
    return {
        "player_id": player_id,
        "skill": 5.5,
        "bankroll_mgmt": 5.0,
        "tilt_control": 5.0,
        "study_hours_week": 4.0,
        "tournaments_played": 20,
        "avg_field_size": 100,
        "avg_buyin": 15.0,
        "bankroll_buyins": 50,
        "itm_rate": 10.0,
        "final_table_rate": 5.0,
        "win_rate": 0.0,
        "biggest_cash_x": 6.0,
        "final_bankroll_bi": 45.0,
        "realized_roi": -10.0,
        "went_broke": 0,
        "profitable": 0,
        **overrides,
    }


class PipelineTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.csv_path = self.root / "players.csv"
        self.db_path = self.root / "poker.db"
        self.report_path = self.root / "reports" / "summary.md"

    def write_csv(self, rows, fields=FIELDS, encoding="utf-8"):
        with self.csv_path.open("w", encoding=encoding, newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(fields)
            writer.writerows([row.get(field, "") for field in fields] for row in rows)

    def query(self, sql):
        with closing(sqlite3.connect(self.db_path)) as connection, connection:
            return connection.execute(sql).fetchall()

    def players(self):
        return self.query("SELECT player_id FROM poker_raw ORDER BY player_id")

    def run_cli(self, csv_path):
        return subprocess.run(
            [
                sys.executable,
                str(ROOT / "src" / "load_to_db.py"),
                "--csv", str(csv_path),
                "--db", str(self.db_path),
                "--report", str(self.report_path),
            ],
            cwd=self.root,
            capture_output=True,
            text=True,
        )

    def test_repeat_refresh_preserves_schema_and_indexes(self):
        self.write_csv([player("P1"), player("P2")])
        self.assertEqual(load_to_sqlite(self.csv_path, self.db_path), 2)
        self.query("CREATE INDEX roi_lookup ON poker_raw(realized_roi)")

        self.write_csv([player("P3")])
        for _ in range(2):
            self.assertEqual(load_to_sqlite(self.csv_path, self.db_path), 1)
            self.assertEqual(self.players(), [("P3",)])

        self.assertEqual(
            self.query("SELECT name FROM sqlite_schema WHERE name = 'roi_lookup'"), [("roi_lookup",)]
        )
        with self.assertRaisesRegex(sqlite3.IntegrityError, "CHECK constraint failed"):
            self.query("UPDATE poker_raw SET skill = 11")

    def test_existing_legacy_database_is_refreshed(self):
        # The old importer created a table with inferred columns and no constraints.
        self.query("CREATE TABLE poker_raw AS SELECT " + ", ".join(f"NULL AS {name}" for name in FIELDS))
        self.query("CREATE INDEX legacy_lookup ON poker_raw(player_id)")
        self.write_csv([player("P1")])

        self.assertEqual(load_to_sqlite(self.csv_path, self.db_path), 1)
        self.assertEqual(self.players(), [("P1",)])
        self.assertEqual(
            self.query("SELECT name FROM sqlite_schema WHERE name = 'legacy_lookup'"),
            [("legacy_lookup",)],
        )

    def test_accepts_reordered_columns_and_supported_encodings(self):
        for encoding in ("utf-8-sig", "latin-1"):
            with self.subTest(encoding=encoding):
                self.write_csv([player("Jérôme")], list(reversed(FIELDS)), encoding)
                load_to_sqlite(self.csv_path, self.db_path)
                self.assertEqual(self.players(), [("Jérôme",)])

    def test_rejects_invalid_headers_or_empty_input_before_creating_database(self):
        cases = [
            (["skill"], [player("P1")], "missing:.*player_id"),
            ([*FIELDS, "extra"], [player("P1")], "unexpected:.*extra"),
            ([*FIELDS, "skill"], [player("P1")], "duplicate columns"),
            (FIELDS, [], "no player records"),
        ]
        for header, rows, error in cases:
            with self.subTest(error=error):
                self.write_csv(rows, header)
                with self.assertRaisesRegex(DataValidationError, error):
                    load_to_sqlite(self.csv_path, self.db_path)
                self.assertFalse(self.db_path.exists())

    def test_invalid_rows_keep_previous_database_and_report(self):
        self.write_csv([player("previous")])
        load_to_sqlite(self.csv_path, self.db_path, self.report_path)
        previous_report = self.report_path.read_bytes()
        cases = [
            (player("P1"), "UNIQUE constraint failed"),
            (player(""), "player_id is required"),
            (player("P2", tilt_control=""), "tilt_control is required"),
            (player("P2", realized_roi="NaN"), "realized_roi must be finite"),
            (player("P2", avg_buyin="inf"), "avg_buyin must be finite"),
            (player("P2", tournaments_played="2.5"), "tournaments_played must be a valid int"),
            (player("P2", skill=11), "skill BETWEEN"),
            (player("P2", win_rate=101), "win_rate BETWEEN"),
            (player("P2", went_broke=2), "went_broke IN"),
            (player("P2", realized_roi=1), "profitable_matches_roi"),
        ]
        for row, error in cases:
            with self.subTest(error=error):
                self.write_csv([player("P1"), row])
                with self.assertRaisesRegex(DataValidationError, f"CSV line 3: .*{error}"):
                    load_to_sqlite(self.csv_path, self.db_path, self.report_path)
                self.assertEqual(self.players(), [("previous",)])
                self.assertEqual(self.report_path.read_bytes(), previous_report)

    def test_rejects_ragged_and_malformed_csv_rows(self):
        header = ",".join(FIELDS)
        for row, error in (("P1,5\n", "expected 17 fields"), ('"P1\n', "unexpected end of data")):
            with self.subTest(error=error):
                self.csv_path.write_text(f"{header}\n{row}", encoding="utf-8")
                with self.assertRaisesRegex(DataValidationError, error):
                    load_to_sqlite(self.csv_path, self.db_path)
                self.assertFalse(self.db_path.exists())

    def test_database_write_failure_rolls_back_deleted_rows(self):
        self.write_csv([player("previous")])
        load_to_sqlite(self.csv_path, self.db_path, self.report_path)
        previous_report = self.report_path.read_bytes()
        self.query(
            """CREATE TRIGGER reject_insert BEFORE INSERT ON poker_raw
            WHEN NEW.player_id = 'rejected'
            BEGIN SELECT RAISE(ABORT, 'test write failure'); END"""
        )

        self.write_csv([player("P1"), player("rejected")])
        with self.assertRaisesRegex(sqlite3.IntegrityError, "test write failure"):
            load_to_sqlite(self.csv_path, self.db_path, self.report_path)
        self.assertEqual(self.players(), [("previous",)])
        self.assertEqual(self.report_path.read_bytes(), previous_report)

    def test_report_staging_failure_rolls_back_database(self):
        self.write_csv([player("previous")])
        load_to_sqlite(self.csv_path, self.db_path, self.report_path)
        previous_report = self.report_path.read_bytes()
        self.write_csv([player("replacement")])

        with patch("src.load_to_db.Path.write_text", side_effect=OSError("test write failure")):
            with self.assertRaisesRegex(OSError, "test write failure"):
                load_to_sqlite(self.csv_path, self.db_path, self.report_path)
        self.assertEqual(self.players(), [("previous",)])
        self.assertEqual(self.report_path.read_bytes(), previous_report)
        self.assertEqual(list(self.report_path.parent.iterdir()), [self.report_path])

    def test_readers_see_previous_snapshot_until_commit(self):
        self.write_csv([player("previous")])
        load_to_sqlite(self.csv_path, self.db_path)
        self.write_csv([player("replacement", realized_roi=15.0, profitable=1)])

        def inspect_snapshot(connection, source_hash):
            self.assertEqual(self.players(), [("previous",)])
            return render_report(connection, source_hash)

        with patch("src.load_to_db.render_report", side_effect=inspect_snapshot):
            load_to_sqlite(self.csv_path, self.db_path, self.report_path)
        self.assertEqual(self.players(), [("replacement",)])
        self.assertIn("| Mean player ROI | 15.00% |", self.report_path.read_text(encoding="utf-8"))

    def test_earlier_import_cannot_overwrite_newer_report(self):
        def finish_second_import(*args):
            self.write_csv([player("second", realized_roi=20.0, profitable=1)])
            with patch("src.load_to_db.publish_report", publish_report):
                load_to_sqlite(self.csv_path, self.db_path, self.report_path)
            publish_report(*args)

        for journal_mode in ("delete", "wal"):
            with self.subTest(journal_mode=journal_mode):
                self.assertEqual(self.query(f"PRAGMA journal_mode = {journal_mode}"), [(journal_mode,)])
                self.write_csv([player("first")])
                with patch("src.load_to_db.publish_report", side_effect=finish_second_import):
                    with self.assertRaisesRegex(OSError, "another connection updated the database"):
                        load_to_sqlite(self.csv_path, self.db_path, self.report_path)
                self.assertEqual(self.players(), [("second",)])
                report = self.report_path.read_text(encoding="utf-8")
                self.assertIn("| Mean player ROI | 20.00% |", report)
                self.assertEqual(list(self.report_path.parent.iterdir()), [self.report_path])

    def test_report_cannot_overwrite_input_or_sqlite_files(self):
        self.write_csv([player("P1")])
        original = self.csv_path.read_bytes()
        for target in (self.csv_path, self.db_path, Path(f"{self.db_path}-wal")):
            with self.subTest(target=target):
                with self.assertRaisesRegex(ValueError, "Report path must differ"):
                    load_to_sqlite(self.csv_path, self.db_path, target)
        self.assertEqual(self.csv_path.read_bytes(), original)
        self.assertFalse(self.db_path.exists())

    def test_database_parent_directory_created_only_after_validation(self):
        nested_db = self.root / "nested" / "warehouse" / "poker.db"
        self.write_csv([player("P1")], ["skill"])
        with self.assertRaisesRegex(DataValidationError, "missing:.*player_id"):
            load_to_sqlite(self.csv_path, nested_db)
        self.assertFalse(nested_db.parent.exists())

        self.write_csv([player("P1")])
        with self.assertRaisesRegex(ValueError, "Database path must name a file"):
            load_to_sqlite(self.csv_path, self.root)
        self.assertEqual(load_to_sqlite(self.csv_path, nested_db), 1)
        self.assertTrue(nested_db.is_file())

    def test_report_preserves_broke_label_and_calculates_odd_median(self):
        self.write_csv([
            player("P1", realized_roi=0.0, went_broke=1, final_bankroll_bi=0.5),
            player("P2", realized_roi=-30.0, final_bankroll_bi=0.0),
            player("P3", realized_roi=20.0, profitable=1),
        ])
        load_to_sqlite(self.csv_path, self.db_path, self.report_path)
        report = self.report_path.read_text(encoding="utf-8")
        self.assertIn("| Median player ROI | 0.00% |", report)
        self.assertIn("| Flagged broke with a positive ending bankroll | 1 |", report)
        self.assertIn("| Zero ending bankroll without a broke flag | 1 |", report)
        self.assertEqual(self.query("SELECT went_broke FROM poker_raw WHERE player_id = 'P1'"), [(1,)])

    def test_cli_reports_invalid_csv_as_failure(self):
        self.write_csv([player("P1")], ["skill"])
        result = self.run_cli(self.csv_path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Invalid CSV header", result.stderr)
        self.assertFalse(self.db_path.exists())
        self.assertFalse(self.report_path.exists())

    def test_sample_cli_report_matches_readme_and_queries_run(self):
        result = self.run_cli(DEFAULT_CSV)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Loaded 45,000 player records", result.stdout)
        self.assertEqual(self.query("SELECT COUNT(*) FROM poker_raw"), [(45_000,)])
        report = self.report_path.read_text(encoding="utf-8")
        source_hash = hashlib.sha256(DEFAULT_CSV.read_bytes()).hexdigest()
        self.assertIn(f"Source CSV SHA-256 `{source_hash}`.", report)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        metrics = readme.split("<!-- BEGIN SAMPLE METRICS -->\n")[1].split("\n<!-- END SAMPLE METRICS -->")[0]
        report_metrics = report.split("## Sample metrics\n\n")[1]
        report_metrics = report_metrics.split("\n\nEach row summarizes one player.")[0]
        self.assertEqual(metrics, report_metrics)
        with closing(sqlite3.connect(self.db_path)) as connection:
            connection.executescript((ROOT / "sql" / "queries.sql").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
