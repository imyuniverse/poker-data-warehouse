WITH records AS (
    SELECT
        {cohort} AS cohort_id,
        {roi_band} AS band_id,
        realized_roi,
        profitable
    FROM poker_raw
),
ranked AS (
    SELECT
        cohort_id,
        realized_roi,
        profitable,
        ROW_NUMBER() OVER (PARTITION BY cohort_id ORDER BY realized_roi) AS position,
        COUNT(*) OVER (PARTITION BY cohort_id) AS players
    FROM records
),
metrics AS (
    SELECT
        cohort_id,
        COUNT(*) AS players,
        AVG(CASE WHEN position IN ((players + 1) / 2, (players + 2) / 2) THEN realized_roi END) AS median_roi,
        SUM(profitable) AS profitable_players
    FROM ranked
    GROUP BY cohort_id
),
distribution AS (
    SELECT cohort_id, band_id, COUNT(*) AS band_players
    FROM records
    GROUP BY cohort_id, band_id
)
SELECT metrics.cohort_id, players, median_roi, profitable_players, band_id, band_players
FROM metrics
JOIN distribution USING (cohort_id)
ORDER BY metrics.cohort_id, band_id;
