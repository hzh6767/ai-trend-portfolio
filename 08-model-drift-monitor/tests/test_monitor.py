import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from model_drift_monitor import monitor
from model_drift_monitor.cli import main


class DriftMonitorTests(unittest.TestCase):
    def test_identical_numeric_distribution_is_stable(self):
        report = monitor({"x": [1, 2, 3, 4]}, {"x": [1, 2, 3, 4]})
        self.assertEqual(report.drifted, ())
        self.assertEqual(report.metrics[0].score, 0.0)

    def test_categorical_shift_is_detected(self):
        report = monitor(
            {"color": ["red"] * 8 + ["blue"] * 2},
            {"color": ["blue"] * 8 + ["red"] * 2},
            thresholds={"color": 0.1},
        )
        self.assertEqual(report.metrics[0].kind, "categorical")
        self.assertEqual(report.drifted, ("color",))

    def test_feature_mismatch_and_empty_values_fail(self):
        with self.assertRaises(ValueError):
            monitor({"x": [1]}, {"y": [1]})
        with self.assertRaises(ValueError):
            monitor({"x": []}, {"x": [1]})

    def test_constant_baseline_with_shifted_current_is_drift(self):
        report = monitor(
            {"x": [5.0, 5.0, 5.0, 5.0]}, {"x": [100.0, 100.0, 100.0, 100.0]}, thresholds={"x": 0.1}
        )
        self.assertEqual(report.drifted, ("x",))
        self.assertEqual(monitor({"x": [5.0, 5.0]}, {"x": [5.0, 5.0]}, thresholds={"x": 0.1}).drifted, ())

    def test_invalid_data_and_thresholds_are_explicit(self):
        for values in ("abc", [[1]], [float("nan")], [float("inf")]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                monitor({"x": values}, {"x": values})
        for thresholds in ({"y": 0.5}, {"x": float("nan")}, {"x": True}):
            with self.subTest(thresholds=thresholds), self.assertRaises(ValueError):
                monitor({"x": [1]}, {"x": [1]}, thresholds=thresholds)

    def test_mixed_categories_preserve_boolean_identity(self):
        result = monitor({"x": [True, "a", 1]}, {"x": [1, "a", 1]}, thresholds={"x": 0.1})
        self.assertEqual(result.metrics[0].details["baseline_counts"], [1, 1, 1])
        self.assertIn("x", result.drifted)

    def test_local_report_optional_exit_gate(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "windows.json"
            path.write_text('{"baseline":{"x":[1]},"current":{"x":[9]}}', encoding="utf-8")
            for extra, code in (([], 0), (["--fail-on-drift"], 3)):
                with redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(main(["--input", str(path), "--json", *extra]), code)
                    self.assertEqual(json.loads(out.getvalue())["drifted"], ["x"])


if __name__ == "__main__":
    unittest.main()
