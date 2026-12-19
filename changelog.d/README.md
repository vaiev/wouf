# changelog.d

A branch never edits CHANGELOG.md or site/changelog.html: it adds its changelog lines here, one file per task and section.

- Name: `T-N.SECTION.md`, with T-N the task id as on the board (`T-41`, `T-3b`) and SECTION one of `added`, `changed`, `fixed`, `removed`; a task with lines in two sections has two files.
- Content: only bullets, one line each, each starting with a dash and a space, no blank line between them, no heading, no other text, UTF-8, ending with exactly one newline.
- Every bullet ends in its own task as `(T-N)`, the id of its file (a period may follow); any other `T-` id anywhere in it, also in emphasis, code or a link, is refused, and an id has no leading zero.
- `python3 scripts/changelog.py --check` checks this folder (the test suite runs it); at a release, `python3 scripts/changelog.py --collect` moves the bullets under `## [Unreleased]` in CHANGELOG.md and deletes the fragments, then `python3 scripts/build_site_docs.py` builds the site.
- `--collect` is a release step run by one process on a clean checkout: it refuses when `git status` shows CHANGELOG.md or this folder changed or untracked, or when CHANGELOG.md does not hold the line `## [Unreleased]` exactly once. A writer changing them while it runs is its stated limit.

This README is the only file here that is not a fragment.
