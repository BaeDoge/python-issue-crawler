import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import history


class HistoryRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.state = root / "state"
        self.output = root / "output_files"
        self.history_path = self.state / "history.json"
        self.attempt_path = self.state / "attempt_history.json"
        self.legacy_history = self.output / "history.json"
        self.legacy_attempts = self.output / "attempt_history.json"
        self.patches = [
            patch.object(history, "HISTORY_PATH", self.history_path),
            patch.object(history, "ATTEMPT_HISTORY_PATH", self.attempt_path),
            patch.object(history, "LEGACY_HISTORY_PATH", self.legacy_history),
            patch.object(history, "LEGACY_ATTEMPT_HISTORY_PATH", self.legacy_attempts),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_reads_legacy_ledgers_and_migrates_without_losing_entries(self):
        self.legacy_history.parent.mkdir(parents=True)
        self.legacy_history.write_text(
            json.dumps({"troubleshooting": [{"link": "https://stackoverflow.com/questions/123", "title": "old"}]}),
            encoding="utf-8",
        )
        self.legacy_attempts.write_text(
            json.dumps({"troubleshooting": [{"link": "https://stackoverflow.com/questions/456", "title": "failed", "status": "review_failed"}]}),
            encoding="utf-8",
        )

        snapshot = history.history_snapshot()
        self.assertEqual(len(snapshot["history"]["troubleshooting"]), 1)
        self.assertEqual(len(snapshot["attempts"]["troubleshooting"]), 1)
        self.assertEqual(snapshot["history_source_path"], str(self.legacy_history))

        history.mark_attempted(
            "troubleshooting",
            "https://stackoverflow.com/questions/789",
            "new",
        )
        migrated = json.loads(self.attempt_path.read_text(encoding="utf-8"))
        migrated_reviewed = json.loads(self.history_path.read_text(encoding="utf-8"))
        self.assertEqual(len(migrated["troubleshooting"]), 2)
        self.assertEqual(migrated["troubleshooting"][0]["title"], "failed")
        self.assertEqual(len(migrated_reviewed["troubleshooting"]), 1)
        self.assertEqual(migrated_reviewed["troubleshooting"][0]["title"], "old")

    def test_corrupt_history_fails_closed_instead_of_silently_resetting(self):
        self.history_path.parent.mkdir(parents=True)
        self.history_path.write_text("{broken", encoding="utf-8")

        with self.assertRaises(history.HistoryIntegrityError):
            history.history_snapshot()

        self.assertEqual(self.history_path.read_text(encoding="utf-8"), "{broken")

    def test_title_only_attempts_are_upserted_not_duplicated(self):
        history.mark_attempted("paper-review", None, "A paper title", status="drafting")
        history.update_attempt_status("paper-review", None, "A paper title", status="review_failed")

        data = json.loads(self.attempt_path.read_text(encoding="utf-8"))
        self.assertEqual(len(data["paper-review"]), 1)
        self.assertEqual(data["paper-review"][0]["status"], "review_failed")


if __name__ == "__main__":
    unittest.main()
