"""Hidden feature tests: limiting invalid prompt attempts.

Each test's docstring starts with the requirement ids from instruction.md
that it verifies.
"""

import pytest

import click


def prompt_command(**prompt_kwargs):
    @click.command()
    def cli():
        value = click.prompt("Port", **prompt_kwargs)
        click.echo(f"value={value!r}")

    return cli


def test_too_many_attempts_exception_api():
    """R4: TooManyAttempts is a ClickException exported from click."""
    import click.exceptions

    assert click.TooManyAttempts is click.exceptions.TooManyAttempts
    exc = click.TooManyAttempts(3)
    assert isinstance(exc, click.ClickException)
    assert exc.attempts == 3
    assert exc.exit_code == 1
    assert exc.format_message() == "Aborting after 3 invalid attempts."


def test_too_many_attempts_singular_message():
    """R4: the message uses 'attempt' for a single attempt."""
    assert click.TooManyAttempts(1).format_message() == "Aborting after 1 invalid attempt."


def test_none_is_unlimited(runner):
    """R1: max_attempts=None (the default) keeps asking until a valid value."""
    cli = prompt_command(type=int, max_attempts=None)
    result = runner.invoke(cli, input="a\nb\nc\nd\ne\n7\n")
    assert result.exit_code == 0, result.output
    assert result.output.count("is not a valid integer.") == 5
    assert result.output.endswith("value=7\n")
    result = runner.invoke(prompt_command(type=int), input="a\nb\nc\nd\n8\n")
    assert result.output.endswith("value=8\n")


def test_gives_up_after_max_attempts(runner):
    """R2, R3, R4: the third invalid answer aborts with exit code 1."""
    cli = prompt_command(type=int, max_attempts=3)
    result = runner.invoke(cli, input="a\nb\nc\n42\n")
    assert result.exit_code == 1
    assert result.output == (
        "Port: a\n"
        "Error: 'a' is not a valid integer.\n"
        "Port: b\n"
        "Error: 'b' is not a valid integer.\n"
        "Port: c\n"
        "Error: 'c' is not a valid integer.\n"
        "Error: Aborting after 3 invalid attempts.\n"
    )
    assert isinstance(result.exception, SystemExit)


def test_exception_raised_from_prompt(runner):
    """R3, R4: prompt() itself raises TooManyAttempts with the attempt count."""
    caught = []

    @click.command()
    def cli():
        try:
            click.prompt("Port", type=int, max_attempts=2)
        except click.TooManyAttempts as exc:
            caught.append(exc.attempts)
            click.echo("caught")

    result = runner.invoke(cli, input="x\ny\n5\n")
    assert result.exit_code == 0, result.output
    assert caught == [2]
    assert result.output.endswith("caught\n")
    assert "Port: 5" not in result.output


def test_single_attempt(runner):
    """R3, R4: max_attempts=1 stops at the first invalid answer."""
    cli = prompt_command(type=int, max_attempts=1)
    result = runner.invoke(cli, input="nope\n")
    assert result.exit_code == 1
    assert result.output == (
        "Port: nope\nError: 'nope' is not a valid integer.\nError: Aborting after 1 invalid attempt.\n"
    )


def test_valid_answer_within_limit(runner):
    """R5: a valid answer before the limit returns normally."""
    cli = prompt_command(type=int, max_attempts=3)
    result = runner.invoke(cli, input="a\nb\n8080\n")
    assert result.exit_code == 0, result.output
    assert result.output.endswith("value=8080\n")
    assert "Aborting" not in result.output


def test_blank_input_does_not_count(runner):
    """R2: blank answers that are re-asked (no default) are not attempts."""
    cli = prompt_command(type=int, max_attempts=2)
    result = runner.invoke(cli, input="a\n\n\n\n9\n")
    assert result.exit_code == 0, result.output
    assert result.output.endswith("value=9\n")


def test_default_counts_as_an_answer(runner):
    """R2: blank input with a default uses the default."""
    cli = prompt_command(type=int, default=5, max_attempts=1)
    result = runner.invoke(cli, input="\n")
    assert result.exit_code == 0, result.output
    assert result.output.endswith("value=5\n")


def test_confirmation_mismatch_counts(runner):
    """R2, R3: a mismatched confirmation is an invalid attempt."""
    cli = prompt_command(confirmation_prompt=True, max_attempts=2)
    result = runner.invoke(cli, input="a\nb\nc\nd\n")
    assert result.exit_code == 1
    assert result.output.count("Error: The two entered values do not match.") == 2
    assert result.output.endswith("Error: Aborting after 2 invalid attempts.\n")


