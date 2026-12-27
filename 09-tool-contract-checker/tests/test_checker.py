import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tool_contract_checker import ToolContract, check_invocation, validate_contract
from tool_contract_checker.cli import main

CONTRACT = ToolContract(
    "read_report",
    "Read a report",
    {
        "path": {"type": "string", "minLength": 1},
        "limit": {"type": "integer", "minimum": 1},
        "format": {"type": "string", "enum": ["csv", "json"]},
    },
    ("path",),
)


class ToolContractTests(unittest.TestCase):
    def test_valid_invocation(self):
        result = check_invocation(CONTRACT, {"path": "reports/today.csv", "limit": 10})
        self.assertTrue(result.valid)
        self.assertEqual(result.errors, ())

    def test_shape_and_type_errors(self):
        result = check_invocation(CONTRACT, {"limit": "many", "extra": True})
        self.assertFalse(result.valid)
        self.assertIn("missing required parameter: path", result.errors)
        self.assertIn("limit: expected integer", result.errors)
        self.assertIn("unknown parameter: extra", result.errors)

    def test_safety_warnings_are_reported(self):
        result = check_invocation(CONTRACT, {"path": "../secret.csv;cat /etc/passwd"})
        self.assertTrue(result.valid)
        self.assertTrue(any("path traversal" in warning for warning in result.warnings))
        self.assertTrue(any("shell metacharacters" in warning for warning in result.warnings))

    def test_invalid_contract(self):
        bad = ToolContract("", "", {"x": {"type": "unsupported"}}, ("missing",))
        errors = validate_contract(bad)
        self.assertGreaterEqual(len(errors), 3)

    def test_real_nul_byte_is_flagged_as_shell_metacharacter(self):
        result = check_invocation(CONTRACT, {"path": "a\x00b"})
        self.assertTrue(any("shell metacharacters" in warning for warning in result.warnings))

    def test_malformed_contracts_are_reported_before_checking_inputs(self):
        for spec in (
            None,
            {"type": []},
            {"type": "string", "minLength": "3"},
            {"type": "number", "minimum": True},
            {"type": "integer", "enum": [True]},
        ):
            bad = ToolContract("report", "", {"n": spec})
            with self.subTest(spec=spec):
                self.assertFalse(check_invocation(bad, {"n": "x"}).valid)
        self.assertFalse(check_invocation(ToolContract("report", "", {}, ([],)), {}).valid)

    def test_from_dict_does_not_coerce_contract_flags(self):
        for fields in (
            {"allow_extra": "false"},
            {"required": "n"},
            {"allow_extras": True},
            {"parameters": []},
            {"name": None},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                ToolContract.from_dict({"name": "report", **fields})

    def test_non_finite_argument_is_invalid(self):
        contract = ToolContract("report", "", {"n": {"type": "number"}})
        for n in (float("nan"), float("inf"), True):
            self.assertFalse(check_invocation(contract, {"n": n}).valid)

    def test_cli_accepts_local_files_and_returns_failure_on_invalid_arguments(self):
        with tempfile.TemporaryDirectory() as directory:
            contract = Path(directory) / "contract.json"
            arguments = Path(directory) / "args.json"
            contract.write_text(json.dumps(CONTRACT.__dict__), encoding="utf-8")
            for payload, code in [
                ('{"path":"report"}', 0),
                ("{}", 2),
                ('{"path":"a","path":"b"}', 2),
                ('{"path":1e999}', 2),
            ]:
                arguments.write_text(payload, encoding="utf-8")
                with self.subTest(payload=payload), redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(
                        main(["--contract", str(contract), "--arguments-file", str(arguments)]), code
                    )
                    self.assertEqual(json.loads(out.getvalue())["valid"], code == 0)


if __name__ == "__main__":
    unittest.main()
