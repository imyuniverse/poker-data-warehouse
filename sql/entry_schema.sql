-- The importer supplies one of its fixed table names.
CREATE TABLE IF NOT EXISTS {table} (
    entry_id TEXT NOT NULL PRIMARY KEY CHECK (length(trim(entry_id)) > 0),
    data_origin TEXT NOT NULL CONSTRAINT simulated_provenance CHECK (data_origin = 'simulated'),
    tournament_id TEXT NOT NULL CHECK (length(trim(tournament_id)) > 0),
    player_id TEXT NOT NULL CHECK (length(trim(player_id)) > 0),
    entry_number INTEGER NOT NULL CHECK (entry_number > 0),
    tournament_started_at_utc TEXT NOT NULL,
    buy_in_cents INTEGER NOT NULL CHECK (buy_in_cents >= 0),
    fee_cents INTEGER NOT NULL CHECK (fee_cents >= 0),
    finish_position INTEGER CHECK (finish_position > 0),
    payout_cents INTEGER NOT NULL CHECK (payout_cents >= 0),
    CONSTRAINT unique_registration UNIQUE (tournament_id, player_id, entry_number),
    CONSTRAINT valid_entry_cost CHECK (
        (buy_in_cents > 0 OR fee_cents > 0) AND buy_in_cents <= 9223372036854775807 - fee_cents
    )
) STRICT;
