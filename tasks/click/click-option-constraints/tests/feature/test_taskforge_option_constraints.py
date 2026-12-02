"""Hidden feature tests: conflicts_with / requires constraints on options.

Each test's docstring starts with the requirement ids from instruction.md
that it verifies.
"""

import pytest

import click
from click.core import ParameterSource


def output_cli():
    @click.command()
    @click.option("-j", "--json", "as_json", is_flag=True, conflicts_with=["yaml"])
    @click.option("--yaml/--no-yaml", default=False, envvar="OUT_YAML")
    @click.option("--password", requires="user")
    @click.option("--user", envvar="APP_USER")
    def cli(as_json, yaml, password, user):
        click.echo(f"json={as_json} yaml={yaml} password={password} user={user}")

    return cli


def test_attributes_default_to_empty_tuples():
    """R1: conflicts_with and requires default to empty tuples."""
    option = click.Option(["--a"])
    assert option.conflicts_with == ()
    assert option.requires == ()


def test_attributes_store_tuples_of_names():
    """R1: sequences are stored as tuples, a single string as one name."""
    option = click.Option(["--a"], conflicts_with=["b", "c"], requires="d")
    assert option.conflicts_with == ("b", "c")
    assert option.requires == ("d",)


def test_decorator_passes_constraints():
    """R1: @click.option accepts the new arguments."""

    @click.command()
    @click.option("--a", conflicts_with="b", requires=["c"])
    @click.option("--b")
    @click.option("--c")
    def cli(a, b, c):
        pass

    option = cli.params[0]
    assert option.conflicts_with == ("b",)
    assert option.requires == ("c",)


def test_no_constraint_triggered(runner):
    """R2: unset options never trigger constraints."""
    result = runner.invoke(output_cli(), [])
    assert result.exit_code == 0, result.output
    assert result.output == "json=False yaml=False password=None user=None\n"


def test_conflict_on_command_line(runner):
    """R3, R5: two conflicting options on the command line are a usage error."""
    result = runner.invoke(output_cli(), ["--json", "--yaml"])
    assert result.exit_code == 2
    assert "Usage: cli [OPTIONS]" in result.output
    assert "Error: Option '-j' / '--json' cannot be used together with option '--yaml'." in result.output


def test_conflict_reported_when_declared_on_one_side(runner):
    """R3: the declaring option is named first regardless of argument order."""
    result = runner.invoke(output_cli(), ["--yaml", "-j"])
    assert result.exit_code == 2
    assert "Error: Option '-j' / '--json' cannot be used together with option '--yaml'." in result.output


def test_explicit_false_flag_counts_as_set(runner):
    """R2, R3: '--no-yaml' sets the option even though its value is False."""
    result = runner.invoke(output_cli(), ["--json", "--no-yaml"])
    assert result.exit_code == 2
    assert "cannot be used together with option '--yaml'." in result.output


def test_conflict_from_environment_variable(runner):
    """R2, R3: a value from an environment variable counts as set."""
    result = runner.invoke(output_cli(), ["--json"], env={"OUT_YAML": "1"})
    assert result.exit_code == 2
    assert "Error: Option '-j' / '--json' cannot be used together with option '--yaml'." in result.output


def test_conflict_from_default_map(runner):
    """R2, R3: a value from the context's default_map counts as set."""
    result = runner.invoke(output_cli(), ["--json"], default_map={"yaml": True})
    assert result.exit_code == 2
    assert "cannot be used together with option '--yaml'." in result.output


def test_default_value_does_not_count(runner):
    """R2: a value that comes from the option's own default is not set."""

    @click.command()
    @click.option("--fast", is_flag=True, conflicts_with="safe")
    @click.option("--safe", is_flag=True, default=True)
    def cli(fast, safe):
        click.echo(f"fast={fast} safe={safe}")

    result = runner.invoke(cli, ["--fast"])
    assert result.exit_code == 0, result.output
    assert result.output == "fast=True safe=True\n"


def test_requires_missing(runner):
    """R4, R5: a set option whose requirement is unset is a usage error."""
    result = runner.invoke(output_cli(), ["--password", "s3cret"])
    assert result.exit_code == 2
    assert "Error: Option '--password' requires option '--user'." in result.output


def test_requires_satisfied(runner):
    """R4: the requirement is satisfied by the command line."""
    result = runner.invoke(output_cli(), ["--password", "s3cret", "--user", "ann"])
    assert result.exit_code == 0, result.output
    assert result.output == "json=False yaml=False password=s3cret user=ann\n"


def test_requires_satisfied_by_environment(runner):
    """R2, R4: the requirement is satisfied by an environment variable."""
    result = runner.invoke(output_cli(), ["--password", "s3cret"], env={"APP_USER": "env-user"})
    assert result.exit_code == 0, result.output
    assert "user=env-user" in result.output


def test_requires_not_satisfied_by_plain_default(runner):
    """R2, R4: a required option that only has its default value is not set."""

    @click.command()
    @click.option("--token", requires="host")
    @click.option("--host", default="localhost")
    def cli(token, host):
        click.echo(host)

    result = runner.invoke(cli, ["--token", "t"])
    assert result.exit_code == 2
    assert "Error: Option '--token' requires option '--host'." in result.output


