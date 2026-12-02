# A `Duration` parameter type for Click

You are working in the Git repository of **Click** (`pallets/click`), checked
out at release 8.5.1 in `/app`. Click is a Python toolkit for building command
line interfaces. Its source code is in `src/click/` and its test suite in
`tests/`.

## Goal

Command line tools constantly accept time spans: `--timeout 30s`,
`--retention 2w`, `--interval 1h30m`. Click has `DateTime` for points in time
but nothing for durations, so every project parses them by hand. Add a built-in
parameter type, `click.Duration`, that converts human-readable durations into
`datetime.timedelta` objects.

## Requirements

### R1. The type

- Add a class `Duration` to `click.types`, a subclass of `click.ParamType`, and
  export it as `click.Duration` (the same object).
- Its `name` is `"duration"` and `repr(click.Duration())` is `'Duration'`.
- The constructor is `Duration(min=None, max=None)`; `min` and `max` are
  optional `datetime.timedelta` bounds (see R6).
- Converted values are `datetime.timedelta` instances.

### R2. Duration strings

A duration string is one or more *components*. Each component is a number
immediately followed by a unit, with no space in between:

- the number is one or more digits, optionally followed by a `.` and one or
  more digits (`5`, `05`, `1.5`, `0.25`); there is no sign, no exponent, and no
  leading or trailing dot (`.5`, `1.` are invalid);
- the unit is one of `w` (weeks), `d` (days), `h` (hours), `m` (minutes),
  `s` (seconds) or `ms` (milliseconds), matched case-insensitively
  (`1H30M` is valid). `5ms` is five milliseconds, never five minutes followed
  by something else.

The value of the string is the sum of its components, so
`1w2d3h4m5s6ms` is 1 week, 2 days, 3 hours, 4 minutes, 5 seconds and
6 milliseconds, and `1.5h` is 90 minutes. Components may be separated by
whitespace (`1h 30m`, `1d  2h\t3m`), and whitespace at the start and end of the
string is ignored.

Within one string each unit may appear at most once, and units must appear from
the largest to the smallest in the order `w`, `d`, `h`, `m`, `s`, `ms`. So
`1h30m` is valid, but `30m1h` and `1h1h` are not.

### R3. Plain numbers

A string that consists only of a number (same number syntax as above,
surrounding whitespace ignored) is a number of seconds: `90` is 90 seconds and
`1.5` is 1.5 seconds. Mixing is not allowed: in `1h30` the trailing `30` has no
unit, so the value is invalid.

### R4. Invalid strings

Any string that does not follow R2/R3 (including an empty or blank string)
fails through the type's `fail()` method, i.e. raises `click.BadParameter`,
with exactly this message, where `<value>` is `repr()` of the value received:

```
<value> is not a valid duration. Use a number followed by a unit (w, d, h, m, s, ms), for example '1h30m'.
```

For example: `'30m1h' is not a valid duration. Use a number followed by a unit (w, d, h, m, s, ms), for example '1h30m'.`

### R5. Python values

`convert()` also accepts Python values:

- a `datetime.timedelta` is returned unchanged (the same object);
- an `int` or `float` is a number of seconds (`90` becomes 90 seconds);
- negative numbers, NaN, negative timedeltas, booleans and values of any other
  type are invalid and fail with the R4 message (using `repr()` of the value,
  e.g. `-1 is not a valid duration. ...`, `nan is not a valid duration. ...` or
  `True is not a valid duration. ...`).

### R6. Bounds

`min` and `max` are inclusive and apply to every accepted input (strings,
numbers and timedeltas). Violations fail with:

- `<value> is shorter than the minimum duration <min>.`
- `<value> is longer than the maximum duration <max>.`

where `<value>` is `repr()` of the value received and `<min>` / `<max>` is
`str()` of the bound. For example, with `min=timedelta(minutes=1)` the value
`"59s"` fails with `'59s' is shorter than the minimum duration 0:01:00.`, and
with `max=timedelta(days=2)` the value `timedelta(days=3)` fails with
`datetime.timedelta(days=3) is longer than the maximum duration 2 days, 0:00:00.`

### R7. Out of range

A value that is syntactically valid but too large to be represented as a
`timedelta` (for example `99999999999999999999w`) fails with
`<value> is out of range.`, e.g. `'99999999999999999999w' is out of range.`

### R8. Command line integration

`Duration` behaves like the other built-in types wherever a type is used:

- values from the command line, environment variables, defaults (for example
  `default="5m"`) and prompts are converted;
- an invalid value is a usage error (exit code 2) reported with Click's usual
  prefix, for example
  `Error: Invalid value for '--timeout': 'soon' is not a valid duration. Use a number followed by a unit (w, d, h, m, s, ms), for example '1h30m'.`;
- when prompting, an invalid answer prints the error and asks again;
- the help page shows the metavar `DURATION`, e.g. `--timeout DURATION`.

### R9. Type inference

Click infers parameter types from `type=` and from `default=`. Extend that:

- `type=datetime.timedelta` selects a `Duration()` instance;
- when no `type` is given and the `default` is a `datetime.timedelta`, the
  parameter's type is a `Duration()` instance.

### R10. Introspection

`Duration().to_info_dict()` returns the usual `param_type` and `name` keys plus
the bounds:

```python
{"param_type": "Duration", "name": "duration", "min": None, "max": None}
```

## Example

```python
import datetime
import click

@click.command()
@click.option("--timeout", type=click.Duration(max=datetime.timedelta(hours=1)), default="5m")
def wait(timeout):
    click.echo(repr(timeout))
```

```console
$ wait --timeout 1h30m
Usage: wait [OPTIONS]
Try 'wait --help' for help.

Error: Invalid value for '--timeout': '1h30m' is longer than the maximum duration 1:00:00.
$ wait --timeout "1m 30s"
datetime.timedelta(seconds=90)
```

## Constraints

- Keep every existing behaviour that is not mentioned above unchanged; the
  existing test suite must keep passing.
- Do not add new third-party dependencies.
