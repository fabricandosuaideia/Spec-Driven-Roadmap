from src import account_signup


def test_supported():
    assert account_signup.supported()


def test_refuses_empty():
    assert not account_signup.allowed("")
