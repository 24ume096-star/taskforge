# Limit invalid answers to prompts (max_attempts)

> Reviewer notes. This file is not shown to the agent; the agent only sees
> `instruction.md`.

click.prompt(max_attempts=...) counts failed conversions and mismatched confirmations (not blank re-asks) and raises the new click.TooManyAttempts ClickException (exit code 1, pluralised message) when the limit is reached; argument validation; Option(prompt_max_attempts=...) forwards the limit.

| | |
|---|---|
| Repository | [pallets/click](https://github.com/pallets/click) |
| Base | `8.5.1` @ `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` |
| Category | feature · interactive-prompts · extend-existing-api |
| Interaction / rule type | stdin · retry-limit |
| Difficulty (heuristic) | easy |
| Feature tests (fail_to_pass) | 24 |
| Regression tests (pass_to_pass) | 2434 |
| Reference change | 88 lines added, 0 removed in `CHANGES.md`, `docs/prompts.md`, `src/click/__init__.py`, `src/click/core.py`, `src/click/exceptions.py`, `src/click/termui.py` |

## Requirements covered by the hidden tests

- **R1** — prompt(max_attempts=None) keeps unlimited behaviour
- **R2** — Invalid attempts: conversion UsageErrors and confirmation mismatches; blank re-asks excluded
- **R3** — Error line printed, then TooManyAttempts raised at the limit without re-asking
- **R4** — click.TooManyAttempts ClickException: attempts attribute, exit code 1, pluralised message
- **R5** — A valid answer within the limit is returned
- **R6** — max_attempts must be a positive int (not bool): ValueError before prompting
- **R7** — Option(prompt_max_attempts=...) forwards the limit to its prompt

## Layout

- `instruction.md`: the requirement document given to the agent.
- `environment/Dockerfile`: pallets/click at the base commit, test tooling pinned.
- `solution/solve.sh` + `solution/solution.patch`: reference implementation (oracle).
- `tests/test.sh`: verifier entrypoint; `tests/taskforge/grade.py` restores the
  pristine test suite, adds `tests/feature/*`, runs pytest with a pinned config
  and writes `/logs/verifier/reward.txt`.
- `tests/fail_to_pass.json` / `tests/pass_to_pass.json`: SWE-bench-style lists.

## Validate

```bash
harbor run -p . -a nop    -k 1 -o /tmp/harbor-nop    --no-delete -y   # expect 0.0
harbor run -p . -a oracle -k 1 -o /tmp/harbor-oracle --no-delete -y   # expect 1.0
```
