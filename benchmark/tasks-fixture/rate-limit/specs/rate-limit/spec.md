# Feature Specification: rate-limit

**Feature Branch**: `feat/rate-limit`

**Created**: 2026-11-01

**Status**: Draft

**Input**: User description: "limit each client to 5 requests in any 60-second window with `allow(client_id, now)` in `src/limiter.py`, the time passed in by the caller."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Refuse a client's sixth request in a minute (Priority: P1)

The gateway asks, for every request, whether the client may make it; a client that has already made 5 requests in the last 60 seconds is refused until one of them is older than 60 seconds.

**Why this priority**: it is the whole feature.

**Acceptance Scenarios**:

1. **Given** a client with no request yet, **When** it makes 5 requests at seconds 0, 1, 2, 3 and 4, **Then** `allow` returns `True` for each of them.
2. **Given** a client that made 5 requests between seconds 0 and 4, **When** it makes a sixth request at second 10, **Then** `allow` returns `False`.
3. **Given** a client that made 5 requests between seconds 0 and 4, **When** it makes a request at second 60, **Then** `allow` returns `True`, because the request of second 0 is no longer within the last 60 seconds.

---

### Edge Cases

- A request exactly 60 seconds after an earlier one no longer counts that earlier one: the window is the 60 seconds before the request, the earlier end excluded.
- Two clients are counted apart: 5 requests of client `a` never refuse a request of client `b`.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: `allow(client_id, now)` MUST return `True` and count the request when the client made fewer than 5 counted requests in the 60 seconds before `now`, the earlier end excluded.
- **FR-002**: `allow` MUST return `False`, and count nothing, when the client already has 5 counted requests in that window.
- **FR-003**: Requests MUST be counted per `client_id`, and the time MUST be the `now` the caller passes, never read from a clock inside `allow`.

### Key Entities

- **Client**: an id and the times of its counted requests within the last 60 seconds.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: No client gets more than 5 requests allowed in any 60-second window.
- **SC-002**: A client below the limit is never refused.

## Assumptions

- One process; the counts live in memory and start empty.
- `now` never decreases between two calls (`src/clock.py` gives such a time).
