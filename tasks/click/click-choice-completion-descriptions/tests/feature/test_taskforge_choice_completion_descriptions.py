import click
import pytest


def test_completion_help_can_be_passed_positionally() -> None:
    """R1: completion_help is accepted as the third positional argument."""
    choice = click.Choice(["a", "b"], False, {"a": "A"})
    assert choice.case_sensitive is False
    assert choice.completion_help == {"a": "A"}


def test_completion_help_can_be_passed_by_keyword() -> None:
    """R1: completion_help is accepted as a keyword argument."""
    choice = click.Choice(["a"], completion_help={"a": "A"})
    assert choice.completion_help == {"a": "A"}


def test_completion_help_parameter_is_after_case_sensitive() -> None:
    """R1: completion_help follows case_sensitive and defaults to None."""
    import inspect

    params = inspect.signature(click.Choice.__init__).parameters
    names = list(params)
    assert "completion_help" in params
    assert names.index("completion_help") == names.index("case_sensitive") + 1
    assert params["completion_help"].default is None


def test_completion_help_defaults_to_empty_dict() -> None:
    """R1: omitting completion_help stores an empty dict."""
    choice = click.Choice(["a"])
    assert choice.completion_help == {}
    assert type(choice.completion_help) is dict


@pytest.mark.parametrize(
    ("value", "type_name"),
    [([], "list"), ("text", "str"), (42, "int")],
)
def test_completion_help_requires_mapping(value: object, type_name: str) -> None:
    """R1: non-mapping completion_help raises TypeError with the type name."""
    with pytest.raises(TypeError) as exc_info:
        click.Choice(["a"], completion_help=value)

    assert str(exc_info.value) == f"completion_help must be a mapping, got {type_name}."


def test_completion_help_is_shallow_copied() -> None:
    """R1: the source mapping is copied and later mutation has no effect."""
    source = {"a": "A"}
    choice = click.Choice(["a", "b"], completion_help=source)

    assert choice.completion_help is not source
    assert type(choice.completion_help) is dict

    source["a"] = "changed"
    source["b"] = "B"

    assert choice.completion_help == {"a": "A"}


def test_completion_help_accepts_non_dict_mapping() -> None:
    """R1: any Mapping is accepted and stored as a plain dict."""
    from types import MappingProxyType

    source = MappingProxyType({"a": "A"})
    choice = click.Choice(["a"], completion_help=source)

    assert type(choice.completion_help) is dict
    assert choice.completion_help == {"a": "A"}


def test_completion_help_unknown_key_message() -> None:
    """R2: an unknown key raises ValueError with the key repr."""
    with pytest.raises(ValueError) as exc_info:
        click.Choice(["a", "b"], completion_help={"c": "C"})

    assert str(exc_info.value) == "completion_help key 'c' is not one of the choices."


def test_completion_help_unknown_non_string_key_message() -> None:
    """R2: key repr is used for non-string unknown keys."""
    with pytest.raises(ValueError) as exc_info:
        click.Choice([1, 2], completion_help={3: "Three"})

    assert str(exc_info.value) == "completion_help key 3 is not one of the choices."


@pytest.mark.parametrize(
    ("description", "type_name"),
    [(1, "int"), (None, "NoneType"), ([], "list")],
)
def test_completion_help_description_must_be_string(
    description: object, type_name: str
) -> None:
    """R2: non-string descriptions raise ValueError with the value type name."""
    with pytest.raises(ValueError) as exc_info:
        click.Choice(["a"], completion_help={"a": description})

    assert (
        str(exc_info.value)
        == f"completion_help value for 'a' must be a string, got {type_name}."
    )


def test_completion_help_checks_key_before_value() -> None:
    """R2: key membership is checked before the value type for one entry."""
    with pytest.raises(ValueError) as exc_info:
        click.Choice(["a"], completion_help={"b": 1})

    assert str(exc_info.value) == "completion_help key 'b' is not one of the choices."


