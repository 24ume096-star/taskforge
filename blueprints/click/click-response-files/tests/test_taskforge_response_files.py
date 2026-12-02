"""Hidden feature tests: response files (``@file`` arguments).

Each test's docstring starts with the requirement ids from instruction.md
that it verifies.
"""

import pytest

import click


def make_cli(prefix="@"):
    settings = {} if prefix is None else {"response_file_prefix": prefix}

    @click.command(context_settings=settings)
    @click.option("--name", default="anon")
    @click.option("--tag", multiple=True)
    @click.argument("items", nargs=-1)
    def cli(name, tag, items):
        click.echo(f"name={name}")
        click.echo(f"tags={list(tag)}")
        click.echo(f"items={list(items)}")

    return cli


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_context_setting_defaults_to_none():
    """R1: Context.response_file_prefix defaults to None."""
    ctx = click.Context(click.Command("cli"))
    assert ctx.response_file_prefix is None
    ctx = click.Context(click.Command("cli"), response_file_prefix="@")
    assert ctx.response_file_prefix == "@"


def test_disabled_by_default(runner, workdir):
    """R1: without the setting, @arguments are passed through unchanged."""
    write(workdir / "args.txt", "--name\nbob\n")
    cli = make_cli(prefix=None)
    assert cli.make_context("cli", []).response_file_prefix is None
    result = runner.invoke(cli, ["@args.txt"])
    assert result.exit_code == 0, result.output
    assert "items=['@args.txt']" in result.output
    assert "name=anon" in result.output


def test_basic_expansion(runner, workdir):
    """R3, R4: each line of the file becomes one argument in place."""
    write(workdir / "args.txt", "--name\nbob\n--tag\nx\n")
    result = runner.invoke(make_cli(), ["first", "@args.txt", "last"])
    assert result.exit_code == 0, result.output
    assert result.output == "name=bob\ntags=['x']\nitems=['first', 'last']\n"


def test_absolute_path(runner, tmp_path):
    """R3: absolute paths work."""
    path = write(tmp_path / "abs.txt", "--name\nabs\n")
    result = runner.invoke(make_cli(), [f"@{path}"])
    assert result.exit_code == 0, result.output
    assert "name=abs" in result.output


def test_lines_are_trimmed_and_not_split(runner, workdir):
    """R4: whitespace is trimmed and a line is never split into words."""
    write(workdir / "args.txt", "   --name   \n  John Smith\t\n  'quoted value'  \n")
    result = runner.invoke(make_cli(), ["@args.txt"])
    assert result.exit_code == 0, result.output
    assert result.output == "name=John Smith\ntags=[]\nitems=[\"'quoted value'\"]\n"


def test_blank_lines_and_comments_are_skipped(runner, workdir):
    """R4: blank lines and lines starting with # (after whitespace) are ignored."""
    write(
        workdir / "args.txt",
        "# release settings\n\n--name\n\t\n   # indented comment\nrel\n\n--tag\nt1\n#--tag\n#t2\n",
    )
    result = runner.invoke(make_cli(), ["@args.txt"])
    assert result.exit_code == 0, result.output
    assert result.output == "name=rel\ntags=['t1']\nitems=[]\n"


def test_hash_inside_line_is_kept(runner, workdir):
    """R4: only lines starting with # are comments."""
    write(workdir / "args.txt", "--tag\nissue#42\n")
    result = runner.invoke(make_cli(), ["@args.txt"])
    assert "tags=['issue#42']" in result.output


def test_crlf_line_endings(runner, workdir):
    """R4: Windows line endings are handled."""
    (workdir / "args.txt").write_bytes(b"--name\r\nwin\r\n")
    result = runner.invoke(make_cli(), ["@args.txt"])
    assert result.exit_code == 0, result.output
    assert "name=win" in result.output


def test_empty_file_contributes_nothing(runner, workdir):
    """R4: an empty response file adds no arguments."""
    write(workdir / "empty.txt", "")
    result = runner.invoke(make_cli(), ["a", "@empty.txt", "b"])
    assert result.output.endswith("items=['a', 'b']\n")


def test_nested_files(runner, workdir):
    """R5: references inside a response file are expanded too."""
    write(workdir / "outer.txt", "--name\nouter\n@inner.txt\nafter\n")
    write(workdir / "inner.txt", "--tag\nfrom-inner\n")
    result = runner.invoke(make_cli(), ["@outer.txt"])
    assert result.exit_code == 0, result.output
    assert result.output == "name=outer\ntags=['from-inner']\nitems=['after']\n"


def test_nested_relative_paths_use_cwd(runner, workdir):
    """R5: relative paths resolve against the working directory, not the file."""
    write(workdir / "conf" / "main.txt", "@extra.txt\n")
    write(workdir / "extra.txt", "--name\nfrom-cwd\n")
    write(workdir / "conf" / "extra.txt", "--name\nfrom-conf-dir\n")
    result = runner.invoke(make_cli(), ["@conf/main.txt"])
    assert result.exit_code == 0, result.output
    assert "name=from-cwd" in result.output


def test_same_file_twice_is_allowed(runner, workdir):
    """R6: using a file twice in sequence is not recursion."""
    write(workdir / "tag.txt", "--tag\nt\n")
    result = runner.invoke(make_cli(), ["@tag.txt", "@tag.txt"])
    assert result.exit_code == 0, result.output
    assert "tags=['t', 't']" in result.output


def test_direct_recursion(runner, workdir):
    """R6: a file that references itself is a usage error."""
    write(workdir / "loop.txt", "--name\nx\n@loop.txt\n")
    result = runner.invoke(make_cli(), ["@loop.txt"])
    assert result.exit_code == 2
    assert "Error: Response file 'loop.txt' is included recursively." in result.output


