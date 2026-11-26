from src import agenda_lifecycle


def test_supported():
    assert agenda_lifecycle.supported()


def test_refuses_empty():
    assert not agenda_lifecycle.allowed("")
