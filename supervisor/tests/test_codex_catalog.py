"""Offline catalog protocol and cache checks."""
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import codex_catalog as catalog


class CatalogTests(unittest.TestCase):
    def test_visible_only(self):
        replies = [{}, {"data": [{"model": "one"}, {"model": "hidden", "hidden": True}],
                        "nextCursor": "second"},
                   {"data": [{"model": "one"}, {"model": "two"}, {"model": "bad id"}]}]
        stream = [json.dumps(dict(id=i, result=result)) for i, result in enumerate(replies, 1)]
        process = SimpleNamespace(stdin=io.StringIO(), stdout=iter(stream))
        self.assertEqual(catalog._models(process), ("one", "two"))
        calls = [json.loads(line) for line in process.stdin.getvalue().splitlines()]
        self.assertEqual([row["method"] for row in calls], ["initialize", "initialized", "model/list", "model/list"])
        self.assertEqual(calls[-1]["params"]["cursor"], "second")

    def test_cache_and_unavailable_cli(self):
        with patch.object(catalog, "_cache", (0, ())), patch.object(catalog, "_discover", side_effect=OSError) as discover:
            self.assertEqual(catalog.visible_models(), [])
            self.assertEqual(catalog.visible_models(), [])
            discover.assert_called_once()