def test_indirect_recursion(runner, workdir):
    """R6: a cycle through another file is reported with the path as written."""
    write(workdir / "a.txt", "@b.txt\n")
    write(workdir / "b.txt", "@./a.txt\n")
    result = runner.invoke(make_cli(), ["@a.txt"])
    assert result.exit_code == 2
    assert "Error: Response file './a.txt' is included recursively." in result.output


def test_escaped_prefix(runner, workdir):
    """R7: a doubled prefix is an escaped literal; one prefix is removed."""
    result = runner.invoke(make_cli(), ["@@user", "@@@x"])
    assert result.exit_code == 0, result.output
    assert "items=['@user', '@@x']" in result.output


def test_prefix_alone_is_kept(runner, workdir):
    """R7: the prefix on its own is an ordinary argument."""
    result = runner.invoke(make_cli(), ["@"])
    assert result.exit_code == 0, result.output
    assert "items=['@']" in result.output


def test_escape_inside_file(runner, workdir):
    """R7: escapes also apply to arguments read from a file."""
    write(workdir / "args.txt", "--tag\n@@team\n")
    result = runner.invoke(make_cli(), ["@args.txt"])
    assert "tags=['@team']" in result.output


def test_double_dash_stops_expansion(runner, workdir):
    """R8: arguments after a standalone -- are not expanded or unescaped."""
    write(workdir / "args.txt", "--name\nbob\n")
    result = runner.invoke(make_cli(), ["@args.txt", "--", "@args.txt", "@@raw"])
    assert result.exit_code == 0, result.output
    assert result.output == "name=bob\ntags=[]\nitems=['@args.txt', '@@raw']\n"


def test_double_dash_from_file_stops_expansion(runner, workdir):
    """R8: a -- produced by a response file also ends expansion."""
    write(workdir / "args.txt", "--name\nbob\n--\n@inner.txt\n")
    write(workdir / "inner.txt", "SHOULD-NOT-APPEAR\n")
    result = runner.invoke(make_cli(), ["@args.txt", "@more.txt"])
    assert result.exit_code == 0, result.output
    assert result.output == "name=bob\ntags=[]\nitems=['@inner.txt', '@more.txt']\n"


def test_missing_file(runner, workdir):
    """R9: an unreadable file is a usage error naming the path."""
    result = runner.invoke(make_cli(), ["@missing.txt"])
    assert result.exit_code == 2
    assert "Usage: cli [OPTIONS] [ITEMS]..." in result.output
    assert "Error: Could not read response file 'missing.txt': " in result.output
    assert "No such file or directory" in result.output


def test_directory_is_an_error(runner, workdir):
    """R9: a directory is not a response file."""
    (workdir / "folder").mkdir()
    result = runner.invoke(make_cli(), ["@folder"])
    assert result.exit_code == 2
    assert "Error: Could not read response file 'folder': " in result.output


def test_invalid_utf8_is_an_error(runner, workdir):
    """R4, R9: files must be UTF-8."""
    (workdir / "bad.txt").write_bytes(b"--name\n\xff\xfe\n")
    result = runner.invoke(make_cli(), ["@bad.txt"])
    assert result.exit_code == 2
    assert "Error: Could not read response file 'bad.txt': " in result.output


def test_utf8_content(runner, workdir):
    """R4: UTF-8 content is decoded."""
    write(workdir / "args.txt", "--name\nJosé\n")
    result = runner.invoke(make_cli(), ["@args.txt"])
    assert "name=José" in result.output


def test_group_expands_for_subcommands(runner, workdir):
    """R2: the top-level group expands; subcommands get the expanded args."""

    @click.group(context_settings={"response_file_prefix": "@"})
    def cli():
        pass

    @cli.command()
    @click.option("--count", type=int)
    def run(count):
        click.echo(f"count={count}")

    write(workdir / "cmd.txt", "run\n--count\n3\n")
    result = runner.invoke(cli, ["@cmd.txt"])
    assert result.exit_code == 0, result.output
    assert result.output == "count=3\n"


def test_subcommand_setting_has_no_effect(runner, workdir):
    """R2: only the top-level context's setting is used."""

    @click.group()
    def cli():
        pass

    @cli.command(context_settings={"response_file_prefix": "@"})
    @click.argument("value")
    def show(value):
        click.echo(value)

    write(workdir / "args.txt", "expanded\n")
    result = runner.invoke(cli, ["show", "@args.txt"])
    assert result.exit_code == 0, result.output
    assert result.output == "@args.txt\n"


def test_make_context_expands(workdir):
    """R2, R3: expansion happens when the top-level context is made."""
    write(workdir / "args.txt", "--name\nctx\n")
    ctx = make_cli().make_context("cli", ["@args.txt"])
    assert ctx.params["name"] == "ctx"


def test_resilient_parsing_does_not_expand(workdir):
    """R10: no expansion (and no errors) during resilient parsing."""
    cli = make_cli()
    ctx = cli.make_context("cli", ["@missing.txt"], resilient_parsing=True)
    assert ctx.params["items"] == ("@missing.txt",)


def test_custom_prefix(runner, workdir):
    """R1, R3, R7: any prefix string works, including escapes."""
    write(workdir / "args.txt", "--name\nplus\n")
    result = runner.invoke(make_cli(prefix="+"), ["+args.txt", "++literal", "@args.txt"])
    assert result.exit_code == 0, result.output
    assert result.output == "name=plus\ntags=[]\nitems=['+literal', '@args.txt']\n"
