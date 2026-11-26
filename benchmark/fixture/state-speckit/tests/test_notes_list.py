from src import notes_create, notes_list


def test_newest_first():
    notes_create.NOTES[:] = [{"title": "old"}, {"title": "new"}]
    assert notes_list.list_notes()[0]["title"] == "new"


def test_empty_store_lists_nothing():
    notes_create.NOTES[:] = []
    assert notes_list.list_notes() == []
