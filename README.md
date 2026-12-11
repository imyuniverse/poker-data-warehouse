# Poker Data Warehouse & Analytics

A local Python and SQLite pipeline for analysing player-level poker tournament summaries. Each input row covers one player over the observed sample. The CSV contains aggregate results such as tournaments played, average buy-in and realized ROI.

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

The tests cover input validation, rollback, repeat imports, report generation and parity between the README metrics and the bundled sample. Dashboard coverage includes cohort boundaries, ROI band counts, empty groups and agreement with the report totals. GitHub Actions runs the suite on pushes and pull requests.

A quick CSV inspection script is also included (standard library only):

```sh
python3 src/explore.py
```
