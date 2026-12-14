"""Cleanliness check before a commit: nothing from the work environment may enter the repository.

  py tools/check_clean.py

Checks exactly the files git would commit (git ls-files --cached --others --exclude-standard):
  - no file from data/, results/ (except results/mob6/), local/ and no database other than the synthetic sample;
  - no Windows user paths, no bearer tokens, no value of CW2_API_TOKEN;
  - no forbidden name from local/forbidden.txt (one per line: in-house catalog, schema and table names, connection
    profiles, host names). That list is itself local and never committed.
The result is written to results/clean_check_<time>.txt. Exit code 0 = clean.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GENERIC = [
    (re.compile(r"[A-Za-z]:\\+Users\\+", re.I), "Windows user path"),
    (re.compile(r"/[a-z]/Users/", re.I), "user path"),
    (re.compile(r"Bearer\s+[A-Za-z0-9_\-]{20,}"), "bearer token"),
    (re.compile(r"(password|passwd|secret)\s*=\s*['\"][^'\"]+['\"]", re.I), "hard-coded secret"),
]
BLOCKED_DIRS = ("data/", "results/", "local/")
ALLOWED_DIRS = ("results/mob6/",)                  # MOB6 aggregates by cohort, committed by decision 2026-12-14
ALLOWED_DB = {"sample/cw2_synthetic.db"}


def tracked_files() -> list[str]:
    r = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                       capture_output=True, text=True, check=True)
    return [x for x in r.stdout.splitlines() if x]


def forbidden_words() -> list[str]:
    f = ROOT / "local" / "forbidden.txt"
    if not f.exists():
        return []
    return [w.strip() for w in f.read_text(encoding="utf-8").splitlines() if w.strip() and not w.startswith("#")]


def api_token() -> str:
    """CW2_API_TOKEN of this process, or (Windows) the user variable set with setx. Only compared, never printed."""
    token = os.environ.get("CW2_API_TOKEN", "")
    if not token and sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                token = str(winreg.QueryValueEx(k, "CW2_API_TOKEN")[0])
        except OSError:
            token = ""
    return token


def main() -> int:
    files = tracked_files()
    words = forbidden_words()
    token = api_token()
    tok_file = ROOT / "local" / "api_token.txt"
    secrets_ = [s for s in {token, tok_file.read_text(encoding="ascii").strip() if tok_file.exists() else ""} if s]
    problems = []
    for f in files:
        if f.startswith(BLOCKED_DIRS) and not f.startswith(ALLOWED_DIRS):
            problems.append(f"{f}: file from a private folder")
        if f.endswith((".db", ".sqlite")) and f not in ALLOWED_DB:
            problems.append(f"{f}: database file")
        if f.endswith(".db"):
            continue                                        # the synthetic database is generated, checked via its CSV
        text = (ROOT / f).read_text(encoding="utf-8", errors="replace")
        for rx, what in GENERIC:
            for m in rx.finditer(text):
                problems.append(f"{f}:{text[:m.start()].count(chr(10)) + 1}: {what}")
        for w in words:
            for m in re.finditer(re.escape(w), text, re.I):
                problems.append(f"{f}:{text[:m.start()].count(chr(10)) + 1}: forbidden name #{words.index(w) + 1}")
        for s in secrets_:
            if s in text:
                problems.append(f"{f}: contains the API token")
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    report = [f"clean check {stamp}: files {len(files)}, forbidden names checked {len(words)}, "
              f"token checked {'yes' if secrets_ else 'no'}",
              "RESULT: " + ("CLEAN" if not problems else f"{len(problems)} problem(s)")] + problems
    (ROOT / "results").mkdir(exist_ok=True)
    out = ROOT / "results" / f"clean_check_{dt.datetime.now():%Y%m%d_%H%M%S}.txt"
    out.write_text("\n".join(report + ["", "files:"] + files) + "\n", encoding="utf-8")
    print("\n".join(report))
    print(f"-> {out.relative_to(ROOT).as_posix()}")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
