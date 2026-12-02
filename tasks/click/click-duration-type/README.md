# A Duration parameter type for Click

> Reviewer notes. This file is not shown to the agent; the agent only sees
> `instruction.md`.

New click.Duration ParamType converting strings such as '1h30m', '2d 4h' or '500ms' into datetime.timedelta, with a strict grammar (ordered, unique, case-insensitive units), plain seconds, Python value handling, inclusive bounds, overflow handling, CLI integration and type inference from timedelta.

| | |
|---|---|
| Repository | [pallets/click](https://github.com/pallets/click) |
| Base | `8.5.1` @ `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` |
| Category | feature · parameter-types · new-public-api |
| Interaction / rule type | value-conversion · parsing-grammar |
| Difficulty (heuristic) | medium |
| Feature tests (fail_to_pass) | 68 |
| Regression tests (pass_to_pass) | 2434 |
| Reference change | 196 lines added, 0 removed in `CHANGES.md`, `docs/api.md`, `docs/parameter-types.md`, `src/click/__init__.py`, `src/click/types.py` |

## Requirements covered by the hidden tests

- **R1** — click.Duration / click.types.Duration ParamType named 'duration' with min/max
- **R2** — Component grammar: number+unit (w, d, h, m, s, ms), case-insensitive, summed, whitespace-separated
- **R3** — A plain number is seconds
- **R4** — Invalid strings, repeated or out-of-order units fail with the exact message
- **R5** — timedelta passthrough; numbers are seconds; negatives, bools, other types invalid
- **R6** — Inclusive min/max bounds with exact messages for every input kind
- **R7** — Unrepresentable values fail with 'is out of range.'
- **R8** — CLI integration: command line, env vars, defaults, prompts, usage errors, DURATION metavar
- **R9** — type=timedelta and timedelta defaults infer Duration
- **R10** — to_info_dict reports min and max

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
