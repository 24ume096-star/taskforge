# Review: can the tests be passed from the instruction alone?

You are reviewing a task for an AI coding benchmark. A competent engineer will read only
the instruction below and must be able to pass every hidden test without guessing.

List every place where a test asserts something the instruction does not specify
precisely (exact messages, ordering, defaults, edge cases), and anything in the
instruction that is ambiguous or contradicts the tests.

Return only JSON:
```json
{"verdict": "clear" | "needs_changes", "issues": [{"test": "...", "problem": "...", "fix": "what to add to the instruction"}]}
```

## Instruction
$instruction

## Hidden tests
```python
$tests
```
