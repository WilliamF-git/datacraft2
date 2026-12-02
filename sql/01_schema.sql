-- Joueurs suivis
CREATE TABLE players (
    id           SERIAL PRIMARY KEY,
    slug         TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    main_race    TEXT,
    country      TEXT,
    notes        TEXT
);

CREATE TABLE player_aliases (
    id        SERIAL PRIMARY KEY,
    player_id INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    alias     TEXT NOT NULL,
    UNIQUE (player_id, alias)
);
CREATE INDEX idx_aliases_lower ON player_aliases (lower(alias));

CREATE TABLE player_accounts (
    id          SERIAL PRIMARY KEY,
    player_id   INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    toon_handle TEXT UNIQUE NOT NULL,
    region      TEXT,
    verified    BOOLEAN NOT NULL DEFAULT FALSE,
    notes       TEXT
);

-- Parties
CREATE TABLE games (
    id           SERIAL PRIMARY KEY,
    replay_hash  TEXT UNIQUE NOT NULL,
    map_name     TEXT,
    played_at    TIMESTAMP,
    duration_s   INTEGER,
    game_version TEXT,
    region       TEXT,
    source       TEXT,
    source_id    TEXT
);
CREATE UNIQUE INDEX idx_games_source ON games (source, source_id) WHERE source IS NOT NULL;

-- Participation d'un joueur à une partie (adversaires inclus)
CREATE TABLE game_players (
    id          SERIAL PRIMARY KEY,
    game_id     INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    player_id   INTEGER REFERENCES players(id),
    pid         INTEGER NOT NULL,
    name        TEXT NOT NULL,
    toon_handle TEXT,
    race        TEXT,
    result      TEXT,
    mmr         INTEGER,
    UNIQUE (game_id, pid)
);
CREATE INDEX idx_gp_player ON game_players (player_id);
CREATE INDEX idx_gp_toon   ON game_players (toon_handle);
CREATE INDEX idx_gp_name   ON game_players (lower(name));

-- Ordres
CREATE TABLE commands (
    id               BIGSERIAL PRIMARY KEY,
    game_id          INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    game_player_id   INTEGER NOT NULL REFERENCES game_players(id) ON DELETE CASCADE,
    frame            INTEGER NOT NULL,
    second           REAL NOT NULL,
    event_type       TEXT NOT NULL,
    is_update        BOOLEAN NOT NULL DEFAULT FALSE,
    ability_name     TEXT,
    x                REAL,
    y                REAL,
    target_unit_type TEXT,
    target_unit_id   BIGINT
);
CREATE INDEX idx_commands ON commands (game_id, game_player_id, frame);

-- Sélections et groupes de contrôle
CREATE TABLE selections (
    id             BIGSERIAL PRIMARY KEY,
    game_id        INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    game_player_id INTEGER NOT NULL REFERENCES game_players(id) ON DELETE CASCADE,
    frame          INTEGER NOT NULL,
    second         REAL NOT NULL,
    event_type     TEXT NOT NULL,
    control_group  INTEGER,
    unit_types     TEXT[],
    unit_count     INTEGER
);
CREATE INDEX idx_selections ON selections (game_id, game_player_id, frame);

-- Caméra (table volumineuse)
CREATE TABLE camera (
    game_id        INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    game_player_id INTEGER NOT NULL REFERENCES game_players(id) ON DELETE CASCADE,
    frame          INTEGER NOT NULL,
    x              REAL,
    y              REAL
);
CREATE INDEX idx_camera ON camera (game_id, game_player_id, frame);

-- Cycle de vie des unités
CREATE TABLE unit_events (
    id                    BIGSERIAL PRIMARY KEY,
    game_id               INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    frame                 INTEGER NOT NULL,
    second                REAL NOT NULL,
    event_type            TEXT NOT NULL,
    unit_id               BIGINT,
    unit_type             TEXT,
    owner_game_player_id  INTEGER REFERENCES game_players(id),
    killer_game_player_id INTEGER REFERENCES game_players(id),
    x                     REAL,
    y                     REAL
);
CREATE INDEX idx_unit_events_time ON unit_events (game_id, frame);
CREATE INDEX idx_unit_events_unit ON unit_events (game_id, unit_id);

-- État économique (~10 s) : pas d'unicité imposée (relevés doublés en fin de partie)
CREATE TABLE player_stats (
    id               BIGSERIAL PRIMARY KEY,
    game_id          INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    game_player_id   INTEGER NOT NULL REFERENCES game_players(id) ON DELETE CASCADE,
    frame            INTEGER NOT NULL,
    second           REAL NOT NULL,
    minerals_current INTEGER,
    vespene_current  INTEGER,
    minerals_rate    INTEGER,
    vespene_rate     INTEGER,
    workers          INTEGER,
    food_used        REAL,
    food_made        REAL,
    army_minerals    INTEGER,
    army_vespene     INTEGER,
    minerals_lost    INTEGER,
    minerals_killed  INTEGER
);
CREATE INDEX idx_player_stats ON player_stats (game_id, game_player_id, frame);

CREATE TABLE upgrades (
    game_id        INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    game_player_id INTEGER NOT NULL REFERENCES game_players(id) ON DELETE CASCADE,
    frame          INTEGER NOT NULL,
    second         REAL NOT NULL,
    upgrade_name   TEXT
);
CREATE INDEX idx_upgrades ON upgrades (game_id, game_player_id);

-- File d'attente de téléchargement/import
CREATE TABLE replay_queue (
    source     TEXT NOT NULL,
    source_id  TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'pending',   -- pending / done / failed
    error      TEXT,
    game_id    INTEGER REFERENCES games(id) ON DELETE SET NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT now(),
    PRIMARY KEY (source, source_id)
);
