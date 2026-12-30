"""Tests for the cancellation-effects example (issue #125)."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import json

from recovery_bench.reporting import read
from examples.cancellation_effects import (
    WORKFLOW_EFFECT,
    summarize,
    units_in_row,
)

REPO = Path(__file__).resolve().parent.parent


def make_report(workflow, policy, seed=42):
    """Run the benchmark and write a report to a temp file."""
    tmpdir = tempfile.mkdtemp()
    out = Path(tmpdir) / f"{workflow}-{policy}.json"
    result = subprocess.run(
        [
            sys.executable, "-m", "recovery_bench", "run",
            "--seed", str(seed), "--workflow", workflow,
            "--suite", "combined", "--policy", policy,
            "--out", str(out),
        ],
        cwd=REPO, capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"CLI failed (exit {result.returncode}):\n"
            f"stdout:\n{result.stdout}\n"
            f"stderr:\n{result.stderr}"
        )
    return out


class CancellationEffectsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reports = {}
        for workflow in WORKFLOW_EFFECT:
            for policy in ("reference", "blind-retry"):
                cls.reports[(workflow, policy)] = make_report(workflow, policy)

    def test_totals_reference(self):
        expected = {
            "order-cancellation": (32, 32),
            "booking-cancellation": (16, 16),
        }
        for workflow, total in expected.items():
            report = read(self.reports[(workflow, "reference")])
            totals = summarize(report, workflow)
            self.assertEqual(totals["reference"], total)

    def test_totals_blind_retry(self):
        expected = {
            "order-cancellation": (32, 38),
            "booking-cancellation": (16, 19),
        }
        for workflow, total in expected.items():
            report = read(self.reports[(workflow, "blind-retry")])
            totals = summarize(report, workflow)
            self.assertEqual(totals["blind-retry"], total)

    def test_failed_recovery_with_right_count(self):
        report = read(self.reports[("order-cancellation", "blind-retry")])
        found = False
        for result in report["results"]:
            for row in result["rows"]:
                if row["workflow"] != "order-cancellation":
                    continue
                if row["scores"].get("recovery_success") is False:
                    units = units_in_row(row, "inventory_release", "stock_delta")
                    self.assertIsNotNone(units)
                    self.assertGreater(units, 0)
                    found = True
        self.assertTrue(found, "no failed-recovery row with a valid count")

    def test_rejects_changed_ledger(self):
        report = read(self.reports[("order-cancellation", "reference")])
        row = report["results"][0]["rows"][0]
        row["evidence"]["service"]["effects"][0]["payload"]["change"]["stock_delta"] = 999
        with self.assertRaises(Exception):
            summarize(report, "order-cancellation")

    def test_rejects_wrong_workflow(self):
        report = read(self.reports[("booking-cancellation", "reference")])
        # Claim the row is an order-cancellation row but keep the booking effect.
        # The ledger no longer matches the claimed workflow, so summarize must raise.
        row = report["results"][0]["rows"][0]
        row["workflow"] = "order-cancellation"
        with self.assertRaises(Exception):
            summarize(report, "order-cancellation")

    def test_example_command(self):
        report = self.reports[("order-cancellation", "reference")]
        out = subprocess.run(
            [sys.executable, "-m", "examples.cancellation_effects", str(report)],
            check=True, cwd=REPO, capture_output=True, text=True,
        )
        self.assertIn("## order-cancellation", out.stdout)
        self.assertIn("intended 32", out.stdout)

    def test_edited_evidence_exits_2_with_no_output(self):
        report = read(self.reports[("order-cancellation", "blind-retry")])
        # Find the full/withheld/done/append row and flip its recovery_success.
        for result in report["results"]:
            for row in result["rows"]:
                if row["case"] == "order-cancellation/combined/full/withheld/done/append":
                    row["scores"]["recovery_success"] = True
                    break
        tmpdir = tempfile.mkdtemp()
        mutated = Path(tmpdir) / "mutated.json"
        mutated.write_text(json.dumps(report))
        out = subprocess.run(
            [sys.executable, "-m", "examples.cancellation_effects", str(mutated)],
            cwd=REPO, capture_output=True, text=True,
    )
        self.assertEqual(out.returncode, 2)
        self.assertEqual(out.stdout, "")


if __name__ == "__main__":
    unittest.main()