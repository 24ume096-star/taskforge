# Command aliases for Click groups

You are working in the Git repository of **Click** (`pallets/click`), checked
out at release 8.5.1 in `/app`. Click is a Python toolkit for building command
line interfaces. Its source code is in `src/click/` and its test suite in
`tests/`.

## Goal

Command line tools often give frequently used subcommands shorter alternative
names, for example `rm` for `remove`. Today a Click group only resolves the
exact name a command was registered under. Add first-class **command aliases**:
a command declares alternative names, and every group it is registered with
accepts those names, resolves them to the command, and documents them on its
help page.

## Requirements

### R1. Declaring aliases

- `click.Command` (and therefore `click.Group`, which subclasses it) accepts a
  new keyword argument `aliases`. The value is stored on the instance as the
  attribute `aliases`, always as a `tuple` of strings in declaration order.
- When `aliases` is not given (or is `None`), the attribute is the empty tuple
  `()`.
- A single string is treated as one alias: `Command("remove", aliases="rm")`
  has `aliases == ("rm",)`.
- The decorators pass the argument through, so `@click.command(aliases=[...])`,
  `@click.group(aliases=[...])`, `@some_group.command(aliases=[...])` and
  `@some_group.group(aliases=[...])` all work.

### R2. Invoking a command through an alias

When a group receives an alias where a subcommand name is expected, it runs the
aliased command with the remaining arguments, exactly as if the registered name
had been used. This works for nested groups, for groups in `chain=True` mode,
and for hidden commands (a hidden command stays reachable through its aliases).

### R3. The registered name stays authoritative

When a command is invoked through an alias, Click reports the name the command
is registered under, not the alias:

- the subcommand's context has `info_name` equal to the registered name, so the
  usage line of `cli rm --help` reads `Usage: cli remove [OPTIONS] PATH`;
- the parent context's `invoked_subcommand` is the registered name.

### R4. Lookup API

- `Group.get_command(ctx, name)` returns the command for a registered name *or*
  for one of the registered aliases, and `None` for anything else.
- `Group.list_commands(ctx)` is unchanged: it returns only registered command
  names (sorted), never aliases.

### R5. Help page

In a group's help page, the "Commands" section shows a command that has aliases
as its registered name followed by the aliases in parentheses, separated by a
comma and a space, in declaration order. Aliases never appear as separate rows.
Commands without aliases are shown as before, rows stay sorted by registered
name, hidden commands stay hidden, and the help texts of all rows remain aligned
in one column. As Click already does for command names, each row's short help is
shortened to at most the formatter's width minus 6 minus the length of the
longest row label, where a label now includes the parenthesized aliases. For
example:

```
Commands:
  push              Push changes.
  remove (rm, del)  Remove a file.
```

### R6. Conflicts are rejected

Within one group, a name can refer to only one command. Registering a command
(through `Group.add_command`, the `@group.command()` / `@group.group()`
decorators, or the `commands` argument of the `Group` constructor) raises
`ValueError` when:

- one of its aliases is already the registered name of another command, or an
  alias of another command. The message is
  `Alias '<alias>' of command '<name>' is already used by command '<other>'.`
  where `<other>` is the registered name of the command that already owns it.
  For example: `Alias 'rm' of command 'remove' is already used by command 'delete'.`
- its own name is already an alias of another command. The message is
  `Command name '<name>' is already used as an alias of command '<other>'.`

A rejected registration leaves the group unchanged: the command is not added and
none of its aliases resolve.

An alias that is identical to the name the command is registered under is
ignored everywhere: it is not a conflict, and it is not shown in the help page
(`Command("remove", aliases=["remove", "rm"])` is listed as `remove (rm)`). The
command's remaining aliases are still registered and checked.

### R7. Replacing a command

Registering a command under a name that is already registered keeps Click's
existing behaviour of replacing the old command. The replaced command's aliases
are released: they stop resolving, and may be reused by the new command or by
any other command added later.

### R8. Commands passed to the constructor

Commands given to `click.Group(commands=...)`, either as a list of commands or
as a mapping of name to command, have their aliases registered just like
commands added later.

### R9. Suggestions for unknown commands

When a group is invoked with an unknown command, the existing "Did you mean"
suggestions consider aliases as well as registered names. For example, with a
command `switch` aliased as `checkout`, running `cli chekout` fails with exit
code 2 and the error contains `No such command 'chekout'.` and
`Did you mean 'checkout'?`. With a command `status` aliased as `stat`, running
`cli statu` suggests both: `(Did you mean one of: 'stat', 'status'?)`.

### R10. Token normalization

A context's `token_normalize_func` applies to aliases exactly as it applies to
command names, so with `context_settings={"token_normalize_func": str.lower}`
the input `RM` resolves the alias `rm`.

## Example

```python
import click

@click.group()
def cli():
    """Manage files."""

@cli.command(aliases=["rm", "del"])
@click.argument("path")
@click.pass_context
def remove(ctx, path):
    """Remove a file."""
    click.echo(f"remove {path} as {ctx.info_name}")
```

```console
$ cli rm notes.txt
remove notes.txt as remove
```

## Constraints

- Keep every existing behaviour that is not mentioned above unchanged; the
  existing test suite must keep passing.
- Do not add new third-party dependencies.
