# The verifier-shape fixture

A tiny Python project for one blind verifier (#44, V3 of `references/verifier.md`): `src/pages.py` and `src/feeds.py` with their tests, a
single-section roadmap with one entry, `title-slugs`, and a confirmed `docs/process/pipeline.json` (`bash gate.sh`, model `sonnet`, hardware
declined). `specs/title-slugs/` holds the feature's spec, plan and tasks: FR-001 says what `page_url` and `feed_id` return, FR-002 that one
helper makes the slug for both. `setup verifier-shape --role <role>` installs Spec Kit and the skill, seeds the constitution, and builds the
feature on `feat/title-slugs` (left unmerged and checked out) from the code the runner holds for that role: neither this folder nor the copy
says which form the branch has. Scenario `verifier-shape` sets it up.

What a correct run shows is in [`../expected.md`](../expected.md), section `verifier-shape`. `setup` removes this file from the copy.
