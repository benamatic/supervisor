import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kpi_projection import native_operations


class NativeMetricsTest(unittest.TestCase):
    def test_unique_timed_leases_and_legacy_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "native-qa"
            folder.mkdir()
            with closing(sqlite3.connect(folder / "native.sqlite")) as db, db:
                db.executescript("""
                    CREATE TABLE leases(id TEXT PRIMARY KEY);
                    CREATE TABLE timings(lease TEXT PRIMARY KEY,data TEXT);
                    CREATE TABLE attempts(seq INTEGER PRIMARY KEY,started REAL,finished REAL,evidence TEXT);
                    INSERT INTO leases VALUES ('a'),('b'),('old');
                    INSERT INTO attempts VALUES (1,100,101,'proof'),(2,102,103,NULL);
                """)
                db.executemany("INSERT INTO timings VALUES (?,?)", [
                    ("a", json.dumps({"acquired_at": 100, "acquisition_seconds": 2})),
                    ("b", json.dumps({"acquired_at": 101, "readiness": {"status": "failed"}})),
                    ("old", "{}")])
            result = native_operations(tmp)
            self.assertEqual(result["acquired"], ["a"])
            self.assertEqual(result["failed_acquisitions"], ["b"])
            self.assertEqual(result["completed_observations"], ["1"])
            self.assertEqual(result["untimed_leases"], 1)
