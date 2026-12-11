"""M13 — куда ушла просрочка 31–60 у Consumer: когорта 2026-07 против 2026-04…06.

Кредиты: Consumer (product_id 4), ever30@MOB3 = 1, max_dpd 31–60 (T1). Для каждого — конец худшего эпизода по T1:
dat_delay0 = first30_date − 31, последний день эпизода ≈ dat_delay0 + max_dpd («до»), следующий снимок календаря («после»).
Из Oracle — только эти дни, по одному дню снимка, с агрегацией в Oracle (GROUP BY голых столбцов + count):
branch, ld_id, dat_delay, pros_ekv, kredit_ekv. Сравнение «до» и «после»:
  погасил           — общий долг (kredit + pros) упал хотя бы на 80% просрочки «до»;
  реструктуризация  — просрочки «после» нет, общий долг изменился меньше чем на 20% просрочки «до»;
  сброс даты        — «после» новый dat_delay, просрочка та же (±5%);
  другое            — прочее, включая: кредита нет в снимке «после», эпизод «до» не найден (оценка по T1 не сошлась).
Наружу — только доли групп по когортам. Строки кредитов держатся в памяти и на диск не пишутся.
Лимит — 60 мин на весь шаг. Дни читаются по приоритету: сначала все дни когорты 2026-07, затем недостающие для 2026-06,
2026-05, 2026-04. При исчерпании лимита чтение останавливается; классифицируются только кредиты, у которых прочитаны
оба дня, полнота по когортам записывается.
"""
import datetime as dt
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402

LIMIT_MIN = 60
COHORTS = ("2026-04", "2026-05", "2026-06", "2026-07")


def extra(p):
    p.add_argument("--probe", action="store_true", help="только посчитать нужные дни и замерить один день")


