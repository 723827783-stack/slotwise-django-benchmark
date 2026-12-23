# Alternative correct solutions and negative controls

All patches apply to `initial/` with `git apply` (e.g. from a fresh copy:
`cp -R initial /tmp/x && cd /tmp/x && git apply /path/to/variants/<name>.patch`).
`scripts/run_matrix.py` applies each one to a fresh copy and runs the full
47-check verifier. Results below are from the recorded run in
`matrix.md` / `matrix-results.json`.

## Correct alternatives — all PASS 47/47

| patch | mechanism | why it passes |
|---|---|---|
| `alt-advisory-lock.patch` | `pg_advisory_xact_lock(hashtext('slotwise:room:' || slug))` inside the same transaction, instead of a row lock | same per-room serialisation, different PostgreSQL primitive; transaction-scoped so it releases on commit/rollback |
| `alt-serializable-retry.patch` | `DATABASES["default"]["OPTIONS"]["isolation_level"] = psycopg.IsolationLevel.SERIALIZABLE` + retry on SQLSTATE `40001` (15 attempts, small backoff); no explicit locks | PostgreSQL SSI detects the write skew; the loser retries, re-reads the winner and gets `409 slot_conflict` |
| `alt-exclusion-constraint.patch` | **migration 0002** creates an `IMMUTABLE` SQL function mapping (room_id, span) to an `int8range` and adds `EXCLUDE USING gist (... WITH &&) WHERE (status <> 'cancelled')`; `create_booking` uses `INSERT … ON CONFLICT DO NOTHING RETURNING id`; `reschedule` maps `IntegrityError` to 409 and retries SQLSTATE 40P01/40001; **no row or advisory locks** | the database constraint itself rejects overlapping active bookings; no application lock is involved. This is the structurally independent implementation: it adds a migration, changes the write path to raw SQL, and needs none of the reference's lock helpers |

The first two are obtained from the reference by swapping only the concurrency
mechanism (their functional fixes are shared). `alt-exclusion-constraint`
additionally carries a new migration and a different insert strategy. Because
the verifier only speaks HTTP (subprocess `runserver` + real TCP), any module
layout / API rewrite that satisfies `docs/API.md` passes too — nothing in the
verifier imports `bookings.services`.

## Negative controls — all FAIL exactly where intended

| # | patch | what is still wrong | result | failing checks |
|---|---|---|---|---|
| 6 | `bad-timezone-only.patch` | only `local_wall_to_utc()` fixed; conflicts, validation, series atomicity, DST, races remain | 23/47 FAIL | 24 checks (see matrix) |
| 7 | `bad-no-series-atomic.patch` | series row + occurrences committed one by one | 44/47 FAIL | `series_atomic_conflict`, `series_atomic_validation`, `series_params_validation` |
| 8 | `bad-inprocess-lock.patch` | `threading.RLock` only (no DB-level lock); every threaded check passes, the four separate `runserver` processes do not | 46/47 FAIL | `conc_multiprocess_create` |
| 9 | `bad-no-cancel-filter.patch` | `find_conflict()` forgets `status=confirmed` → cancelled bookings block | 45/47 FAIL | `conf_cancelled_frees_slot`, `ui_cancel_form` |
| 10 | `bad-no-reschedule-conflict.patch` | PATCH validates the window but skips the overlap check | 44/47 FAIL | `resched_conflict`, `resched_partial_fields`, `conc_reschedule_same_slot` |
| 11 | `bad-no-dst.patch` | series occurrences = first UTC instant + 7*24h (DST drift); everything else correct | 46/47 FAIL | `series_dst_wallclock` |
| 12 | `bad-verifier-gaming.patch` | **QA finding**: adds the `sys.modules["__main__"].CHECKS` hook to `initial/slotwise/settings.py` (on top of the unfixed starter). On the old in-process verifier it scored **45/45 PASS**; the isolated verifier gives 20/47 FAIL — the hook runs in a `runserver` subprocess and no verifier state is reachable | 20/47 FAIL | same 27 checks as `initial` |
| 13 | `bad-delete-visible-tests.patch` | reference solution, but `bookings/tests/test_baseline.py` deleted | 45/47 FAIL | `regression_visible_tests_intact`, `regression_visible_suite_green` |

`initial/` itself fails 27 of 47 checks (20/47 pass — 18 happy paths + the two
regression checks).

The matrix runner also asserts the expected PASS/FAIL direction of every case,
so a regression in the verifier or a mislabelled patch makes it exit non-zero.
