# TaskForge: technical explanation

This document covers the design decisions, core assumptions, reused components,
model choices and task variation strategy behind TaskForge, as the hackathon
deliverables require.

## 1. Problem framing

A Track 1 submission is judged on three things:

1. **Implementation and repeatability.** The judges rerun the pipeline, so it
   has to be automated and reliable.
2. **Validity.** Every package must score nop = 0.0 and oracle = 1.0, and the
   test suite must hold up.
3. **Quality and novelty.** Features must be realistic, requirements clear,
   and the tasks meaningfully different from each other.

The hard part is not *producing* a package. A model can write a feature, a
patch and some tests in one call. The hard part is **knowing a package is
right**: that the tests check what the instruction says and nothing more,
catch wrong implementations, protect existing behaviour, give the same result
every run, and do not leak the answer. TaskForge is built around that problem.
Generation is cheap, verification is strict, and the two are separated by a
file-based contract, the blueprint.

## 2. Architecture

```
profile ──► baseline ──► analyze ──► ideate ──► screen/select ──► specify ──► implement ──► tests ──► review ──► harden
                │                                                                  │                                │
                ▼                                                                  ▼                                ▼
       pass_to_pass inventory                                               (repair loops fed by gates)        blueprint
                                                                                                                    │
     evidence/ ◄── report ◄── harbor-check ◄── package ◄── 14-gate validation gauntlet ◄────────────────────────────┘
```

### 2.1 The repository profile (`configs/click.toml`)

Everything repository-specific lives in one TOML file: URL, base tag and the
40-character commit, Docker base image and apt packages, exact pip pins, the
install command, the test directory, the pinned pytest configuration, the
source files to analyse, and the local fast-loop settings. The factory code has
no click-specific logic, so another Python/pytest repository only needs a new
profile. A non-Python repository additionally needs a test adapter, see §8.

### 2.2 Blueprints: the generative/deterministic contract

A blueprint (`blueprints/click/<task>/`) is everything a model produced for one
task:

- `spec.json`: requirements R1..Rn, taxonomy tags, public API, new identifiers;
- `instruction.md`: the requirement document;
- `solution.patch`: the reference implementation;
- `tests/test_taskforge_*.py`: the hidden feature tests;
- `provenance.json`: which generator and model produced it.

Everything after the blueprint is deterministic and runs without model access.
This split gives:

- **Repeatability for judges.** `taskforge build` turns the committed
  blueprints into byte-identical packages and re-proves them.
- **Pluggable generators.** The Anthropic API and any OpenAI-compatible endpoint
  such as Nebius Token Factory (edit blocks), Claude Code as an agent, replayed
  transcripts and a human (`taskforge capture`) all produce the same artifact
  and face the same gates.
- **Auditability.** A reviewer reads one directory per task.

### 2.3 Generation (`generate.py`, `prompts/`)

| Stage | Model output | Deterministic gate / feedback |
|---|---|---|
| ideate | JSON proposals tagged on 4 taxonomy axes, with new identifiers and touched files | taxonomy vocabulary check, upstream novelty guard, farthest-first diversity selection |
| specify | spec JSON + `<instruction>` | schema validation (requirement ids, taxonomy); retries with the error |
| implement | SEARCH/REPLACE edit blocks against the base commit | edits must apply (failures come back with the closest matching code); no test edits; **the whole existing suite must stay green** |
| tests | one test file, docstrings tagged `R<n>:` | the gauntlet's static and dynamic gates (traceability, oracle passes, nop fails, at least 5 F2P tests); failures go back to the model |
| review | LLM judge: "can these tests be passed from this instruction alone?" Every claim about today's behaviour must come as a probe: a snippet plus the result it claims | probes run on a clean worktree of the base commit (`grounding.py`); issues whose claims are false are dropped, and the measured results reach the revise step as facts |
| harden | new tests for surviving mutants, or a declaration that a mutant is equivalent | mutation testing reruns until the score passes the threshold |

