import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import cleanup_manager
import status_report


class CleanupManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.output = Path(self.temp.name) / "output_files"
        self.output.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def _write(self, relative: str, content: str) -> Path:
        path = self.output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def _article(
        self,
        path: Path,
        *,
        topic="troubleshooting",
        status="review_failed",
        review_passed=False,
        translation_status="",
        english_path=None,
        english_exists=False,
    ):
        meta_path = path.with_name(path.stem + ".meta.json")
        meta_path.write_text(
            json.dumps({"title": path.stem, "review_passed": review_passed}),
            encoding="utf-8",
        )
        return {
            "topic": topic,
            "title": path.stem,
            "slug": path.stem,
            "path": str(path),
            "meta_path": str(meta_path),
            "meta": {"title": path.stem},
            "status": status,
            "review_passed": review_passed,
            "translation_status": translation_status,
            "english_path": str(english_path or ""),
            "english_exists": english_exists,
        }

    def test_inventory_separates_review_failure_empty_orphan_and_failed_english(self):
        review = self._write(
            "troubleshooting/review-failed.mdx",
            '---\ntitle: "Review failed"\n---\n\n## 원인\n내용입니다.\n',
        )
        review_row = self._article(review)

        empty = self._write("algorithm/empty.mdx", "")
        empty_row = self._article(
            empty, topic="algorithm", status="review_unknown", review_passed=None
        )

        korean = self._write(
            "troubleshooting/translation-failed.mdx",
            '---\ntitle: "Translation failed"\n---\n\n## 원인\n내용입니다.\n',
        )
        english = self._write(
            "troubleshooting/en/translation-failed.mdx",
            '---\ntitle: "Translation failed"\n---\n\n## Cause\nText.\n',
        )
        english_row = self._article(
            korean,
            status="english_missing",
            review_passed=True,
            translation_status="failed",
            english_path=english,
            english_exists=True,
        )

        retry_korean = self._write(
            "algorithm/translation-retry.mdx",
            '---\\ntitle: "Translation retry"\\n---\\n\\n## Cause\\nKeep this source draft.\\n',
        )
        retry_row = self._article(
            retry_korean,
            topic="algorithm",
            status="english_missing",
            review_passed=True,
            translation_status="failed",
            english_path=self.output / "algorithm/en/translation-retry.mdx",
            english_exists=False,
        )

        orphan = self._write(
            "algorithm/writer-interrupted.meta.json",
            json.dumps({"title": "Writer interrupted"}),
        )

        report = {
            "local_posts": [review_row, empty_row, english_row, retry_row],
            "local_duplicates": [],
            "possible_duplicate_posts": [
                {
                    "scope": "local",
                    "existing": {"title": "A"},
                    "duplicate": {"title": "B"},
                }
            ],
            "attempts_without_draft": [{"title": "Retry me"}],
        }
        inventory = cleanup_manager.build_cleanup_inventory(
            report=report, output_dir=self.output
        )

        self.assertEqual(inventory["counts"]["review_failed"], 1)
        self.assertEqual(inventory["counts"]["incomplete"], 1)
        self.assertEqual(inventory["counts"]["orphan_metadata"], 1)
        self.assertEqual(inventory["counts"]["english_failed"], 1)
        self.assertEqual(len(inventory["preserved_items"]), 1)
        self.assertIn("재번역/재발행", inventory["preserved_items"][0]["reason"])
        self.assertEqual(len(inventory["manual_review_duplicates"]), 1)
        self.assertEqual(len(inventory["attempts_without_draft"]), 1)
        self.assertIn(str(english), inventory["groups"]["english_failed"][0]["paths"])
        self.assertNotIn(str(korean), inventory["groups"]["english_failed"][0]["paths"])
        self.assertTrue(review.exists())
        self.assertTrue(orphan.exists())

    def test_exact_duplicate_keeps_best_reviewed_and_published_copy(self):
        failed = self._write(
            "troubleshooting/duplicate-failed.mdx",
            '---\ntitle: "Failed duplicate"\n---\n\n## Cause\nText.\n',
        )
        keeper = self._write(
            "troubleshooting/duplicate-good.mdx",
            '---\ntitle: "Good duplicate"\n---\n\n## Cause\nText.\n',
        )
        failed_row = self._article(failed, status="review_failed", review_passed=False)
        keeper_row = self._article(keeper, status="remote_ref", review_passed=True)

        report = {
            "local_posts": [failed_row, keeper_row],
            "local_duplicates": [{
                "topic": "troubleshooting",
                "identity": "same-source",
                "posts": [
                    {"title": "Failed duplicate", "path": str(failed)},
                    {"title": "Good duplicate", "path": str(keeper)},
                ],
            }],
            "possible_duplicate_posts": [],
            "attempts_without_draft": [],
        }
        inventory = cleanup_manager.build_cleanup_inventory(
            report=report, output_dir=self.output
        )

        self.assertEqual(inventory["counts"]["duplicates"], 1)
        candidate = inventory["groups"]["duplicates"][0]
        self.assertEqual(candidate["title"], "duplicate-failed")
        self.assertIn(str(failed), candidate["paths"])
        self.assertNotIn(str(keeper), candidate["paths"])
        self.assertEqual(inventory["counts"]["review_failed"], 0)

    def test_quarantine_and_restore_round_trip_without_deleting_files(self):
        mdx = self._write("troubleshooting/bad.mdx", "bad draft")
        meta = self._write("troubleshooting/bad.meta.json", '{"review_passed": false}')
        candidate = {
            "title": "bad draft",
            "reason": "review failed",
            "paths": [str(mdx), str(meta)],
        }
        now = datetime(2026, 12, 3, 5, 0, tzinfo=timezone.utc)

        result = cleanup_manager.quarantine_candidates(
            [candidate], output_dir=self.output, now=now
        )
        self.assertEqual(result["moved"], 2)
        self.assertFalse(mdx.exists())
        self.assertFalse(meta.exists())
        self.assertTrue(Path(result["manifest"]).is_file())

        restored = cleanup_manager.restore_quarantine_session(
            result["manifest"], output_dir=self.output
        )
        self.assertEqual(restored["restored"], 2)
        self.assertEqual(restored["conflicts"], [])
        self.assertTrue(mdx.is_file())
        self.assertTrue(meta.is_file())
        self.assertEqual(mdx.read_text(encoding="utf-8"), "bad draft")

    def test_manifest_write_retries_transient_windows_permission_error(self):
        import os
        manifest = self.output / "_quarantine" / "session" / "manifest.json"
        real_replace = os.replace
        payload = {"version": 1, "entries": []}
        attempts = 0

        def flaky_replace(source, destination):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise PermissionError(5, "Access is denied")
            return real_replace(source, destination)

        with patch(
            "cleanup_manager.os.replace",
            side_effect=flaky_replace,
        ) as replace:
            cleanup_manager._write_manifest(manifest, payload)
        self.assertEqual(replace.call_count, 2)
        self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), payload)
        self.assertEqual([p.name for p in manifest.parent.iterdir()], ["manifest.json"])

    def test_restore_does_not_overwrite_a_new_file_at_original_path(self):
        original = self._write("troubleshooting/item.mdx", "old content")
        result = cleanup_manager.quarantine_candidates(
            [{"title": "item", "reason": "test", "paths": [str(original)]}],
            output_dir=self.output,
            now=datetime(2026, 12, 3, 5, 1, tzinfo=timezone.utc),
        )
        original.write_text("new content", encoding="utf-8")
        restored = cleanup_manager.restore_quarantine_session(
            result["manifest"], output_dir=self.output
        )

        self.assertEqual(restored["restored"], 0)
        self.assertEqual(restored["conflicts"], [str(original)])
        self.assertEqual(original.read_text(encoding="utf-8"), "new content")

    def test_quarantine_rejects_files_outside_output_dir(self):
        outside = Path(self.temp.name) / "outside.mdx"
        outside.write_text("do not move", encoding="utf-8")
        result = cleanup_manager.quarantine_candidates(
            [{"title": "outside", "reason": "test", "paths": [str(outside)]}],
            output_dir=self.output,
        )
        self.assertEqual(result["moved"], 0)
        self.assertTrue(outside.exists())


    def test_status_inventory_does_not_count_quarantined_posts_as_local_drafts(self):
        self._write(
            "_quarantine/20261203_000000/troubleshooting/old-failure.mdx",
            '---\\ntitle: "Old failure"\\n---\\n\\n## Cause\\nQuarantined.\\n',
        )
        valid = self._write(
            "troubleshooting/active-draft.mdx",
            '---\\ntitle: "Active draft"\\n---\\n\\n## Cause\\nStill active.\\n',
        )
        with patch.object(status_report, "OUTPUT_DIR", self.output):
            articles, errors = status_report._local_articles()

        self.assertEqual(errors, [])
        self.assertEqual([item["slug"] for item in articles], ["active-draft"])
        self.assertTrue(valid.is_file())


if __name__ == "__main__":
    unittest.main()
