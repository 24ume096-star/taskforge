# Command aliases for Click groups

> Reviewer notes. This file is not shown to the agent; the agent only sees
> `instruction.md`.

Commands declare alternative names (aliases). Groups resolve aliases to the command, keep reporting the registered name, list aliases in help, reject conflicting registrations atomically, release aliases when a command is replaced, and include aliases in typo suggestions.

| | |
|---|---|
| Repository | [pallets/click](https://github.com/pallets/click) |
| Base | `8.5.1` @ `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` |
| Category | feature · command-dispatch · extend-existing-api |
| Interaction / rule type | command-resolution · name-resolution |
| Difficulty (heuristic) | hard |
| Feature tests (fail_to_pass) | 31 |
| Regression tests (pass_to_pass) | 2434 |
| Reference change | 137 lines added, 6 removed in `CHANGES.md`, `docs/commands-and-groups.md`, `src/click/core.py` |

## Requirements covered by the hidden tests

- **R1** — Command(aliases=...) stores a tuple; single string is one alias; decorators pass it through
- **R2** — A group runs the aliased command (nested groups, chain mode, hidden commands)
- **R3** — info_name and invoked_subcommand use the registered name
- **R4** — get_command resolves aliases; list_commands returns names only
- **R5** — Help lists 'name (alias, alias)' rows, aligned, no separate alias rows
- **R6** — Conflicting names/aliases raise ValueError with exact messages; registration is atomic
- **R7** — Replacing a command releases its aliases
- **R8** — Group(commands=...) registers aliases (list or mapping)
- **R9** — 'Did you mean' suggestions consider aliases
- **R10** — token_normalize_func applies to aliases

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
