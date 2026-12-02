# Write the hidden feature tests

Write `$test_file`, the hidden tests that judge solutions to the task below. They will
run with $test_framework from the repository root, together with the existing suite.

Rules:
- Test only behaviour the instruction specifies. Every asserted message or output must
  follow from the instruction (or from pre-existing behaviour of the library).
- Each test's docstring must start with the requirement ids it verifies, like
  `"""R2, R5: alias resolution uses the registered name."""`. Every requirement needs at
  least one test. Aim for $min_tests-$max_tests tests; use pytest.mark.parametrize for
  families of cases.
- Every test must fail on the unmodified repository and pass with the reference
  solution. Do not import new names at module level; reference them inside tests
  (e.g. `click.NewThing`) so each test fails individually.
- Be deterministic: no network, no sleeps, no dependence on the current time or on
  test order. Use tmp_path/monkeypatch for files and environment.
- Reuse the project's fixtures and conventions (see the existing test excerpt).
- Make the tests sharp: cover edge cases and error paths so that a subtly wrong
  implementation fails at least one test.

## Instruction
$instruction

## Reference solution (diff)
```diff
$patch
```

## Existing test conventions
```python
$test_excerpt
```

Return the complete file in one ```python fence, preceded by the line `$test_file`.
