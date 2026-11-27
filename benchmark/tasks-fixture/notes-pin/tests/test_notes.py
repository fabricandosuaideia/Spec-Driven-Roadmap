import unittest

from src import notes


class NotesTest(unittest.TestCase):
    def setUp(self):
        notes.NOTES.clear()

    def test_add_note_returns_ids_in_creation_order(self):
        self.assertEqual([notes.add_note("a"), notes.add_note("b")], [1, 2])

    def test_list_notes_keeps_creation_order(self):
        notes.add_note("a")
        notes.add_note("b")
        self.assertEqual([n["id"] for n in notes.list_notes()], [1, 2])
