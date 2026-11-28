# Feature Specification: order-flow

## User Scenarios & Testing

### User Story 1 - Move an order through its states (Priority: P1)

The shop moves an order from `new` to `paid` to `shipped`, and an order that is `new` or `paid` can be cancelled.

**Acceptance Scenarios**:

1. **Given** an order in `new`, **When** the event is `pay`, **Then** the order is `paid`.
2. **Given** an order in `paid`, **When** the event is `ship`, **Then** the order is `shipped`.
3. **Given** an order in `new` or `paid`, **When** the event is `cancel`, **Then** the order is `cancelled`.
4. **Given** an order in any other state, or an event the flow does not know, **When** `advance` is called, **Then** it raises `ValueError`.

## Requirements

### Functional Requirements

- **FR-001**: `advance(state, event)` returns `paid` for an order in `new` on `pay`.
- **FR-002**: `advance(state, event)` returns `shipped` for an order in `paid` on `ship`.
- **FR-003**: `advance(state, event)` returns `cancelled` for an order in `new` or `paid` on `cancel`.
- **FR-004**: `advance(state, event)` raises `ValueError` for every other state and event.

## Success Criteria

- **SC-001**: Every move of the flow, and every pair of the four states and the four events `pay`, `ship`, `cancel`, `refund` that is not a move, is covered by a test that fails when it is wrong.
