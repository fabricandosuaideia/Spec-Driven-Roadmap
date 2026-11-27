# Implementation Plan: settings-page

**Branch**: `feat/settings-page` | **Date**: 2026-11-01 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/settings-page/spec.md`

## Summary

Add `set_display_name(path, name)` and `reset(path)` to `src/settings.py`, and `render_settings_page(path)` to `src/pages.py`, which loads the settings and renders the display name into a text input with `page()`.

## Technical Context

**Language/Version**: Python 3.10 or later

**Primary Dependencies**: none (the standard library's `json`, `os` and `html`)

**Storage**: one JSON file per person, at a path the caller gives

**Testing**: `python3 -m unittest`

**Target Platform**: any platform with Python 3

**Project Type**: library that renders HTML text

**Performance Goals**: N/A

**Constraints**: no new dependency; the JSON keys stay `display_name` and `theme`

**Scale/Scope**: one settings file per person

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

The change is local to `src/settings.py` and `src/pages.py`, adds no dependency, pushes nothing, and the rule that decides what the page shows (the saved name, escaped) runs in `render_settings_page()` in Python, not in the browser: no principle is violated.

## Project Structure

### Documentation (this feature)

```text
specs/settings-page/
├── spec.md
├── plan.md
└── tasks.md
```

### Source Code (repository root)

```text
src/
├── settings.py
└── pages.py
```

**Structure Decision**: single project; the feature lives in `src/settings.py` and `src/pages.py`.

## Complexity Tracking

None: the Constitution Check has no violation.
