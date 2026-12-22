import unittest
from types import SimpleNamespace
from unittest.mock import patch

import batch


class BatchDefaultsTests(unittest.TestCase):
    def test_default_batch_creates_only_one_article_per_core_category(self):
        self.assertEqual(batch.DEFAULT_TROUBLESHOOTING_COUNT, 1)
        self.assertEqual(batch.DEFAULT_ALGORITHM_COUNT, 1)

    def test_default_retry_budget_is_small(self):
        self.assertEqual(batch.DEFAULT_MAX_ATTEMPTS, 5)

    def test_batch_engine_receives_remaining_article_count_in_one_run(self):
        with patch(
            "batch.subprocess.run",
            return_value=SimpleNamespace(stdout="", returncode=0),
        ) as run:
            self.assertEqual(batch.run_engine("troubleshooting", count=3), 0)

        command = run.call_args.args[0]
        self.assertIn("--count", command)
        self.assertEqual(command[command.index("--count") + 1], "3")


if __name__ == "__main__":
    unittest.main()
