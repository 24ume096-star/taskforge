"""Hidden feature tests: command aliases for click groups.

Each test's docstring starts with the requirement ids from instruction.md
that it verifies.
"""

import pytest

import click


def make_cli():
    @click.group()
    def cli():
        """Manage files."""

    @cli.command(aliases=["rm", "del"])
    @click.argument("path")
    @click.pass_context
    def remove(ctx, path):
        """Remove a file."""
        click.echo(f"remove {path} as {ctx.info_name}")
        click.echo(f"parent saw {ctx.parent.invoked_subcommand}")

    @cli.command()
    def push():
        """Push changes."""
        click.echo("pushed")

    @cli.command(aliases=["ls"], hidden=True)
    def listing():
        """List files."""
        click.echo("listed")

    return cli


def test_aliases_attribute_defaults_to_empty_tuple():
    """R1: Command.aliases is an empty tuple when no aliases are given."""
    assert click.Command("plain").aliases == ()


def test_aliases_attribute_keeps_declaration_order():
    """R1: aliases are stored as a tuple in declaration order."""
    cmd = click.Command("remove", aliases=["rm", "del", "erase"])
    assert cmd.aliases == ("rm", "del", "erase")
    assert isinstance(click.Command("x", aliases=["a"]).aliases, tuple)


def test_single_string_is_one_alias():
    """R1: a single string is treated as one alias, not as characters."""
    assert click.Command("remove", aliases="rm").aliases == ("rm",)


def test_decorators_accept_aliases():
    """R1: @click.command and @click.group accept aliases."""

    @click.command(aliases=["st"])
    def status():
        pass

    @click.group(aliases=["cfg"])
    def config():
        pass

    assert status.aliases == ("st",)
    assert config.aliases == ("cfg",)


@pytest.mark.parametrize("name", ["remove", "rm", "del"])
def test_invoke_by_name_or_alias(runner, name):
    """R2, R3: an alias runs the command and reports the registered name."""
    result = runner.invoke(make_cli(), [name, "notes.txt"])
    assert result.exit_code == 0, result.output
    assert result.output == "remove notes.txt as remove\nparent saw remove\n"


def test_alias_of_subgroup(runner):
    """R2: aliases work for nested groups too."""

    @click.group()
    def cli():
        pass

    @cli.group(aliases=["cfg"])
    def config():
        pass

    @config.command(aliases=["g"])
    def get():
        click.echo("got")

    result = runner.invoke(cli, ["cfg", "g"])
    assert result.exit_code == 0, result.output
    assert result.output == "got\n"


def test_alias_in_chain_mode(runner):
    """R2: aliases resolve when the group runs in chain mode."""

    @click.group(chain=True)
    def cli():
        pass

    @cli.command(aliases=["b"])
    def build():
        click.echo("build")

    @cli.command(aliases=["t"])
    def test():
        click.echo("test")

    result = runner.invoke(cli, ["b", "t", "build"])
    assert result.exit_code == 0, result.output
    assert result.output == "build\ntest\nbuild\n"


def test_usage_uses_registered_name(runner):
    """R3: help for a command invoked through an alias shows the real name."""
    result = runner.invoke(make_cli(), ["del", "--help"])
    assert result.exit_code == 0, result.output
    assert "Usage: cli remove [OPTIONS] PATH" in result.output


def test_get_command_resolves_alias():
    """R4: get_command returns the aliased command; list_commands has names only."""
    cli = make_cli()
    ctx = click.Context(cli)
    remove = cli.get_command(ctx, "remove")
    assert remove is not None
    assert cli.get_command(ctx, "rm") is remove
    assert cli.get_command(ctx, "del") is remove
    assert cli.get_command(ctx, "nope") is None
    assert cli.list_commands(ctx) == ["listing", "push", "remove"]


def test_help_lists_aliases_next_to_name(runner):
    """R5: the Commands section shows 'name (alias, alias)'."""
    result = runner.invoke(make_cli(), ["--help"])
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    commands = lines[lines.index("Commands:") + 1 :]
    assert [line.split()[0] for line in commands] == ["push", "remove"]
    assert any(
        line.strip().startswith("remove (rm, del)") and line.strip().endswith("Remove a file.")
        for line in commands
    )
    assert any(line.strip().split() == ["push", "Push", "changes."] for line in commands)


