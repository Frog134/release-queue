SELECT position, id, start_s, finish_s
FROM slot WHERE snapshot_key = :key ORDER BY position;
