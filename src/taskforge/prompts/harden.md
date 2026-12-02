# Strengthen the hidden tests (mutation-guided)

The reference solution was mutated (one small change at a time) and the mutants below
still pass every hidden test. For each one, either add a test that fails on the mutant
and passes on the reference solution, or explain in one line why the mutant is
equivalent (behaves identically for every input the instruction allows).

Only test behaviour the instruction specifies. Keep the docstring requirement-id
convention.

## Surviving mutants
$survivors

## Instruction
$instruction

## Current test file ($test_file)
```python
$tests
```

Return the complete updated test file in one ```python fence, preceded by the line
`$test_file`, followed by a ```json fence listing equivalent mutants:
`{"equivalent": [{"id": "...", "reason": "..."}]}`.
