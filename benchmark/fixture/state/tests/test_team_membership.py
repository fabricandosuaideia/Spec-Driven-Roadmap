from src import team_membership


def test_supported():
    assert team_membership.supported()


def test_refuses_empty():
    assert not team_membership.allowed("")
