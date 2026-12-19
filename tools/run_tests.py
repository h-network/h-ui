"""Run from the checkout root with python -m tools.run_tests."""

from pathlib import Path
import sys
import unittest


class CountingResult(unittest.TextTestResult):
    passed = 0

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed += 1


def run(suite, stream):
    collected = suite.countTestCases()
    runner = unittest.TextTestRunner(stream=stream, resultclass=CountingResult, verbosity=2)
    result = runner.run(suite)
    print(f"Collected: {collected}  Passed: {result.passed}", file=stream)
    return 0 if collected and result.wasSuccessful() else 1


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    suite = unittest.defaultTestLoader.discover(str(root / "tests"), top_level_dir=str(root))
    sys.exit(run(suite, sys.stdout))
