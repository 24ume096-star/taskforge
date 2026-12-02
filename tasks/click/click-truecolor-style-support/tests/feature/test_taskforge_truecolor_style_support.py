import pytest

import click


def test_rgb_foreground_tuple_and_list():
    """R1, R2: hex, tuple and list foreground colors emit the same 24-bit escape."""
    expected = "\x1b[38;2;10;11;12mx\x1b[0m"
    assert click.style("x", fg="#0a0B0c") == expected
    assert click.style("x", fg=(10, 11, 12)) == expected
    assert click.style("x", fg=[10, 11, 12]) == expected


def test_rgb_background_tuple_and_list():
    """R1, R2: hex, tuple and list background colors emit the same 24-bit escape."""
    expected = "\x1b[48;2;10;11;12mx\x1b[0m"
    assert click.style("x", bg="#0a0B0c") == expected
    assert click.style("x", bg=(10, 11, 12)) == expected
    assert click.style("x", bg=[10, 11, 12]) == expected


@pytest.mark.parametrize(
    ("color", "expected"),
    [
        ("#ff0000", "\x1b[38;2;255;0;0m"),
        ("#0a0B0c", "\x1b[38;2;10;11;12m"),
        ("#0A0B0C", "\x1b[38;2;10;11;12m"),
        ("#00000a", "\x1b[38;2;0;0;10m"),
    ],
)
def test_hex_foreground_escape_sequences(color, expected):
    """R1, R2: hex foreground colors decode to exact decimal components."""
    assert click.style("x", fg=color) == expected + "x\x1b[0m"


@pytest.mark.parametrize(
    ("color", "expected"),
    [
        ("#00ff00", "\x1b[48;2;0;255;0m"),
        ("#00000a", "\x1b[48;2;0;0;10m"),
        ("#abcdef", "\x1b[48;2;171;205;239m"),
    ],
)
def test_hex_background_escape_sequences(color, expected):
    """R1, R2: hex background colors use the 48;2 true-color sequence."""
    assert click.style("x", bg=color) == expected + "x\x1b[0m"


def test_hex_case_insensitivity_and_tuple_equivalence():
    """R1, R2: mixed/upper hex and the equivalent tuple decode identically."""
    expected = "\x1b[38;2;10;11;12mx\x1b[0m"
    assert click.style("x", fg=(10, 11, 12)) == expected
    assert click.style("x", fg="#0a0B0c") == expected
    assert click.style("x", fg="#0A0B0C") == expected


def test_named_colors_unchanged():
    """R4: named colors keep their exact foreground and background codes."""
    assert click.style("x", fg="#010203") == "\x1b[38;2;1;2;3mx\x1b[0m"
    colors = {
        "black": (30, 40),
        "red": (31, 41),
        "green": (32, 42),
        "yellow": (33, 43),
        "blue": (34, 44),
        "magenta": (35, 45),
        "cyan": (36, 46),
        "white": (37, 47),
        "reset": (39, 49),
        "bright_black": (90, 100),
        "bright_red": (91, 101),
        "bright_green": (92, 102),
        "bright_yellow": (93, 103),
        "bright_blue": (94, 104),
        "bright_magenta": (95, 105),
        "bright_cyan": (96, 106),
        "bright_white": (97, 107),
    }
    for name, (fg_code, bg_code) in colors.items():
        assert click.style("x", fg=name) == f"\x1b[{fg_code}m" + "x\x1b[0m"
        assert click.style("x", bg=name) == f"\x1b[{bg_code}m" + "x\x1b[0m"


def test_integer_palette_colors_unchanged():
    """R4: integers keep 256-color codes and zero differs from RGB zero."""
    assert click.style("x", fg="#010203") == "\x1b[38;2;1;2;3mx\x1b[0m"
    assert click.style("x", fg=0) == "\x1b[38;5;0mx\x1b[0m"
    assert click.style("x", bg=117) == "\x1b[48;5;117mx\x1b[0m"
    assert click.style("x", fg=(0, 0, 0)) == "\x1b[38;2;0;0;0mx\x1b[0m"
    assert click.style("x", fg=0) != click.style("x", fg=(0, 0, 0))


def test_style_flags_order_with_rgb():
    """R5: fg, bg, flags, text and reset appear in the specified order."""
    result = click.style(
        "x",
        fg="#00ff00",
        bg="#0000ff",
        bold=True,
        dim=True,
        underline=True,
        overline=True,
        italic=True,
        blink=True,
        reverse=True,
        strikethrough=True,
    )
    assert result == (
        "\x1b[38;2;0;255;0m"
        "\x1b[48;2;0;0;255m"
        "\x1b[1m"
        "\x1b[2m"
        "\x1b[4m"
        "\x1b[53m"
        "\x1b[3m"
        "\x1b[5m"
        "\x1b[7m"
        "\x1b[9m"
        "x"
        "\x1b[0m"
    )


