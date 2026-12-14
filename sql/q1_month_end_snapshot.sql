-- Q1. Last collected snapshot of each calendar month, so repeated daily snapshots of the
-- same cohort are not counted twice (snapshot selection fixed: one snapshot per month).
SELECT s.*
FROM cohort_status s
JOIN (SELECT substr(snapshot_date, 1, 7) AS m, MAX(snapshot_date) AS last_date
      FROM cohort_status GROUP BY 1) l
  ON s.snapshot_date = l.last_date
ORDER BY s.product_id, s.cohort_month;