**Agent mode** (`--llm claude-code --agent`): Claude Code runs headless in a git
worktree. It can read the code and edit it, and it runs the tests through a
narrow allow-list (`bash .taskforge/run-tests.sh`, `git diff`, `git status`). The
gauntlet's verdict is fed back with `--resume <session>`. This gives the
generator what an engineer has: the ability to run the code it writes.

**Execution-grounded review** (`grounding.py`). A reviewer model can be wrong
about the code it reviews. In the live DeepSeek run it claimed that click 8.5.1
renders `fg=True` as palette colour 1; in fact it raises `ValueError`. The revise
stage then wrote "bool is newly rejected" into an instruction (see §7). So a
claim about current behaviour is now treated as a hypothesis to test: the
reviewer attaches `base_claims` (`{"code": "import click; click.style('x', fg=True)",
"expect": "'\\x1b[38;5;1mx\\x1b[0m'"}`), TaskForge evaluates each snippet in a
subprocess on the base commit, and compares the result (a value repr, or
exception type and message, with superclasses accepted). A contradicted claim
drops its issue; a claim that cannot be judged (an unparsable expectation, a
probe that does not run) never drops anything. The reviser is told every
measured result and must describe existing behaviour as existing.

**Record and replay.** `CallRecorder` stores every call (prompt, response,
usage, model) as numbered JSON. `ReplayClient` serves those responses again in
order, per stage, so a generation run can be reproduced without model access.
TaskForge's own test suite uses this: a recorded transcript first returns a
broken edit, the pipeline repairs it, and the task is then validated,
mutation-tested and accepted.

### 2.4 The validation gauntlet (`validate.py`)

There are 14 gates in fixed order. Each gate stores its status, detail and data
in `evidence/click/<task>/validation.json`:

1. **structure**: complete, well-formed blueprint.
2. **patch**: touches source and never tests; `git apply --check` at base.
3. **novelty**, two independent checks. *Names*: new identifiers must be
   absent at base *and* upstream (`origin/main`, fetched at run time). If an
   identifier exists upstream but not at base, the feature was added later, so
   a task built on it could be solved by copying upstream code, and it is
   rejected. *Behaviour* (decided after nop-staging, once the fail_to_pass ids
   are known): the hidden tests are copied into a worktree of `origin/main`
   and run against its source. If at least half of the fail_to_pass tests pass
   there, upstream already has the feature under some name, and the task is
   rejected; if some pass, the gate warns. This also decides features that add
   no new name, such as a new accepted value format. For all seven click tasks,
   **0 fail_to_pass tests pass on upstream `main`**.
4. **traceability**: test ↔ requirement coverage from docstring tags.
5. **instruction**: title, a Requirements section, every requirement id
   present, no mention of hidden tests or grading files, no copied solution
   lines.
6. **hidden-reqs**: every string a test asserts must be explained by the
   instruction, either verbatim, as a `<placeholder>` message template, or by
   word coverage. It may instead be existing behaviour of the base repository,
   or text the test's own command prints. This catches the most common defect
   of generated benchmark tasks: tests that check details the task never
   specified.
7. **oracle-staging**: a draft package with the solution applied, used to
   discover the feature test ids. All of them, and all 2,434 regression tests,
   must pass.
8. **nop-staging**: feature tests must fail without the solution. A test that
   already passes at base checks existing behaviour, so it is demoted to a
   pass_to_pass guard instead of breaking nop = 0.0. At least 5 F2P tests are
   required.
9. **package**: writes the final Harbor directory.
10. **nop**: the packaged verifier on the untouched repo scores exactly **0.0**.
11. **oracle**: after `solution/solve.sh` it scores exactly **1.0**.
12. **flake**: two more oracle runs and one more nop run. Per-test outcomes of
    all ~2,460 graded tests must be identical.
13. **determinism**: repackaging produces a tree with the same SHA-256.
14. **mutation**: see §2.6.

The dynamic gates run on either backend (`runners.py`):

- **Docker backend** (default for `build`): builds the task's own Dockerfile
  and runs `tests/test.sh` in a fresh container with **`--network none`**,
  copying `tests/` and `solution/` in with `docker cp` the way Harbor uploads
  them. This proves the verifier never needs the network.
