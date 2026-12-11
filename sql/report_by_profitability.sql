SELECT
    profitable,
    COUNT(*) AS players,
    AVG(skill) AS mean_skill,
    AVG(tilt_control) AS mean_tilt_control
FROM poker_raw
GROUP BY profitable
ORDER BY profitable DESC;
