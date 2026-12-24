import unittest
from calc import add

class Addition(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(7, 3), 10)
