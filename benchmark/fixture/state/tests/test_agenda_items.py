from src import agenda_items


def test_supported():
    assert agenda_items.supported()


def test_refuses_empty():
    assert not agenda_items.allowed("")
