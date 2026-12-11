"""S01 — структура источника: SHOW CREATE TABLE, DESCRIBE, тип каталога, наличие колонок."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import Step, parse_args  # noqa: E402

REQUIRED = ["v_date", "branch", "ld_id", "client_id", "ld_date", "dat_delay", "tip_cl_kod",
            "kur", "target", "shifr_id", "ld_amount_eqv", "dist_sum_eqv", "rate", "date_close",
            "birthday", "region_id", "distr"] + [f"guarr{i}" for i in range(1, 15)]


def main():
    args = parse_args(__doc__)
    src = config.SOURCE_TABLE
    catalog = src.split(".")[0]
    with Step(__file__, args, {"table": src}) as st:
        desc = st.run_query(f"DESCRIBE {src}", "describe")
        desc.columns = [c.lower() for c in desc.columns]
        st.save_result(desc[["column", "type"]], "describe", show=0)

        try:
            ddl = st.run_query(f"SHOW CREATE TABLE {src}", "show_create").iloc[0, 0]
        except Exception as e:  # у некоторых коннекторов может не работать
            ddl = f"SHOW CREATE TABLE недоступен: {type(e).__name__}"
        # DDL — только метаданные (имена и типы колонок, свойства таблицы)
        (Path(st.save_json({"ddl": ddl}, "ddl")))
        print("---- DDL (без колонок) ----")
        tail = ddl.split(")\n", 1)[-1] if ")\n" in ddl else ddl[-800:]
        print(tail[:1500])

        cats = st.run_query(
            "SELECT catalog_name, connector_name FROM system.metadata.catalogs "
            f"WHERE catalog_name IN ('{catalog}', 'project')", "catalogs")
        print(cats.to_string(index=False))

        cols = {c.lower(): t for c, t in zip(desc["column"], desc["type"])}
        missing = [c for c in REQUIRED if c not in cols]
        key_types = {c: cols.get(c) for c in ["v_date", "branch", "ld_id", "client_id", "ld_date",
                                               "dat_delay", "tip_cl_kod", "kur", "target", "shifr_id",
                                               "ld_amount_eqv", "rate", "date_close", "birthday"]}
        out = {
            "table": src,
            "n_columns": len(cols),
            "catalogs": cats.to_dict("records"),
            "missing_required": missing,
            "key_types": key_types,
            "partition_hint": [ln.strip() for ln in ddl.splitlines()
                               if any(k in ln.lower() for k in ("partition", "format", "bucket", "location"))],
        }
        print(out)
        st.save_json(out, "summary")
        st.note = f"cols={len(cols)} missing={len(missing)}"


if __name__ == "__main__":
    main()
