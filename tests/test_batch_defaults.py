import unittest

import batch


class BatchDefaultsTests(unittest.TestCase):
    def test_default_batch_creates_only_one_article_per_core_category(self):
        self.assertEqual(batch.DEFAULT_TROUBLESHOOTING_COUNT, 1)
        self.assertEqual(batch.DEFAULT_ALGORITHM_COUNT, 1)

    def test_default_retry_budget_is_small(self):
        self.assertEqual(batch.DEFAULT_MAX_ATTEMPTS, 5)


if __name__ == "__main__":
    unittest.main()
