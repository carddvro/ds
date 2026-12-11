"""S20A — удаление рабочей таблицы pd_t1_inc_a (куски A ежемесячной доклейки T1). Правило 4a.

Выполняется только после успешного run_monthly.py с загрузкой и проверки s20_t1_inc_check (match=True),
только для таблицы из config.DROP_4A. Следующий run_monthly.py создаёт таблицу заново.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import drop_4a  # noqa: E402

TABLE = f"{config.PROJECT}.pd_t1_inc_a"

if __name__ == "__main__":
    drop_4a(__file__, TABLE, __doc__, "удаление pd_t1_inc_a (рабочие куски A доклейки T1)")
