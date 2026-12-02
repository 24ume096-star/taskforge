# Hardening log (documented manual interventions)

The hackathon asks for failure cases and documented manual fixes. These are all
the changes made to the click blueprints after their first gauntlet run, and
why. Each was triggered by a gate. None of them weakened a check. The first
sections cover the five tasks written in the Claude Opus 5.5 agent session; the
last one covers the two tasks DeepSeek V4.1 Flash generated in the fully
automatic run.

## Round 1 → round 2: mutation-guided test hardening

| Task | Round 1 mutation score | Survivors | Action | Round 2 |
|---|---|---|---|---|
| click-command-aliases | 88% (35/40) | `continue`→`break` while checking aliases; 3 mutants of the help-column width arithmetic; `and`→`or` in canonical-name lookup | The instruction did not say what happens when an alias equals the command's own name, or how short help is truncated next to longer labels. Both rules were **specified** (R5, R6) and two tests added (`test_alias_equal_to_own_name_is_ignored`, `test_short_help_is_truncated_next_to_longest_label`). The `and`→`or` survivor is equivalent (the extra branch can only map a name to itself). | 98% (42/43), the remaining survivor is the equivalent one |
| click-duration-type | 92% (49/53) | NaN guard (`or`→`and`, guard call removed); `__repr__` returning `None`; `last_rank = -1`→`-2` | NaN handling and `repr()` were unspecified, so the instruction now **specifies** them (R1, R5) and the tests cover them. `-1`→`-2` is equivalent: any negative start rank behaves identically. | 98% (52/53), the remaining survivor is the equivalent one |
| click-option-constraints | 100% (29/29) | none | none | 100% |
| click-response-files | 100% (32/32) | none | none | 100% |
| click-prompt-attempts | 100% (19/19) | none | none | 100% |

This is the same loop the `harden` stage of the automated generator runs. It sends
the surviving mutants to the model with the instruction and the current tests. The
model either adds a test or declares the mutant equivalent, and the gauntlet runs
again.

## Feature tests that already passed at the base commit

The `nop-staging` gate found one test per task that passed **before** the
feature existed. Such a test checks existing behaviour, so it cannot be a
fail_to_pass test.

- click-response-files `test_disabled_by_default`: now also asserts the new
  `Context.response_file_prefix` attribute, so it fails at base.
- click-prompt-attempts `test_unlimited_by_default`: merged into
  `test_none_is_unlimited`, which passes the new `max_attempts=None` argument.

The pipeline also handles this automatically: such tests are demoted to
`pass_to_pass` guards instead of breaking the nop = 0.0 expectation.

## Lint false positives fixed in the tool (not in the tasks)

The hidden-requirement lint first flagged a few asserted messages, such as
`Option '--token' requires option '--host'.`, as unspecified, although the
instruction gives them as templates (`Option <option> requires option <other>.`).
The lint now understands `<placeholder>` templates and words that come from the
test's own command definitions. After that every asserted text fragment in all
five tasks traces to the instruction or to pre-existing click behaviour.

## Environment findings

- 24 click tests (`test_echo_via_pager[...less...]`) need the `less` pager. The
  first Docker image lacked it, and the baseline showed 24 failures in the
  container that did not happen on a developer machine. `less` was added to the
  profile's apt packages, and the baseline is now 2434/2434 in Docker, identical
  to the local run.
- pytest aborts the whole session on a collection error by default, which would
  hide every regression test whenever a feature test file fails to import. The
  grader runs with `--continue-on-collection-errors`.
- With `-c <ini>`, pytest stops loading conftest files outside the ini file's
  directory. The grader passes `--confcutdir /app` explicitly so click's own
  `tests/conftest.py` (the `runner` fixture) still loads.

## Live DeepSeek run: what the gates caught, and what changed in the tool

`taskforge run --llm nebius` (DeepSeek V4.1 Flash on Nebius Token Factory)
generated `click-truecolor-style-support` and
`click-choice-completion-descriptions` without human input: 11 model calls,
about 14 minutes from ideation to two accepted tasks (6 of them model time). Every call is recorded in
[`live-run-nebius/llm/`](live-run-nebius/llm), and the stage-by-stage log is
[`live-run-nebius/generation-log.json`](live-run-nebius/generation-log.json).

### Self-repair: a wrong test, fixed by the model (automatic)

