import unittest

from reading_list import ReadingList


class ReadingListTest(unittest.TestCase):
    def test_add_and_list(self):
        books = ReadingList()
        books.add("Dune")
        books.add("Dune")
        books.add("Kindred")
        self.assertEqual(books.titles(), ["Dune", "Kindred"])
