-- Q5. Retrospective errors by model and issue month (input to the Diebold-Mariano test
-- and the month-block bootstrap).
SELECT model, substr(cohort_month, 1, 7) AS issue_month,
       AVG(ABS(predicted - actual)) * 100 AS mae_pp,
       AVG(predicted - actual) * 100      AS bias_pp,
       COUNT(*)                           AS n_product_cohorts
FROM prediction_retro
GROUP BY model, issue_month
ORDER BY issue_month, model;
