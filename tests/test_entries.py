import csv
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from src.load_entries import ENTRY_FIELDS, SIMULATED_CSV, load_entries
from src.load_to_db import ROOT, DataValidationError, load_to_sqlite


class EntryPipelineTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.db_path = self.root / "poker.db"
        self.csv_path = self.root / "simulated.csv"
        with SIMULATED_CSV.open(encoding="utf-8", newline="") as handle:
            self.fixture = list(csv.DictReader(handle))

    def write_csv(self, rows):
        with self.csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=ENTRY_FIELDS)
            writer.writeheader()
            writer.writerows(rows)

    def query(self, sql):
        with closing(sqlite3.connect(self.db_path)) as connection, connection:
            return connection.execute(sql).fetchall()

    def test_retains_reentries_and_reimport_is_repeatable(self):
        expected = [("SIM-E001", 1, None, 0), ("SIM-E002", 2, 1, 5500)]
        for _ in range(2):
            load_entries(SIMULATED_CSV, self.db_path)
            facts = self.query(
                """SELECT entry_id, entry_number, finish_position, payout_cents
                FROM fact_tournament_entry
                WHERE tournament_id = 'SIM-T001' AND player_id = 'SIM-P001'
                ORDER BY entry_number"""
            )
            self.assertEqual(facts, expected)
            self.assertEqual(self.query("SELECT COUNT(*) FROM fact_tournament_entry"), [(7,)])
        self.assertEqual(
            self.query("SELECT DISTINCT data_origin FROM fact_tournament_entry"), [("simulated",)]
        )

    def test_monthly_and_overall_roi_use_investment_and_include_fees(self):
        jan, feb, overall = load_entries(SIMULATED_CSV, self.db_path)
        results = [tuple(row) for row in (jan, feb, overall)]
        self.assertEqual(results[:2], [
            ("simulated", "2025-01", 4, 5500, 6600, 1100, 20.0),
            ("simulated", "2025-02", 3, 13200, 9900, -3300, -25.0),
        ])
        self.assertEqual(results[2][:-1], ("simulated", "Overall", 7, 18700, 16500, -2200))
        self.assertAlmostEqual(overall["roi_pct"], 100 * (-2200 / 18700))
        self.assertNotAlmostEqual(overall["roi_pct"], (jan["roi_pct"] + feb["roi_pct"]) / 2)
        query_sql = (ROOT / "sql" / "entry_roi.sql").read_text(encoding="utf-8")
        self.assertEqual(self.query(query_sql), results)

    def test_invalid_entries_preserve_previous_snapshot(self):
        baseline = [tuple(row) for row in load_entries(SIMULATED_CSV, self.db_path)]
        first = self.fixture[0]
        second = self.fixture[1]
        cases = [
            ([first, first], "UNIQUE constraint failed"),
            ([first, {**second, "entry_id": first["entry_id"]}], r"entry_stage\.entry_id"),
            ([first, {**first, "entry_id": "SIM-DUPLICATE"}], r"entry_stage\.tournament_id"),
            ([first, {**second, "tournament_started_at_utc": "2025-02-01T00:00:00Z"}], "conflicting UTC"),
            ([{**first, "tournament_started_at_utc": "2025-02-30T00:00:00Z"}], "must use YYYY"),
            ([{**first, "tournament_started_at_utc": "2025-01-31T23:59:59+00:00"}], "must use YYYY"),
            ([{**first, "data_origin": "observed"}], "simulated_provenance"),
            ([{**first, "buy_in_cents": 0, "fee_cents": 0}], "valid_entry_cost"),
            ([{**first, "fee_cents": -1}], "fee_cents >= 0"),
            ([{**first, "payout_cents": "10.25"}], "payout_cents must be a valid int"),
            ([{**first, "entry_number": 0}], "entry_number > 0"),
            ([{**first, "finish_position": 0}], "finish_position > 0"),
            ([], "no tournament entries"),
        ]
        query_sql = (ROOT / "sql" / "entry_roi.sql").read_text(encoding="utf-8")
        for rows, message in cases:
            with self.subTest(message=message):
                self.write_csv(rows)
                with self.assertRaisesRegex(DataValidationError, message):
                    load_entries(self.csv_path, self.db_path)
                self.assertEqual(self.query(query_sql), baseline)

    def test_database_write_failure_rolls_back_snapshot_refresh(self):
        load_entries(SIMULATED_CSV, self.db_path)
        self.query(
            """CREATE TRIGGER reject_entry BEFORE INSERT ON fact_tournament_entry
            WHEN NEW.entry_id = 'SIM-REJECTED'
            BEGIN SELECT RAISE(ABORT, 'test write failure'); END"""
        )
        self.write_csv([self.fixture[0], {**self.fixture[1], "entry_id": "SIM-REJECTED"}])
        with self.assertRaisesRegex(sqlite3.IntegrityError, "test write failure"):
            load_entries(self.csv_path, self.db_path)
        facts = self.query("SELECT entry_id FROM fact_tournament_entry ORDER BY entry_id")
        self.assertEqual(facts, [(row["entry_id"],) for row in self.fixture])

    def test_overflowing_integer_totals_roll_back_snapshot_refresh(self):
        load_entries(SIMULATED_CSV, self.db_path)
        self.write_csv([{**row, "buy_in_cents": 2**62} for row in self.fixture[:2]])
        with self.assertRaisesRegex(sqlite3.OperationalError, "integer overflow"):
            load_entries(self.csv_path, self.db_path)
        self.assertEqual(self.query("SELECT COUNT(*) FROM fact_tournament_entry"), [(7,)])

    def test_cli_coexists_with_player_summary_and_matches_documented_totals(self):
        load_to_sqlite(db_path=self.db_path)
        run = subprocess.run(
            [sys.executable, str(ROOT / "src" / "load_entries.py"), "--db", str(self.db_path)],
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("Simulated tournament entries", run.stdout)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for line in run.stdout.splitlines():
            if line.startswith("| "):
                self.assertIn(line, readme)
        self.assertEqual(self.query("SELECT COUNT(*) FROM poker_raw"), [(45_000,)])
        load_to_sqlite(db_path=self.db_path)
        self.assertEqual(self.query("SELECT COUNT(*) FROM fact_tournament_entry"), [(7,)])

    def test_database_parent_directory_created_only_after_validation(self):
        nested_db = self.root / "nested" / "warehouse" / "poker.db"
        self.write_csv([])
        with self.assertRaisesRegex(DataValidationError, "no tournament entries"):
            load_entries(self.csv_path, nested_db)
        self.assertFalse(nested_db.parent.exists())

        with self.assertRaisesRegex(ValueError, "Database path must name a file"):
            load_entries(SIMULATED_CSV, self.root)
        metrics = load_entries(SIMULATED_CSV, nested_db)
        self.assertTrue(nested_db.is_file())
        self.assertEqual(metrics[-1]["entry_count"], 7)


if __name__ == "__main__":
    unittest.main()
