-- Q4. Point-in-time training set: cohorts whose MOB6 label existed on the prediction date
-- (:prediction_date), with at least 100 loans.
WITH lab AS (
  SELECT product_id, cohort_month, MAX(n_loans) AS n_loans,
         MAX(CASE WHEN mob = 6 THEN ever90_pct END) / 100.0 AS r90_mob6,
         date(cohort_month, '+7 months', '-1 day') AS label_available_date
  FROM vintage_backfill GROUP BY product_id, cohort_month)
SELECT * FROM lab
WHERE r90_mob6 IS NOT NULL
  AND label_available_date <= :prediction_date
  AND n_loans >= 100
ORDER BY cohort_month, product_id;
