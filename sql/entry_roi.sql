-- All amounts are integer USD cents. Periods use the tournament start in UTC.
WITH entries AS (
    SELECT
        data_origin,
        SUBSTR(tournament_started_at_utc, 1, 7) AS utc_month,
        buy_in_cents + fee_cents AS invested_cents,
        payout_cents
    FROM fact_tournament_entry
),
totals AS (
    SELECT
        data_origin,
        utc_month,
        COUNT(*) AS entry_count,
        SUM(invested_cents) AS invested_cents,
        SUM(payout_cents) AS payout_cents
    FROM entries
    GROUP BY data_origin, utc_month
    UNION ALL
    SELECT data_origin, NULL, COUNT(*), SUM(invested_cents), SUM(payout_cents)
    FROM entries
    GROUP BY data_origin
)
SELECT
    data_origin,
    COALESCE(utc_month, 'Overall') AS period,
    entry_count,
    invested_cents,
    payout_cents,
    payout_cents - invested_cents AS profit_cents,
    100.0 * (payout_cents - invested_cents) / NULLIF(invested_cents, 0) AS roi_pct
FROM totals
ORDER BY data_origin, utc_month IS NULL, utc_month;
