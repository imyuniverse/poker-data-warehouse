from pathlib import Path


SQL_DIR = Path(__file__).resolve().parents[1] / "sql"


def render_metrics(connection):
    summary_sql = (SQL_DIR / "report_summary.sql").read_text(encoding="utf-8")
    groups_sql = (SQL_DIR / "report_by_profitability.sql").read_text(encoding="utf-8")
    total, mean_roi, median_roi, profitable, broke, broke_with_bankroll, zero_unflagged = (
        connection.execute(summary_sql).fetchone()
    )
    lines = [
        "### Sample overview",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Players | {total:,} |",
        f"| Mean player ROI | {mean_roi:.2f}% |",
        f"| Median player ROI | {median_roi:.2f}% |",
        f"| Players with positive ROI | {profitable:,} ({profitable / total:.2%}) |",
        f"| Players flagged `went_broke=1` | {broke:,} ({broke / total:.2%}) |",
        "",
        "### Metrics by profitability",
        "",
        "| Group | Players | Mean skill | Mean tilt control |",
        "| --- | ---: | ---: | ---: |",
    ]
    for is_profitable, count, mean_skill, mean_tilt in connection.execute(groups_sql):
        group = "Positive ROI" if is_profitable else "Zero or negative ROI"
        lines.append(f"| {group} | {count:,} | {mean_skill:.2f} | {mean_tilt:.2f} |")
    lines += [
        "",
        "### Bankroll label checks",
        "",
        "| Check | Players |",
        "| --- | ---: |",
        f"| Flagged broke with a positive ending bankroll | {broke_with_bankroll:,} |",
        f"| Zero ending bankroll without a broke flag | {zero_unflagged:,} |",
    ]
    return "\n".join(lines)


def render_report(connection, source_sha256):
    return (
        "# Poker tournament player report\n\n"
        f"Source CSV SHA-256 `{source_sha256}`.\n\n"
        "## Sample metrics\n\n"
        f"{render_metrics(connection)}\n\n"
        "Each row summarizes one player. ROI figures give each player equal weight. "
        "The profitability table describes differences within this sample.\n\n"
        "`went_broke` is the source flag. Its timing and relationship to ending bankroll "
        "require confirmation from the data provider.\n"
    )
