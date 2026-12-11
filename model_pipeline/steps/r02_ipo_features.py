"""R02 (часть 4) — признаки дозагруженных ипотек и новая pd_train.

1) Из pd_t2_ipo_stage — только кредиты из pd_ipo_missing; первый снимок ≤ ld_date + 31 день; те же преобразования
   и маппинг, что в T2 (sql.queries.t2_from_stage: min_by по v_date, kur 11 → product_id 24).
2) Резервные копии pd_loan_features_v1 и pd_train_v1 (создаются только если их ещё нет — перезапуск не затирает).
3) pd_loan_features_v2 = v1 ∪ новые ипотеки; проверка дублей ключа и числа строк; pd_loan_features пересоздаётся из _v2.
4) pd_train пересобирается steps/s07_t3_train.py --branch-join.
5) Проверка: Microloan, Consumer, Carloan в новой pd_train совпадают с pd_train_v1 (строки, сумма ever60_mob3,
   созревшие) по продукту и когорте. Не совпадает — стоп.
Только project; наружу — агрегаты.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
from common import Step, StepError, last_run, parse_args, read_run_log  # noqa: E402
from sql.queries import t2_from_stage  # noqa: E402

S = config.PROJECT
T_STAGE, T_MISSING = f"{S}.pd_t2_ipo_stage", f"{S}.pd_ipo_missing"
F, F1, F2 = config.T_FEATURES, f"{config.T_FEATURES}_v1", f"{config.T_FEATURES}_v2"
TR, TR1 = config.T_TRAIN, f"{config.T_TRAIN}_v1"
WIN = 31
CONCL = ROOT / "CONCLUSIONS_model.md"


def thn(v):
    return f"{int(v):,}".replace(",", " ")


def md(df):
    out = ["| " + " | ".join(map(str, df.columns)) + " |", "|" + "---|" * len(df.columns)]
    out += ["| " + " | ".join(str(v) for v in r) + " |" for r in df.itertuples(index=False)]
    return "\n".join(out)


def exists(st, table):
    name = table.split(".")[-1]
    return int(st.run_query("SELECT count(*) FROM project.information_schema.tables "
                            f"WHERE table_schema = 'project' AND table_name = '{name}'", f"exists {name}").iloc[0, 0]) > 0


def new_features_sql():
    q = t2_from_stage(T_STAGE)
    head = q.split("),", 1)[0]
    assert head.startswith("WITH s7 AS (SELECT * FROM")
    s7 = (f"WITH s7 AS (SELECT s.* FROM {T_STAGE} s JOIN {T_MISSING} m ON m.branch_id = s.branch_id AND m.ld_id = s.ld_id "
          f"WHERE s.v_date <= date_add('day', {WIN}, s.ld_date) AND s.ld_date >= DATE '{config.COHORT_START}' "
          f"AND s.kur = '11'")
    return s7 + q[len(head):]


def main():
    args = parse_args(__doc__)
    with Step(__file__, args, {"window": WIN}) as st:
        r01 = last_run("r01_ipo_daily")
        if not r01 or r01["status"] != "ok":
            raise StepError("R01 не завершён (нет успешного запуска r01_ipo_daily)")
        # 1) резервные копии (только если их нет — перезапуск их не затирает)
        made = []
        for src, dst in [(F, F1), (TR, TR1)]:
            if not exists(st, dst):
                st.run_statement(f"CREATE TABLE {dst} WITH (format = 'PARQUET') AS SELECT * FROM {src}", f"backup {dst}")
                made.append(dst)
        n_f1 = int(st.run_query(f"SELECT count(*) FROM {F1}", "f1 rows").iloc[0, 0])
        n_tr1 = int(st.run_query(f"SELECT count(*) FROM {TR1}", "tr1 rows").iloc[0, 0])
        # 2) v2 = v1 ∪ новые ипотеки (без промежуточной таблицы); проверка
        st.run_statement(f"DROP TABLE IF EXISTS {F2}", "drop v2")
        st.run_statement(f"CREATE TABLE {F2} WITH (format = 'PARQUET') AS SELECT * FROM {F1} UNION ALL "
                         f"SELECT * FROM ({new_features_sql()}) x", "create v2")
        chk_new = st.run_query(f"""
