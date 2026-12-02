# Propose feature-development tasks for $repo

Below is a map of the public API of $repo at $base_ref, the list of existing test
files, recent changelog entries, and the tasks that already exist.

Propose $count candidate features. Good candidates:
- are realistic: something users of this library would ask for and maintainers might accept;
- are not already implemented (check the API map and the changelog) and are not bug fixes;
- can be implemented in roughly 40-250 lines of library code, plus docs;
- are testable deterministically with the existing test tooling;
- have several precise rules (edge cases, error messages, interactions with existing
  features) so that a careless implementation fails some tests;
- differ from each other and from the existing tasks in behaviour, rules or interactions,
  not just in naming.

Tag every candidate on four axes, choosing exactly one value from each vocabulary:
- subsystem: $subsystems
- change_kind: $change_kinds
- interaction: $interactions
- rule_type: $rule_types

Keep each proposal compact: a summary of at most two sentences, at most six
requirements of at most 25 words each. Your reply must be exactly one ```json block
containing the array: no introduction, no commentary after it.

Return only a JSON array; each element:
```json
{
  "id": "kebab-case-id",
  "title": "short title",
  "summary": "two or three sentences: what changes and why users want it",
  "taxonomy": {"subsystem": "...", "change_kind": "...", "interaction": "...", "rule_type": "..."},
  "new_identifiers": ["new public names this introduces"],
  "touched_files": ["$source_root/..."],
  "requirements": ["R1: ...", "R2: ..."],
  "estimated_loc": 120
}
```

## Existing tasks (do not duplicate)
$existing

## Public API map
$api_map

## Test files
$test_files

## Recent changelog
$changelog