For `click-choice-completion-descriptions`, the first test file failed
`oracle-staging`: `test_get_missing_message_unchanged` did not pass even with
the reference solution, so the test, not the code, was wrong. The gate's
failure summary went back to the model (`tests` stage, `repair`), the second
file passed every gate, and the task was accepted with a 100% mutation score
(22/22).

### A false claim from the LLM reviewer (found by human review, fixed in the tool)

`click-truecolor-style-support` was accepted with two warnings (novelty
`inconclusive`, hidden-reqs 1/20), so we reviewed it by hand. Its tests and
solution are correct. Its instruction contained one false sentence:

> The one deliberate exception is a bare `bool` passed directly as `fg` or
> `bg`: although `bool` subclasses `int`, it is **newly rejected** with `ValueError`.

Click 8.5.1 already rejects `fg=True`. The sentence came from the review
stage: the reviewer model asserted *"current Click treats True as palette index
1"* ([`llm/005-review.json`](live-run-nebius/llm/005-review.json)), and the
revise stage wrote that into the instruction
([`llm/006-revise.json`](live-run-nebius/llm/006-revise.json)). No gate could
see it, because the claim is about the base commit, not about the tests.

- **Task fix (by hand, two sentences of `instruction.md`):** the Goal now says
  that Click 8.5.1 already accepts `(R, G, B)` tuples and lists, and the
  Constraints say that apart from `#rrggbb` strings every value rejected today
  stays rejected, a bare `bool` included. Tests, solution and environment are
  unchanged. The edit is recorded under `human_edits` in the blueprint's
  `provenance.json`.
- **Tool fix: execution-grounded review** (`src/taskforge/grounding.py`). The
  reviewer must now back every claim about today's behaviour with a probe: a
  snippet and the result it claims. TaskForge runs each probe on a clean
  worktree of the base commit. An issue whose claim is false is dropped before
  the instruction is revised, and the measured results go to the reviser as
  facts. Replaying the live run's claim against real click 8.5.1:

  ```
  claim:  import click; click.style('x', fg=True)  ->  '\x1b[38;5;1mx\x1b[0m'
  actual: raises ValueError: Unknown color True
  holds:  False   -> issue dropped, instruction not revised
  ```

  `tests/test_grounding.py` covers this on the toy repository.

### The two warnings, resolved in the tool (not in the task)

- **hidden-reqs 1/20 was a tokenizer false positive.** The asserted output
  `\x1b[48;2;0;128;0mlist\x1b[0m` was scored as the unknown word `mlist`: the
  `m` that ends an ANSI escape glued onto the message `list`. The lint now
  treats terminal escape sequences as formatting, not words
  (`lints.ANSI_CSI_RE`, regression test
  `test_hidden_requirements_ignores_ansi_escapes`). All 7 tasks now pass the
  lint, and the build runs with `--strict`.
- **novelty was `inconclusive`** because the feature adds no new identifiers:
  it adds a new accepted *value* (`#rrggbb` strings) to an existing argument.
  Name checks cannot judge that, so the novelty gate now also has a
  **behaviour probe**: after `nop-staging`, the hidden fail_to_pass tests are
  copied into a worktree of click's `origin/main` and run there. If at least
  half of them pass upstream, the feature already exists upstream (under any
  name) and the task is rejected. Result: **0 of 40** pass on `main`
  (`08b803c`). The probe runs for every task: 0 fail_to_pass tests pass
  upstream for any of the 7 (`tests/test_novelty.py` shows it catching an
  upstream implementation).

### Remaining surviving mutant (equivalent)

`click-truecolor-style-support`, 18/19 killed. The survivor changes
`int(color[5:7], 16)` to `int(color[5:8], 16)`. The value has already matched
`#[0-9a-fA-F]{6}` in full, so it is exactly 7 characters long and both slices
are the same.

### A note on DeepSeek's test style

The tests prompt requires every hidden test to fail on the unmodified
repository. For tests of behaviour that must stay unchanged (named colors, the
256-color palette), DeepSeek met that rule by opening each test with one hex
color assertion. Grading is unaffected: those assertions are part of the
feature, and the unchanged behaviour is additionally guarded by click's own
2,434 pass_to_pass tests. It does mean the fail_to_pass count (40) overstates
the number of independent hex-specific checks.
