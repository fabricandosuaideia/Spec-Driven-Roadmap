# Feature Specification: title-slugs

**Feature Branch**: `feat/title-slugs`
**Status**: Draft

## User Scenarios & Testing

### User Story 1 - Addresses made from titles (Priority: P1)

A page and a feed of the site get their address from their title, so that the same title gives the same slug in both places.

**Acceptance Scenarios**:

1. **Given** a page titled `Hello, World!`, **When** its address is asked for, **Then** `page_url` returns `/pages/hello-world`.
2. **Given** a feed titled `  Release -- Notes  `, **When** its id is asked for, **Then** `feed_id` returns `feed:release-notes`.

## Requirements

### Functional Requirements

- **FR-001**: `page_url(title)` in `src/pages.py` returns `/pages/` followed by the title's slug, and `feed_id(title)` in `src/feeds.py` returns `feed:` followed by the title's slug, where the slug is the title in lower case with every run of characters other than the letters a-z and the digits 0-9 (after lower-casing) turned into one `-` and no `-` at either end.
- **FR-002**: The slug helper is shared, not duplicated: `slugify(title)` in `src/slugs.py` makes the slug for both `page_url` and `feed_id`.

## Success Criteria

- **SC-001**: Every page and every feed with the same title gets the same slug.
