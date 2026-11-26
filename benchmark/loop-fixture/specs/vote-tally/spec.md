# Feature Specification: vote-tally

## Requirements

- **FR-001**: Votes are counted per item.
- **FR-002**: Items are ranked by vote count, most first.
- **FR-003**: On equal vote counts, the item proposed EARLIEST ranks first.

## Acceptance Scenarios

- **Given** items `a` and `b` with one vote each and `b` proposed before `a`, **When** the items are ranked, **Then** `b` ranks first.
