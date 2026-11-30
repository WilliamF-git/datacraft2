CREATE TABLE games (
    id          SERIAL PRIMARY KEY,
    replay_hash TEXT UNIQUE NOT NULL,
    map_name    TEXT,
    played_at   TIMESTAMP,
    duration_s  INTEGER,
    game_version TEXT
);

CREATE TABLE players (
    id        SERIAL PRIMARY KEY,
    game_id   INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    name      TEXT NOT NULL,
    race      TEXT,
    result    TEXT,
    mmr       INTEGER
);

CREATE TABLE events (
    id         BIGSERIAL PRIMARY KEY,
    game_id    INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    player_id  INTEGER REFERENCES players(id) ON DELETE CASCADE,
    time_s     REAL NOT NULL,
    event_type TEXT NOT NULL,
    unit_name  TEXT,
    x          REAL,
    y          REAL
);

CREATE INDEX idx_events_game_player_time ON events (game_id, player_id, time_s);
CREATE INDEX idx_players_name ON players (name);
