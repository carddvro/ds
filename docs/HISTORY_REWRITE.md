# History rewrite of `main`, 2026-12-14

**When:** 2026-12-14 12:00:00 +05:00 (local), with `git filter-branch` on the author's clone. Pushed to `origin/main`
with `git push --force-with-lease origin main`. The push time is recorded in `docs/CHECKPOINTS.md`.

**Reason:** по решению автора из сообщений коммитов убраны строки соавторства ИИ; использование ИИ раскрыто в AI Use
Declaration и docs/AI_USE_RECORD.md. (By the author's decision, the AI co-authorship lines were removed from the commit
messages; the use of AI is disclosed in the AI Use Declaration and in `docs/AI_USE_RECORD.md`.)

**What changed:**

- In every commit message on `main`, only these lines were removed (case-insensitive):
  - lines starting with `Co-Authored-By: Claude`;
  - lines starting with `Claude-Session:`;
  - lines starting with `🤖 Generated with`.
- Blank lines left at the end of the message were then removed.
- Nothing else changed: files (trees), authors, author dates, committer dates and the rest of each message are
  identical. In fact every old message had exactly one such line, `Co-Authored-By: Claude …`, preceded by a blank line.
- Commit hashes change because the messages changed.

**Command** (Git Bash, in the repository root; `local/msgfilter.sh` is a local, git-ignored helper):

```
git branch backup-before-rewrite
# local/msgfilter.sh:
#   sed -e '/^Co-Authored-By: Claude/Id' -e '/^Claude-Session:/Id' -e '/^🤖 Generated with/Id' \
#     | sed -e :a -e '/^\n*$/{$d;N;ba' -e '}'
FILTER_BRANCH_SQUELCH_WARNING=1 git filter-branch --msg-filter "sh '$PWD/local/msgfilter.sh'" -- main
```

This is the command proposed by the author, with the case-insensitive flag on all three patterns and the
trailing-blank-line step added. The branch `backup-before-rewrite` is local only and is not pushed.

## Old → new hashes

| # | old hash | new hash | author date = committer date | first line |
|---|---|---|---|---|
| 1 | `54b0ef93dc60ef9434dfab88a942733074e94f4e` | `35ea29fc5c250e5c7786924abd5af15d38c1c3f2` | 2026-12-02 19:48:15+05:00 | CW2: read-only API, collector, project database, synthetic sample and tests |
| 2 | `30b9684c12b56cb2948a6e25bbd5c575a513a5d5` | `5402de9c9252159cd2f902eacfff42ed374ac3e8` | 2026-12-03 11:45:27+05:00 | Public journal copy, backfill waits for the daily run, token check in clean check |
| 3 | `e8e36b2f66596989240e993071146ffe64ae49ab` | `9b0206e33e4f287715384d5cad799318dba439d1` | 2026-12-07 13:57:01+05:00 | Public journal: first daily collection (04.12) and backup-copy retention fix |
| 4 | `e5970a4f29ebec62484535b44f8a411cd6d316c8` | `263a2128d0859dc50ea0c46238beba2cafe610d3` | 2026-12-07 13:57:35+05:00 | Public journal: missed collections of 05.12 and 07.12 |
| 5 | `7b06d2b51f19c600507e09669593776ddc528376` | `c51ea0581be77758c48b16f2252c72d33c18b0bf` | 2026-12-07 14:01:45+05:00 | Public journal: API restarted, task also runs Mon-Fri 07:00 |
| 6 | `8de0f8c973c02ca7bbdea3c8acfb90248be259a6` | `726ee9fe62ad05981c451c7ace65917bd6d8646e` | 2026-12-11 18:47:57+05:00 | Public journal: source outage 08-09.12, self-recovery 10.12, missing 07.12 snapshot |
| 7 | `dc77428fa8ce8cb58a42a6bb1f32ff730d7c1676` | `950f7f4c5d2060de2684c4a2fd1a7cff0bfa3b11` | 2026-12-11 20:27:07+05:00 | Evidence snapshot: collected data, forecasts and logs without in-house names |
| 8 | `5ff19dc130355a50de090be45e14897cb62a98ec` | `de1237e1d42d80b7a4e2f707647c219133fdac07` | 2026-12-11 20:27:12+05:00 | Keep evidence files LF so manifest hashes match on checkout |
| 9 | `a6afee88a51b85525e63da33276ae395e4c8dd17` | `fe67b8db61a23bba6223117fd36c04c4784fb7c6` | 2026-12-11 20:39:11+05:00 | Model pipeline: published copy of the NPL model code and conclusions |
| 10 | `4824ff132781e8315c4eddbb3c78c8e7c2cdc4fa` | `8787eac0aec2a9dcb0eb0ba3032c51720943b394` | 2026-12-14 11:59:42+05:00 | MOB6 analysis, evidence to 14.12, approval and data plan, predictions register, decisions, LO map, AI use record |

The last row is the local commit of 2026-12-14 11:59:42. It had no such line and was not pushed before the rewrite;
it changes only because its parent changed. Commit hashes quoted in `docs/DECISIONS.md`, `docs/AI_USE_RECORD.md`,
`COLLECTION_LOG_public.md` and `evidence/` are the old ones; use this table to map them.

## Checks (all passed)

| check | result |
|---|---|
| number of commits on `main` before / after | 10 / 10 |
| tree hash of each new commit equals the old one | 10 of 10 |
| author name, e-mail, author date, committer date equal | 10 of 10 |
| first line of every message equal | 10 of 10 |
| messages differ only by the removed lines (`diff` old vs new) | yes: only `Co-Authored-By: Claude …` and the blank line before it |
| `git log --format=%B main` contains "Claude" | 0 times |
| `git log --format=%B origin/main..main` contains "Claude" (before push) | 0 times |

Tags were not used before the rewrite. The checkpoint tags cp1–cp4 were set afterwards, on the new hashes
(`docs/CHECKPOINTS.md`).
