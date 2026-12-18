from core.auth import should_handle


def test_owner_in_private_chat_is_allowed():
    assert should_handle(111, "private", 111)


def test_other_user_is_ignored():
    assert not should_handle(222, "private", 111)


def test_owner_in_group_is_ignored():
    assert not should_handle(111, "group", 111)
    assert not should_handle(111, "supergroup", 111)


def test_fails_closed_without_owner_or_user():
    assert not should_handle(111, "private", None)
    assert not should_handle(None, "private", 111)
