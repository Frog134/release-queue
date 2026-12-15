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
-- В примере скорость целая (60 Мбит/с). Для целых a и b > 0
-- округление a / b вверх равно целочисленному (a + b - 1) / b.
WITH channel AS (SELECT 80 * 75 / 100 AS rate, 10 AS setup_s)
SELECT id, arrival,
       CASE priority WHEN 'urgent' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END AS priority_rank,
       setup_s + (8 * size_mb + rate - 1) / rate AS duration_s
FROM cards CROSS JOIN channel
WHERE license_ok AND integrity_ok;

SELECT id, duration_s, sum(duration_s) OVER
       (ORDER BY priority_rank, arrival, id) AS finish_s
FROM eligible ORDER BY priority_rank, arrival, id;
ROLLBACK;
