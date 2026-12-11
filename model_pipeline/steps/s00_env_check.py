"""S00 — окружение: версии пакетов и SELECT 1 через выбранный профиль Trino."""
import platform
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import Step, parse_args  # noqa: E402


def main():
    args = parse_args(__doc__)
    with Step(__file__, args, {"profile": args.profile}) as st:
        import pandas
        import trino
        try:
            import matplotlib
            mpl = matplotlib.__version__
        except Exception as e:
            mpl = f"нет ({type(e).__name__})"
        info = {
            "profile": args.profile,
            "python": platform.python_version(),
            "trino": getattr(trino, "__version__", "?"),
            "pandas": pandas.__version__,
            "matplotlib": mpl,
        }
        df = st.run_query("SELECT 1 AS ok", "select1")
        info["select1"] = int(df.iloc[0, 0]) == 1
        print(info)
        st.save_json(info)
        st.note = f"select1={info['select1']}"


if __name__ == "__main__":
    main()
