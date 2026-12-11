"""Параметры пайплайна NPL-модели (ever60@MOB3)."""

SOURCE_TABLE = "warehouse.loans.daily_snapshot"
PROJECT = "project.project"
TABLE_PREFIX = f"{PROJECT}.pd_"          # писать можно только сюда

T_CALENDAR = f"{PROJECT}.pd_snap_calendar"
T_EVENTS_PART = f"{PROJECT}.pd_loan_events_part"
T_EVENTS = f"{PROJECT}.pd_loan_events"
T_FEATURES = f"{PROJECT}.pd_loan_features"
T_TRAIN = f"{PROJECT}.pd_train"
T_COHORT_ANALYSIS = f"{PROJECT}.cohort_analysis"   # только чтение (S12)

COHORT_START = "2025-01-01"                 # решение пользователя 2026-11-29: когорты 2024 не идут в обучение (S02b)
CA_START = "2025-07-01"                     # с этой когорты есть cohort_analysis

PRODUCTS = {4: "Consumer", 24: "Mortgage", 34: "Carloan", 51: "Microloan"}

EXPECTED_PROFILE_TYPE = "trino"
# Правила пользователя 2026-11-29 (заменяют лимиты ранбука, раздел 7, и все прежние лимиты по времени):
# единственный общий лимит — крайний срок DEADLINE (Ташкент, локальное время ПК); месяц T2 — не дольше 45 мин.
DEADLINE = "2026-12-03 23:00:00"                 # 03.12: часть 7 (cw2), C0–C6 — крайний срок 23:00 (пользователь 02.12); C7–C8 без базы. До этого: 02.12 23:00 — первый запуск с загрузкой и витрины D2/D4;                # 02.12: первый запуск с загрузкой и витрины D2/D4 — крайний срок 23:00; доработка версии 1 (30.11) — 18:00 (часть 4 — 10:00, часть 3 — 20:00, часть 2 — 22:00, часть 1 — 17:00)
MONTH_MAX_MINUTES = 45
MAX_QUERY_MINUTES = None                     # None — запрос ограничен только крайним сроком
MAX_FULL_RUN_HOURS = None                    # больше не применяется

THRESHOLDS = {
    "snap_gap_days": 2,
    "key_dup_pct": 0.01,
    "stable_pct": 99.5,
    "holes_pct": 1.0,
    "features_found_pct": 98.0,
    "empty_feature_pct": 5.0,
    "ca_diff_pct": 1.0,
    "exit_31_60_pct": 5.0,
    "min_matured_cohorts": 12,
}

# Раздел 4a ранбука: промежуточные таблицы, которые удаляются после проверки склейки T1
# (список подтверждён пользователем 2026-11-28). Удалять что-либо вне списка запрещено.
DROP_4A = (
    f"{PROJECT}.pd_t1_summary_part",
    f"{PROJECT}.pd_t1_episodes_part",
    f"{PROJECT}.pd_loan_events_fast_check",
    f"{PROJECT}.pd_loan_events_part",
    f"{PROJECT}.pd_t2_stage",             # промежуточная T2 (S06d); удаление разрешено пользователем 2026-11-29
    f"{PROJECT}.pd_t2_ipo_stage",         # промежуточная дозагрузка ипотек (часть 4, R01); удаление — по ранбуку части 4, R03
    f"{PROJECT}.pd_ipo_missing",          # ключи ипотек без признаков (часть 4, R00); удаление — по ранбуку части 4, R03
    f"{PROJECT}.pd_t1_inc_a",             # рабочие куски A/B ежемесячной доклейки T1 (run_monthly.py); удаление —
    f"{PROJECT}.pd_t1_inc_b",             # после успешного запуска и проверки s20_t1_inc_check (пользователь 2026-12-02)
)
# какой проверкой подтверждается удаление каждой таблицы 4a
DROP_4A_CHECK = {f"{PROJECT}.pd_t2_stage": "s07c_check_t2_stage",
                 f"{PROJECT}.pd_t2_ipo_stage": "r03_ipo_checks", f"{PROJECT}.pd_ipo_missing": "r03_ipo_checks",
                 f"{PROJECT}.pd_t1_inc_a": "s20_t1_inc_check", f"{PROJECT}.pd_t1_inc_b": "s20_t1_inc_check"}

# --- Версия 1 модели и ежемесячный запуск (run_monthly.py, пользователь 2026-11-30) ---------------
# Пороги th — значения версии 1 (pd_forecast_model_v1), не пересчитываются. 0 — итог.
TH_V1 = {51: 0.03435127835127835, 4: 0.12551880471044452, 24: 0.06009303739738526,
         34: 0.1366708385481853, 0: 0.07286009490280117}
# Фиксированная конфигурация версии 1: логистика + a по 3 / B0 по 6 когортам; шок c_p90.
MODEL_V1 = {51: "a3", 4: "a3", 24: "a3", 34: "b0_6"}
C_QUANTILE_V1 = 0.90
T_LOAD_LOG = f"{PROJECT}.pd_load_log"              # журнал загрузок снимков (append-only)
T_SNAP_COUNTS = f"{PROJECT}.pd_snap_counts"
# рабочие таблицы ежемесячной загрузки (пересоздаются каждым запуском run_monthly.py)
T_T1_INC_A = f"{PROJECT}.pd_t1_inc_a"
T_T1_INC_B = f"{PROJECT}.pd_t1_inc_b"
T_T2_INC_STAGE = f"{PROJECT}.pd_t2_inc_stage"
DAY_MIN_SHARE = 0.80                                # день снимка грузится, если строк ≥ 80% медианы прошлого месяца
T2_WINDOW = {"19": 7, "11": 31}                     # окно признаков от ld_date: kur 19 — 7 дней, kur 11 — 31 день
