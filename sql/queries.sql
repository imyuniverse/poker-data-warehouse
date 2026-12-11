-- 1. Overview: total players, mean weekly study hours, and equal-weighted mean ROI (%).
SELECT 
    COUNT(DISTINCT player_id) AS total_players,
    ROUND(AVG(study_hours_week), 2) AS avg_study_hours,
    ROUND(AVG(realized_roi), 2) AS avg_roi
FROM poker_raw;

-- 2. Comparison: tilt control and bankroll management by went_broke flag.
SELECT 
    went_broke,
    COUNT(*) AS player_count,
    ROUND(AVG(tilt_control), 2) AS avg_tilt_control,
    ROUND(AVG(bankroll_mgmt), 2) AS avg_bankroll_mgmt
FROM poker_raw
GROUP BY went_broke;

-- 3. Top 10 players by skill score, showing ROI and win rate (ties broken by player_id).
SELECT 
    player_id, 
    skill, 
    ROUND(realized_roi, 2) AS roi,
    ROUND(win_rate, 2) AS win_rate
FROM poker_raw
ORDER BY skill DESC, player_id
LIMIT 10;

-- 4. Window function: rank players by realized ROI alongside their skill score.
SELECT 
    player_id,
    ROUND(realized_roi, 2) AS roi,
    RANK() OVER (ORDER BY realized_roi DESC) AS roi_rank,
    skill
FROM poker_raw
ORDER BY roi_rank, player_id
LIMIT 20;
