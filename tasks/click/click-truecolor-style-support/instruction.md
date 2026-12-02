# 24-bit color support in style and secho

The repository in `/app` is Click 8.5.1. The terminal UI helpers (`style`, `secho`, `unstyle`) live in `src/click/termui.py`, and the test suite is in `tests/`.

## Goal

Users who pick colors in a design tool get values like `#1E90FF`. Click should accept such strings directly as foreground and background colors and render them as exact 24-bit ANSI colors instead of approximating them with a 256-color palette index. Click 8.5.1 already accepts exact colors as an `(R, G, B)` tuple or list; a hex string must decode to the same components and produce the same sequence, and both forms must be validated and formatted consistently, without changing anything about the color forms and style flags that already work.

## Requirements

### R1. RGB color inputs for fg and bg

For both the `fg` and the `bg` argument of `click.style()` (and therefore of `click.secho()`), two color forms are accepted:

- a `tuple` or `list` of exactly three `int` values, each in the inclusive range 0-255;
- a `str` made of `#` followed by exactly six hexadecimal digits (`0-9`, `a-f`, `A-F`); the digits are case-insensitive and the leading `#` is required.

A string is first compared against the named colors (`black`, `red`, `green`, `yellow`, `blue`, `magenta`, `cyan`, `white`, the `bright_*` variants and `reset`). Any string that is not a named color is treated as a hex color.

A bare `bool` passed directly as `fg` or `bg` is not accepted, even though `bool` subclasses `int`: it is not treated as a 256-color palette index and raises `ValueError` as described in R3. Likewise, `bool` is not accepted as a component of a tuple/list even though it subclasses `int`. No other input forms are added.

### R2. 24-bit escape sequences

An RGB foreground emits the sequence `ESC[38;2;<R>;<G>;<B>m` and an RGB background emits `ESC[48;2;<R>;<G>;<B>m`, where `ESC` is the single character `\x1b` and `<R>`, `<G>`, `<B>` are the decimal (`str(int)`) values of the components separated by `;`, with no spaces, padding, or leading zeros. A hex color is decoded to its three components before formatting, so `#0a0B0c`, `#0A0B0C` and `(10, 11, 12)` all produce the same sequence, and `fg="#ff0000"` yields exactly `'\x1b[38;2;255;0;0m'`.

### R3. Invalid color values raise ValueError

Any `fg`/`bg` value that is not one of the supported forms raises `ValueError` with the message `Unknown color <repr of the value>`, exactly `'Unknown color {colour!r}'.format(colour=value)`. This applies to:

- a bare `bool` passed directly as `fg` or `bg`: `fg=True` raises `ValueError: Unknown color True`, and `bg=False` raises `ValueError: Unknown color False`;
- a tuple or list whose length is not 3;
- a component that is not an `int` (for example a string or a float);
- a component outside the range 0-255;
- a `bool` component;
- a string that is neither a named color nor `#` plus six hex digits: a missing `#` (`"ff0000"`), a wrong length (`"#fff"`, `"#ffffffff"`, `""`), non-hex characters (`"#gg0000"`), or embedded whitespace.

Concrete examples: `fg="#ff00"` raises `ValueError: Unknown color '#ff00'`; `fg=(256, 0, 0)` raises `ValueError: Unknown color (256, 0, 0)`; `bg=[1, 2]` raises `ValueError: Unknown color [1, 2]`; `fg="RED"` raises `ValueError: Unknown color 'RED'`.

### R4. Existing color forms unchanged

Named colors keep their codes and their exact, case-sensitive matching: `fg="red"` gives `'\x1b[31m'`, `bg="red"` gives `'\x1b[41m'`, `fg="bright_blue"` gives `'\x1b[94m'`, `fg="reset"` gives `'\x1b[39m'`, and `bg="reset"` gives `'\x1b[49m'`. Integer colors keep emitting 256-color sequences: `fg=0` gives `'\x1b[38;5;0m'` and `bg=117` gives `'\x1b[48;5;117m'`; an integer is a palette index and is not the same as the RGB triple `(0, 0, 0)`. This integer-palette behavior does not apply to bare `bool` values: even though `bool` subclasses `int`, `fg=True` and `bg=False` are invalid as stated in R1 and R3. The `bold`, `dim`, `underline`, `overline`, `italic`, `blink`, `reverse`, `strikethrough` and `reset` arguments keep their codes, ordering and behavior.

### R5. Ordering and combination with style flags

Inside the string returned by `click.style()`, the foreground escape comes first, then the background escape, then the flag escapes in the order bold, dim, underline, overline, italic, blink, reverse, strikethrough, then the text, then `'\x1b[0m'` when `reset` is true. Validation happens before any of this: an invalid `fg` or `bg` raises `ValueError` no matter which other arguments are given. For example `style("x", fg="#00ff00", bg="#0000ff", bold=True)` returns `'\x1b[38;2;0;255;0m\x1b[48;2;0;0;255m\x1b[1mx\x1b[0m'`, and `style("x", fg="#00ff00", reset=False)` returns `'\x1b[38;2;0;255;0mx'`.

### R6. secho forwarding and unstyle stripping

`click.secho()` forwards `fg` and `bg` to `click.style()`, so `secho("done", fg="#00ff00")` writes `'\x1b[38;2;0;255;0mdone\x1b[0m\n'` to stdout and `secho("done", bg=(0, 128, 0))` writes `'\x1b[48;2;0;128;0mdone\x1b[0m\n'`. Byte and bytearray messages are still passed to `echo` without styling. `click.unstyle()` removes the generated sequences: `unstyle(style("x", fg="#ff0000", bg=(0, 0, 255), bold=True)) == "x"`.

## Example

```python
import click

print(repr(click.style("warning", fg="#ff8800", bold=True)))
print(repr(click.style("ok", bg=(0, 128, 0))))
click.secho("done", fg="#00ff00")
```

Console output (the last line shows the raw bytes written by `secho`):

```
'\x1b[38;2;255;136;0m\x1b[1mwarning\x1b[0m'
'\x1b[48;2;0;128;0mok\x1b[0m'
\x1b[38;2;0;255;0mdone\x1b[0m
```

## Constraints

- Use only the Python standard library; do not add dependencies.
- Do not change the existing public signatures or keyword names of `click.style`, `click.secho` or `click.unstyle`; `fg` and `bg` simply accept more values.
- Every value that is valid today must keep producing byte-for-byte identical output, including named colors, 256-color integers, RGB tuples and lists, all style flags, `reset`, bytes/bytearray handling in `secho`, and `unstyle`. Apart from `#rrggbb` strings, every value that is rejected today must stay rejected; in particular, Click 8.5.1 already rejects a bare `bool` passed as `fg` or `bg` (see R1 and R3).
- The existing test suite must keep passing.