WITH n AS (SELECT v.*, IF(m.ld_id IS NULL, 1, 0) AS nm FROM {F2} v
           LEFT JOIN {F1} o ON o.branch_id = v.branch_id AND o.ld_id = v.ld_id
           LEFT JOIN {T_MISSING} m ON m.branch_id = v.branch_id AND m.ld_id = v.ld_id
           WHERE o.ld_id IS NULL)
SELECT (SELECT count(*) FROM {F2}) AS rows_v2,
       (SELECT count(*) FROM {F2}) - (SELECT count(DISTINCT CAST(branch_id AS varchar) || '|' || CAST(ld_id AS varchar)) FROM {F2}) AS dup_v2,
       count(*) AS rows_new, count_if(product_id <> 24) AS not_24,
       COALESCE(sum(nm), 0) AS not_missing,
       min(date_diff('day', ld_date, feat_v_date)) AS lag_min, max(date_diff('day', ld_date, feat_v_date)) AS lag_max
FROM n""", "v2 check")
        st.save_result(chk_new, "v2_check", show=5)
        c = chk_new.iloc[0]
        if int(c.dup_v2) or int(c.not_24) or int(c.not_missing) or int(c.rows_v2) != n_f1 + int(c.rows_new):
            raise StepError(f"v2: дубли {c.dup_v2}, не 24: {c.not_24}, не из missing: {c.not_missing}, "
                            f"строк {c.rows_v2} ≠ {n_f1} + {c.rows_new}")
        v2 = chk_new.rename(columns={"rows_v2": "n"})
        st.run_statement(f"DROP TABLE IF EXISTS {F}", "drop features")
        st.run_statement(f"CREATE TABLE {F} WITH (format = 'PARQUET') AS SELECT * FROM {F2}", "features from v2")
        n_f = int(st.run_query(f"SELECT count(*) FROM {F}", "features rows").iloc[0, 0])
        if n_f != int(c.rows_v2):
            raise StepError(f"pd_loan_features после подмены {n_f} ≠ v2 {v2.iloc[0].n}")
        # 4) новая pd_train
        r = subprocess.run([sys.executable, str(ROOT / "steps" / "s07_t3_train.py"), "--profile", args.profile,
                            "--branch-join"], cwd=str(ROOT))
        if r.returncode != 0:
            raise StepError("s07_t3_train.py --branch-join упал")
        # 5) проверка Microloan, Consumer, Carloan
        cmp = st.run_query(f"""
WITH a AS (SELECT product_id, cohort_month, count(*) AS n, sum(ever60_mob3) AS bad, sum(matured_mob3) AS mat
           FROM {TR} GROUP BY 1, 2),
b AS (SELECT product_id, cohort_month, count(*) AS n, sum(ever60_mob3) AS bad, sum(matured_mob3) AS mat
      FROM {TR1} GROUP BY 1, 2)
SELECT COALESCE(a.product_id, b.product_id) AS product_id, COALESCE(a.cohort_month, b.cohort_month) AS cohort,
       b.n AS n_v1, a.n AS n_new, b.bad AS bad_v1, a.bad AS bad_new, b.mat AS mat_v1, a.mat AS mat_new
