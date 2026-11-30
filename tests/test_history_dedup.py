import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import history


class TopicHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.output_dir = self.root / "output_files"
        self.output_dir.mkdir()
        self.patchers = [
            patch.object(history, "OUTPUT_DIR", self.output_dir),
            patch.object(history, "HISTORY_PATH", self.output_dir / "history.json"),
            patch.object(history, "ATTEMPT_HISTORY_PATH", self.output_dir / "attempt_history.json"),
            patch.object(history, "PUBLISH_TARGETS", []),
        ]
        for patcher in self.patchers:
            patcher.start()

    def tearDown(self):
        for patcher in reversed(self.patchers):
            patcher.stop()
        self.temp.cleanup()

    def test_failed_attempt_is_excluded_from_later_runs(self):
        link = "https://stackoverflow.com/questions/123/example"
        history.mark_attempted("troubleshooting", link, "NumPy array element-wise Boolean operation", "review_failed")

        self.assertTrue(history.is_used("troubleshooting", link))
        self.assertIn(history._canonical_link(link), history.used_links("troubleshooting"))

        kept, skipped = history.filter_candidates("troubleshooting", [{
            "title": "NumPy 배열 요소별 논리 연산 오류",
            "link": link,
        }])
        self.assertEqual(kept, [])
        self.assertEqual(len(skipped), 1)

    def test_semantically_duplicate_candidate_is_skipped_even_with_a_new_url(self):
        history.mark_attempted(
            "troubleshooting",
            "https://stackoverflow.com/questions/1/first",
            "NumPy 배열 원소별 불리언 연산 오류",
            "review_failed",
        )
        kept, skipped = history.filter_candidates("troubleshooting", [{
            "title": "NumPy 배열 요소별 논리 연산 오류",
            "link": "https://stackoverflow.com/questions/2/second",
        }])

        self.assertEqual(kept, [])
        self.assertEqual(len(skipped), 1)
        self.assertEqual(skipped[0]["matched_title"], "NumPy 배열 원소별 불리언 연산 오류")

    def test_local_failed_draft_metadata_is_used_for_duplicate_detection(self):
        topic_dir = self.output_dir / "troubleshooting"
        topic_dir.mkdir()
        meta = {
            "content_type": "troubleshooting",
            "title": "[트러블슈팅] NumPy 배열 원소별 논리 연산 오류",
            "chosen_candidate": "NumPy 배열 원소별 불리언 연산 오류",
            "chosen_link": "https://stackoverflow.com/questions/10/numpy",
            "review_passed": False,
        }
        (topic_dir / "numpy-10.meta.json").write_text(
            json.dumps(meta, ensure_ascii=False),
            encoding="utf-8",
        )

        kept, skipped = history.filter_candidates("troubleshooting", [{
            "title": "NumPy 배열 요소별 불리언 연산 오류",
            "link": "https://stackoverflow.com/questions/11/numpy",
        }])

        self.assertEqual(kept, [])
        self.assertEqual(len(skipped), 1)

    def test_published_repository_posts_are_scanned(self):
        repo = self.root / "blog"
        posts = repo / "content" / "troubleshooting"
        posts.mkdir(parents=True)
        (posts / "existing.mdx").write_text(
            '---\n'
            'title: "[트러블슈팅] Python list.sort() NoneType 오류"\n'
            'tag: "Troubleshooting"\n'
            '---\n\n'
            '## 출처\n'
            '- StackOverflow: [Python list sort returns None](https://stackoverflow.com/questions/22/example)\n',
            encoding="utf-8",
        )
        patcher = patch.object(history, "PUBLISH_TARGETS", [{
            "repo_path": repo,
            "posts_dir": Path("content"),
            "en_posts_dir": None,
        }])
        with patcher:
            known = history.known_topics("troubleshooting")
            titles = {item.get("title") for item in known}
            self.assertIn("[트러블슈팅] Python list.sort() NoneType 오류", titles)
            self.assertIn("Python list sort returns None", titles)

            kept, skipped = history.filter_candidates("troubleshooting", [{
                "title": "Python 리스트 정렬 결과 NoneType 에러",
                "link": "https://stackoverflow.com/questions/23/another",
            }])
            self.assertEqual(kept, [])
            self.assertEqual(len(skipped), 1)

    def test_clear_attempt_allows_manual_retry(self):
        link = "https://stackoverflow.com/questions/123/example"
        history.mark_attempted("troubleshooting", link, "Example error", "review_failed")
        self.assertTrue(history.clear_attempt("troubleshooting", link))
        self.assertFalse(history.is_used("troubleshooting", link))


    def test_published_article_context_extracts_cause_and_solution(self):
        fence = chr(96) * 3
        mdx = "\n".join([
            "---",
            'title: "Generator exhaustion"',
            'tag: "Troubleshooting"',
            "---",
            "## 현상",
            "",
            "A generator can only be consumed once.",
            "## 원인",
            "",
            "The iterator state advances and becomes exhausted after iteration.",
            fence + "python",
            "next(items)",
            fence,
            "## 해결 방법",
            "",
            "Create a new generator or materialize values when reuse is required.",
            "## 출처",
            "",
            "- Example: https://stackoverflow.com/questions/12/demo",
        ])
        context = history._topic_context_from_mdx(mdx)
        self.assertIn("iterator state advances", context)
        self.assertIn("Create a new generator", context)
        self.assertNotIn("next(items)", context)


if __name__ == "__main__":
    unittest.main()
