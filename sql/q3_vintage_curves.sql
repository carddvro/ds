-- Q3. Loan-weighted ever-30+ and ever-90+ curves by product and month on book.
SELECT v.product_id, p.name AS product, v.mob,
       SUM(v.n_loans * v.ever30_pct) / NULLIF(SUM(v.n_loans), 0) AS ever30_pct,
       SUM(v.n_loans * v.ever90_pct) / NULLIF(SUM(v.n_loans), 0) AS ever90_pct,
       COUNT(*) AS n_cohorts
FROM vintage_backfill v JOIN products p USING (product_id)
GROUP BY v.product_id, p.name, v.mob
ORDER BY v.product_id, v.mob;
