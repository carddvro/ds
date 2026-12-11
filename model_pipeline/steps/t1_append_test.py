"""Тест доклейки T1 (пользователь 2026-11-30, п. 4): один филиал, только в памяти, без записи в базу.

Филиал — с наименьшим числом кредитов среди тех, у кого есть кредиты, видимые и в сентябре, и в октябре 2026
(иначе доклейке нечего склеивать). Сырой код филиала char(5) проверяется запросом count за один день.
  (а) T1 по снимкам 2026-09-01…2026-10-31 одним проходом: запросы A и B быстрого T1 за весь период → t1_events_select;
  (б) T1 по 2026-09 (A и B за сентябрь) и доклейка 2026-10 (A и B за октябрь) логикой run_monthly.py:
      sql.queries_fast.t1_append_select — та же функция, что в monthly_lib.append_t1.
Обе выборки — одним SELECT из Oracle через Trino в память; сравнение (а) и (б) по всем полям T1, ожидается полное совпадение.
В results/ и CONCLUSIONS_model.md — только агрегаты (число кредитов, расхождения по полям).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "model"))
import config  # noqa: E402
import common_model as cm  # noqa: E402
from common import Step, StepError, parse_args  # noqa: E402
from sql.queries import T1_COLUMNS  # noqa: E402
from sql.queries_fast import t1_append_select, t1_events_select, t1fast_a, t1fast_b  # noqa: E402

COLS = [c.strip() for c in T1_COLUMNS.replace("\n", " ").split(",")]


def rel_events(lo, hi, br):
    return f"({t1_events_select('(' + t1fast_a(lo, hi, br) + ')', '(' + t1fast_b(lo, hi, br) + ')')})"


def main():
    import pandas as pd
    args = parse_args(__doc__)
    with Step(__file__, args, {"period": "2026-09-01…2026-10-31"}) as st:
        cand = st.run_query(f"""
SELECT branch_id, count(*) AS loans,
       count_if(first_v < DATE '2026-10-01' AND last_v >= DATE '2026-10-01') AS both_months
FROM {config.T_EVENTS}
WHERE first_v <= DATE '2026-10-31' AND last_v >= DATE '2026-09-01'
GROUP BY branch_id HAVING count_if(first_v < DATE '2026-10-01' AND last_v >= DATE '2026-10-01') > 0
ORDER BY loans, branch_id LIMIT 5""", "branch candidates")
        br, raw = None, None
        pday = pd.Timestamp(st.run_query(f"SELECT min(v_date) FROM {config.T_CALENDAR} WHERE v_date >= DATE '2026-10-01'",
                                         "probe day").iloc[0, 0]).date()
        pday1 = pday + pd.Timedelta(days=1)
        for r in cand.itertuples():
            for fmt in (f"{int(r.branch_id):05d}", f"{int(r.branch_id):<5d}", f"{int(r.branch_id):>5d}"):
                n = int(st.run_query(f"SELECT count(*) FROM {config.SOURCE_TABLE} WHERE v_date >= TIMESTAMP '{pday} 00:00:00' "
                                     f"AND v_date < TIMESTAMP '{pday1} 00:00:00' AND branch = '{fmt}'", "branch probe").iloc[0, 0])
                if n > 0:
                    br, raw = r, fmt
                    break
            if br is not None:
                break
        if br is None:
            raise StepError("не найден сырой код филиала (char(5)) для кандидатов")
        print(f"филиал {int(br.branch_id)}: кредитов в сентябре–октябре {int(br.loans)}, из них в обоих месяцах "
              f"{int(br.both_months)}", flush=True)
        sel = ", ".join(COLS)
        a = st.run_query(f"SELECT {sel} FROM {rel_events('2026-09-01', '2026-11-01', raw)} x ORDER BY branch_id, ld_id",
                         "(а) один проход")
        sec_a = st.last_seconds
        b = st.run_query(f"SELECT {sel} FROM ({t1_append_select(rel_events('2026-09-01', '2026-10-01', raw), rel_events('2026-10-01', '2026-11-01', raw))}) x "
                         "ORDER BY branch_id, ld_id", "(б) сентябрь + доклейка октября")
        sec_b = st.last_seconds
        old = st.run_query(f"SELECT count(*) AS n FROM {rel_events('2026-09-01', '2026-10-01', raw)} x", "сентябрь").iloc[0, 0]
        m = a.merge(b, on=["branch_id", "ld_id"], how="outer", suffixes=("_a", "_b"), indicator=True)
        only = m["_merge"].value_counts().to_dict()
        diff = []
        for c in COLS[2:]:
            x, y = m[c + "_a"], m[c + "_b"]
            same = (x.astype(str) == y.astype(str)) | (x.isna() & y.isna())
            diff.append({"field": c, "mismatches": int((~same).sum())})
        diff = pd.DataFrame(diff)
        st.save_result(diff, "fields", show=30)
        n_bad = int(diff.mismatches.sum())
        match = n_bad == 0 and only.get("left_only", 0) == 0 and only.get("right_only", 0) == 0 and len(a) == len(b)
        st.rows = len(a)
        st.note = (f"match={match}; branch={int(br.branch_id)}; loans_a={len(a)}; loans_b={len(b)}; sept={int(old)}; "
                   f"field_mismatches={n_bad}; a_s={sec_a}; b_s={sec_b}")
        bad_f = diff[diff.mismatches > 0]
        cm.append_model_conclusion(
            f"## Тест доклейки T1 (п. 4) — один филиал, Oracle, в памяти\n- Запуск: {st.run_id}, {st.started}. "
            "Скрипт `steps/t1_append_test.py`; в базу ничего не писалось.\n"
            f"- Филиал {int(br.branch_id)} — наименьший по числу кредитов среди филиалов, у которых есть кредиты и в сентябре, "
            f"и в октябре 2026: {int(br.loans)} кредитов в сентябре–октябре, {int(br.both_months)} — в обоих месяцах.\n"
            f"- (а) T1 по снимкам 2026-09-01…2026-10-31 одним проходом: {len(a)} кредитов ({sec_a:.0f} с).\n"
            f"- (б) T1 по 2026-09 ({int(old)} кредитов) и доклейка 2026-10 функцией `t1_append_select` "
            f"(та же, что в `run_monthly.py`): {len(b)} кредитов ({sec_b:.0f} с).\n"
            f"- Сравнение по всем {len(COLS)} полям T1 (ключ branch_id + ld_id): "
            + ("**полное совпадение**, расхождений 0." if match else
               f"**НЕ совпало**: только в (а) {only.get('left_only', 0)}, только в (б) {only.get('right_only', 0)}; "
               "поля с расхождениями: " + ", ".join(f"{r.field} — {r.mismatches}" for r in bad_f.itertuples()) + "."))
        if not match:
            raise StepError("доклейка T1 не совпала с одним проходом — см. results/t1_append_test_fields_*.csv")


if __name__ == "__main__":
    main()
