# 24-bit color support in style and secho

> Reviewer notes. This file is not shown to the agent; the agent only sees
> `instruction.md`.

click.style() and click.secho() accept exact 24-bit colors for fg and bg: a 3-item tuple/list of ints in [0,255] or a case-insensitive '#RRGGBB' string, emitting ESC[38;2;R;G;Bm for foreground and ESC[48;2;R;G;Bm for background. Malformed values raise ValueError naming the value, and every existing color form, flag and reset behavior stays byte-for-byte identical.

| | |
|---|---|
| Repository | [pallets/click](https://github.com/pallets/click) |
| Base | `8.5.1` @ `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` |
| Category | feature · terminal-output · extend-existing-api |
| Interaction / rule type | stdout-stderr · formatting |
| Difficulty (heuristic) | medium |
| Feature tests (fail_to_pass) | 40 |
| Regression tests (pass_to_pass) | 2434 |
| Reference change | 32 lines added, 8 removed in `src/click/termui.py` |

## Requirements covered by the hidden tests

- **R1** — RGB color inputs for fg and bg
- **R2** — 24-bit escape sequences
- **R3** — Invalid color values raise ValueError
- **R4** — Existing color forms unchanged
- **R5** — Ordering and combination with style flags
- **R6** — secho forwarding and unstyle stripping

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