def test_requires_satisfied_by_prompt(runner):
    """R2, R4: a prompted value counts as set."""

    @click.command()
    @click.option("--password", requires="user")
    @click.option("--user", prompt=True)
    def cli(password, user):
        click.echo(f"user={user}")

    result = runner.invoke(cli, ["--password", "x"], input="bob\n")
    assert result.exit_code == 0, result.output
    assert result.output.endswith("user=bob\n")


def test_constraint_on_unset_option_is_ignored(runner):
    """R3, R4: constraints only apply when the declaring option is set."""

    @click.command()
    @click.option("--a", conflicts_with="b", requires="c")
    @click.option("--b")
    @click.option("--c")
    def cli(a, b, c):
        click.echo("ok")

    result = runner.invoke(cli, ["--b", "1"])
    assert result.exit_code == 0, result.output
    assert result.output == "ok\n"


def test_multiple_names_and_first_violation(runner):
    """R6: options in declaration order, conflicts before requires."""

    @click.command()
    @click.option("--a", is_flag=True, conflicts_with=["b", "c"], requires=["d"])
    @click.option("--b", is_flag=True)
    @click.option("--c", is_flag=True, conflicts_with="d")
    @click.option("--d", is_flag=True)
    def cli(a, b, c, d):
        click.echo("ok")

    result = runner.invoke(cli, ["--c", "--a"])
    assert "Error: Option '--a' cannot be used together with option '--c'." in result.output
    result = runner.invoke(cli, ["--a"])
    assert "Error: Option '--a' requires option '--d'." in result.output
    result = runner.invoke(cli, ["--d", "--c"])
    assert "Error: Option '--c' cannot be used together with option '--d'." in result.output


def test_processing_errors_come_first(runner):
    """R6: conversion and missing-parameter errors are reported before constraints."""

    @click.command()
    @click.option("--json", is_flag=True, conflicts_with="yaml")
    @click.option("--yaml", is_flag=True)
    @click.option("--count", type=int)
    @click.option("--name", required=True)
    def cli(json, yaml, count, name):
        pass

    result = runner.invoke(cli, ["--json", "--yaml", "--count", "x", "--name", "n"])
    assert "Invalid value for '--count'" in result.output
    result = runner.invoke(cli, ["--json", "--yaml"])
    assert "Missing option '--name'" in result.output


def test_callback_not_called_on_violation(runner):
    """R3: the command callback does not run when a constraint is violated."""
    calls = []

    @click.command()
    @click.option("--a", is_flag=True, conflicts_with="b")
    @click.option("--b", is_flag=True)
    def cli(a, b):
        calls.append((a, b))

    runner.invoke(cli, ["--a", "--b"])
    assert calls == []


def test_help_still_works(runner):
    """R7: eager options such as --help run before the checks."""
    result = runner.invoke(output_cli(), ["--json", "--yaml", "--help"])
    assert result.exit_code == 0, result.output
    assert "Usage: cli [OPTIONS]" in result.output
    assert "cannot be used together" not in result.output


def test_unknown_name_raises_type_error(runner):
    """R8: a constraint naming an unknown option is a programming error."""

    @click.command()
    @click.option("--a", conflicts_with="missing")
    def cli(a):
        pass

    result = runner.invoke(cli, [])
    assert isinstance(result.exception, TypeError)
    assert str(result.exception) == "Option '--a' declares a constraint on unknown option 'missing'."


def test_argument_name_is_not_an_option(runner):
    """R8: names must refer to options; arguments are rejected."""

    @click.command()
    @click.argument("src")
    @click.option("--a", requires="src")
    def cli(src, a):
        pass

    result = runner.invoke(cli, ["x"])
    assert isinstance(result.exception, TypeError)
    assert str(result.exception) == "Option '--a' declares a constraint on unknown option 'src'."


def test_flag_spelling_is_not_a_name(runner):
    """R1, R8: constraints use parameter names, not flags such as '--yaml'."""

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with="--yaml")
    @click.option("--yaml", is_flag=True)
    def cli(as_json, yaml):
        pass

    result = runner.invoke(cli, [])
    assert isinstance(result.exception, TypeError)


def test_resilient_parsing_skips_checks():
    """R9: no constraint errors while parsing resiliently (shell completion)."""
    cli = output_cli()
    ctx = cli.make_context("cli", ["--json", "--yaml"], resilient_parsing=True)
    assert ctx.params["as_json"] is True
    assert ctx.get_parameter_source("yaml") is ParameterSource.COMMANDLINE


def test_group_options_are_checked(runner):
    """R10: constraints on a group's own options are enforced."""

    @click.group()
    @click.option("--verbose", is_flag=True, conflicts_with="quiet")
    @click.option("--quiet", is_flag=True)
    def cli(verbose, quiet):
        pass

    @cli.command()
    def run():
        click.echo("ran")

    result = runner.invoke(cli, ["--verbose", "--quiet", "run"])
    assert result.exit_code == 2
    assert "Error: Option '--verbose' cannot be used together with option '--quiet'." in result.output
    assert "ran" not in result.output


@pytest.mark.parametrize("args", [["--json"], ["--yaml"], ["--password", "p", "--user", "u"]])
def test_valid_combinations_pass(runner, args):
    """R3, R4: valid combinations run the command normally."""
    result = runner.invoke(output_cli(), args)
    assert result.exit_code == 0, result.output