FROM a FULL JOIN b ON a.product_id = b.product_id AND a.cohort_month = b.cohort_month
ORDER BY 1, 2""", "compare")
        st.save_result(cmp, "compare", show=0)
        oth = cmp[cmp.product_id != 24]
        bad = oth[(oth.n_v1.fillna(-1) != oth.n_new.fillna(-1)) | (oth.bad_v1.fillna(-1) != oth.bad_new.fillna(-1))
                  | (oth.mat_v1.fillna(-1) != oth.mat_new.fillna(-1))]
        ipo = cmp[cmp.product_id == 24].copy()
        match = bad.empty
        st.rows = int(c.rows_new)
        st.note = (f"match={match}; new={int(c.rows_new)}; features {n_f1}->{n_f}; train_v1={n_tr1}; "
                   f"mortgage {int(ipo.n_v1.fillna(0).sum())}->{int(ipo.n_new.fillna(0).sum())}; backups={','.join(made) or 'были'}")
        ipo["cohort"] = ipo["cohort"].astype(str).str[:7]
        tab = ipo[["cohort", "n_v1", "n_new", "bad_v1", "bad_new"]].fillna(0).astype({"n_v1": int, "n_new": int,
                                                                                     "bad_v1": int, "bad_new": int})
        tab = tab.rename(columns={"cohort": "когорта", "n_v1": "ипотек было", "n_new": "стало",
                                  "bad_v1": "ever60@MOB3 было", "bad_new": "стало "})
        ch = [x for x in read_run_log() if x["script"] == "r01_ipo_daily:chunk"]
        okc = [x for x in ch if x["status"] == "ok"]
        longest = max(okc, key=lambda x: float(x["duration_s"]))
        r01_txt = (f"\n## R01 — загрузка по дням (Oracle, способ S06e)\n- Запуск: {r01['run_id']} (перед ним — пробный на 3 дня); "
                   f"дней прочитано {len(okc)}, упавших попыток {len(ch) - len(okc)}; строк в `{T_STAGE}` "
                   f"{thn(sum(int(x['rows'] or 0) for x in okc))}; время загрузки {sum(float(x['duration_s']) for x in okc) / 60:.0f} мин; "
                   f"самый долгий день — {json.loads(longest['params'])['day']}, {float(longest['duration_s']):.0f} с "
                   f"(лимит 10 мин). Итог R01: {r01['note']}.\n")
        text = r01_txt + (f"\n## R02 — признаки дозагруженных ипотек и новая pd_train\n- Запуск: {st.run_id}, {st.started}\n"
                f"- Новые признаки: {thn(c.rows_new)} ипотек из `pd_ipo_missing` (первый снимок ≤ выдача + {WIN} дн.; лаг "
                f"{int(c.lag_min)}–{int(c.lag_max)} дн.), все product_id = 24, все из `pd_ipo_missing`, дублей ключа в `_v2` 0.\n"
                f"- Резервные копии: `{F1}` ({thn(n_f1)} строк), `{TR1}` ({thn(n_tr1)} строк)"
                + (" — созданы сейчас" if made else " — уже были, не перезаписаны") + ".\n"
                f"- `{F2}` = старые ∪ новые: {thn(c.rows_v2)} строк, дублей ключа 0; `{F}` пересоздана из `_v2` "
                f"({thn(n_f)} строк). `pd_train` пересобрана `s07_t3_train.py --branch-join`.\n"
                f"- **Проверка Microloan, Consumer, Carloan** (строки, сумма ever60_mob3, созревшие — по продукту и когорте, "
                f"{len(oth)} пар): " + ("**совпадают полностью**." if match else f"**НЕ совпадают в {len(bad)} парах — стоп.**")
                + "\n\n**Ипотек в pd_train: было → стало**\n\n" + md(tab) + "\n"
                f"- Итого: {thn(ipo.n_v1.fillna(0).sum())} → {thn(ipo.n_new.fillna(0).sum())}.\n")
        with CONCL.open("a", encoding="utf-8") as f:
            f.write(text)
        if not match:
            st.save_result(bad, "mismatch", show=20)
            raise StepError(f"строки Microloan/Consumer/Carloan изменились в {len(bad)} парах (продукт, когорта) — стоп")


if __name__ == "__main__":
    main()