def test_reset_false_with_rgb():
    """R5: reset=False omits the trailing reset sequence for RGB colors."""
    assert click.style("x", fg="#00ff00", reset=False) == "\x1b[38;2;0;255;0mx"


@pytest.mark.parametrize(
    "color",
    [
        (256, 0, 0),
        (0, -1, 0),
        (0, 0, 256),
        (1, 2),
        (1, 2, 3, 4),
        ["1", 2, 3],
        [1.0, 2, 3],
        [1, None, 3],
        [True, 0, 0],
        (1, False, 3),
        True,
    ],
)
def test_invalid_foreground_values_raise_unknown_color(color):
    """R1, R3: invalid RGB and bool values raise the exact ValueError."""
    assert click.style("x", fg="#010203") == "\x1b[38;2;1;2;3mx\x1b[0m"
    with pytest.raises(ValueError) as exc_info:
        click.style("x", fg=color)
    assert str(exc_info.value) == f"Unknown color {color!r}"


@pytest.mark.parametrize(
    "color",
    [
        "ff0000",
        "#fff",
        "#ffffffff",
        "",
        "#gg0000",
        "#ff 000",
        "RED",
        "#ff0000\n",
    ],
)
def test_invalid_strings_raise_unknown_color(color):
    """R1, R3: non-named non-#rrggbb strings raise the exact ValueError."""
    assert click.style("x", fg="#010203") == "\x1b[38;2;1;2;3mx\x1b[0m"
    with pytest.raises(ValueError) as exc_info:
        click.style("x", fg=color)
    assert str(exc_info.value) == f"Unknown color {color!r}"


@pytest.mark.parametrize(
    "color",
    [
        (256, 0, 0),
        [1, 2],
        "#ff00",
    ],
)
def test_invalid_background_values_raise_unknown_color(color):
    """R3: invalid background colors raise the exact ValueError."""
    assert click.style("x", bg="#000102") == "\x1b[48;2;0;1;2mx\x1b[0m"
    with pytest.raises(ValueError) as exc_info:
        click.style("x", bg=color)
    assert str(exc_info.value) == f"Unknown color {color!r}"


def test_validation_happens_before_style_flags():
    """R5: invalid fg or bg raises even when style flags are supplied."""
    assert click.style("x", fg="#00ff00", bold=True) == (
        "\x1b[38;2;0;255;0m\x1b[1mx\x1b[0m"
    )
    with pytest.raises(ValueError) as exc_info:
        click.style(
            "x",
            fg="#ff00",
            bold=True,
            dim=True,
            underline=True,
            overline=True,
            italic=True,
            blink=True,
            reverse=True,
            strikethrough=True,
            reset=False,
        )
    assert str(exc_info.value) == "Unknown color '#ff00'"

    with pytest.raises(ValueError) as exc_info:
        click.style(
            "x",
            fg="#00ff00",
            bg=[1, 2],
            bold=True,
            reset=False,
        )
    assert str(exc_info.value) == "Unknown color [1, 2]"


def test_secho_forwards_rgb_fg_and_bg(runner):
    """R6: secho forwards RGB foreground and background values to style."""

    @click.command()
    def cli():
        click.secho("done", fg="#00ff00")
        click.secho("ok", bg=(0, 128, 0))
        click.secho("list", bg=[0, 128, 0])

    result = runner.invoke(cli, [], color=True)
    assert result.output == (
        "\x1b[38;2;0;255;0mdone\x1b[0m\n"
        "\x1b[48;2;0;128;0mok\x1b[0m\n"
        "\x1b[48;2;0;128;0mlist\x1b[0m\n"
    )


def test_secho_bytes_and_bytearray_not_styled(monkeypatch):
    """R6: bytes and bytearray messages reach echo without style escapes."""
    seen = []

    def fake_echo(message=None, **kwargs):
        seen.append(message)

    monkeypatch.setattr("click.termui.echo", fake_echo)
    click.secho("text", fg="#00ff00")
    click.secho(b"bytes", fg="#ff0000", bold=True)
    click.secho(bytearray(b"array"), bg="#0000ff")
    assert seen == [
        "\x1b[38;2;0;255;0mtext\x1b[0m",
        b"bytes",
        bytearray(b"array"),
    ]


def test_unstyle_strips_truecolor_sequences():
    """R6: unstyle removes generated 24-bit foreground and background sequences."""
    styled = click.style("x", fg="#ff0000", bg=(0, 0, 255), bold=True)
    assert styled == (
        "\x1b[38;2;255;0;0m"
        "\x1b[48;2;0;0;255m"
        "\x1b[1m"
        "x"
        "\x1b[0m"
    )
    assert click.unstyle(styled) == "x"
    assert click.unstyle(click.style("y", fg=[0, 255, 0])) == "y"
