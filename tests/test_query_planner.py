import unittest

from app.services.query_planner import _decode_json_object, _json_schema


class QueryPlannerResponseTests(unittest.TestCase):
    def test_decodes_plain_json_object(self):
        self.assertEqual(
            _decode_json_object('{"answer":"ok","source_ids":[0]}'),
            {"answer": "ok", "source_ids": [0]},
        )

    def test_decodes_json_wrapped_in_markdown_fence(self):
        self.assertEqual(
            _decode_json_object('```json\n{"queries":["find method"]}\n```'),
            {"queries": ["find method"]},
        )

    def test_decodes_json_object_surrounded_by_prose(self):
        self.assertEqual(
            _decode_json_object('Result: {"sufficient":true} done'), {"sufficient": True}
        )

    def test_synthesis_schema_requires_expected_fields(self):
        schema = _json_schema("synthesis")
        self.assertEqual(schema["required"], ["answer", "source_ids"])
        self.assertEqual(schema["properties"]["source_ids"]["items"]["type"], "integer")


if __name__ == "__main__":
    unittest.main()
