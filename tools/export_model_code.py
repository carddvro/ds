"""Published copy of the NPL model pipeline: ../ (in-house, not in git) -> model_pipeline/ (committed).

  py tools/export_model_code.py

The model pipeline runs inside the bank against the in-house warehouse and keeps its real catalog, schema, table,
product and profile names. This script copies its code and its written conclusions into model_pipeline/ and replaces
every in-house identifier by a neutral, valid one (for example the source table becomes warehouse.loans.daily_snapshot,
project tables get the prefix pd_, products become Microloan / Consumer / Mortgage / Carloan). Nothing else is changed:
the logic, SQL, parameters and comments are the ones that produced the results in evidence/.

The replacement list is local (local/code_aliases.txt, pattern<TAB>replacement, longest first); for each pattern the
exact, lower-case, upper-case and capitalised spellings are replaced. The script refuses to write if any name from
local/forbidden.txt is left, and every copied .py file must still compile.
Then run tools/check_clean.py, as before every commit.
"""
from __future__ import annotations

import csv
import hashlib
import io
import py_compile
import re
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_public_log as mpl  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PIPE = ROOT.parent
OUT = ROOT / "model_pipeline"
CODE = ["config.py", "common.py", "monthly_lib.py", "run_daily.py", "run_monthly.py", "bak_retention.py",
        "t1_chunks.py", "t1fast_chunks.py", "sql/*.py", "steps/*.py", "model/*.py"]
DOCS = {"CONCLUSIONS.md": "docs/CONCLUSIONS_data.md", "CONCLUSIONS_model.md": "docs/CONCLUSIONS_model.md",
        "versions/v1/MANIFEST.md": "docs/MANIFEST_v1.md"}


def code_rules() -> list[tuple[re.Pattern, str]]:
    out = []
    for line in mpl.read_list("code_aliases.txt"):
        pat, _, rep = line.partition("\t")
        if not rep:
            raise SystemExit(f"local/code_aliases.txt: no replacement for a pattern ({len(out) + 1})")
        for p, r in {(pat, rep), (pat.lower(), rep.lower()), (pat.upper(), rep.upper()),
                     (pat.capitalize(), rep.capitalize())}:
            out.append((re.compile(re.escape(p)), r.replace("\\", "\\\\")))
    out.sort(key=lambda x: -len(x[0].pattern))
    return out


def neutral(text: str, rules) -> str:
    for rx, rep in rules:
        text = rx.sub(rep, text)
    return text


def main() -> int:
    words = [w.strip() for w in mpl.read_list("forbidden.txt")]
    if not words:
        print("local/forbidden.txt is empty or missing: refusing to export without the list")
        return 1
    rules = code_rules()
    files: list[tuple[str, str, str]] = []            # (published path, text, source)
    for pattern in CODE:
        for src in sorted(PIPE.glob(pattern)):
            rel = src.relative_to(PIPE).as_posix()
            files.append((neutral(rel, rules), neutral(src.read_text(encoding="utf-8"), rules), rel))
    for src, dst in DOCS.items():
        files.append((dst, neutral((PIPE / src).read_text(encoding="utf-8"), rules), src))

    bad = []
    for path, text, _ in files:
        left = mpl.leftovers(path + "\n" + text, words)
        if left:
            bad.append(f"{path}: {', '.join(str(words.index(w) + 1) for w in left)}")
    if bad:
        print("refused: hidden names left (numbers in local/forbidden.txt):\n  " + "\n  ".join(bad))
        return 1
    with tempfile.TemporaryDirectory() as tmp:          # every published .py must still be valid Python
        for path, text, _ in files:
            if path.endswith(".py"):
                f = Path(tmp) / path.replace("/", "_")
                f.write_text(text, encoding="utf-8")
                py_compile.compile(str(f), cfile=str(f) + "c", doraise=True)

    if OUT.exists():                                    # README.md is written by hand and kept
        for p in OUT.iterdir():
            if p.name != "README.md":
                shutil.rmtree(p) if p.is_dir() else p.unlink()
    man = io.StringIO()
    w = csv.writer(man, lineterminator="\n")
    w.writerow(["file", "lines", "sha256"])
    for path, text, _ in files:
        p = OUT / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="")
        w.writerow([path, len(text.splitlines()), hashlib.sha256(text.encode("utf-8")).hexdigest()])
    (OUT / "MANIFEST.csv").write_text(man.getvalue(), encoding="utf-8", newline="")
    print(f"-> {OUT.name}/: {len(files)} files, hidden names left 0 (checked {len(words)}), all .py compile")
    return 0


if __name__ == "__main__":
    sys.exit(main())
