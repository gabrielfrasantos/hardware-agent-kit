## What and why

<!-- One or two sentences. Link the issue or the decision in docs/design.md. -->

## Checklist

- [ ] Every new or changed number has a source (document ID, section), or is marked *(derived)* or *rule of thumb*
- [ ] House-style rules are labelled as such; nothing board-specific added to this repo
- [ ] `python3 -m pytest -q` passes; new script behaviour has a test
- [ ] `ruff check --select F skills evals examples scripts adapters` and `python3 scripts/hardware_agent_kit.py build --check` pass
- [ ] Agent-facing text is terse (ASD-STE100, sentences ≤ 20 words in procedures, ≤ 25 in descriptions); no source dropped
- [ ] README skill table, `bundles.json` and `docs/design.md` updated if a skill or decision changed

## Verified on

<!-- Real boards, KiCad versions or networks this was checked against, and what could not be checked. -->
