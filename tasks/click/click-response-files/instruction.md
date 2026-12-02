# Response files (`@file` arguments) for Click

You are working in the Git repository of **Click** (`pallets/click`), checked
out at release 8.5.1 in `/app`. Click is a Python toolkit for building command
line interfaces. Its source code is in `src/click/` and its test suite in
`tests/`.

## Goal

Some invocations are too long or too repetitive to type: build tools, deploy
scripts and compilers solve this with *response files*, where an argument such
as `@release.txt` stands for the arguments listed in that file. Python's
`argparse` offers this as `fromfile_prefix_chars`; Click has nothing similar.
Add opt-in response file support to Click.

## Requirements

### R1. Opt-in context setting

- `click.Context` accepts a new keyword argument `response_file_prefix`
  (a string, default `None`) and stores it as the attribute
  `response_file_prefix`. Like every context setting it can be given through a
  command's `context_settings`, e.g.
  `@click.command(context_settings={"response_file_prefix": "@"})`.
- When the setting is `None` (the default), arguments are never expanded and
  Click behaves exactly as before.
- Any non-empty prefix string works, for example `"@"` or `"+"`.

### R2. Where expansion happens

Expansion is done once, on the arguments of the **top-level** context (the
context that has no parent), when that context is created by
`Command.make_context` and before any parsing. That includes running the
command through `main()` / `CliRunner.invoke` and calling `make_context`
directly. For a group, the arguments are expanded before the subcommand is
resolved, so a response file may contain the subcommand name and its options.
A `response_file_prefix` given in a *subcommand's* own `context_settings` has
no effect.

### R3. Response file references

An argument that starts with the prefix and is longer than the prefix (and is
not an escape, see R7) is a reference: the rest of the argument is a file path,
and the argument is replaced, at the same position, by the arguments read from
that file. For example, with the prefix `@`, `cli first @args.txt last` becomes
`cli first <arguments from args.txt> last`.

### R4. File format

- Files are read as UTF-8 text. Both `\n` and `\r\n` line endings work.
- Every line holds one argument. Leading and trailing whitespace of the line is
  removed. The line is never split further and no shell-style processing
  happens: a line `John Smith` is the single argument `John Smith`, and quotes
  are kept as they are.
- Blank lines (empty or whitespace only) are skipped.
- Lines whose first non-whitespace character is `#` are comments and are
  skipped. A `#` elsewhere in a line is kept (`issue#42` is an argument).

### R5. Nested response files

Arguments read from a response file are processed by the same rules, so a
response file can reference other response files. A relative path is always
resolved against the current working directory, not against the directory of
the file that contains the reference.

### R6. Recursion

If a response file is referenced again while it is being expanded (directly in
itself, or through other files), expansion fails with a `click.UsageError`
whose message is `Response file '<path>' is included recursively.`, where
`<path>` is the path exactly as written in the reference that closed the loop.
For example, if `a.txt` contains `@b.txt` and `b.txt` contains `@./a.txt`, the
message is `Response file './a.txt' is included recursively.` Using the same
file several times one after another (`@tag.txt @tag.txt`) is not recursion and
is allowed.

### R7. Escaping the prefix

- An argument that starts with the prefix twice is not a reference; one copy of
  the prefix is removed: `@@user` becomes `@user` and `@@@x` becomes `@@x`.
  This also applies to arguments read from response files.
- An argument that is exactly the prefix (`@`) is kept unchanged.

### R8. End of options

Once an argument that is exactly `--` has been produced, whether it was given on
the command line or read from a response file, every argument after it is kept
unchanged: no references are expanded and no escapes are processed. The `--`
itself is kept, so Click's parser still sees it.

### R9. Errors

If a referenced file cannot be read (it does not exist, it is a directory, it
is not valid UTF-8, ...), expansion fails with a `click.UsageError` (exit code
2, printed with the usual usage lines) whose message starts with
`Could not read response file '<path>': ` followed by a short reason. For
operating-system errors the reason is the error's description (its
`strerror`), for example:

```
Error: Could not read response file 'missing.txt': No such file or directory
```

### R10. Resilient parsing

When the top-level context is created with `resilient_parsing=True` (as shell
completion does), arguments are not expanded and no file is read.

## Example

```python
import click

@click.command(context_settings={"response_file_prefix": "@"})
@click.option("--name")
@click.option("--tag", multiple=True)
@click.argument("files", nargs=-1)
def deploy(name, tag, files):
    click.echo(f"{name} {list(tag)} {list(files)}")
```

With `release.txt`:

```text
# nightly release
--name
nightly build
--tag
@@team
```

```console
$ deploy @release.txt app.tar.gz
nightly build ['@team'] ['app.tar.gz']
```

## Constraints

- Keep every existing behaviour that is not mentioned above unchanged; the
  existing test suite must keep passing.
- Do not add new third-party dependencies.
