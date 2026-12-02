"""Apply db/schema.sql to the project database (empty or existing; idempotent).

  py -m db.apply_schema [--db PATH]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import settings  # noqa: E402
from db import apply_schema, connect  # noqa: E402


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=str(settings.project_db()))
    a = p.parse_args()
    con = connect(a.db)
    apply_schema(con)
    objs = con.execute("SELECT type, count(*) FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' GROUP BY type").fetchall()
    con.close()
    print("schema applied: " + ", ".join(f"{t} {n}" for t, n in objs))


if __name__ == "__main__":
    main()
