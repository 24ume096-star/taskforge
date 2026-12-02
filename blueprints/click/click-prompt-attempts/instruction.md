# Limit invalid answers to Click prompts

You are working in the Git repository of **Click** (`pallets/click`), checked
out at release 8.5.1 in `/app`. Click is a Python toolkit for building command
line interfaces. Its source code is in `src/click/` and its test suite in
`tests/`.

## Goal

`click.prompt()` asks again and again until it receives a valid value. That is
friendly for humans but bad for scripts and for sensitive input such as PINs:
a wrong answer piped into a tool can loop until the input runs out, and there
is no way to say "three strikes and you're out". Add an optional limit on the
number of invalid answers.

## Requirements

### R1. New `max_attempts` argument

`click.prompt()` accepts a new keyword argument `max_attempts`. The default,
`None`, keeps today's behaviour: keep asking until a valid value is given.

### R2. What counts as an invalid attempt

Within one call to `prompt()`, each of the following is one invalid attempt:

- an answer rejected by conversion, i.e. the type conversion or the
  `value_proc` raised a `click.UsageError` (this includes `click.BadParameter`,
  which is what the built-in types raise);
- a confirmation that does not match, when `confirmation_prompt` is used.

Both kinds count towards the same limit. A blank answer that is simply asked
again because there is no default does **not** count. A blank answer when
there is a default uses the default, as today.

### R3. Giving up

After each invalid attempt `prompt()` prints exactly the same error line as it
does today (for example `Error: 'a' is not a valid integer.` or
`Error: The two entered values do not match.`). When the number of invalid
attempts reaches `max_attempts`, `prompt()` does not ask again: right after
printing that error line it raises `click.TooManyAttempts` with the number of
attempts (see R4). For example, with `type=int, max_attempts=3` and the answers
`a`, `b`, `c` the user sees:

```
Port: a
Error: 'a' is not a valid integer.
Port: b
Error: 'b' is not a valid integer.
Port: c
Error: 'c' is not a valid integer.
Error: Aborting after 3 invalid attempts.
```

(The last line is how Click reports the uncaught exception, see R4.)

### R4. The `TooManyAttempts` exception

- Add `TooManyAttempts` to `click.exceptions` and export it as
  `click.TooManyAttempts` (the same class).
- It subclasses `click.ClickException`; its exit code is `1`.
- It is constructed as `TooManyAttempts(attempts)` and stores the number on
  the attribute `attempts`.
- Its message (`format_message()`) is `Aborting after <n> invalid attempts.`,
  and for exactly one attempt `Aborting after 1 invalid attempt.`
- When it is not caught inside a command, Click's normal error handling prints
  `Error: <message>` and exits with code 1.

### R5. Success within the limit

If a valid answer arrives before the limit is reached, `prompt()` returns it
as usual (for example two invalid answers and then a valid one with
`max_attempts=3`).

### R6. Validating the argument

`max_attempts` must be `None` or an `int` greater than or equal to 1; booleans
are not accepted. Otherwise `prompt()` raises
`ValueError("max_attempts must be a positive integer.")` immediately, before it
prints or reads anything.

### R7. Options that prompt

`click.Option` (and so `@click.option` and helpers built on it, such as
`@click.password_option`) accepts a new keyword argument `prompt_max_attempts`
(default `None`), stored on the option as the attribute `prompt_max_attempts`.
When the option prompts the user for a value, the limit is passed to the prompt
as `max_attempts`, so an option declared with `prompt=True, type=int,
prompt_max_attempts=2` aborts the command with exit code 1 after two invalid
answers. When the value is given on the command line there is no prompt and the
setting has no effect. The yes/no confirmation used for boolean flags is not
affected.

## Example

```python
import click

@click.command()
@click.option("--port", type=int, prompt=True, prompt_max_attempts=3)
def serve(port):
    click.echo(f"port={port}")

@click.command()
def unlock():
    try:
        click.prompt("PIN", type=int, hide_input=True, max_attempts=3)
    except click.TooManyAttempts as exc:
        click.echo(f"locked after {exc.attempts} tries")
```

## Constraints

- Keep every existing behaviour that is not mentioned above unchanged; the
  existing test suite must keep passing.
- Do not add new third-party dependencies.