def test_help_does_not_list_aliases_separately_or_hidden(runner):
    """R5: aliases are not separate rows and hidden commands stay hidden."""
    result = runner.invoke(make_cli(), ["--help"])
    commands = result.output.split("Commands:", 1)[1]
    assert "\n  rm " not in commands
    assert "\n  del " not in commands
    assert "listing" not in commands
    assert "ls" not in commands


def test_hidden_command_alias_still_resolves(runner):
    """R2, R5: a hidden command is still reachable through its alias."""
    result = runner.invoke(make_cli(), ["ls"])
    assert result.exit_code == 0, result.output
    assert result.output == "listed\n"


def test_help_column_alignment_accounts_for_aliases(runner):
    """R5: help text of every row starts in the same column."""
    result = runner.invoke(make_cli(), ["--help"])
    rows = result.output.split("Commands:\n", 1)[1].splitlines()
    starts = {row.index("Push changes.") if "Push" in row else row.index("Remove a file.") for row in rows}
    assert len(starts) == 1


def test_short_help_is_truncated_next_to_longest_label(runner):
    """R5: the short help is limited to width - 6 - longest label."""

    @click.group(context_settings={"terminal_width": 60})
    def cli():
        pass

    @cli.command(aliases=["rm", "del"], help=" ".join("abcdefghij"[i % 10] for i in range(80)))
    def remove():
        pass

    @cli.command(help="Short.")
    def ls():
        pass

    result = runner.invoke(cli, ["--help"])
    rows = result.output.split("Commands:\n", 1)[1].splitlines()
    assert rows == [
        "  ls                Short.",
        "  remove (rm, del)  a b c d e f g h i j a b c d e f g h...",
    ]


def test_alias_equal_to_own_name_is_ignored(runner):
    """R5, R6: an alias equal to the registered name is ignored everywhere."""
    cli = click.Group("cli")
    cli.add_command(click.Command("remove", aliases=["remove", "rm"], help="Remove."))
    ctx = click.Context(cli)
    assert cli.get_command(ctx, "rm") is cli.get_command(ctx, "remove")
    result = runner.invoke(cli, ["--help"])
    assert "remove (rm)" in result.output

    other = click.Group("cli")
    other.add_command(click.Command("rm"))
    with pytest.raises(ValueError) as excinfo:
        other.add_command(click.Command("remove", aliases=["remove", "rm"]))
    assert str(excinfo.value) == "Alias 'rm' of command 'remove' is already used by command 'rm'."


def test_alias_conflicting_with_command_name():
    """R6: an alias equal to another command's name raises ValueError."""
    cli = click.Group("cli")
    cli.add_command(click.Command("rm"))
    with pytest.raises(ValueError) as excinfo:
        cli.add_command(click.Command("remove", aliases=["rm"]))
    assert str(excinfo.value) == "Alias 'rm' of command 'remove' is already used by command 'rm'."


def test_alias_conflicting_with_other_alias():
    """R6: an alias already used by another command raises ValueError."""
    cli = click.Group("cli")
    cli.add_command(click.Command("delete", aliases=["rm"]))
    with pytest.raises(ValueError) as excinfo:
        cli.add_command(click.Command("remove", aliases=["x", "rm"]))
    assert str(excinfo.value) == "Alias 'rm' of command 'remove' is already used by command 'delete'."


def test_command_name_conflicting_with_alias():
    """R6: a command name equal to an existing alias raises ValueError."""
    cli = click.Group("cli")
    cli.add_command(click.Command("remove", aliases=["rm"]))
    with pytest.raises(ValueError) as excinfo:
        cli.add_command(click.Command("rm"))
    assert str(excinfo.value) == "Command name 'rm' is already used as an alias of command 'remove'."


