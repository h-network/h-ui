from io import StringIO
import unittest

from tools.run_tests import run


class RunnerTests(unittest.TestCase):
    def test_only_successes_count_as_passed(self):
        class Cases(unittest.TestCase):
            def test_success(self):
                pass

            def test_failure(self):
                self.fail()

            @unittest.skip("unavailable")
            def test_skip(self):
                pass

        stream = StringIO()
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(Cases)
        self.assertEqual(run(suite, stream), 1)
        self.assertIn("Collected: 3  Passed: 1", stream.getvalue())

    def test_empty_suite_fails(self):
        stream = StringIO()
        self.assertEqual(run(unittest.TestSuite(), stream), 1)
        self.assertIn("Collected: 0  Passed: 0", stream.getvalue())
