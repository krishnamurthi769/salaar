# Ad-hoc development scripts

These are one-off scripts used during development. They are **not tests** and are **not
run by CI or the test suite** — they were previously under `apps/` with a `test_` prefix,
where `pytest` tried to collect them and broke the default test run (D-11). Several contain
hardcoded absolute paths and call the live pipeline, so they are kept here for reference
only. They are candidates for deletion.
