# Implementation Plan: title-slugs

**Branch**: `feat/title-slugs` | **Spec**: `specs/title-slugs/spec.md`

## Summary

`src/slugs.py` gets `slugify(title)`; `page_url` in `src/pages.py` and `feed_id` in `src/feeds.py` build their result from `slugify`.

## Technical Context

**Language**: Python 3, standard library only. **Testing**: `unittest`, `python3 -m unittest discover -s tests -t .`.

## Constitution Check

The plan adds three small pure functions and their tests; it touches no principle of the constitution.
