-- The loader supplies one of its fixed internal table names.
CREATE TABLE IF NOT EXISTS {table} (
    player_id TEXT NOT NULL PRIMARY KEY CHECK (length(trim(player_id)) > 0),
    skill REAL NOT NULL CHECK (skill BETWEEN 0 AND 10),
    bankroll_mgmt REAL NOT NULL CHECK (bankroll_mgmt BETWEEN 0 AND 10),
    tilt_control REAL NOT NULL CHECK (tilt_control BETWEEN 0 AND 10),
    study_hours_week REAL NOT NULL CHECK (study_hours_week >= 0),
    tournaments_played INTEGER NOT NULL CHECK (tournaments_played > 0),
    avg_field_size INTEGER NOT NULL CHECK (avg_field_size > 0),
    avg_buyin REAL NOT NULL CHECK (avg_buyin > 0),
    bankroll_buyins INTEGER NOT NULL CHECK (bankroll_buyins >= 0),
    itm_rate REAL NOT NULL CHECK (itm_rate BETWEEN 0 AND 100),
    final_table_rate REAL NOT NULL CHECK (final_table_rate BETWEEN 0 AND 100),
    win_rate REAL NOT NULL CHECK (win_rate BETWEEN 0 AND 100),
    biggest_cash_x REAL NOT NULL CHECK (biggest_cash_x >= 0),
    final_bankroll_bi REAL NOT NULL CHECK (final_bankroll_bi >= 0),
    realized_roi REAL NOT NULL,
    went_broke INTEGER NOT NULL CHECK (went_broke IN (0, 1)),
    profitable INTEGER NOT NULL CHECK (profitable IN (0, 1)),
    CONSTRAINT profitable_matches_roi CHECK (profitable = (realized_roi > 0))
) STRICT;
