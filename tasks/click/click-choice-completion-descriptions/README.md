# Choice completion descriptions

> Reviewer notes. This file is not shown to the agent; the agent only sees
> `instruction.md`.

Add an optional completion_help mapping to click.Choice so shell completions can show a description for each choice value without changing parsing, validation, metavars, or help output.

| | |
|---|---|
| Repository | [pallets/click](https://github.com/pallets/click) |
| Base | `8.5.1` @ `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` |
| Category | feature · shell-completion · extend-existing-api |
| Interaction / rule type | shell-integration · formatting |
| Difficulty (heuristic) | medium |
| Feature tests (fail_to_pass) | 45 |
| Regression tests (pass_to_pass) | 2434 |
| Reference change | 54 lines added, 8 removed in `src/click/types.py` |

## Requirements covered by the hidden tests

- **R1** — Add the completion_help parameter
- **R2** — Validate completion_help entries
- **R3** — Attach descriptions to shell completion items
- **R4** — Choices without descriptions are unchanged
- **R5** — Look up help by original choice
- **R6** — No other Choice behavior changes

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
