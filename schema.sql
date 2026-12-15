PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS snapshot (
    key        TEXT PRIMARY KEY NOT NULL,
    policy     TEXT NOT NULL,
    link_json  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS request (
    snapshot_key  TEXT NOT NULL REFERENCES snapshot(key) ON DELETE CASCADE,
    id            TEXT NOT NULL,
    input_json    TEXT NOT NULL,
    PRIMARY KEY (snapshot_key, id)
);

CREATE TABLE IF NOT EXISTS slot (
    snapshot_key  TEXT NOT NULL,
    id            TEXT NOT NULL,
    position      INTEGER NOT NULL CHECK (position >= 1),
    start_s       INTEGER NOT NULL CHECK (start_s >= 0),
    finish_s      INTEGER NOT NULL CHECK (finish_s > start_s),
    PRIMARY KEY (snapshot_key, id),
    UNIQUE (snapshot_key, position),
    FOREIGN KEY (snapshot_key, id) REFERENCES request(snapshot_key, id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS hold (
    snapshot_key  TEXT NOT NULL,
    id            TEXT NOT NULL,
    reason        TEXT NOT NULL CHECK (reason IN ('license_unconfirmed', 'integrity_unconfirmed')),
    PRIMARY KEY (snapshot_key, id, reason),
    FOREIGN KEY (snapshot_key, id) REFERENCES request(snapshot_key, id) ON DELETE CASCADE
);
