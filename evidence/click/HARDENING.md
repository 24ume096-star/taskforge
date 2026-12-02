# Hardening log (documented manual interventions)

The hackathon asks for failure cases and documented manual fixes. These are all
the changes made to the five click blueprints after their first gauntlet run, and
why. Each was triggered by a gate. None of them weakened a check.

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
