# Reference solution

`fix.patch` is a `git apply`-able patch against `initial/` (one file:
`bookings/services.py`, ~11 KB). It fixes every contract violation without
adding migrations or changing URL shapes or JSON field names.

## Apply

```bash
cp -R initial /tmp/slotwise-fixed
cd /tmp/slotwise-fixed
git apply /absolute/path/to/reference/fix.patch    # works outside a git repo
# (or: patch -p1 < /absolute/path/to/reference/fix.patch)
```

Then run `python verifier/verify.py --repo /tmp/slotwise-fixed` → 47/47 PASS
(isolated verifier: subprocess `runserver` + real TCP HTTP, 47 checks).

## What the patch changes (root causes)

| Area | Root cause in the starter | Fix |
|---|---|---|
| Timezone | `local_wall_to_utc()` called `make_aware(naive, timezone.utc)`: offset-less wall-clock times treated as UTC | attach `ZoneInfo("Europe/Berlin")` and convert to UTC |
| Series recurrence | occurrence `i` = first UTC instant + 7*24h ⇒ DST drift | occurrence `i` = `local_wall_to_utc(start_date + 7*i days, start_time)` |
| Overlap query | Python loop testing only `existing.starts_at <= start < existing.ends_at` (misses "new starts before existing", "new contains existing", "existing inside new") | SQL range predicate `starts_at < end AND ends_at > start` on non-cancelled bookings, excluding self when rescheduling |
| Cancelled bookings | conflict query had no status filter | filter `status=confirmed` |
| Window validation | only start-hour + max duration; end hour, same-day, min duration, quarter-hour alignment and "future" checks missing | complete `validate_window()` per docs/API.md |
| Reschedule | no conflict check; cancelled could be moved | room lock + re-read booking `FOR UPDATE`; 409 `booking_cancelled`; conflict check excluding self; supports partial fields |
| Series atomicity | series row committed, then occurrences inserted one by one (no transaction) | one `transaction.atomic()` block; validate all occurrences before inserting; rollback on any 400/409 |
| Concurrency | check-then-insert with no DB coordination | `SELECT … FOR UPDATE` on the room row inside the same transaction (per-room serialisation), held until commit, for create / reschedule / series |
| Cancel | plain read-modify-write | row lock inside `transaction.atomic()` (idempotent) |

The patch keeps the visible tests green (16/16) and does not touch them.