@pytest.mark.parametrize(
    ("mapping", "message"),
    [
        (
            {"a": 1, "b": "B"},
            "completion_help value for 'a' must be a string, got int.",
        ),
        (
            {"b": "B", "a": 1},
            "completion_help key 'b' is not one of the choices.",
        ),
        (
            {"a": "A", "b": 1},
            "completion_help key 'b' is not one of the choices.",
        ),
    ],
)
def test_completion_help_validates_in_mapping_order(
    mapping: dict, message: str
) -> None:
    """R2: entries are validated in mapping order and the first invalid wins."""
    with pytest.raises(ValueError) as exc_info:
        click.Choice(["a"], completion_help=mapping)

    assert str(exc_info.value) == message


def test_completion_help_keys_are_not_case_normalized() -> None:
    """R2, R5: validation uses original choices and does not apply case folding."""
    with pytest.raises(ValueError) as exc_info:
        click.Choice(["Foo"], case_sensitive=False, completion_help={"foo": "lower"})

    assert str(exc_info.value) == "completion_help key 'foo' is not one of the choices."


def test_completion_help_keys_are_not_string_normalized() -> None:
    """R2, R5: keys are compared as original objects, not normalized strings."""
    with pytest.raises(ValueError) as exc_info:
        click.Choice([1], completion_help={"1": "one"})

    assert str(exc_info.value) == "completion_help key '1' is not one of the choices."


def test_completion_help_allows_empty_description() -> None:
    """R2, R4: an empty string is a valid description and remains empty help."""
    choice = click.Choice(["a"], completion_help={"a": ""})

    assert choice.completion_help == {"a": ""}

    items = choice.shell_complete(None, None, "")
    assert len(items) == 1
    assert items[0].value == "a"
    assert items[0].help == ""


def test_shell_complete_attaches_help_to_all_matches() -> None:
    """R3: every matching choice gets its description as CompletionItem.help."""
    choice = click.Choice(
        ["json", "yaml"],
        completion_help={
            "json": "JavaScript Object Notation",
            "yaml": "YAML Ain't Markup Language",
        },
    )

    items = choice.shell_complete(None, None, "")

    assert [(item.value, item.help) for item in items] == [
        ("json", "JavaScript Object Notation"),
        ("yaml", "YAML Ain't Markup Language"),
    ]
    assert [item.type for item in items] == ["plain", "plain"]


def test_shell_complete_filters_and_keeps_help() -> None:
    """R3: the incomplete prefix still filters items with descriptions."""
    choice = click.Choice(
        ["json", "yaml"],
        completion_help={"json": "JSON", "yaml": "YAML"},
    )

    items = choice.shell_complete(None, None, "y")

    assert [(item.value, item.help) for item in items] == [("yaml", "YAML")]


def test_shell_complete_preserves_choice_order_and_plain_type() -> None:
    """R3, R4: item order follows choices and default type stays plain."""
    choice = click.Choice(
        ["z", "a", "m"],
        completion_help={"m": "M", "z": "Z"},
    )

    items = choice.shell_complete(None, None, "")

    assert [item.value for item in items] == ["z", "a", "m"]
    assert [item.help for item in items] == ["Z", None, "M"]
    assert [item.type for item in items] == ["plain", "plain", "plain"]


def test_shell_complete_respects_case_sensitive_matching() -> None:
    """R3: case-sensitive matching remains unchanged when help is present."""
    choice = click.Choice(
        ["Foo", "bar"],
        completion_help={"Foo": "F", "bar": "B"},
    )

    assert [
        (item.value, item.help) for item in choice.shell_complete(None, None, "F")
    ] == [("Foo", "F")]
    assert choice.shell_complete(None, None, "f") == []


def test_shell_complete_respects_case_insensitive_matching() -> None:
    """R3, R5: case-insensitive matching still looks help up by original choice."""
    choice = click.Choice(
        ["Foo", "bar"],
        case_sensitive=False,
        completion_help={"Foo": "F", "bar": "B"},
    )

    assert [
        (item.value, item.help) for item in choice.shell_complete(None, None, "F")
    ] == [("foo", "F")]
    assert [
        (item.value, item.help) for item in choice.shell_complete(None, None, "B")
    ] == [("bar", "B")]


