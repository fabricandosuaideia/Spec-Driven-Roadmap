# Feature Specification: settings-page

**Feature Branch**: `feat/settings-page`

**Created**: 2026-11-01

**Status**: Draft

**Input**: User description: "let a person save a display name, see it on the settings page, and reset the settings to their defaults, with `src/settings.py` and `render_settings_page` in `src/pages.py`."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Save a display name (Priority: P1)

A person sets the name the app shows for them, and it is still there the next time the settings are loaded.

**Why this priority**: the other two stories need a saved value to show and to reset.

**Acceptance Scenarios**:

1. **Given** no settings file, **When** the person saves the display name `Ana`, **Then** loading the settings returns `Ana` as the display name and the theme is still `light`.
2. **Given** a display name of 41 characters, **When** the person saves it, **Then** `ValueError` is raised and the file is unchanged.

---

### User Story 2 - The settings page shows the saved name (Priority: P2)

A person opens the settings page and sees the display name they saved, ready to edit.

**Why this priority**: it is how the person sees what was saved.

**Acceptance Scenarios**:

1. **Given** the saved display name `Ana`, **When** `render_settings_page(path)` is called, **Then** the page holds a text input named `display_name` whose value is `Ana`.
2. **Given** the saved display name `<b>Ana</b>`, **When** the page is rendered, **Then** the value is HTML-escaped, never markup.

---

### User Story 3 - Reset to the defaults (Priority: P3)

A person who no longer wants their settings goes back to the defaults.

**Why this priority**: a convenience; the person can also save the old values by hand.

**Acceptance Scenarios**:

1. **Given** the saved display name `Ana` and the theme `dark`, **When** the person resets the settings, **Then** loading them returns the defaults: an empty display name and the theme `light`.

---

### Edge Cases

- A display name of spaces only is refused like an empty one.
- Rendering the page with no settings file shows an empty display name.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: `set_display_name(path, name)` MUST trim the name, refuse one shorter than 1 or longer than 40 characters with `ValueError`, and otherwise save it with the other settings unchanged.
- **FR-002**: `render_settings_page(path)` MUST return a page, built with `page()`, holding a text input named `display_name` whose value is the saved display name, HTML-escaped.
- **FR-003**: `reset(path)` MUST save the defaults of `DEFAULTS` in place of the current settings.

### Key Entities

- **Settings**: a display name and a theme, saved as JSON at a path the caller gives.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A saved display name appears on the settings page exactly as it was saved, escaped.
- **SC-002**: After a reset, loading the settings returns `DEFAULTS`.

## Assumptions

- One person per settings file; nothing is shared between files.
