"""S05F — удаление pd_loan_events_fast_check (сверка S04c за 2025-03). Раздел 4a ранбука.

Выполняется только после успешной проверки склейки T1 (S05c) и только для таблицы из config.DROP_4A.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import drop_4a  # noqa: E402

TABLE = f"{config.PROJECT}.pd_loan_events_fast_check"

if __name__ == "__main__":
    drop_4a(__file__, TABLE, __doc__, "удаление pd_loan_events_fast_check (сверка S04c за 2025-03)")
