"""Public copy of the collection journal: COLLECTION_LOG.md (local) -> COLLECTION_LOG_public.md (committed).

  py tools/make_public_log.py

Every identifier that contains an in-house name is replaced by a neutral one (for example <source_table>,
<project_table:...>). Dates, statuses, run ids and numbers are not changed. The names to hide come from
local/forbidden.txt, the neutral replacements from local/public_aliases.txt (pattern<TAB>alias, first match wins;
{suffix} in an alias is the rest of the identifier after the pattern). Both lists are local and never committed;
a name without an alias becomes <internal_name>. The script refuses to write the copy if any hidden name is left.
Run it before every commit, then tools/check_clean.py.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "COLLECTION_LOG.md"
OUT = ROOT / "COLLECTION_LOG_public.md"
TOKEN_CHARS = r"[A-Za-z0-9_.\\:/$*-]"
HEADER = ("> Public copy of the local collection journal, made by `tools/make_public_log.py`: in-house names of "
          "catalogs, schemas, tables, products, profiles and paths are replaced by neutral ones; dates, statuses and "
          "numbers are unchanged.\n\n")


def read_list(name: str) -> list[str]:
    f = ROOT / "local" / name
    if not f.exists():
        return []
    return [x for x in f.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]


def rules() -> list[tuple[str, str]]:
    out = []
    for line in read_list("public_aliases.txt"):
        pattern, _, alias = line.partition("\t")
        out.append((pattern, alias or "<internal_name>"))
    known = {p.lower() for p, _ in out}
    out += [(w.strip(), "<internal_name>") for w in read_list("forbidden.txt") if w.strip().lower() not in known]
    return out


def replace_all(text: str, rules_: list[tuple[str, str]]) -> str:
    for pattern, alias in rules_:
        rx = re.compile(f"{TOKEN_CHARS}*{re.escape(pattern)}{TOKEN_CHARS}*", re.I)

        def sub(m: re.Match) -> str:
            tok = m.group(0)
            tail = re.search(r"[.:,]+$", tok)                 # sentence punctuation is not part of the name
            tail = tail.group(0) if tail else ""
            tok = tok[: len(tok) - len(tail)]
            suffix = re.split(re.escape(pattern), tok, flags=re.I)[-1].strip("_.")
            if "{suffix}" in alias:
                rep = alias.replace("{suffix}", suffix) if suffix else alias.replace(":{suffix}", "")
            else:
                rep = alias
            return rep + tail

        text = rx.sub(sub, text)
    return text


def leftovers(text: str, words: list[str]) -> list[str]:
    return [w for w in words if re.search(re.escape(w), text, re.I)]


def main() -> int:
    if not SRC.exists():
        print(f"{SRC.name} not found")
        return 1
    rules_ = rules()
    words = [w.strip() for w in read_list("forbidden.txt")]
    if not words:
        print("local/forbidden.txt is empty or missing: refusing to build a public copy without the list")
        return 1
    text = replace_all(SRC.read_text(encoding="utf-8"), rules_)
    left = leftovers(text, words)
    if left:
        print(f"refused: {len(left)} hidden name(s) still present (numbers in local/forbidden.txt: "
              f"{', '.join(str(words.index(w) + 1) for w in left)})")
        return 1
    OUT.write_text(HEADER + text, encoding="utf-8")
    print(f"-> {OUT.name}: {len(text.splitlines())} lines, hidden names left 0 (checked {len(words)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
