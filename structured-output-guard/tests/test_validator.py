import unittest

from structured_output_guard import ValidationError, extract_json, validate

SCHEMA = {
    "type": "object",
    "required": ["answer"],
    "properties": {"answer": {"type": "string"}},
    "additionalProperties": False,
}


class GuardTests(unittest.TestCase):
    def test_fenced_json_and_schema(self):
        value = extract_json('```json\n{"answer":"ok"}\n```')
        self.assertEqual(validate(value, SCHEMA)["answer"], "ok")

    def test_missing_required_is_rejected(self):
        with self.assertRaisesRegex(ValidationError, "missing required"):
            validate({}, SCHEMA)

    def test_duplicate_keys_are_rejected_before_validation(self):
        for response in ('{"a":0,"a":1}', '```json\n[{"a":0,"\\u0061":1}]\n```'):
            with (
                self.subTest(response=response),
                self.assertRaisesRegex(ValidationError, "duplicate JSON key"),
            ):
                extract_json(response)

    def test_distinct_objects_can_reuse_a_key(self):
        self.assertEqual(extract_json('[{"a":0},{"a":1}]'), [{"a": 0}, {"a": 1}])

    def test_extra_fields_are_rejected(self):
        with self.assertRaisesRegex(ValidationError, "unexpected"):
            validate({"answer": "ok", "secret": "x"}, SCHEMA)

    def test_non_finite_numbers_fail_including_unconstrained_children(self):
        for literal in ("NaN", "Infinity", "-Infinity", "1e9999"):
            with self.subTest(literal=literal), self.assertRaises(ValidationError):
                extract_json('{"n": [' + literal + "]}")
        with self.assertRaises(ValidationError):
            validate({"n": float("nan")}, {"type": "object"})

    def test_full_schema_is_checked_before_matching(self):
        for schema in (
            {"type": "int"},
            {"type": []},
            {"enum": "abc"},
            {"enum": []},
            {"type": "object", "additionalProperties": "false"},
            {"properties": {"optional": {"type": "invalid"}}},
            {"items": None},
            {"type": "integer", "maximum": 4},
        ):
            with self.subTest(schema=schema), self.assertRaises(ValidationError):
                validate({}, schema)

    def test_nested_enum_distinguishes_booleans_and_numbers(self):
        with self.assertRaises(ValidationError):
            validate({"n": [True]}, {"enum": [{"n": [1]}]})
        self.assertEqual(validate(1, {"enum": [1.0]}), 1)

    def test_inferred_container_types_and_nested_errors(self):
        with self.assertRaisesRegex(ValidationError, "expected object"):
            validate("x", {"required": ["x"]})
        with self.assertRaisesRegex(ValidationError, r"\$\[1\].answer: expected string"):
            validate([{"answer": "yes"}, {"answer": False}], {"items": SCHEMA})


if __name__ == "__main__":
    unittest.main()
