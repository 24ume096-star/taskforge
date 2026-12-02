# Conflicting and required options (conflicts_with / requires)

> Reviewer notes. This file is not shown to the agent; the agent only sees
> `instruction.md`.

Options declare conflicts_with and requires by parameter name. After all parameters are processed, Click enforces them based on ParameterSource (anything but DEFAULT counts as set), in a defined order, with exact usage-error messages, TypeError for invalid declarations, and no checks during resilient parsing.

| | |
|---|---|
| Repository | [pallets/click](https://github.com/pallets/click) |
| Base | `8.5.1` @ `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` |
| Category | feature · parameter-validation · extend-existing-api |
| Interaction / rule type | parameter-sources · cross-parameter-validation |
| Difficulty (heuristic) | medium |
| Feature tests (fail_to_pass) | 28 |
| Regression tests (pass_to_pass) | 2434 |
| Reference change | 127 lines added, 0 removed in `CHANGES.md`, `docs/options.md`, `src/click/core.py` |

## Requirements covered by the hidden tests

- **R1** — Option(conflicts_with=..., requires=...) stored as tuples of parameter names
- **R2** — 'Set' means parameter source other than DEFAULT (command line, env, default_map, prompt)
- **R3** — conflicts_with violation is a UsageError naming the declaring option first
- **R4** — requires violation is a UsageError
- **R5** — Options named with Click's error hint ('-j' / '--json')
- **R6** — Checked after processing, in declaration order, conflicts before requires, first violation only
- **R7** — Eager --help/--version still work
- **R8** — Unknown names (incl. flags, arguments) raise TypeError with exact message
- **R9** — No checks during resilient parsing
- **R10** — Group options are checked before subcommands run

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
