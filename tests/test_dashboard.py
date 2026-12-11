import hashlib
import json
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.dashboard import ROI_BANDS, query_cohorts, read_dashboard, write_dashboard
from src.load_to_db import DEFAULT_CSV, ROOT, load_to_sqlite


class DashboardTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.db_path = self.root / "poker #snapshot.db"
        self.output_path = self.root / "reports" / "dashboard.html"

    def create_snapshot(self, records):
        with closing(sqlite3.connect(self.db_path)) as connection, connection:
            connection.execute(
                """CREATE TABLE poker_raw (
                    tournaments_played INTEGER,
                    avg_buyin REAL,
                    bankroll_buyins INTEGER,
                    skill REAL,
                    tilt_control REAL,
                    realized_roi REAL,
                    profitable INTEGER
                )"""
            )
            connection.executemany(
                "INSERT INTO poker_raw VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (*record, None if record[-1] is None else int(record[-1] > 0))
                    for record in records
                ],
            )

    def test_exact_boundaries_even_and_odd_medians_and_bin_counts(self):
        self.create_snapshot([
            (49, 9.99, 19, 2.99, 2.99, -100.01),
            (50, 10, 20, 3.0, 3.0, -100),
            (99, 24.99, 49, 4.99, 4.99, -75),
            (100, 25, 50, 5.0, 5.0, 0),
            (250, 50, 100, 7.0, 7.0, 25),
            (499, 99.99, 199, 8.5, 8.5, 100),
            (500, 100, 200, 10.0, 10.0, 200),
        ])

        result = read_dashboard(self.db_path)
        overall = result["overall"]
        self.assertEqual(overall["players"], 7)
        self.assertEqual(overall["median_roi"], 0)
        self.assertEqual(overall["profitable_players"], 3)
        self.assertEqual(overall["bins"], [1, 1, 1, 0, 0, 1, 1, 0, 0, 1, 1])
        expected_counts = (
            [1, 2, 1, 2, 1],
            [1, 2, 1, 2, 1],
            [1, 2, 1, 3],
            [1, 2, 1, 3],
            [1, 2, 1, 3],
        )
        self.assertEqual(len(result["groupings"]), len(expected_counts))
        for grouping, expected in zip(result["groupings"], expected_counts):
            groups = grouping["groups"]
            self.assertEqual([group["players"] for group in groups], expected)
            self.assertEqual([group["profitable_players"] for group in groups],
                             [0, 0, 0, *expected[3:]])
            self.assertEqual(groups[1]["median_roi"], -87.5)
            self.assertEqual([sum(bin_counts) for bin_counts in zip(*(group["bins"] for group in groups))],
                             overall["bins"])

    def test_empty_groups_and_empty_snapshot_have_no_median(self):
        self.create_snapshot([])
        data = read_dashboard(self.db_path)
        groups = [data["overall"], *(group for table in data["groupings"] for group in table["groups"])]
        for group in groups:
            self.assertEqual(group["players"], 0)
            self.assertIsNone(group["median_roi"])
            self.assertEqual(group["profitable_players"], 0)
            self.assertEqual(group["bins"], [0] * len(ROI_BANDS))
        self.assertEqual(write_dashboard(self.db_path, self.output_path), 0)
        self.assertTrue(self.output_path.is_file())

    def test_rejects_null_values_in_required_columns(self):
        self.create_snapshot([(50, 10.0, 25, None, 5.0, 10.0)])
        with self.assertRaisesRegex(ValueError, "NULL values in required dashboard columns"):
            read_dashboard(self.db_path)

    def test_all_groups_use_one_sqlite_read_snapshot(self):
        self.create_snapshot([(49, 5, 12, 4.0, 4.0, -12.5)])
        with closing(sqlite3.connect(self.db_path)) as writer, writer:
            self.assertEqual(writer.execute("PRAGMA journal_mode = wal").fetchone(), ("wal",))

            def query_and_refresh(*args):
                results = query_cohorts(*args)
                if len(args) == 2:
                    writer.execute("INSERT INTO poker_raw VALUES (500, 100, 250, 8.0, 8.0, 25, 1)")
                    writer.commit()
                return results

            with patch("src.dashboard.query_cohorts", side_effect=query_and_refresh):
                original = read_dashboard(self.db_path)
        self.assertEqual(original["overall"]["players"], 1)
        for grouping in original["groupings"]:
            self.assertEqual(sum(group["players"] for group in grouping["groups"]), 1)
        self.assertEqual(read_dashboard(self.db_path)["overall"]["players"], 2)

    def test_missing_database_and_invalid_output_do_not_create_files(self):
        result = subprocess.run(
            [
                sys.executable, str(ROOT / "src" / "dashboard.py"),
                "--db", str(self.db_path), "--output", str(self.output_path),
            ],
            cwd=self.root, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("Run python3 src/load_to_db.py first", result.stderr)
        self.assertFalse(self.db_path.exists())
        self.assertFalse(self.output_path.exists())
        with self.assertRaisesRegex(ValueError, "output must be an .html file"):
            write_dashboard(self.db_path, self.root / "players.csv")

    def test_bundled_data_matches_report_and_html_contains_only_aggregates(self):
        load_to_sqlite(DEFAULT_CSV, self.db_path)
        before = hashlib.sha256(self.db_path.read_bytes()).hexdigest()
        result = subprocess.run(
            [
                sys.executable, str(ROOT / "src" / "dashboard.py"),
                "--db", str(self.db_path), "--output", str(self.output_path),
            ],
            cwd=self.root, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("45,000", result.stdout)
        self.assertEqual(hashlib.sha256(self.db_path.read_bytes()).hexdigest(), before)
        html = self.output_path.read_text(encoding="utf-8")
        self.assertNotIn("<script src=", html)
        self.assertNotIn("PLR000001", html)
        encoded = html.split('<script id="dashboard-data" type="application/json">')[1].split("</script>")[0]
        data = json.loads(encoded)
        overall = data["overall"]
        summary_sql = (ROOT / "sql" / "report_summary.sql").read_text(encoding="utf-8")
        with closing(sqlite3.connect(self.db_path)) as connection:
            players, _, median, profitable, *_ = connection.execute(summary_sql).fetchone()
        self.assertEqual((overall["players"], overall["median_roi"], overall["profitable_players"]),
                         (players, median, profitable))
        self.assertEqual((players, median, profitable), (45_000, -34.0, 8_726))
        for grouping in data["groupings"]:
            groups = grouping["groups"]
            self.assertEqual(sum(group["players"] for group in groups), players)
            self.assertEqual(sum(group["profitable_players"] for group in groups), profitable)
            for group in groups:
                self.assertEqual(sum(group["bins"]), group["players"])


if __name__ == "__main__":
    unittest.main()
