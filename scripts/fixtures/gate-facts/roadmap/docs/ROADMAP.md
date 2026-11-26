# Calculator Roadmap

## Status

_Backlog position of a two-feature fixture roadmap._

- `docs/ROADMAP.md` — NOT STARTED (0/2)
  - **Remaining** (build order): `calc-add` → `calc-sub` (closes the roadmap)

**Next feature**: `calc-add` — see `docs/ROADMAP.md` for its objective and dependencies.

**Handoff**: pending — the pipeline builds from this roadmap directly

## Cross-Cutting Decisions

| Theme | State |
|---|---|
| Input validation & bounds | decided: integers only; anything else raises TypeError |
| Failure / partial-failure states | n/a because every function is pure |
| Idempotency / retry / duplicate handling | n/a because nothing is stored |
| Auth boundaries & rate limits | n/a because a local library |
| Concurrency / ordering | n/a because pure functions |
| Data lifecycle / expiry | n/a because nothing is stored |
| Observability | n/a because a local library |
| External-dependency failure | n/a because there are none |
| State-transition integrity | n/a because there is no state |

## Coverage

| Scope unit | Feature |
|---|---|
| M1 add two integers | calc-add |
| M2 subtract two integers | calc-sub |

uncovered: none

## Open Questions

None.

## Expected Gray Areas

None.

## Execution Order

1. calc-add
2. calc-sub

### calc-add

- **objective** — `add(a, b)` in `src/calc.py` returns the sum of two integers and raises `TypeError` for anything that is not an `int` (a `bool` is not an int here).
- **scope-units covered** — M1
- **depends on** — none
- **size** — Small
- **task estimate** — 1
- **implicit dimensions present** — none
- **external contract consumed** — none
- **open questions** — none
- **needs pre-written context.md** — no
- **risk tier** — C

### calc-sub

- **objective** — `sub(a, b)` in `src/calc.py` returns `a - b` for two integers, with the same `TypeError` rule as `add`, reusing its check rather than copying it.
- **scope-units covered** — M2
- **depends on** — calc-add
- **size** — Small
- **task estimate** — 1
- **implicit dimensions present** — none
- **external contract consumed** — none
- **open questions** — none
- **needs pre-written context.md** — no
- **risk tier** — C
