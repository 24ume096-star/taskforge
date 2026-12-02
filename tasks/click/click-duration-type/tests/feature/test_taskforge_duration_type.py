"""Hidden feature tests: the click.Duration parameter type.

Each test's docstring starts with the requirement ids from instruction.md
that it verifies.
"""

import datetime

import pytest

import click

td = datetime.timedelta

INVALID_TAIL = (
    "is not a valid duration. Use a number followed by a unit"
    " (w, d, h, m, s, ms), for example '1h30m'."
)


def convert(value, **kwargs):
    return click.Duration(**kwargs).convert(value, None, None)


def test_duration_is_exported():
    """R1: Duration is a ParamType exported from click and click.types."""
    import click.types

    assert click.Duration is click.types.Duration
    duration = click.Duration()
    assert isinstance(duration, click.ParamType)
    assert duration.name == "duration"
    assert repr(duration) == "Duration"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("90s", td(seconds=90)),
        ("1h30m", td(hours=1, minutes=30)),
        ("2d", td(days=2)),
        ("1w", td(weeks=1)),
        ("500ms", td(milliseconds=500)),
        ("1w2d3h4m5s6ms", td(weeks=1, days=2, hours=3, minutes=4, seconds=5, milliseconds=6)),
        ("1.5h", td(hours=1, minutes=30)),
        ("0.25s", td(milliseconds=250)),
        ("0s", td(0)),
        ("05m", td(minutes=5)),
    ],
)
def test_valid_components(value, expected):
    """R2: number+unit components are summed into a timedelta."""
    result = convert(value)
    assert isinstance(result, datetime.timedelta)
    assert result == expected


def test_ms_means_milliseconds():
    """R2: 'ms' is milliseconds, not minutes followed by seconds."""
    assert convert("5ms") == td(milliseconds=5)
    assert convert("5m") == td(minutes=5)
    assert convert("5m1s") == td(minutes=5, seconds=1)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1H30M", td(hours=1, minutes=30)),
        ("2D", td(days=2)),
        ("10S", td(seconds=10)),
        ("250MS", td(milliseconds=250)),
        ("1W", td(weeks=1)),
    ],
)
def test_units_are_case_insensitive(value, expected):
    """R2: units are matched case-insensitively."""
    assert convert(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1h 30m", td(hours=1, minutes=30)),
        ("1d  2h\t3m", td(days=1, hours=2, minutes=3)),
        ("  45m  ", td(minutes=45)),
    ],
)
def test_whitespace_between_components(value, expected):
    """R2: components may be separated by whitespace; outer whitespace is ignored."""
    assert convert(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("90", td(seconds=90)), ("0", td(0)), ("1.5", td(seconds=1.5)), (" 30 ", td(seconds=30))],
)
def test_plain_number_is_seconds(value, expected):
    """R3: a value that is only a number is a number of seconds."""
    assert convert(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "abc",
        "5x",
        "h",
        "1 h",
        "1.h",
        ".5h",
        "-5m",
        "+5m",
        "1e3s",
        "1h30",
        "1hx",
        "5 m 3",
    ],
)
def test_invalid_syntax(value):
    """R4: anything outside the grammar fails with the documented message."""
    with pytest.raises(click.BadParameter) as excinfo:
        convert(value)
    assert excinfo.value.message == f"{value!r} {INVALID_TAIL}"


@pytest.mark.parametrize("value", ["30m1h", "1s1m", "1h1h", "1m 2m", "5ms1s"])
def test_units_must_descend_and_not_repeat(value):
    """R4: units must go from largest to smallest and appear at most once."""
    with pytest.raises(click.BadParameter) as excinfo:
        convert(value)
    assert excinfo.value.message == f"{value!r} {INVALID_TAIL}"


def test_timedelta_is_returned_unchanged():
    """R5: a timedelta value is accepted as is."""
    value = td(minutes=7)
    assert convert(value) is value


@pytest.mark.parametrize(("value", "expected"), [(90, td(seconds=90)), (1.5, td(seconds=1.5)), (0, td(0))])
def test_numbers_are_seconds(value, expected):
    """R5: int and float values are numbers of seconds."""
    assert convert(value) == expected


@pytest.mark.parametrize(
    "value", [-1, -0.5, float("nan"), td(seconds=-1), True, False, [1], None.__class__]
)
def test_negative_and_non_duration_python_values(value):
    """R5: negative numbers/timedeltas, booleans and other objects are invalid."""
    with pytest.raises(click.BadParameter) as excinfo:
        convert(value)
    assert excinfo.value.message == f"{value!r} {INVALID_TAIL}"


def test_minimum_is_inclusive():
    """R6: values equal to min are accepted; shorter ones fail."""
    assert convert("1m", min=td(minutes=1)) == td(minutes=1)
    with pytest.raises(click.BadParameter) as excinfo:
        convert("59s", min=td(minutes=1))
    assert excinfo.value.message == "'59s' is shorter than the minimum duration 0:01:00."


