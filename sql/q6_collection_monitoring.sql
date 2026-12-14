-- Q6. Collection monitoring: runs by day and status, rows stored and snapshot collected.
SELECT substr(started_at, 1, 10) AS run_day, source, status,
       COUNT(*) AS runs, SUM(rows) AS rows_stored, MAX(snapshot_date) AS snapshot_date
FROM collection_run
GROUP BY run_day, source, status
ORDER BY run_day, source;
