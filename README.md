# TaskForge — a Coding Task Factory for Harbor

**Innodata AI Hackathon · Track 1: Coding Task Factory**

TaskForge reads a real repository pinned at a release commit and produces
**feature-development tasks** for evaluating AI coding agents. Each task is a
complete [Harbor 0.25](https://www.harborframework.com/) package: requirement
document, reference solution, hidden fail-to-pass tests, a pass-to-pass
regression list and a Docker environment. No package is published until a
14-gate validation gauntlet accepts it. The gauntlet covers nop/oracle runs,
flake reruns, mutation testing, requirement traceability, a hidden-requirement
lint, an upstream novelty guard and a byte-for-byte determinism check.

Repository: **[pallets/click](https://github.com/pallets/click)** at release
**8.5.1**, commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`. All 2,434 existing
tests pass there, in three identical Docker runs with networking disabled.

## Results at a glance

| Task | What the agent must build | Subsystem | F2P | P2P | Harbor nop | Harbor oracle | Mutation score |
|---|---|---|---|---|---|---|---|
| [`click-command-aliases`](tasks/click/click-command-aliases) | Command aliases: resolution, canonical names, help listing, atomic conflict detection, typo suggestions | command dispatch | 31 | 2434 | **0.0** | **1.0** | 98% |
| [`click-duration-type`](tasks/click/click-duration-type) | `click.Duration` type: a strict `1h30m` grammar, bounds, overflow handling, type inference | parameter types | 68 | 2434 | **0.0** | **1.0** | 98% |
| [`click-option-constraints`](tasks/click/click-option-constraints) | `conflicts_with` / `requires` checks based on where each value came from | parameter validation | 28 | 2434 | **0.0** | **1.0** | 100% |
| [`click-response-files`](tasks/click/click-response-files) | `@file` response files: nesting, cycle detection, escapes, `--` | argument preprocessing | 28 | 2434 | **0.0** | **1.0** | 100% |
| [`click-prompt-attempts`](tasks/click/click-prompt-attempts) | `prompt(max_attempts=...)` and a new `TooManyAttempts` error | interactive prompts | 24 | 2434 | **0.0** | **1.0** | 100% |

The Harbor columns are real `harbor run -a nop|oracle -k 1 --no-delete -y`
jobs, and `harbor lint` is clean for every task. The five tasks use five
different subsystems, interactions and rule types. Full evidence:
[`evidence/REPORT.md`](evidence/REPORT.md) and
[`evidence/dashboard.html`](evidence/dashboard.html).

## Hackathon deliverables map

| Deliverable | Where |
|---|---|
| Runnable source code + setup/run instructions | `src/taskforge/`, [Quickstart](#quickstart), `Makefile`, `Dockerfile` |
| Sample outputs (task packages tied to the base commit) | [`tasks/click/`](tasks/click) (Harbor packages), [`blueprints/click/`](blueprints/click) (generator output) |
| Validation evidence (logs, metrics, failure cases, manual fixes, mutation testing) | [`evidence/`](evidence): `REPORT.md`, `dashboard.html`, per-task `validation.json`, `mutation.json`, `harbor.json`, Harbor trial logs, [`HARDENING.md`](evidence/click/HARDENING.md) |
| Technical explanation | [`docs/TECHNICAL_EXPLANATION.md`](docs/TECHNICAL_EXPLANATION.md) |
| Walkthrough demo | [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md) (scene-by-scene script for the video) |

## How it works

```mermaid
flowchart LR
  A[Repo profile<br/>configs/click.toml] --> B[Baseline<br/>green base + P2P inventory]
  A --> C[Analyze<br/>public API map]
  C --> D[Ideate<br/>taxonomy-tagged proposals]
  D --> E[Screen + select<br/>novelty guard, farthest-first diversity]
  E --> F[Specify<br/>spec + instruction.md]
  F --> G[Implement<br/>edit blocks or Claude Code agent]
  G --> H[Hidden tests<br/>requirement-tagged]
  H --> I[Review + harden<br/>LLM judge, mutation-guided]
  I --> J[(Blueprint)]
  J --> K{Validation gauntlet<br/>14 gates}
  K -->|accepted| L[Harbor task package]
  K -->|rejected + feedback| G
  L --> M[harbor run nop / oracle]
  M --> N[Evidence report]
```

* **Generative half** (needs a model): ideate → specify → implement → test →
  review → harden. Every model call is checked by a deterministic gate, and
  failures are fed back into a bounded repair loop. Every call is recorded,
  so a run can be replayed without model access.
* **Deterministic half** (no model): the gauntlet, packaging, Harbor checks
  and the report. The contract between the two halves is the **blueprint**
  (`blueprints/<repo>/<task>/`), so judges can rebuild every package from the
  committed blueprints.

### The validation gauntlet

| Gate | What it proves |
|---|---|
| structure, patch | the blueprint is complete; the solution changes source files (never tests) and applies cleanly at the base commit |
| novelty | the feature's new public identifiers do not exist at the base commit or upstream (`origin/main`), so the task is not already solved upstream |
| traceability | every hidden test names the requirements it checks (`"""R2, R5: ..."""`), and every requirement has tests |
| instruction | the requirement document is complete, names every requirement, and leaks neither tests nor solution code |
| hidden-reqs | every message a test asserts is specified by the instruction (literally or as a `<placeholder>` template) or is existing click behaviour |
| oracle-staging / nop-staging | finds the feature test ids. With the solution they all pass; without it they fail. Tests that already pass at base become pass_to_pass guards |
| package | writes the Harbor task directory deterministically |
| nop / oracle | the packaged verifier scores **0.0** on the untouched repository and **1.0** after `solution/solve.sh` |
| flake | 3 oracle runs and 2 nop runs produce identical per-test outcomes for all ~2,460 graded tests |
| determinism | repackaging is byte-identical (SHA-256 of the tree) |
| mutation | mutants placed only on the lines the solution adds are killed by the graded tests (threshold 70%) |

### Grading (inside the container)

`tests/test.sh` runs `tests/taskforge/grade.py` with the system Python, so a
broken project virtualenv still gets a grade (0.0) rather than a crash:

1. Restore every tracked file under `tests/` from the base commit, delete untracked test files and stray `conftest.py` files (anti-tamper).
2. Copy the hidden feature tests in.
3. Run pytest with a **pinned config** (`-c tests/taskforge/pytest.ini --rootdir /app --confcutdir /app --continue-on-collection-errors`), a per-test timeout (SIGALRM), and a plugin that streams every outcome to JSON lines.
4. Reward: **0.0 if any pass_to_pass test does not pass; otherwise passed F2P / total F2P.** The grader writes `/logs/verifier/reward.txt` plus `grading.json` with every per-test outcome.

## Quickstart

Requirements: Python ≥ 3.11, git, Docker (daemon running). On Windows, run
everything inside WSL2 (Ubuntu) with Docker Desktop's WSL integration turned on.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[harbor,dev]"            # installs harbor==0.25.*
taskforge doctor                           # python, git, docker, harbor, model access

# Rebuild and prove the five committed tasks (no model needed)
taskforge baseline     --profile configs/click.toml   # verify the base commit, build the P2P inventory (Docker)
taskforge build        --profile configs/click.toml   # gauntlet + Harbor packages -> tasks/click/*
taskforge harbor-check --profile configs/click.toml   # real `harbor run` nop/oracle + `harbor lint`
taskforge report       --profile configs/click.toml   # evidence/REPORT.md + dashboard.html
```

Or validate one package by hand, exactly as the hackathon describes:

```bash
harbor run -p tasks/click/click-duration-type -a nop    -k 1 -o /tmp/nop    --no-delete -y   # 0.0
harbor run -p tasks/click/click-duration-type -a oracle -k 1 -o /tmp/oracle --no-delete -y   # 1.0
```

### Generating new tasks automatically

```bash
export ANTHROPIC_API_KEY=...                       # or use your Claude Code login (--llm claude-code)
taskforge run --profile configs/click.toml --llm anthropic --model claude-opus-5-5 --select 5

# DeepSeek V4.1 Flash on Nebius Token Factory (OpenAI-compatible API).
# It is a reasoning model: requests start at 65,536 output tokens and double
# automatically if the reasoning trace leaves the answer empty.
export NEBIUS_API_KEY=...
taskforge run --profile configs/click.toml --llm nebius --select 2
# optional: TASKFORGE_REASONING_EFFORT=low for faster, cheaper runs

# any other OpenAI-compatible endpoint (OpenAI, OpenRouter, vLLM, Ollama, ...)
taskforge run --profile configs/click.toml --llm openai \
  --base-url https://<host>/v1 --api-key-env MY_KEY_VAR --model <model-id>

# or step by step
taskforge ideate   --profile configs/click.toml --llm anthropic --count 12 --select 5
taskforge generate --profile configs/click.toml --llm anthropic --run-id <id>        # edit-block mode
taskforge generate --profile configs/click.toml --llm claude-code --agent --run-id <id>  # Claude Code works in a worktree

# replay a recorded run byte-for-byte, without model access
taskforge generate --profile configs/click.toml --llm replay \
  --transcript .taskforge/click/runs/<id>/llm --run-id <id>
```

`make test` runs TaskForge's own test suite (23 tests). It includes a full
generation run with a replayed model: the model returns a broken edit, the
pipeline asks it to repair the edit, then validates, mutation-tests and accepts
the task.

### Standardized Docker environment

```bash
docker build -t taskforge-runner .
docker run --rm -it -v /var/run/docker.sock:/var/run/docker.sock \
  -v "$PWD":"$PWD" -w "$PWD" taskforge-runner make reproduce
```

The working directory is mounted at the same path because Harbor bind-mounts
trial directories into task containers through the host's Docker daemon.

## Repository layout

```
configs/click.toml            repository profile (the only repo-specific input)
src/taskforge/                the factory
  generate.py                 ideate → specify → implement → test → review → harden
  llm/                        Anthropic API, OpenAI-compatible (Nebius/DeepSeek), Claude Code CLI, replay
  validate.py                 the 14-gate gauntlet
  runners.py                  local (worktree + venv) and Docker verifier backends
  mutation.py                 patch-scoped AST mutation testing
  lints.py                    traceability, instruction quality, hidden requirements, hygiene
  novelty.py taxonomy.py      upstream novelty guard; variation metrics + diverse selection
  package.py harbor.py        Harbor packaging; harbor run/lint wrapper
  templates/verifier/         grade.py, pytest plugin, test.sh (copied into every task)
  prompts/                    every prompt the generator uses
blueprints/click/<task>/      generator output: spec, instruction, solution.patch, hidden tests, provenance
tasks/click/<task>/           Harbor task packages (instruction.md, task.toml, environment/, solution/, tests/)
evidence/                     baseline, per-task validation + mutation + Harbor results, REPORT.md, dashboard
docs/                         technical explanation, demo script
tests/                        TaskForge's own tests
```

## Task package layout

```
tasks/click/click-duration-type/
├── instruction.md            the only file the agent sees
├── task.toml                 schema 1.4; [metadata] repo, base_commit (40 chars), license, taxonomy, counts
├── README.md                 reviewer notes (not shown to the agent)
├── environment/Dockerfile    ubuntu:24.04 + click fetched at base_commit only (depth 1), pinned test deps
├── solution/solve.sh         git apply solution.patch (oracle)
├── solution/solution.patch
└── tests/
    ├── test.sh               Harbor verifier entrypoint
    ├── fail_to_pass.json     SWE-bench style
    ├── pass_to_pass.json
    ├── feature/test_taskforge_duration_type.py
    └── taskforge/            grade.py, pytest plugin, pinned pytest.ini, config.json
```

## Models and tools (declared)

| Use | Tool / model |
|---|---|
| Task generation (default) | Claude Opus 5.5 (`claude-opus-5-5`) through the Anthropic Messages API |
| Task generation (alternative) | DeepSeek V4.1 Flash (`deepseek-ai/DeepSeek-V4.1-Flash-1017-fast`) on Nebius Token Factory through its OpenAI-compatible API (`--llm nebius`) |
| Agentic generation (optional) | Claude Code CLI (`claude -p`, headless, edit permissions in a git worktree) |
| Instruction review / repair loops | same model as generation (configurable with `--model`) |
| The five sample tasks | written in an agent session by Claude Opus 5.5 playing the generator role, then captured with `taskforge capture` and validated by the pipeline (see [docs/TECHNICAL_EXPLANATION.md](docs/TECHNICAL_EXPLANATION.md#how-the-sample-tasks-were-produced)) |
| Evaluation harness | Harbor 0.25.0, Docker, pytest 9.0.2 (pinned from click's `uv.lock`) |

## License

TaskForge is MIT licensed. Task content derived from click (solution patches,
tests built on click's fixtures) is under click's BSD-3-Clause license, which
every `task.toml` records.
