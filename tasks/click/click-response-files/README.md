# Response files (@file arguments)

> Reviewer notes. This file is not shown to the agent; the agent only sees
> `instruction.md`.

Opt-in response_file_prefix context setting: the top-level context replaces prefixed arguments with the lines of the named UTF-8 file (trimmed, comments and blanks skipped, never split), recursively with cycle detection, doubled-prefix escapes, '--' ending expansion, clear usage errors, and no expansion during resilient parsing.

| | |
|---|---|
| Repository | [pallets/click](https://github.com/pallets/click) |
| Base | `8.5.1` @ `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` |
| Category | feature · argument-preprocessing · new-public-api |
| Interaction / rule type | filesystem · input-expansion |
| Difficulty (heuristic) | medium |
| Feature tests (fail_to_pass) | 28 |
| Regression tests (pass_to_pass) | 2434 |
| Reference change | 137 lines added, 0 removed in `CHANGES.md`, `docs/advanced.md`, `src/click/core.py` |

## Requirements covered by the hidden tests

- **R1** — Context(response_file_prefix=None) setting, opt-in, any prefix string
- **R2** — Expanded once on the top-level context in make_context; subcommand settings ignored
- **R3** — Prefixed arguments are replaced in place by the file's arguments
- **R4** — UTF-8, one trimmed argument per line, blank and # lines skipped, no splitting
- **R5** — Nested files; relative paths resolve against the working directory
- **R6** — Recursive inclusion is a usage error naming the path as written
- **R7** — Doubled prefix escapes; the bare prefix is kept
- **R8** — A '--' from the command line or a file ends expansion
- **R9** — Unreadable files are usage errors with 'Could not read response file' message
- **R10** — No expansion during resilient parsing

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