def test_maximum_is_inclusive():
    """R6: values equal to max are accepted; longer ones fail."""
    assert convert("2h", max=td(hours=2)) == td(hours=2)
    with pytest.raises(click.BadParameter) as excinfo:
        convert("1d", max=td(hours=2))
    assert excinfo.value.message == "'1d' is longer than the maximum duration 2:00:00."


def test_bounds_apply_to_python_values():
    """R6: the bounds also apply to timedelta and number values."""
    with pytest.raises(click.BadParameter) as excinfo:
        convert(td(days=3), max=td(days=2))
    assert excinfo.value.message == (
        "datetime.timedelta(days=3) is longer than the maximum duration 2 days, 0:00:00."
    )
    with pytest.raises(click.BadParameter):
        convert(5, min=td(seconds=10))


def test_too_large_value_is_out_of_range():
    """R7: values timedelta cannot represent fail with 'is out of range.'"""
    with pytest.raises(click.BadParameter) as excinfo:
        convert("99999999999999999999w")
    assert excinfo.value.message == "'99999999999999999999w' is out of range."


def make_command(**option_kwargs):
    @click.command()
    @click.option("--timeout", **option_kwargs)
    def cli(timeout):
        click.echo(repr(timeout))

    return cli


def test_option_from_command_line(runner):
    """R8: an option with type=click.Duration() receives a timedelta."""
    cli = make_command(type=click.Duration())
    result = runner.invoke(cli, ["--timeout", "1h30m"])
    assert result.exit_code == 0, result.output
    assert result.output == "datetime.timedelta(seconds=5400)\n"


def test_option_error_message(runner):
    """R4, R8: an invalid command line value is a usage error (exit code 2)."""
    cli = make_command(type=click.Duration())
    result = runner.invoke(cli, ["--timeout", "soon"])
    assert result.exit_code == 2
    assert (
        "Error: Invalid value for '--timeout': 'soon' is not a valid duration. Use a"
        " number followed by a unit (w, d, h, m, s, ms), for example '1h30m'."
    ) in result.output


def test_option_bounds_error(runner):
    """R6, R8: bound violations are usage errors naming the option."""
    cli = make_command(type=click.Duration(max=td(minutes=10)))
    result = runner.invoke(cli, ["--timeout", "11m"])
    assert result.exit_code == 2
    assert "Error: Invalid value for '--timeout': '11m' is longer than the maximum duration 0:10:00." in result.output


def test_option_default_and_envvar(runner):
    """R8: string defaults and environment variables are converted too."""
    cli = make_command(type=click.Duration(), default="5m", envvar="APP_TIMEOUT")
    assert runner.invoke(cli, []).output == "datetime.timedelta(seconds=300)\n"
    result = runner.invoke(cli, [], env={"APP_TIMEOUT": "2d"})
    assert result.output == "datetime.timedelta(days=2)\n"


def test_help_metavar(runner):
    """R8: the help page shows DURATION as the metavar."""
    cli = make_command(type=click.Duration(), help="How long to wait.")
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "--timeout DURATION" in result.output


def test_prompt_uses_duration(runner):
    """R8: prompting re-asks until a valid duration is entered."""

    @click.command()
    @click.option("--wait", type=click.Duration(), prompt=True)
    def cli(wait):
        click.echo(f"got {wait!r}")

    result = runner.invoke(cli, input="later\n15s\n")
    assert result.exit_code == 0, result.output
    assert "'later' is not a valid duration." in result.output
    assert result.output.endswith("got datetime.timedelta(seconds=15)\n")


def test_type_inferred_from_timedelta():
    """R9: type=datetime.timedelta and timedelta defaults select Duration."""
    by_type = click.Option(["--a"], type=datetime.timedelta)
    by_default = click.Option(["--b"], default=td(minutes=5))
    assert isinstance(by_type.type, click.Duration)
    assert isinstance(by_default.type, click.Duration)


def test_inferred_type_on_command_line(runner):
    """R9: an option with a timedelta default parses durations."""
    cli = make_command(default=td(minutes=5))
    assert runner.invoke(cli, []).output == "datetime.timedelta(seconds=300)\n"
    assert runner.invoke(cli, ["--timeout", "1m"]).output == "datetime.timedelta(seconds=60)\n"


def test_to_info_dict():
    """R10: to_info_dict reports the type and its bounds."""
    assert click.Duration().to_info_dict() == {
        "param_type": "Duration",
        "name": "duration",
        "min": None,
        "max": None,
    }
    info = click.Duration(min=td(seconds=1), max=td(hours=1)).to_info_dict()
    assert info["min"] == td(seconds=1)
    assert info["max"] == td(hours=1)
