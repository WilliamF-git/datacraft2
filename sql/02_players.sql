INSERT INTO players (slug, display_name) VALUES
    ('clem',    'Clem'),
    ('serral',  'Serral'),
    ('hero',    'herO'),
    ('classic', 'Classic'),
    ('raynor', 'Raynor');

INSERT INTO player_aliases (player_id, alias)
SELECT id, display_name FROM players;

INSERT INTO player_aliases (player_id, alias)
SELECT id, 'LiquidClem' FROM players WHERE slug = 'clem';
