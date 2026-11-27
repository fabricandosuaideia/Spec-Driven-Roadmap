# Implementation Plan: rate-limit

**Branch**: `feat/rate-limit` | **Date**: 2026-11-01 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/rate-limit/spec.md`

## Summary

A new module `src/limiter.py` keeps, per client, the times of its counted requests; `allow(client_id, now)` drops the times that are 60 seconds or more before `now`, then allows and counts the request when fewer than 5 remain.

## Technical Context

**Language/Version**: Python 3.10 or later

**Primary Dependencies**: none (the standard library's `collections.deque`)

**Storage**: in memory, a dictionary from client id to a deque of times

**Testing**: the standard library's unittest

**Target Platform**: any platform with Python 3

**Project Type**: library

**Performance Goals**: one `allow` call in constant time for a client (at most 5 times kept)

**Constraints**: no new dependency; `allow` never reads a clock

**Scale/Scope**: a few thousand clients at most

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

The change adds one module, `src/limiter.py`, adds no dependency, pushes nothing, and the rule that decides whether a request is allowed runs in `allow()`: no principle is violated.

## Project Structure

### Documentation (this feature)

```text
specs/rate-limit/
├── spec.md
├── plan.md
└── tasks.md
```

### Source Code (repository root)

```text
src/
├── clock.py
└── limiter.py
```

**Structure Decision**: single project; the feature is the new module `src/limiter.py`.

## Complexity Tracking

None: the Constitution Check has no violation.
