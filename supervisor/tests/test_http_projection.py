import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_qa import contracts as c


class HttpProjectionTests(unittest.TestCase):
    def test_projection_and_rejection(self):
        action = {"operation": "http_assert", "path": "/items", "expected_status": 200,
                  "operator": "json_contains", "expected_body": '{"items":[{"name":"Blue Book"}]}'}
        c.action("web", action)
        def result(body, complete=True):
            return c.http_assertion_result(action, {"status": 200, "body": body, "body_complete": complete})
        self.assertTrue(result('{ "items": [ {"name": "Blue Book", "id": 7} ], "total": 1 }'))
        self.assertFalse(result('{"items":[{"name":"Wrong"}]}'))
        self.assertFalse(result('{"items":[],"items":[{"name":"Blue Book"}]}'))
        self.assertIsNone(result('{"items":', False))
        with self.assertRaises(ValueError):
            c.action("web", dict(action, expected_body='{}'))
        with self.assertRaises(ValueError):
            c.action("web", dict(action, expected_body='{"value":NaN}'))


    def test_record_projection_and_authentication(self):
        action = {"operation": "http_assert", "path": "/inventory", "expected_status": 200,
                  "operator": "json_contains", "expected_body": '{"name":"Camera","stock":5}'}
        c.action("web", action)
        self.assertTrue(c.http_assertion_result(action, {"status": 200, "body_complete": True,
            "body": '[{"id":1,"name":"Camera","stock":5},{"name":"Other","stock":2}]'}))
        self.assertFalse(c.http_assertion_result(action, {"status": 200, "body_complete": True,
            "body": '[{"id":1,"name":"Camera","stock":4}]'}))
        auth = {"username": "member", "password": "member"}
        c.action("web", {"operation": "authenticate", **auth})
        request = {**action, "method": "POST", "json_body": '{"stock":5}', "basic_auth": auth}
        c.action("web", request)
        c.action("web", {"operation": "http_parallel_assert", "requests": [
            request, {**request, "basic_auth": {"username": "staff", "password": "staff"}}]})
        with self.assertRaises(ValueError):
            c.action("web", {"operation": "authenticate", "username": "bad\rname", "password": "x"})
        with self.assertRaises(ValueError):
            c.action("web", {**action, "basic_auth": {"username": "bad:name", "password": "x"}})
        with self.assertRaises(ValueError):
            c.action("web", {**action, "expected_body": '[]'})

    def test_oracle_projection_is_positive_only(self):
        import functional_qa
        expected = '{"name":"Camera","stock":5}'
        observed = '[{"id":1,"name":"Camera","stock":5}]'
        self.assertTrue(functional_qa._effect_matches(expected, observed, True))
        self.assertFalse(functional_qa._effect_matches(expected, observed))
        self.assertFalse(functional_qa._effect_matches(expected, '[{"name":"Camera","stock":4}]', True))
        self.assertFalse(functional_qa._effect_matches(expected, '[{"name":"Camera","stock":5,"stock":4}]', True))


if __name__ == "__main__":
    unittest.main()