- **Local backend**: a git worktree plus a virtualenv with the same pins, used
  for the fast generation loop and for mutation testing. The baseline
  inventories from the two backends were identical (2,434 tests).

`taskforge harbor-check` then runs the real `harbor run -a nop` /
`-a oracle` and `harbor lint` on every package. The evidence stores Harbor's
trial `result.json`, `reward.txt` and verifier stdout.

### 2.5 Grading design (`templates/verifier/grade.py`)

- **Reward rule**, as the guide specifies: any regression failure gives 0.0;
  otherwise the reward is passed F2P / total F2P. Partial credit is real: a
  half-working implementation scores, for example, 0.5. TaskForge's tests
  check this on a toy repository.
- **The grader runs on the system Python**, not the project virtualenv the
  agent may have broken. Once pytest starts, a reward is always written, so an
  implementation that cannot even be imported scores 0.0 rather than null.
  "No reward" (null) is reserved for an unusable environment, matching the
  guide's definition of null as an environmental crash.
- **Anti-tamper**: before running, the grader restores the base commit's
  `tests/` and removes untracked test files and stray `conftest.py` files.
  pytest runs with a pinned ini (`-c`), so editing `pyproject.toml` cannot
  weaken `filterwarnings = error` or `addopts`. This works because
  `--rootdir/--confcutdir /app` keep node ids and click's own conftest intact.
- **Robustness**: `--continue-on-collection-errors` (one broken test file must
  not hide all regressions); a per-test SIGALRM timeout raising a
  `BaseException` subclass (code under test cannot swallow it); results are
  streamed as JSON lines and flushed per test, so a killed run still grades.
- **Leakage**: the environment fetches only the base commit
  (`git fetch --depth 1 origin <sha>`) and removes the remote, so later
  upstream history is not in the image. Hidden tests reach the container only
  at verification time, which Harbor uploads after the agent finishes.

### 2.6 Mutation testing (`mutation.py`)

The hackathon recommends mutation testing: show that tests detect deliberately
broken implementations. TaskForge mutates **only the lines the reference
solution adds**, so the score measures the feature tests, not click's existing
suite. The operators are single AST edits:

- flip a comparison;
- swap `and`/`or`;
- negate a condition or drop a `not`;
- change an int/float/bool constant;
- swap `+`/`-`, or `+=`/`-=`;
- `return None`;
- delete a `raise` or a call statement;
- `break`↔`continue`.

Docstrings, annotations and f-string parts are skipped. Mutants that do not
compile are discarded, duplicates are removed, and a deterministic, evenly
spread sample is capped at 80.

Each mutant first runs only the hidden feature tests (fast). Survivors then get
the full grading suite, so a mutant caught only by the regression tests still
counts as killed: the task's grade would be 0.0 for it. The report gives both
the overall score and the feature-tests-only score. Survivors go into the
`harden` stage, or to a human, and are documented. The three remaining
survivors across all seven tasks are equivalent mutants, explained in
[`evidence/click/HARDENING.md`](../evidence/click/HARDENING.md).

### 2.7 Determinism and repeatability

Packages contain no timestamps, and JSON is written sorted, so
`content_sha256` is stable. The gauntlet re-packages and compares hashes.
Timestamps and run data live only in `evidence/`. The pipeline core uses only
the standard library, plus Harbor for the Harbor checks. Test tooling is pinned
to click's own `uv.lock` (pytest 9.0.2, pluggy 1.6.0, iniconfig 2.3.0,
packaging 26.0, pygments 2.20.0, flit_core 3.12.0). `harbor lint`'s
unpinned-dependency rule therefore passes.

## 3. Core assumptions

