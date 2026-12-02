# Review: can the tests be passed from the instruction alone?

You are reviewing a task for an AI coding benchmark. A competent engineer will read only
the instruction below and must be able to pass every hidden test without guessing.

List every place where a test asserts something the instruction does not specify
precisely (exact messages, ordering, defaults, edge cases), and anything in the
instruction that is ambiguous or contradicts the tests.

Return only JSON:
```json
{"verdict": "clear" | "needs_changes", "issues": [{"test": "...", "problem": "...", "fix": "what to add to the instruction",
  "base_claims": [{"code": "import pkg; pkg.f(1)", "expect": "'one'"}]}]}
```

Claims about today's behaviour must be checkable. Whenever an issue depends on how the
unmodified repository behaves now ("today X returns Y", "this is currently accepted"),
back every such statement with a `base_claims` entry: `code` is a short Python snippet
whose last line is an expression, and `expect` is what that expression gives on the
unmodified repository, either a Python literal (its repr) or `ExceptionType: message`
when it raises. TaskForge runs each snippet on the base commit before acting on your
review and discards issues whose claims are false. Omit `base_claims` only when the
issue makes no claim about current behaviour.

## Instruction
$instruction

## Hidden tests
```python
$tests
```
