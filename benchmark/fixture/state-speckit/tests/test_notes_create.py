import pytest

from src import notes_create


def test_create_returns_the_note():
    assert notes_create.create("a", "b")["title"] == "a"


def test_blank_title_is_rejected():
    with pytest.raises(ValueError):
        notes_create.create("  ")
