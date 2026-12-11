# Poker Data Warehouse & Analytics

A local Python and SQLite warehouse for poker tournament analysis. The player-summary dataset contains aggregate results such as tournaments played, average buy-in and realized ROI. A separate simulated entry dataset demonstrates registration-level cost and ROI analysis.

## Run the pipeline

Use Python 3.11 or newer with SQLite 3.37 or newer. The importer, report, dashboard generator and tests use the Python standard library.

```sh
python3 src/load_to_db.py --report
```

This validates the bundled CSV, refreshes `poker.db` and writes a Markdown report to `reports/summary.md`. Run without `--report` to refresh the database only. To choose your own input and destinations, run from the repository root.

```sh
python3 src/load_to_db.py --csv path/to/players.csv --db poker.db --report reports/players.md
```

Use the SQLite command-line tool to run the example analyses or inspect the SQL behind the report.

```sh
sqlite3 -header -column poker.db < sql/queries.sql
sqlite3 -header -column poker.db < sql/report_summary.sql
sqlite3 -header -column poker.db < sql/report_by_profitability.sql
```

## Player performance dashboard

Generate an offline HTML dashboard from the current SQLite snapshot.

```sh
python3 src/load_to_db.py
python3 src/dashboard.py
```

Open `reports/player-dashboard.html` in a browser. If the database is already current, run only the dashboard command. Use `--db` and `--output` to choose another SQLite file or HTML destination.

Switch between tournament volume, average buy-in (USD), starting bankroll (buy-ins), skill score, and tilt control score. Each group shows the player count, median realized ROI and percentage of players with ROI above zero. Selecting a group shows the count and share of players in each ROI band on a common scale. All cutoffs are fixed across snapshots. ROI bands include the lower bound and exclude the upper bound. The [SQLite query](sql/dashboard_cohorts.sql) computes group metrics and distribution counts. The generated HTML contains aggregated data and runs without a server or third-party browser assets.

## Tournament entries and ROI

Run the simulated entry import and display its ROI totals. It can run on a fresh database or alongside the player summaries in `poker.db`. Use `--db` to choose a separate database and `--csv` to supply another simulated snapshot.

```sh
python3 src/load_entries.py
sqlite3 -header -column poker.db < sql/entry_roi.sql
```

The [bundled fixture](data/simulated_tournament_entries.csv) was written for this project. Each row is explicitly marked `simulated`. Its players, tournaments and monetary amounts are fictional.

### Entry data contract

| Fields | Meaning |
| --- | --- |
| `entry_id` | Stable ID for one registration. It must be unique in the snapshot. |
| `data_origin` | Must be `simulated` in this import flow. |
| `tournament_id`, `player_id`, `entry_number` | Together identify one registration. A player may register again for the same tournament with a different positive entry number. |
| `tournament_started_at_utc` | Event start in `YYYY-MM-DDTHH:MM:SSZ` format. All rows for one tournament share its start time. |
| `buy_in_cents`, `fee_cents`, `payout_cents` | Nonnegative integer USD cents. Investment is buy-in plus fee and must be positive. Gross payouts are credited to the entry that earned them. |
| `finish_position` | A positive rank if recorded. Leave blank when the entry has no recorded rank. |

The importer validates the CSV in a staging table, then transactionally refreshes `fact_tournament_entry`. Each file is a full replacement for that table, so rerunning it keeps the same registrations and totals. The player-summary pipeline continues to maintain its own `poker_raw` table.

### Simulated verification

`SIM-P001` has entries 1 and 2 in `SIM-T001`. Both cost $11.00, and only the second collects a payout. The fixture includes events on either side of the January–February UTC boundary.

| Period | Entries | Invested | Payout | Net | ROI |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2025-01 | 4 | $55.00 | $66.00 | $11.00 | +20.00% |
| 2025-02 | 3 | $132.00 | $99.00 | -$33.00 | -25.00% |
| Overall | 7 | $187.00 | $165.00 | -$22.00 | -11.76% |

Months are based on the UTC tournament start. For each period, ROI is `100 × (total payouts − total investment) ÷ total investment`. Overall ROI divides the combined net by combined investment, giving months weight in proportion to how much was invested.

## Data contract and refresh

The [field dictionary](data/data_dictionary_poker.csv) defines the 17 columns. The importer validates the header, required values, data types, unique player IDs, score and rate ranges, and binary labels. It checks that `profitable` matches `realized_roi > 0`. UTF-8 (including a BOM) and Latin-1 are supported.

The importer validates the full CSV in an in-memory SQLite staging table before opening the destination database. A single transaction replaces the rows in `poker_raw`. A failed validation or database write leaves the previous snapshot in place. New databases receive the [explicit table schema](sql/schema.sql). Existing tables retain their definitions and indexes, and all new input goes through the same staging checks.

The report is generated from the rows within the import transaction, then published after the database commits. A version check under the SQLite write lock prevents an older import from overwriting a newer report. The source hash identifies the exact CSV snapshot. If publication fails after commit, check the error before retrying.

## Bundled sample results

<!-- BEGIN SAMPLE METRICS -->
### Sample overview

| Metric | Value |
| --- | ---: |
| Players | 45,000 |
| Mean player ROI | -31.88% |
| Median player ROI | -34.00% |
| Players with positive ROI | 8,726 (19.39%) |
| Players flagged `went_broke=1` | 22,520 (50.04%) |

### Metrics by profitability

| Group | Players | Mean skill | Mean tilt control |
| --- | ---: | ---: | ---: |
| Positive ROI | 8,726 | 5.94 | 5.36 |
| Zero or negative ROI | 36,274 | 4.78 | 4.92 |

### Bankroll label checks

| Check | Players |
| --- | ---: |
| Flagged broke with a positive ending bankroll | 20,132 |
| Zero ending bankroll without a broke flag | 0 |
<!-- END SAMPLE METRICS -->

Mean and median ROI give each player equal weight. The skill and tilt-control differences describe this sample, and the data supports an association between those scores and positive ROI. The data source, license, and collection or simulation method are currently unverified.

The pipeline retains `went_broke` as provided. The label's timing and relationship to ending bankroll require confirmation from the data provider. The report exposes both directions of the mismatch so analysts can track the issue across inputs.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The tests cover input validation, rollback, repeat imports, report generation and parity between the README metrics and the bundled sample. Dashboard tests cover cohort boundaries, ROI band counts, empty groups and report parity. Entry tests cover re-entries, duplicate rejection, UTC month boundaries and investment-weighted ROI. GitHub Actions runs the suite on pushes and pull requests.

A quick CSV inspection script is also included (standard library only):

```sh
python3 src/explore.py
```