def test_conversion_and_confirmation_failures_add_up(runner):
    """R2: both kinds of invalid attempts count towards the same limit."""
    cli = prompt_command(type=int, confirmation_prompt=True, max_attempts=2)
    result = runner.invoke(cli, input="x\n1\n2\n3\n3\n")
    assert result.exit_code == 1
    assert "Error: 'x' is not a valid integer." in result.output
    assert "Error: The two entered values do not match." in result.output
    assert result.output.endswith("Error: Aborting after 2 invalid attempts.\n")


def test_confirmed_value_within_limit(runner):
    """R5: a matching confirmation after a mismatch succeeds."""
    cli = prompt_command(confirmation_prompt=True, max_attempts=2)
    result = runner.invoke(cli, input="a\nb\nc\nc\n")
    assert result.exit_code == 0, result.output
    assert result.output.endswith("value='c'\n")


def test_hidden_input_limit(runner):
    """R2, R3: the limit also applies to hidden input."""
    cli = prompt_command(type=int, hide_input=True, max_attempts=2)
    result = runner.invoke(cli, input="secret\nhunter2\n")
    assert result.exit_code == 1
    assert "secret" not in result.output
    assert result.output.endswith("Error: Aborting after 2 invalid attempts.\n")


def test_custom_value_proc_errors_count(runner):
    """R2: a UsageError raised by value_proc is an invalid attempt."""

    def even(value):
        number = int(value)
        if number % 2:
            raise click.BadParameter("must be even")
        return number

    cli = prompt_command(value_proc=even, max_attempts=2)
    result = runner.invoke(cli, input="1\n3\n")
    assert result.exit_code == 1
    assert result.output.count("Error: must be even") == 2
    assert result.output.endswith("Error: Aborting after 2 invalid attempts.\n")


@pytest.mark.parametrize("value", [0, -1, 1.5, "3", True])
def test_invalid_max_attempts(runner, value):
    """R6: invalid max_attempts raises ValueError before prompting."""
    cli = prompt_command(max_attempts=value)
    result = runner.invoke(cli, input="1\n")
    assert isinstance(result.exception, ValueError)
    assert str(result.exception) == "max_attempts must be a positive integer."
    assert "Port" not in result.output


def test_option_attribute():
    """R7: Option stores prompt_max_attempts, defaulting to None."""
    assert click.Option(["--port"], prompt=True).prompt_max_attempts is None
    assert click.Option(["--port"], prompt=True, prompt_max_attempts=4).prompt_max_attempts == 4


def test_option_prompt_limit(runner):
    """R7: an option's prompt honours prompt_max_attempts."""

    @click.command()
    @click.option("--port", type=int, prompt=True, prompt_max_attempts=2)
    def cli(port):
        click.echo(f"port={port}")

    result = runner.invoke(cli, input="a\nb\n80\n")
    assert result.exit_code == 1
    assert result.output == (
        "Port: a\n"
        "Error: 'a' is not a valid integer.\n"
        "Port: b\n"
        "Error: 'b' is not a valid integer.\n"
        "Error: Aborting after 2 invalid attempts.\n"
    )


def test_option_prompt_success(runner):
    """R5, R7: a valid prompted value within the limit is used."""

    @click.command()
    @click.option("--port", type=click.IntRange(1, 100), prompt=True, prompt_max_attempts=2)
    def cli(port):
        click.echo(f"port={port}")

    result = runner.invoke(cli, input="500\n50\n")
    assert result.exit_code == 0, result.output
    assert result.output.endswith("port=50\n")


def test_option_not_prompting_when_value_given(runner):
    """R7: no prompt and no limit when the value is on the command line."""

    @click.command()
    @click.option("--port", type=int, prompt=True, prompt_max_attempts=1)
    def cli(port):
        click.echo(f"port={port}")

    result = runner.invoke(cli, ["--port", "22"])
    assert result.exit_code == 0, result.output
    assert result.output == "port=22\n"


def test_password_option_limit(runner):
    """R7: password_option forwards prompt_max_attempts."""

    @click.command()
    @click.password_option(prompt_max_attempts=1)
    def cli(password):
        click.echo("ok")

    result = runner.invoke(cli, input="one\ntwo\n")
    assert result.exit_code == 1
    assert result.output.endswith("Error: Aborting after 1 invalid attempt.\n")
