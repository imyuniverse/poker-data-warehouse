WITH ranked_roi AS (
    SELECT
        realized_roi,
        ROW_NUMBER() OVER (ORDER BY realized_roi) AS position,
        COUNT(*) OVER () AS total
    FROM poker_raw
)
SELECT
    COUNT(*) AS players,
    AVG(realized_roi) AS mean_player_roi,
    (
        SELECT AVG(realized_roi)
        FROM ranked_roi
        WHERE position IN ((total + 1) / 2, (total + 2) / 2)
    ) AS median_player_roi,
    SUM(profitable) AS profitable_players,
    SUM(went_broke) AS players_flagged_broke,
    SUM(went_broke = 1 AND final_bankroll_bi > 0) AS flagged_broke_with_positive_ending_bankroll,
    SUM(went_broke = 0 AND final_bankroll_bi = 0) AS unflagged_with_zero_ending_bankroll
FROM poker_raw;
