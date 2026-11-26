from src import user_profile


def test_supported():
    assert user_profile.supported()


def test_refuses_empty():
    assert not user_profile.allowed("")
