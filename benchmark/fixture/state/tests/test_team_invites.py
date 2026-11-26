from src import team_invites


def test_supported():
    assert team_invites.supported()


def test_refuses_empty():
    assert not team_invites.allowed("")
