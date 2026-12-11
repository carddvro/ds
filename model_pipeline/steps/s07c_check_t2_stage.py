"""S07c — проверка сборки pd_loan_features из pd_t2_stage перед удалением stage (раздел 4a).

Совпадать должны: число кредитов в pd_loan_features и число разных ключей (branch_id, ld_id) в stage
с v_date ≤ ld_date + 7 и ld_date ≥ COHORT_START; в features нет дублей ключа; все месяцы снимков
с COHORT_START по последний месяц календаря есть в stage.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import Step, StepError, append_conclusion, parse_args  # noqa: E402
from sql.queries import T2_STAGE  # noqa: E402


def main():
    args = parse_args(__doc__)
    with Step(__file__, args, {}) as st:
        df = st.run_query(f"""
SELECT
  (SELECT count(*) FROM {config.T_FEATURES}) AS features_loans,
  (SELECT count(*) FROM (SELECT DISTINCT branch_id, ld_id FROM {T2_STAGE}
                         WHERE v_date <= date_add('day', 7, ld_date) AND ld_date >= DATE '{config.COHORT_START}')) AS stage_loans,
  (SELECT count(*) - count(DISTINCT CAST(branch_id AS varchar) || '|' || CAST(ld_id AS varchar))
     FROM {config.T_FEATURES}) AS features_dup_keys,
  (SELECT count(DISTINCT date_trunc('month', c.v_date)) FROM {config.T_CALENDAR} c
     WHERE c.v_date >= DATE '{config.COHORT_START}'
       AND date_trunc('month', c.v_date) NOT IN (SELECT DISTINCT date_trunc('month', v_date) FROM {T2_STAGE})) AS months_missing_in_stage,
  (SELECT count(*) FROM {T2_STAGE}) AS stage_rows""", "check")
        r = {k: int(v) for k, v in df.iloc[0].items()}
        match = (r["features_loans"] == r["stage_loans"] and r["features_dup_keys"] == 0
                 and r["months_missing_in_stage"] == 0)
        st.save_result(df.T.reset_index().rename(columns={"index": "metric", 0: "value"}), "check")
        st.note = f"match={match}; " + "; ".join(f"{k}={v}" for k, v in r.items())
        fmt = lambda v: f"{v:,}".replace(",", " ")  # noqa: E731
        append_conclusion(
            "## S07c — проверка сборки pd_loan_features перед удалением pd_t2_stage\n"
            f"- Запуск: {st.run_id}, {st.started}\n"
            f"- Результат: кредитов в features {fmt(r['features_loans'])} против {fmt(r['stage_loans'])} разных ключей в stage "
            f"(снимок ≤ 7 дней, выдача ≥ {config.COHORT_START}); дублей ключа {r['features_dup_keys']}; "
            f"месяцев календаря без данных в stage {r['months_missing_in_stage']}; строк в stage {fmt(r['stage_rows'])}.\n"
            f"- Критерий: полное совпадение → {'ВЫПОЛНЕН' if match else 'НЕ ВЫПОЛНЕН'}\n"
            f"- Действие: {'удаление pd_t2_stage (S07d)' if match else 'удаление НЕ выполняется'}.")
        if not match:
            raise StepError("features не сходится со stage — pd_t2_stage не удаляется")


if __name__ == "__main__":
    main()