def main():
    import pandas as pd
    args = cm.parse_args(__doc__, extra)
    with cm.Step(__file__, args, {"probe": args.probe}) as st:
        t0 = time.time()
        loans = st.run_query(f"""
SELECT format_datetime(CAST(t.cohort_month AS timestamp), 'yyyy-MM') AS cohort, t.branch_id, t.ld_id,
       date_add('day', -31, e.first30_date) AS dd0,
       date_add('day', e.max_dpd - 31, e.first30_date) AS ep_end, e.max_dpd
FROM {cm.config.T_TRAIN} t JOIN {cm.config.T_EVENTS} e ON e.branch_id = t.branch_id AND e.ld_id = t.ld_id
WHERE t.product_id = 4 AND t.ever30_mob3 = 1 AND e.max_dpd BETWEEN 31 AND 60
  AND t.cohort_month BETWEEN DATE '2026-04-01' AND DATE '2026-07-01'""", "target loans")
        cal = st.run_query(f"SELECT v_date FROM {cm.config.T_CALENDAR} ORDER BY 1", "calendar")
        cal_d = sorted(pd.to_datetime(cal.v_date).dt.date)
        loans["ep_end"] = pd.to_datetime(loans.ep_end).dt.date
        loans["dd0"] = pd.to_datetime(loans.dd0).dt.date
        import bisect
        def before_after(d):
            i = bisect.bisect_right(cal_d, d) - 1          # последний снимок ≤ конца эпизода
            b = cal_d[i] if i >= 0 else None
            a = cal_d[i + 1] if i + 1 < len(cal_d) else None
            return b, a
        ba = loans["ep_end"].map(before_after)
        loans["d_before"] = ba.map(lambda x: x[0])
        loans["d_after"] = ba.map(lambda x: x[1])
        days = sorted(set(loans.d_before.dropna()) | set(loans.d_after.dropna()))
        print(f"кредитов {len(loans)}, дней снимков {len(days)}: {days[0]} … {days[-1]}", flush=True)
        st.save_result(loans.groupby("cohort").size().rename("loans").reset_index(), "loans", show=10)

        def fetch(day, ids):
            d1 = day + dt.timedelta(days=1)
            lst = ", ".join(str(int(x)) for x in sorted(set(ids)))
            left = LIMIT_MIN - (time.time() - t0) / 60
            if left <= 0:
                raise cm.StepError(f"лимит {LIMIT_MIN} мин исчерпан")
            q = f"""
SELECT CAST(TRIM(branch) AS integer) AS branch_id, CAST(ld_id AS integer) AS ld_id, dat_delay, pros_ekv, kredit_ekv,
       count(*) AS n
FROM {cm.config.SOURCE_TABLE}
WHERE v_date >= TIMESTAMP '{day} 00:00:00' AND v_date < TIMESTAMP '{d1} 00:00:00'
  AND ld_date >= TIMESTAMP '2026-04-01 00:00:00' AND ld_date < TIMESTAMP '2026-08-01 00:00:00'
  AND tip_cl_kod = '08' AND kur IN (19) AND ld_id IN ({lst})
GROUP BY branch, ld_id, dat_delay, pros_ekv, kredit_ekv"""
            r = st.run_query(q, f"day {day}", max_minutes=left)
            r["day"] = day
            return r

        if args.probe:
            day = days[len(days) // 2]
            ids = loans.loc[(loans.d_before == day) | (loans.d_after == day), "ld_id"]
            r = fetch(day, ids)
            st.note = f"probe: loans={len(loans)} days={len(days)} one_day={st.last_seconds}s rows={len(r)}"
            print(st.note)
            return

        order, seen = [], set()
        for c in ("2026-07", "2026-06", "2026-05", "2026-04"):
            sub = loans[loans.cohort == c]
            for d in sorted(set(sub.d_before.dropna()) | set(sub.d_after.dropna())):
                if d not in seen:
                    seen.add(d)
                    order.append(d)
        parts, done_days, stopped = [], set(), False
        for i, day in enumerate(order, 1):
            if (time.time() - t0) / 60 > LIMIT_MIN - 1.5:          # запас на последний запрос (~40 с)
                stopped = True
                break
            ids = loans.loc[(loans.d_before == day) | (loans.d_after == day), "ld_id"]
            try:
                parts.append(fetch(day, ids))
            except cm.StepError:
                stopped = True
                break
            done_days.add(day)
            if i % 10 == 0 or i == len(order):
                print(f"  [{i}/{len(order)}] {day}: {(time.time() - t0) / 60:.1f} мин", flush=True)
        loans["complete"] = loans.d_before.isin(done_days) & loans.d_after.isin(done_days)
        completeness = loans.groupby("cohort")["complete"].agg(["sum", "size"])
        print(completeness, flush=True)
        loans = loans[loans.complete]
        days = sorted(done_days)
        snap = pd.concat(parts, ignore_index=True)
        for c in ("pros_ekv", "kredit_ekv"):
            snap[c] = pd.to_numeric(snap[c], errors="coerce").fillna(0.0)
        snap["dat_delay"] = pd.to_datetime(snap["dat_delay"], errors="coerce").dt.date
        snap = snap.groupby(["branch_id", "ld_id", "day"], as_index=False).agg(
            dat_delay=("dat_delay", "max"), pros=("pros_ekv", "sum"), kredit=("kredit_ekv", "sum"))
        key = lambda df_, d: df_.merge(snap.rename(columns={"day": d}), on=["branch_id", "ld_id", d], how="left")  # noqa: E731
        m = key(loans, "d_before").rename(columns={"dat_delay": "dd_b", "pros": "pros_b", "kredit": "kred_b"})
        m = key(m, "d_after").rename(columns={"dat_delay": "dd_a", "pros": "pros_a", "kredit": "kred_a"})

        def classify(r):
            if pd.isna(r.pros_b) or not (r.pros_b > 0) or r.dd_b != r.dd0:
                return "другое: эпизод «до» не найден"
            if pd.isna(r.kred_a) and pd.isna(r.pros_a):
                return "другое: нет в снимке «после»"
            tot_b, tot_a = r.kred_b + r.pros_b, r.kred_a + r.pros_a
            if r.pros_a > 0 and r.dd_a is not None and r.dd_a != r.dd_b and abs(r.pros_a - r.pros_b) <= 0.05 * r.pros_b:
                return "сброс даты"
            if tot_b - tot_a >= 0.8 * r.pros_b:
                return "погасил"
            if r.pros_a == 0 and abs(tot_a - tot_b) < 0.2 * r.pros_b:
                return "реструктуризация"
            return "другое: прочее"
        m["group"] = m.apply(classify, axis=1)
        res = (m.groupby(["cohort", "group"]).size().rename("loans").reset_index())
        res["share_pct"] = 100 * res.loans / res.groupby("cohort").loans.transform("sum")
        piv = res.pivot_table(index="group", columns="cohort", values="share_pct", fill_value=0).round(1)
        cnt = m.groupby("cohort").size()
        st.save_result(res.round(2), "groups", show=40)
        st.rows = len(res)
        mins = (time.time() - t0) / 60
        st.note = f"loans={len(m)}; days={len(days)}/{len(order)}; stopped={stopped}; {mins:.1f} min"
        compl_txt = "; ".join(f"{c}: {int(r['sum'])} из {int(r['size'])}" for c, r in completeness.iterrows())
        tab = piv.reset_index().rename(columns={"group": "группа"})
        tab.columns = [str(c) for c in tab.columns]
        for c in COHORTS:
            if c in tab:
                tab[c] = tab[c].map(lambda v: cm.fmt(v, 1) + "%")
        tab.loc[len(tab)] = ["кредитов"] + [str(int(cnt.get(c, 0))) for c in COHORTS if c in tab.columns]
        cm.append_model_conclusion(
            f"## M13 — куда ушла просрочка 31–60 у Consumer (Oracle)\n- Запуск: {st.run_id}, {st.started}, {mins:.1f} мин "
            f"(лимит {LIMIT_MIN} мин). Результат: `results/m13_consumer_cure_groups_*.csv` (только доли).\n"
            + (f"- **Остановлено по лимиту {LIMIT_MIN} мин:** прочитано {len(days)} из {len(order)} нужных дней.\n" if stopped else "")
            + f"- Полнота (кредиты, у которых прочитаны оба дня): {compl_txt}.\n"
            f"- Кредиты: Consumer, ever30@MOB3, max_dpd 31–60 по T1 — классифицировано {len(m)} шт. Из Oracle прочитано {len(days)} дней снимков "
            f"({days[0]}…{days[-1]}), по одному дню, с агрегацией в Oracle; только дни «до» и «после» конца эпизода. "
            "Конец эпизода оценён по T1: dat_delay = first30_date − 31, конец = dat_delay + max_dpd. Если в снимке «до» "
            "этого dat_delay нет, кредит отнесён к «другое: эпизод не найден».\n"
            "- Правила: «погасил» — общий долг (kredit_ekv + pros_ekv) упал хотя бы на 80% просрочки «до»; "
            "«реструктуризация» — просрочки «после» нет, общий долг изменился меньше чем на 20% просрочки; "
            "«сброс даты» — «после» новый dat_delay, просрочка та же (±5%); остальное — «другое».\n\n"
            + cm.md_table(tab))


if __name__ == "__main__":
    main()
