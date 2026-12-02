# TaskForge evidence report — pallets/click

Generated 2026-12-02T17:05:21+0530 by TaskForge 1.0.0.

## Baseline

- Base: `8.5.1` @ `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`
- Collected tests: 2459 · pass_to_pass: **2434** · skipped/xfail: 25 · flaky: 0 · failing at base: 0
- All existing tests pass at the base commit: **True** (3 runs on the `docker` backend, networking disabled)

## Validation matrix

| Task | Difficulty | F2P | P2P | Gauntlet nop | Gauntlet oracle | Harbor nop | Harbor oracle | harbor lint | Flake | Mutation | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `click-command-aliases` | hard | 31 | 2434 | 0.0 | 1.0 | 0.0 | 1.0 | ✅ | pass | 98% (42/43) | **accepted** |
| `click-duration-type` | medium | 68 | 2434 | 0.0 | 1.0 | 0.0 | 1.0 | ✅ | pass | 98% (52/53) | **accepted** |
| `click-option-constraints` | medium | 28 | 2434 | 0.0 | 1.0 | 0.0 | 1.0 | ✅ | pass | 100% (29/29) | **accepted** |
| `click-prompt-attempts` | easy | 24 | 2434 | 0.0 | 1.0 | 0.0 | 1.0 | ✅ | pass | 100% (19/19) | **accepted** |
| `click-response-files` | medium | 28 | 2434 | 0.0 | 1.0 | 0.0 | 1.0 | ✅ | pass | 100% (32/32) | **accepted** |

Expected: nop = 0.0 (feature tests fail, regressions pass), oracle = 1.0 (everything passes).
Gauntlet runs use TaskForge's Docker backend (the task's own Dockerfile, `--network none`);
Harbor runs are real `harbor run -a nop|oracle -k 1 --no-delete -y` jobs.

## Gates per task

| Task | structure | patch | novelty | traceability | instruction | hidden-reqs | oracle-staging | nop-staging | package | nop | oracle | flake | determinism | mutation |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `click-command-aliases` | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass |
| `click-duration-type` | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass |
| `click-option-constraints` | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass |
| `click-prompt-attempts` | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass |
| `click-response-files` | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass |

## Task variation

| Task | Subsystem | Change kind | Interaction | Rule type | Source files | Requirements |
|---|---|---|---|---|---|---|
| `click-command-aliases` | command-dispatch | extend-existing-api | command-resolution | name-resolution | `core.py` | 10 |
| `click-duration-type` | parameter-types | new-public-api | value-conversion | parsing-grammar | `__init__.py`, `types.py` | 10 |
| `click-option-constraints` | parameter-validation | extend-existing-api | parameter-sources | cross-parameter-validation | `core.py` | 10 |
| `click-prompt-attempts` | interactive-prompts | extend-existing-api | stdin | retry-limit | `__init__.py`, `core.py`, `exceptions.py`, `termui.py` | 7 |
| `click-response-files` | argument-preprocessing | new-public-api | filesystem | input-expansion | `core.py` | 10 |

Distinct values per axis: subsystem 5/5, change_kind 2/5, interaction 5/5, rule_type 5/5.
Minimum pairwise distance 0.726 (closest pair: click-command-aliases / click-option-constraints); highest requirement-text similarity 0.087.

| Pair | Axis distance | Text distance | File distance | Total |
|---|---|---|---|---|
| click-command-aliases / click-duration-type | 1.0 | 0.984 | 1.0 | 0.995 |
| click-command-aliases / click-option-constraints | 0.9 | 0.919 | 0.0 | 0.726 |
| click-command-aliases / click-prompt-attempts | 0.9 | 0.991 | 0.75 | 0.897 |
| click-command-aliases / click-response-files | 1.0 | 0.969 | 0.0 | 0.791 |
| click-duration-type / click-option-constraints | 1.0 | 0.913 | 1.0 | 0.974 |
| click-duration-type / click-prompt-attempts | 1.0 | 0.965 | 0.8 | 0.95 |
| click-duration-type / click-response-files | 0.9 | 0.962 | 1.0 | 0.939 |
| click-option-constraints / click-prompt-attempts | 0.9 | 0.94 | 0.75 | 0.882 |
| click-option-constraints / click-response-files | 1.0 | 0.924 | 0.0 | 0.777 |
| click-prompt-attempts / click-response-files | 1.0 | 0.949 | 0.75 | 0.935 |

## Surviving mutants

- `click-command-aliases` core:2201:11:boolop-swap: `cmd is not None and cmd_name not in self.commands` → `(cmd is not None or cmd_name not in self.commands)`
- `click-duration-type` types:671:21:int-change: `1` → `2`

## Reproduce

```bash
taskforge baseline     --profile configs/click.toml          # green base + pass_to_pass inventory
taskforge build        --profile configs/click.toml          # gauntlet + packages
taskforge harbor-check --profile configs/click.toml          # real harbor nop/oracle
taskforge report       --profile configs/click.toml
```