def test_failed_registration_leaves_group_unchanged():
    """R6: a rejected command is not registered and its aliases do not resolve."""
    cli = click.Group("cli")
    cli.add_command(click.Command("rm"))
    with pytest.raises(ValueError):
        cli.add_command(click.Command("remove", aliases=["erase", "rm"]))
    ctx = click.Context(cli)
    assert cli.list_commands(ctx) == ["rm"]
    assert cli.get_command(ctx, "erase") is None
    assert cli.get_command(ctx, "remove") is None


def test_decorator_conflict_raises():
    """R6: the conflict check also applies to @group.command."""

    @click.group()
    def cli():
        pass

    @cli.command(aliases=["st"])
    def status():
        pass

    with pytest.raises(ValueError):

        @cli.command(aliases=["st"])
        def stash():
            pass


def test_replacing_command_releases_old_aliases():
    """R7: re-registering a name replaces the command and drops its aliases."""
    cli = click.Group("cli")
    old = click.Command("remove", aliases=["rm", "del"])
    new = click.Command("remove", aliases=["erase"])
    cli.add_command(old)
    cli.add_command(new)
    ctx = click.Context(cli)
    assert cli.get_command(ctx, "remove") is new
    assert cli.get_command(ctx, "erase") is new
    assert cli.get_command(ctx, "rm") is None
    assert cli.get_command(ctx, "del") is None


def test_replacing_command_can_reuse_its_own_aliases():
    """R7: the replacement may keep the aliases of the command it replaces."""
    cli = click.Group("cli")
    cli.add_command(click.Command("remove", aliases=["rm"]))
    new = click.Command("remove", aliases=["rm"])
    cli.add_command(new)
    assert cli.get_command(click.Context(cli), "rm") is new


def test_released_alias_can_be_used_by_another_command():
    """R7: once released, an alias can be registered for a different command."""
    cli = click.Group("cli")
    cli.add_command(click.Command("remove", aliases=["rm"]))
    cli.add_command(click.Command("remove"))
    other = click.Command("rmdir", aliases=["rm"])
    cli.add_command(other)
    assert cli.get_command(click.Context(cli), "rm") is other


@pytest.mark.parametrize("as_dict", [False, True])
def test_group_constructor_registers_aliases(runner, as_dict):
    """R8: commands passed to Group(commands=...) register their aliases."""
    remove = click.Command("remove", aliases=["rm"], callback=lambda: click.echo("removed"))
    commands = {"remove": remove} if as_dict else [remove]
    cli = click.Group("cli", commands=commands)
    result = runner.invoke(cli, ["rm"])
    assert result.exit_code == 0, result.output
    assert result.output == "removed\n"


def test_group_constructor_detects_conflicts():
    """R6, R8: conflicting aliases in Group(commands=...) raise ValueError."""
    with pytest.raises(ValueError):
        click.Group(
            "cli",
            commands=[
                click.Command("remove", aliases=["rm"]),
                click.Command("rmdir", aliases=["rm"]),
            ],
        )


def test_unknown_command_suggests_alias(runner):
    """R9: suggestions for an unknown command include aliases."""

    @click.group()
    def cli():
        pass

    @cli.command(aliases=["checkout"])
    def switch():
        pass

    result = runner.invoke(cli, ["chekout"])
    assert result.exit_code == 2
    assert "No such command 'chekout'." in result.output
    assert "Did you mean 'checkout'?" in result.output


def test_unknown_command_suggestions_still_include_names(runner):
    """R9: command names are still suggested alongside aliases."""

    @click.group()
    def cli():
        pass

    @cli.command(aliases=["stat"])
    def status():
        pass

    result = runner.invoke(cli, ["statu"])
    assert "(Did you mean one of: 'stat', 'status'?)" in result.output


def test_token_normalize_func_applies_to_aliases(runner):
    """R10: token_normalize_func is applied before alias lookup."""

    @click.group(context_settings={"token_normalize_func": str.lower})
    def cli():
        pass

    @cli.command(aliases=["rm"])
    @click.pass_context
    def remove(ctx):
        click.echo(ctx.info_name)

    result = runner.invoke(cli, ["RM"])
    assert result.exit_code == 0, result.output
    assert result.output == "remove\n"