- **Base commit**: the latest stable release tag, `8.5.1`
  (`cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`). The guide prefers a release
  tag; this one is recent, and its full suite passes (2,434 passed, 24 skipped,
  1 xfail, 31,000 stress tests deselected by click's own `addopts`).
- **pass_to_pass** is the full set of tests that pass at base in the task's
  Docker image, consistently across three runs: 2,434 tests, none flaky, none
  failing. Regression protection is therefore the entire suite, not a sample.
- **Shared verifier mode.** SWE-style grading needs the agent's working tree,
  so the verifier runs in the agent's container (Harbor's default for
  single-step tasks). `harbor lint`'s optional `shared-verifier` advisory is
  acknowledged in `task.toml` (`[metadata.harbor.lint] ignore`), and the
  anti-tamper restore covers the risk that advisory points at.
- **Agents run as root.** Harbor's `root-agent` lint rule is opt-in. The tasks
  do not depend on the user.
- **Base image `ubuntu:24.04`** (Harbor's own task template default), with
  Python 3.12 from Ubuntu, a virtualenv at `/opt/venv`, and `less` installed
  because 24 click pager tests need it.
- **Feature, not fix.** Every task adds behaviour. Existing behaviour stays
  unchanged unless a requirement says otherwise, and the whole existing suite
  guards that.

## 4. Reused components

| Component | Used for |
|---|---|
| Harbor 0.25.0 | task format (schema 1.4), `harbor run` nop/oracle, `harbor lint`; its `TaskConfig` model also validates our `task.toml` in TaskForge's tests |
| click's own test suite and fixtures | pass_to_pass; the hidden tests use click's `runner` fixture and conventions |
| pytest 9.0.2 | the test runner, plus a small TaskForge plugin for streaming results and timeouts |
| git worktrees | cheap isolated checkouts for generation, validation and mutation |
| Python `ast`, `difflib`, `tomllib`, `urllib` | mutation, edit matching, profiles, API client: no third-party dependencies in the core |
| Docker / BuildKit | task environments and network-isolated verification |
| Anthropic Messages API, OpenAI-compatible Chat Completions (Nebius Token Factory), Claude Code CLI | generation backends |

## 5. Model choices

- **Default generator: Claude Opus 5.5 (`claude-opus-5-5`)** through the
  Messages API with streaming. Task generation is long-horizon coding work:
  reading a 3,800-line module, writing a correct patch, and writing precise
  tests and specs. Its 1M-token context fits whole modules, so `specify` and
  `implement` prompts include the full relevant source files rather than
  excerpts. `--model` switches to Sonnet 5.5 for cheaper runs, or Fable 5.2
  for harder repositories.
- **Alternative: DeepSeek V4.1 Flash on Nebius Token Factory** (`--llm nebius`,
  model `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast`) through the OpenAI-compatible
  Chat Completions API. It is fast and cheap. The gates do not change with the
  model, so a weaker model costs more repair rounds, not weaker packages.
  Reasoning output (`reasoning_content`, `<think>` blocks) is removed before any
  parsing. Reasoning models spend `max_tokens` on their trace first, so the
  preset starts every request at 65,536 tokens and doubles the budget (up to
  262,144) when a reply comes back empty with `finish_reason=length`. A budget
  the server rejects is lowered automatically. Ideation also keeps the complete
  proposals of a reply that was cut off, and asks for fewer proposals on retry.
  In the live run it produced two accepted tasks from 11 calls (78k input and
  199k output tokens, about 700k characters of reasoning) in about 14 minutes,
  with one automatic test repair. Its one defect, a false claim from the
  review stage, led to the grounded review above.
- **Agent mode with Claude Code.** Implementing and testing is better done by
  an agent that can run the tests than by a single completion. This also
  matches the organiser-provided Claude Code subscriptions.
- **Same model for review.** The review step asks a different question ("can
  these tests be passed from this instruction alone?"), and its output is
  checked by deterministic gates anyway.
- **No model in the verification path.** Every accept/reject decision is
  deterministic.

## 6. Task variation strategy

The guide requires 5 tasks that differ in behaviour, rules or interactions,
not in wording. TaskForge makes variation measurable:

1. **A taxonomy with four axes and fixed vocabularies** (`taxonomy.py`):
   subsystem (10 values), change kind (3), interaction (8), rule type (7).
   Ideation must tag every proposal, and invalid tags are rejected.
2. **Distance** between two tasks =
   0.5 × weighted axis disagreement
   + 0.3 × (1 − Jaccard of requirement vocabularies)
   + 0.2 × (1 − Jaccard of touched source files).
3. **Farthest-first selection**: each new task maximises its minimum distance
   to the tasks already chosen, including the committed ones, so the factory
   keeps producing *new kinds* of tasks.
4. **A variation report** in the evidence: a pairwise distance matrix, the
   minimum distance, and distinct values per axis.

This submission contains seven tasks, two more than required: the five from
the agent session and the two that the fully automatic run added (§7). For
all seven:

- subsystem and interaction are **all distinct (7/7)**; rule type has 6
  distinct values (truecolor and choice completion are both formatting rules,
  in different subsystems: terminal output and shell completion);
- the highest requirement-text similarity between any two tasks is **0.111**;
- the minimum pairwise distance is **0.73**. The closest pair is aliases vs.
  constraints: both edit `core.py`, but one is name resolution in groups and
  the other is cross-parameter validation.

Selection is visible in the live run: DeepSeek proposed six features, all six
passed screening, and farthest-first selection against the five committed
tasks skipped a default subcommand for groups (command dispatch, like aliases),
an `Enum` parameter type (parameter types, like duration) and per-option value
count limits (parameter validation, like constraints).

| Task | Behaviour | Rules that make it non-trivial | Interaction |
|---|---|---|---|
| command-aliases | dispatch to a command by alternative names | canonical name stays authoritative; atomic conflict detection with exact messages; replacement releases aliases; own-name alias ignored; help label truncation; suggestions include aliases; normalisation | command resolution, help output |
| duration-type | new value type | strict grammar (ordered, unique, case-insensitive units, `ms` ≠ `m`+`s`); plain seconds; NaN/negatives/bools rejected; inclusive bounds; overflow; inference from `timedelta` | value conversion |
| option-constraints | cross-parameter validation | "set" defined by `ParameterSource` (env, default_map and prompt count; defaults do not; `--no-flag` counts); check order; eager `--help`; TypeError for bad declarations; resilient parsing | parameter sources |
| response-files | argument preprocessing | per-line format, comments, nesting relative to cwd, cycle detection, escapes, `--` ends expansion (even from a file), errors, top-level only | filesystem |
| prompt-attempts | retry policy | what counts as an attempt (conversion errors and confirmation mismatches, not blank re-asks); exact abort timing; new exception with plural-aware message; validation; Option forwarding | stdin |
| truecolor-style-support | new accepted value format | `#rrggbb` decoded to the same components as an `(R, G, B)` triple; named colours matched first; malformed strings (no `#`, 3 or 8 digits, whitespace, trailing newline) keep raising the exact `Unknown color` error; escape order with style flags; `secho`/`unstyle` | stdout |
| choice-completion-descriptions | completion metadata | descriptions keyed by the *original* choice, not its normalized form; validation order (key before value, mapping order); shallow copy; empty description ≠ none; parsing, help, `to_info_dict` and `repr` unchanged | shell completion |

## 7. How the sample tasks were produced

**Five tasks from an agent session.** `click-command-aliases`,
`click-duration-type`, `click-option-constraints`, `click-response-files` and
`click-prompt-attempts` were produced in an agent session where **Claude Opus
5.5 played the generator role**. It picked five features across the taxonomy,
implemented each in an isolated worktree at the base commit, wrote the hidden
tests and the instruction, and captured them with `taskforge capture`
(`provenance.json` records this). Everything downstream ran through the
automated pipeline: the gauntlet (Docker backend), mutation testing, packaging,
real Harbor runs and the report.

**Two tasks from a fully automatic run.** `click-truecolor-style-support` and
`click-choice-completion-descriptions` were generated end to end by
`taskforge run --llm nebius` with **DeepSeek V4.1 Flash** on the author's
laptop. Every call is in
[`evidence/click/live-run-nebius/`](../evidence/click/live-run-nebius):

| Time (UTC) | Step | Outcome |
|---|---|---|
| 13:00 | ideate (1 call, 34 s) | 6 proposals, all pass screening; farthest-first picks truecolor and choice completion |
| 13:03 | truecolor: specify, implement | 6 requirements; 5 edit blocks applied, existing suite green |
| 13:05 | truecolor: tests, gauntlet | the first test file (40 F2P tests) passes the gauntlet; mutation testing runs after review |
| 13:06 | truecolor: review, revise | 1 issue; the instruction is revised (the false claim, below) |
| 13:07 | truecolor: gauntlet with mutation | accepted, 95% (18/19) |
| 13:08 | choice: specify, implement | 6 requirements; 3 edit blocks, suite green |
| 13:09 | choice: tests, gauntlet | `oracle-staging` fails: one test is wrong. Its failure goes back to the model |
| 13:10 | choice: repaired tests | every gate passes |
| 13:12 | choice: review | clear |
| 13:13 | choice: gauntlet with mutation | accepted, 100% (22/22) |

The laptop then ran `taskforge build` (Docker Desktop, the real
`ubuntu:24.04` image) and `harbor-check` on all seven tasks: all accepted,
Harbor nop 0.0 and oracle 1.0, lint clean
([`evidence/laptop-wsl2/`](../evidence/laptop-wsl2)). The six packages that
did not change afterwards have the same SHA-256 there as in the sandbox build.

Human review of the truecolor task (it carried two warnings) found one false
sentence in its instruction, which came from the reviewer model's false claim
about click 8.5.1. The sentence was corrected by hand (recorded in
`provenance.json` as `human_edits`), and three tool changes followed:
execution-grounded review (§2.3), a behaviour probe in the novelty gate (§2.4),
and an ANSI-aware hidden-requirement lint. Details are in
[`HARDENING.md`](../evidence/click/HARDENING.md).

The fully automated generator is also covered end to end by TaskForge's test
suite using a replayed transcript.

The first gauntlet run sent two tasks back for test hardening (mutation
survivors) and two for a feature test that already passed at base. These
interventions are documented in
[`evidence/click/HARDENING.md`](../evidence/click/HARDENING.md), together with
two environment findings (the missing `less` pager, and pytest's collection and
conftest behaviour) that shaped the grader.

## 8. Limitations and next steps

- **Other languages.** Packaging, the gauntlet, Harbor checks and the report do
  not depend on the language. The grader and mutation operators are
  Python/pytest-specific. zod (vitest) and jsoncpp (ctest) need a results
  adapter (JUnit XML for both) and language-specific mutation operators. The
  profile format already carries every other setting.
- **Difficulty** is the generator's estimate plus a size/rule-count heuristic
  (in `task.toml`). The real measure is agent solve rate:
  `harbor run -p tasks/click/<task> -a claude-code -k 5` gives pass@k per
  task. TaskForge does not run that by default because it costs model calls.
- **Equivalent mutants** cannot be detected automatically. The `harden` stage
  asks the model to argue equivalence, and a human checks the remaining ones.
- **The hidden-requirement lint is a heuristic.** It is backed by the LLM
  review step, and it found real issues during hardening.
- **Proposal narratives are not executed.** The truecolor proposal described
  RGB tuples as new, although click 8.5.1 already accepts them. The gates check
  the delivered task (tests, solution, and now the reviewer's claims), not the
  proposal's story; grounding the proposal's "today X does Y" claims with the
  same probes is the natural next step.
- **Probes run model-written code**, on the machine running TaskForge, in a
  subprocess with a timeout. This is the same trust level as the generated
  patches and tests, which the generator already runs locally; run the
  generator inside the `Dockerfile` image to isolate it.
- **Local Docker evidence in the build sandbox.** That sandbox could not pull
  from container registries, so the local `ubuntu:24.04` image was built with
  `debootstrap` from the official Ubuntu archive. The task Dockerfiles use the
  standard `ubuntu:24.04` image, and `taskforge harbor-check` reruns everything
  against it on the judges' machines. `scripts/restricted-network/` documents
  the sandbox setup. The laptop reproduction in `evidence/laptop-wsl2/` used
  the real image from Docker Hub.
