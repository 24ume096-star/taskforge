# Conflicting and required options in Click

You are working in the Git repository of **Click** (`pallets/click`), checked
out at release 8.5.1 in `/app`. Click is a Python toolkit for building command
line interfaces. Its source code is in `src/click/` and its test suite in
`tests/`.

## Goal

Many commands have options that cannot be combined (`--json` and `--yaml`) or
that only make sense together (`--password` needs `--user`). Click users write
this validation by hand in every command. Add declarative constraints to
options: `conflicts_with` and `requires`.

## Requirements

### R1. Declaring constraints

- `click.Option` (and therefore `@click.option`) accepts two new keyword
  arguments, `conflicts_with` and `requires`. Each is a sequence of names or a
  single name string; a single string is treated as one name.
- The values are stored on the option as the attributes `conflicts_with` and
  `requires`, always as tuples (in the given order). Both default to `()`.
- The names are *parameter names* of other options of the same command: the
  Python identifier the option's value is stored under (for
  `@click.option("-j", "--json", "as_json")` that is `as_json`; for
  `@click.option("--yaml")` it is `yaml`). Flag spellings such as `"--yaml"`
  are not names.

### R2. When an option counts as set

An option is *set* when its value did not come from the option's own default,
that is, when `ctx.get_parameter_source(name)` returns anything other than
`click.core.ParameterSource.DEFAULT`. Values from the command line, from an
environment variable, from the context's `default_map`, and from a prompt all
count as set. Only the source matters, not the value: passing `--no-yaml` sets
`yaml` even though its value is `False`. An option that only has its default
value (including a non-`None` default such as `default="localhost"`) is not set.

### R3. `conflicts_with`

If an option is set and any option named in its `conflicts_with` is also set,
parsing fails with a `click.UsageError` (exit code 2, with the usual usage
lines) whose message is:

```
Option <option> cannot be used together with option <other>.
```

`<option>` is always the option that declares the constraint, whatever order
the arguments were given in. Declaring the conflict on one of the two options is
enough. When a constraint is violated, the command callback does not run.

### R4. `requires`

If an option is set and any option named in its `requires` is not set, parsing
fails with a `click.UsageError` (exit code 2) whose message is:

```
Option <option> requires option <other>.
```

Constraints of an option that is not set are not checked at all.

### R5. How options are named in messages

`<option>` and `<other>` are written the way Click already names options in its
error messages such as `Missing option ...`, i.e. the text returned by the
option's `get_error_hint(ctx)` method: every flag of the option, each in single
quotes, joined by ` / `. For example:
`Error: Option '-j' / '--json' cannot be used together with option '--yaml'.`

### R6. When and in which order constraints are checked

- Constraints are checked once all of the command's parameters have been
  processed, before the command callback is invoked. Errors found while
  processing parameters (invalid values, missing required parameters, and so
  on) are therefore reported first.
- Options are checked in the order they are declared on the command. For each
  set option, its `conflicts_with` names are checked first, in order, then its
  `requires` names, in order. Only the first violation is reported.

### R7. Eager options

Eager options that exit, such as `--help` and `--version`, keep working:
`cli --json --yaml --help` prints the help page and exits with code 0.

### R8. Invalid declarations

Whenever a command parses its arguments (even if the option is not used), a
constraint that names something that is not an option of that command (an
unknown name, a flag spelling, or the name of an argument) raises `TypeError`
with the message:

```
Option <option> declares a constraint on unknown option '<name>'.
```

where `<option>` is named as in R5, e.g.
`Option '--a' declares a constraint on unknown option 'missing'.`

### R9. Resilient parsing

When the context uses `resilient_parsing=True` (as shell completion does), the
constraints are not enforced.

### R10. Groups

Constraints work on the options of a `click.Group` as well; a violation stops
the group before any subcommand runs.

## Example

```python
import click

@click.command()
@click.option("-j", "--json", "as_json", is_flag=True, conflicts_with="yaml")
@click.option("--yaml/--no-yaml", default=False, envvar="OUT_YAML")
@click.option("--password", requires="user")
@click.option("--user")
def export(as_json, yaml, password, user):
    click.echo("exporting")
```

```console
$ export --yaml -j
Usage: export [OPTIONS]
Try 'export --help' for help.

Error: Option '-j' / '--json' cannot be used together with option '--yaml'.
$ export --password secret
Usage: export [OPTIONS]
Try 'export --help' for help.

Error: Option '--password' requires option '--user'.
```

## Constraints

- Keep every existing behaviour that is not mentioned above unchanged; the
  existing test suite must keep passing.
- Do not add new third-party dependencies.
