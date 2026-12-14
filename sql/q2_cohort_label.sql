-- Q2. One row per product x issue month: MOB1/MOB2 ever-30+ as features, MOB6 ever-90+ as label,
-- with label status; zero denominators return NULL instead of failing.
SELECT product_id, cohort_month,
       MAX(n_loans)                                         AS n_loans,
       MAX(CASE WHEN mob = 1 THEN ever30_pct END) / 100.0   AS r30_mob1,
       MAX(CASE WHEN mob = 2 THEN ever30_pct END) / 100.0   AS r30_mob2,
       MAX(CASE WHEN mob = 6 THEN ever90_pct END) / 100.0   AS r90_mob6,
       date(cohort_month, '+3 months', '-1 day')            AS prediction_date,
       date(cohort_month, '+7 months', '-1 day')            AS label_available_date,
       CASE WHEN MAX(CASE WHEN mob = 6 THEN 1 END) = 1 THEN 'observed'
            WHEN MAX(CASE WHEN mob = 2 THEN 1 END) = 1 THEN 'pending'
            ELSE 'not_due' END                              AS label_status
FROM vintage_backfill
GROUP BY product_id, cohort_month
ORDER BY product_id, cohort_month;