def test_shell_complete_returns_no_items_when_nothing_matches() -> None:
    """R3: help metadata does not add unmatched items."""
    choice = click.Choice(["a"], completion_help={"a": "A"})

    assert choice.shell_complete(None, None, "b") == []


@pytest.mark.parametrize(
    "kwargs",
    [{}, {"completion_help": None}, {"completion_help": {}}],
)
def test_shell_complete_without_descriptions_has_none_help(kwargs: dict) -> None:
    """R1, R4: omitted, None, and empty mappings all produce help None."""
    choice = click.Choice(["a"], **kwargs)

    assert choice.completion_help == {}

    items = choice.shell_complete(None, None, "")
    assert len(items) == 1
    assert items[0].value == "a"
    assert items[0].help is None


def test_shell_complete_has_none_help_for_unmapped_choice() -> None:
    """R4: a matching choice without a description has help None."""
    choice = click.Choice(["a", "b"], completion_help={"a": "A"})

    items = choice.shell_complete(None, None, "")

    assert [(item.value, item.help) for item in items] == [
        ("a", "A"),
        ("b", None),
    ]


def test_shell_complete_help_lookup_uses_original_choice() -> None:
    """R5: descriptions are selected by the original choice value."""
    choice = click.Choice(
        ["Foo", "bar"],
        case_sensitive=False,
        completion_help={"Foo": "Foo description"},
    )

    items = choice.shell_complete(None, None, "f")

    assert [(item.value, item.help) for item in items] == [
        ("foo", "Foo description")
    ]


def test_shell_complete_distinguishes_original_choices_with_same_normalized_value() -> None:
    """R5: help is selected by original choice, not by normalized value."""
    choice = click.Choice(
        ["foo", "FOO"],
        case_sensitive=False,
        completion_help={"foo": "lower", "FOO": "upper"},
    )

    items = choice.shell_complete(None, None, "")

    assert [(item.value, item.help) for item in items] == [
        ("foo", "lower"),
        ("foo", "upper"),
    ]


def test_shell_complete_help_lookup_for_non_string_choice() -> None:
    """R5: original non-string choices can have descriptions."""
    choice = click.Choice([1, 2], completion_help={1: "one"})

    items = choice.shell_complete(None, None, "1")

    assert [(item.value, item.help) for item in items] == [("1", "one")]


def test_to_info_dict_does_not_include_completion_help() -> None:
    """R6: to_info_dict output is unchanged and excludes completion_help."""
    plain = click.Choice(["a", "b"])
    described = click.Choice(["a", "b"], completion_help={"a": "A"})

    assert described.to_info_dict() == plain.to_info_dict()
    assert "completion_help" not in described.to_info_dict()


def test_get_metavar_unchanged() -> None:
    """R6: completion_help does not alter get_metavar output."""
    plain = click.Choice(["Foo", "bar"], case_sensitive=False)
    described = click.Choice(
        ["Foo", "bar"],
        case_sensitive=False,
        completion_help={"Foo": "Foo description"},
    )

    for param in (click.Option(["--value"]), click.Argument(["value"])):
        assert described.get_metavar(param, None) == plain.get_metavar(param, None)


def test_get_missing_message_unchanged() -> None:
    """R6: completion_help does not alter missing-value messages."""
    plain = click.Choice(["a", "b"])
    described = click.Choice(["a", "b"], completion_help={"a": "A"})
    param = click.Option(["--value"])

    assert described.get_missing_message(param, None) == plain.get_missing_message(
        param, None
    )


