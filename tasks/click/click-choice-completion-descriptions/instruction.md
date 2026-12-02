# Choice completion descriptions

The repository is in `/app` and is checked out at Click 8.5.1. The implementation for this task is in `src/click/types.py`; the existing test suite is under `tests/` and uses pytest.

## Goal

Click can complete values for a `click.Choice` option, but the completion menu only shows the raw normalized values. For enum-like options, users benefit from a short description next to each value. Add an optional mapping from original choice values to descriptions that shell completions can display, while leaving parsing, validation, metavars, missing-value messages, and help output unchanged.

## Requirements

### R1. Add the `completion_help` parameter

`click.Choice.__init__` gains a third parameter named `completion_help`, after `case_sensitive`. It may be passed positionally or by keyword. The relevant signature is:

```python
def __init__(
    self,
    choices: cabc.Iterable[_ValueT_co],
    case_sensitive: bool = True,
    completion_help: cabc.Mapping[_ValueT_co, str] | None = None,
) -> None: ...
```

`None` is the default and means no descriptions. A non-`None` value must be a `collections.abc.Mapping`; otherwise construction raises:

```text
TypeError("completion_help must be a mapping, got <type>.")
```

where `<type>` is `type(completion_help).__name__`. For example, passing `completion_help=[]` raises:

```text
TypeError: completion_help must be a mapping, got list.
```

The public attribute `Choice.completion_help` is always a `dict`: when the argument is omitted or `None`, it is `{}`; otherwise it is a shallow copy of the supplied mapping. Mutating the original mapping after construction must not affect the `Choice`.

### R2. Validate keys and descriptions

At construction, every key in `completion_help` must be present in `self.choices` using ordinary equality (`key in self.choices`). Keys are not normalized, and case sensitivity is not applied to validation. Every value must be an instance of `str`; the empty string is valid.

Entries are validated in mapping iteration order, and the first invalid entry raises `ValueError`. For a single entry, key membership is checked before the value type.

Unknown key:

```text
ValueError("completion_help key <key!r> is not one of the choices.")
```

where `<key!r>` is `repr(key)`. For example, choices `["a", "b"]` with `completion_help={"c": "C"}` raises:

```text
ValueError: completion_help key 'c' is not one of the choices.
```

Non-string description:

```text
ValueError("completion_help value for <key!r> must be a string, got <type>.")
```

where `<type>` is `type(description).__name__`. For example, `completion_help={"a": 1}` raises:

```text
ValueError: completion_help value for 'a' must be a string, got int.
```

### R3. Attach descriptions to shell completion items

`Choice.shell_complete` continues to return only choices whose normalized value matches `incomplete`. For each returned matching choice that has an entry in `completion_help`, return:

```python
CompletionItem(normalized_value, help=description)
```

where `normalized_value` is exactly the string produced by `normalize_choice(choice, ctx)` today. `CompletionItem.type` remains the default `"plain"`, and item order remains the original `choices` order.

### R4. Choices without descriptions are unchanged

For a matching choice with no `completion_help` entry, return `CompletionItem(normalized_value)` so `item.help` is `None`, as before. This applies when `completion_help` is omitted, `None`, or an empty mapping.

An empty-string description is still a description, so `item.help` is `""` rather than `None`.

### R5. Look up help by original choice

Descriptions are selected using the original object from `self.choices`, not the normalized string. For example:

```python
choice = click.Choice(
    ["Foo", "bar"],
    case_sensitive=False,
    completion_help={"Foo": "Foo description"},
)
```

Completion for `"f"` returns an item with value `"foo"` and help `"Foo description"`. A `completion_help` key of `"foo"` would be invalid for that `Choice` because it is not present in `choices`. Normalization, conversion, matching, and returned completion values remain unchanged.

### R6. No other Choice behavior changes

`completion_help` is metadata only. It must not change `get_metavar`, `get_missing_message`, `normalize_choice`, `convert`, `__repr__`, parsing, validation messages, or help records. `Choice.to_info_dict()` must not include `completion_help` and must have the same output as before.

## Example

```python
import click

choice = click.Choice(
    ["json", "yaml"],
    completion_help={
        "json": "JavaScript Object Notation",
        "yaml": "YAML Ain't Markup Language",
    },
)

print([(item.value, item.help) for item in choice.shell_complete(None, None, "")])
print([(item.value, item.help) for item in choice.shell_complete(None, None, "y")])
```

Output:

```text
[('json', 'JavaScript Object Notation'), ('yaml', "YAML Ain't Markup Language")]
[('yaml', "YAML Ain't Markup Language")]
```

## Constraints

Keep all existing behavior and the existing test suite passing. Do not add new dependencies. Only add the new optional API; do not rename or remove existing public API or change existing parsing and help behavior.
