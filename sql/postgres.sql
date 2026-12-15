-- Независимый расчёт на фиксированном наборе из data/demo.json.
-- Для PostgreSQL: psql -X -v ON_ERROR_STOP=1 -f sql/postgres.sql
BEGIN;
CREATE TEMP TABLE cards (
    id TEXT PRIMARY KEY, priority TEXT NOT NULL, arrival TEXT NOT NULL,
    size_mb INTEGER NOT NULL, license_ok BOOLEAN NOT NULL, integrity_ok BOOLEAN NOT NULL
);
-- Время UTC, все заявки поступили в один день до начала планирования.
INSERT INTO cards VALUES
    ('R01', 'normal',  '09:00:00', 300, TRUE,  TRUE),
    ('R02', 'urgent',  '09:01:00', 600, TRUE,  TRUE),
    ('R03', 'urgent',  '09:02:00', 750, FALSE, TRUE),
    ('R04', 'normal',  '09:03:00', 450, TRUE,  FALSE),
    ('R05', 'urgent',  '09:04:00', 150, TRUE,  TRUE),
    ('R06', 'planned', '09:05:00', 900, TRUE,  TRUE);

CREATE TEMP VIEW eligible AS
SELECT id, arrival,
       CASE priority WHEN 'urgent' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END AS priority_rank,
       10 + CAST(ceil(8.0 * size_mb / (80 * 0.75)) AS INTEGER) AS duration_s
FROM cards
WHERE license_ok AND integrity_ok;

SELECT id, duration_s, sum(duration_s) OVER
       (ORDER BY priority_rank, arrival, id) AS finish_s
FROM eligible ORDER BY priority_rank, arrival, id;
ROLLBACK;