@pytest.mark.parametrize(
    ("case_sensitive", "expected"),
    [(True, "Foo"), (False, "foo")],
)
def test_normalize_choice_unchanged(case_sensitive: bool, expected: str) -> None:
    """R6: normalize_choice ignores completion_help."""
    plain = click.Choice(["Foo", "bar"], case_sensitive=case_sensitive)
    described = click.Choice(
        ["Foo", "bar"],
        case_sensitive=case_sensitive,
        completion_help={"Foo": "F"},
    )

    assert (
        described.normalize_choice("Foo", None)
        == plain.normalize_choice("Foo", None)
        == expected
    )


def test_convert_unchanged() -> None:
    """R6: convert returns the same values when descriptions are present."""
    plain = click.Choice(["Foo", "bar"], case_sensitive=False)
    described = click.Choice(
        ["Foo", "bar"],
        case_sensitive=False,
        completion_help={"Foo": "F"},
    )

    for value in ("Foo", "foo", "bar"):
        assert described.convert(value, None, None) == plain.convert(value, None, None)


def test_convert_invalid_message_unchanged() -> None:
    """R6: convert uses the same validation message with descriptions present."""
    plain = click.Choice(["Foo", "bar"], case_sensitive=False)
    described = click.Choice(
        ["Foo", "bar"],
        case_sensitive=False,
        completion_help={"Foo": "F"},
    )

    with pytest.raises(click.BadParameter) as plain_exc:
        plain.convert("baz", None, None)

    with pytest.raises(click.BadParameter) as described_exc:
        described.convert("baz", None, None)

    assert str(described_exc.value) == str(plain_exc.value)


def test_help_output_unchanged(runner) -> None:
    """R6: option help output is unchanged by completion_help."""

    def make_command(choice_type):
        @click.command(name="cmd")
        @click.option("--value", type=choice_type)
        def cmd(value):
            click.echo(value)

        return cmd

    plain_result = runner.invoke(make_command(click.Choice(["a", "b"])), ["--help"])
    described_result = runner.invoke(
        make_command(click.Choice(["a", "b"], completion_help={"a": "A"})),
        ["--help"],
    )

    assert described_result.exit_code == plain_result.exit_code == 0
    assert described_result.output == plain_result.output


def test_parsing_unchanged(runner) -> None:
    """R6: valid parsing behaves the same with completion_help."""

    def make_command(choice_type):
        @click.command(name="cmd")
        @click.option("--value", type=choice_type)
        def cmd(value):
            click.echo(value)

        return cmd

    plain = make_command(click.Choice(["Foo", "bar"], case_sensitive=False))
    described = make_command(
        click.Choice(
            ["Foo", "bar"],
            case_sensitive=False,
            completion_help={"Foo": "F"},
        )
    )

    for args in (["--value", "Foo"], ["--value", "foo"], ["--value", "bar"]):
        plain_result = runner.invoke(plain, args)
        described_result = runner.invoke(described, args)

        assert described_result.exit_code == plain_result.exit_code == 0
        assert described_result.output == plain_result.output


def test_invalid_parsing_message_unchanged(runner) -> None:
    """R6: invalid parsing messages are unchanged by completion_help."""

    def make_command(choice_type):
        @click.command(name="cmd")
        @click.option("--value", type=choice_type)
        def cmd(value):
            click.echo(value)

        return cmd

    plain = make_command(click.Choice(["Foo", "bar"], case_sensitive=False))
    described = make_command(
        click.Choice(
            ["Foo", "bar"],
            case_sensitive=False,
            completion_help={"Foo": "F"},
        )
    )

    plain_result = runner.invoke(plain, ["--value", "baz"])
    described_result = runner.invoke(described, ["--value", "baz"])

    assert described_result.exit_code == plain_result.exit_code == 2
    assert described_result.output == plain_result.output


def test_repr_does_not_include_completion_help() -> None:
    """R6: repr remains free of completion_help metadata."""
    choice = click.Choice(["a"], completion_help={"a": "DESCRIPTION_MARKER"})
    text = repr(choice)

    assert "completion_help" not in text
    assert "DESCRIPTION_MARKER" not in text
