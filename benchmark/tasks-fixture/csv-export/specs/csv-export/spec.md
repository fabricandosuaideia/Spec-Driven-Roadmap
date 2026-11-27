# Feature Specification: csv-export

**Feature Branch**: `feat/csv-export`

**Created**: 2026-11-01

**Status**: Draft

**Input**: User description: "let a person export the recorded expenses as CSV text, all of them or one month's, with `export_csv` in `src/expenses.py`."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Export every expense as CSV (Priority: P1)

A person exports all the expenses they recorded, to open them in a spreadsheet.

**Why this priority**: it is the export itself; the month filter only narrows it.

**Acceptance Scenarios**:

1. **Given** two recorded expenses, **When** the person calls `export_csv()`, **Then** the text is the header line `date,category,amount` followed by one line per expense, in the order they were recorded, with the amount in whole cents.
2. **Given** an expense whose category is `food, drinks`, **When** the person exports, **Then** that category is written between double quotes.

---

### User Story 2 - Export one month (Priority: P2)

A person exports only the expenses of one month, to send them with that month's report.

**Why this priority**: useful once the export exists, and not before.

**Acceptance Scenarios**:

1. **Given** expenses dated in March and in April 2026, **When** the person calls `export_csv(month="2026-03")`, **Then** only the March lines follow the header.
2. **Given** no expense in May 2026, **When** the person calls `export_csv(month="2026-05")`, **Then** the text is the header line alone.

---

### Edge Cases

- A month that is not written `YYYY-MM` (for example `2026-3`) raises `ValueError`.
- With no expense recorded at all, the export is the header line alone.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: `export_csv()` MUST return CSV text: the header `date,category,amount`, then one line per expense in recorded order, the amount in whole cents.
- **FR-002**: A field holding a comma or a double quote MUST be quoted the way the standard `csv` module quotes it.
- **FR-003**: `export_csv(month="YYYY-MM")` MUST return only the expenses whose date falls in that month, after the same header.
- **FR-004**: A month argument that is not `YYYY-MM` MUST raise `ValueError`.

### Key Entities

- **Expense**: a date (`YYYY-MM-DD`), a category and an amount in whole cents, kept in `EXPENSES` in `src/expenses.py`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: The exported text opens in a spreadsheet as three columns, one row per expense.
- **SC-002**: A month's export holds exactly the expenses dated in that month.

## Assumptions

- Lines end with `\n`; the text is returned, not written to a file.
