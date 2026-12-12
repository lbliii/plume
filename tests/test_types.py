import pytest

from bangle.types import (
    DictOf, ListOf, OptionalOf, RecordRef, Scalar, TypeSyntaxError, check_value, fill_optional, parse_type, render_type,
)

RECORDS = {"Task": {"title": Scalar("str"), "due": OptionalOf(Scalar("str"))}}


@pytest.mark.parametrize(
    "text, expected",
    [
        ("str", Scalar("str")),
        ("int?", OptionalOf(Scalar("int"))),
        ("list[Task]", ListOf(RecordRef("Task"))),
        ("dict[str, list[int]]", DictOf(ListOf(Scalar("int")))),
        ("list[str?]?", OptionalOf(ListOf(OptionalOf(Scalar("str"))))),
    ],
)
def test_parse_and_round_trip(text, expected):
    assert parse_type(text) == expected
    assert parse_type(render_type(expected)) == expected


@pytest.mark.parametrize("text", ["", "list[", "dict[int, str]", "lowercase_record", "str str", "list[str]]", "a-b"])
def test_bad_types(text):
    with pytest.raises(TypeSyntaxError):
        parse_type(text)


def test_bool_is_not_an_int_and_int_is_a_float():
    assert check_value(True, Scalar("int"), {}, "x")
    assert not check_value(3, Scalar("float"), {}, "x")
    assert check_value(True, Scalar("float"), {}, "x")


def test_records_are_strict_about_fields():
    t = ListOf(RecordRef("Task"))
    assert not check_value([{"title": "a"}, {"title": "b", "due": None}], t, RECORDS, "tasks")
    problems = check_value([{"title": "a", "extra": 1}, {"due": "x"}], t, RECORDS, "tasks")
    assert any("no field 'extra'" in p for p in problems)
    assert any("missing field 'title'" in p for p in problems)


def test_fill_optional_adds_absent_optional_fields():
    out = fill_optional([{"title": "a"}], ListOf(RecordRef("Task")), RECORDS)
    assert out == [{"title": "a", "due": None}]
