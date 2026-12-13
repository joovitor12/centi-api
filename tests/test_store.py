import pytest

from db.nudges import (
    MAX_THEMES,
    NoMatch,
    ThemeLimitReached,
    add_note,
    add_theme,
    finish_note,
    list_themes,
    open_notes,
    remove_theme,
)


def test_a_note_is_finished_by_id_or_by_a_unique_bit_of_its_text():
    add_note("n1", "Pay rent")
    add_note("n2", "Call the bank")
    add_note("n3", "Call mom")

    assert finish_note("n1")["text"] == "Pay rent"
    assert finish_note("bank")["id"] == "n2"

    with pytest.raises(NoMatch) as ambiguous:
        add_note("n4", "Call dad")
        finish_note("call")
    assert {note["id"] for note in ambiguous.value.candidates} == {"n3", "n4"}

    with pytest.raises(NoMatch) as missing:
        finish_note("groceries")
    assert missing.value.candidates == []
    assert [note["id"] for note in open_notes()] == ["n3", "n4"]


def test_themes_are_unique_ignoring_case_and_capped():
    assert add_theme("Artificial intelligence")
    assert not add_theme("artificial INTELLIGENCE")
    for number in range(MAX_THEMES - 1):
        add_theme(f"Theme {number}")

    with pytest.raises(ThemeLimitReached):
        add_theme("One too many")
    assert not add_theme("Theme 0")
    assert len(list_themes()) == MAX_THEMES


def test_removing_a_theme_prefers_an_exact_name_then_a_unique_part():
    add_theme("AI")
    add_theme("AI policy")
    add_theme("Música brasileira")

    assert remove_theme("ai") == "AI"
    assert remove_theme("música") == "Música brasileira"
    with pytest.raises(NoMatch):
        remove_theme("jazz")
    assert list_themes() == ["AI policy"]
