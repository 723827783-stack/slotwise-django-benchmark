# Buyer start here — ClawHunt #18776 · Slotwise

**What this is.** A complete, original, synthetic **Django 5.2 + PostgreSQL 16
bug-fix** benchmark item: a makerspace room-booking service with coordinated
defects (UTC/local-date + DST series drift, overlap/containment/cancel/
reschedule rules, window validation, non-atomic series, and write races that
double-book across processes). Repository:
https://github.com/723827783-stack/slotwise-django-benchmark

**Current code / verifier commit:** `ef6cf477b94657ed927b8db4ebaedacc1e03c078`
(`git rev-parse HEAD`; this `BUYER_START_HERE.md` was added by a later
docs-only commit — `git log -1 -- BUYER_START_HERE.md`).

> **Note on versions.** The ClawHunt delivery record / `delivery_check` was
> recorded at first submission against `fdf8ced…` (read `text_only`, all
> criteria "unclear"). The corrected delivery message points at `ef6cf477…`
> (= current HEAD), which is the **subprocess-isolated** QA-remediated verifier.
> Differences are listed in [What changed after submission](#what-changed-after-submission).

## The 5 acceptance criteria → where to look

| # | Criterion | Evidence (current commit) |
|---|---|---|
| 1 | 完整题包：任务说明、初始 workspace、参考解、verifier 齐全 | `problem.md` (task + acceptance), `initial/` (runnable buggy Django app), `reference/fix.patch`, `verifier/verify.py` |
| 2 | 环境能独立启动并稳定复现 | `scripts/setup.sh` (venv, pinned Django 5.2.20 / psycopg 3.3.10 / pgserver 0.1.4), `scripts/reproduce.sh` (all 13 cases), `initial/requirements*.txt`, `initial/scripts/dev_postgres.py`; deterministic seed; `verification-artifacts/` + `SHA256SUMS`; `TEST_EVIDENCE.md` |
| 3 | verifier 独立设计复核，覆盖功能与回归，含正确性检查，适用时含性能/交互 | **47 black-box checks**, run in subprocesses over **real TCP HTTP** against `manage.py runserver --noreload`; candidate code is never imported. Covers contract, DST/timezone, overlap, validation, series atomicity, 4-process races. **Honest caveat:** no separate named-human-engineer sign-off record exists; QA remediation is recorded in `BUILD_REPORT.md` / commit `ef6cf477`. |
| 4 | 不完整实现与规避测试不通过；不同正确实现均通过 | `matrix.md` / `matrix-results.json` (13/13 expected): `initial` **FAIL 20/47**; `reference` **PASS 47/47**; **3 alt correct solutions PASS** (`alt-advisory-lock`, `alt-serializable-retry`, `alt-exclusion-constraint`); **8 negative controls FAIL** (incl. `bad-timezone-only` 23/47, `bad-inprocess-lock` 46/47, `bad-verifier-gaming` 20/47, `bad-delete-visible-tests` 45/47) |
| 5 | 附来源与授权说明 | `LICENSE` (MIT), `AUTHORIZATION.md`, `justification`-equivalent sections in `README.md` + `TEST_EVIDENCE.md`; `source-manifest.json`; `verify_sources.py`; all data synthetic |

Read first if you only have two minutes: **`matrix.md`** (13-case table),
**`TEST_EVIDENCE.md`**, **`BUILD_REPORT.md`** (QA remediation record).

## Reproduce in 3 commands (clean clone; Python ≥ 3.10, network for pip)

```bash
bash scripts/setup.sh
bash scripts/reproduce.sh
python verify_sources.py
```

- `scripts/reproduce.sh` runs the whole 13-case matrix (~2 min); its tail must
  read `MATRIX RESULT: OK (13/13 cases matched expectations)`.
- Manual equivalent: `.venv/bin/python verifier/verify.py --repo initial`
  → `TOTAL 47  PASS 20  FAIL 27 | RESULT: FAIL`; apply `reference/fix.patch`
  to a copy and rerun → `TOTAL 47  PASS 47  FAIL 0 | RESULT: PASS`.
- The matrix includes a **bad-verifier-gaming** case (a `__main__.CHECKS` hook
  that scored 45/45 on the old verifier, 20/47 now) and 8 negative controls.

## What changed after submission

`fdf8ced` (first submission) → **`ef6cf477`** (QA remediation): verifier
**subprocess-isolated** — it runs the candidate in `manage.py runserver`
subprocesses and talks real TCP HTTP (stdlib `urllib`) from a separate psycopg
connection, so candidate code can no longer monkey-patch the checker or the
SQL counter; added more negative controls (incl. `bad-verifier-gaming`),
protected the visible tests by hash, fixed the evidence chain / `SHA256SUMS` /
setup Python guard, and completed the attribution. See `BUILD_REPORT.md`,
`matrix.md`, `TEST_EVIDENCE.md`.

## Known limitations (please judge these, not a sales line)

- **Criterion 3, "由工程师独立设计复核":** the QA round and verifier were done
  by the authors (AI-assisted); no named human engineer's sign-off is in the repo.
- **Environment:** evidence was produced on macOS arm64, Python 3.12.16,
  Django 5.2.20, PostgreSQL 16.2 via pgserver 0.1.4. The **Docker path is
  provided but not executed** on the build host (README §"Residual risks").
- **`runserver` is the graded server** (threaded dev server, real HTTP);
  full multi-worker WSGI servers are not exercised directly. The four-process
  race models multi-process behaviour and is timing-based.
- **Starter boundaries are assumed** (documented table names, `manage.py`
  commands, byte-identical visible test file, documented URLs/JSON fields —
  see `initial/docs/API.md` §6). A solver renaming the project package breaks
  the verifier by design.
- **Difficulty is medium** by design (one app, ~750 LOC starter) and this is a
  bug-fix/concurrency task, not a performance benchmark. No multi-turn user
  trajectory is included.
- **Data:** 100 % synthetic (fictional rooms, users, bookings).
