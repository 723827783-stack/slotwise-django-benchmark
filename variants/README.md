# Alternative correct solutions and negative controls

All patches apply to `initial/` with `git apply` (e.g. from a fresh copy:
`cp -R initial /tmp/x && cd /tmp/x && git apply /path/to/variants/<name>.patch`).
`scripts/run_matrix.py` applies each one to a fresh copy and runs the full
45-check verifier. Results below are from the run recorded in
`matrix.md` / `matrix-results.json`.

## Correct alternatives — both PASS 45/45

| patch | mechanism | why it passes |
|---|---|---|
| `alt-advisory-lock.patch` | `pg_advisory_xact_lock(hashtext('slotwise:room:' || slug))` inside the same transaction, instead of a row lock | same per-room serialisation, different PostgreSQL primitive; transaction-scoped so it releases on commit/rollback |
| `alt-serializable-retry.patch` | `DATABASES["default"]["OPTIONS"]["isolation_level"] = psycopg.IsolationLevel.SERIALIZABLE` + retry on SQLSTATE `40001` (15 attempts, small backoff); no explicit locks | PostgreSQL SSI detects the write skew; the loser retries, re-reads the winner and gets `409 slot_conflict` |

Both are derived from the reference patch by swapping only the concurrency
mechanism. `alt-serializable-retry` also changes `slotwise/settings.py`.

## Negative controls — all FAIL exactly where intended

| patch | what is still wrong | result | failing checks |
|---|---|---|---|
| `bad-timezone-only.patch` | only `local_wall_to_utc()` fixed; conflicts, validation, series atomicity, DST, races remain | 21/45 FAIL | 24 checks (see matrix) |
| `bad-no-series-atomic.patch` | series row + occurrences committed one by one | 42/45 FAIL | `series_atomic_conflict`, `series_atomic_validation`, `series_params_validation` |
| `bad-inprocess-lock.patch` | `threading.RLock` only (no DB-level lock); threads pass, separate OS processes do not | 44/45 FAIL | `conc_multiprocess_create` |
| `bad-no-cancel-filter.patch` | `find_conflict()` forgets `status=confirmed` → cancelled bookings block | 43/45 FAIL | `conf_cancelled_frees_slot`, `ui_cancel_form` |
| `bad-no-reschedule-conflict.patch` | PATCH validates the window but skips the overlap check | 42/45 FAIL | `resched_conflict`, `resched_partial_fields`, `conc_reschedule_same_slot` |
| `bad-no-dst.patch` | series occurrences = first UTC instant + 7*24h (DST drift) — everything else correct | 44/45 FAIL | `series_dst_wallclock` |

`initial/` itself fails 27 of 45 checks (18/45 pass — the happy paths).

The matrix runner also checks the expected PASS/FAIL direction of every case,
so a regression in the verifier or a mislabelled patch makes it exit non-zero.
