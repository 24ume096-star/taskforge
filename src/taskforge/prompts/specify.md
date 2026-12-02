# Write the task specification and instruction

Feature to specify (from ideation):
```json
$proposal
```

Relevant source files at the base commit follow at the end.

Produce two things:

1. A JSON spec:
```json
{
  "task_id": "$repo_id-<kebab-id>",
  "title": "...",
  "summary": "...",
  "category": "feature",
  "difficulty_hint": "easy|medium|hard",
  "taxonomy": {"subsystem": "...", "change_kind": "...", "interaction": "...", "rule_type": "..."},
  "public_api": ["..."],
  "new_identifiers": ["..."],
  "requirements": [{"id": "R1", "title": "...", "text": "..."}]
}
```

2. The complete `instruction.md` for the agent, between the lines `<instruction>` and
`</instruction>`. It is the only document the agent will see. Structure:
- `# <title>`, then one paragraph saying the repository is in /app at $base_ref and where
  the source and tests live;
- `## Goal`: the motivation in a few sentences;
- `## Requirements` with one `### R<n>. <title>` subsection per requirement. State every
  rule precisely: names and signatures of new public API, defaults, ordering, edge cases,
  and the exact text of every new error or output message (use <placeholders> for the
  variable parts and give a concrete example);
- `## Example`: a short code example and its console output;
- `## Constraints`: keep existing behaviour and tests passing; no new dependencies.
Do not describe the implementation strategy, do not mention tests you will write, and
do not include code that solves the task.

## Source files
$sources
