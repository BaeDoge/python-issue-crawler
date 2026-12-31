import unittest
from unittest.mock import patch

from sources import web
from topics import troubleshooting


class TroubleshootingDiscoveryTests(unittest.TestCase):
    @patch.object(web, "TROUBLESHOOTING_TARGET_CANDIDATES", 2)
    @patch.object(web, "TROUBLESHOOTING_MAX_SEED_QUERIES", 3)
    @patch.object(web, "TROUBLESHOOTING_SEEDS_PER_RUN", 1)
    @patch.object(web, "TROUBLESHOOTING_PER_SEED", 1)
    @patch.object(web.random, "shuffle", lambda items: None)
    @patch.object(web, "_broad_discovery_page", return_value=(1, []))
    @patch.object(web, "stackoverflow_for_seed")
    def test_searches_more_seeds_and_skips_history(self, search, _broad):
        search.side_effect = [
            [{"title": "Old topic", "link": "https://stackoverflow.com/questions/1/old"}],
            [{"title": "Pandas DataFrame KeyError when selecting a missing column", "link": "https://stackoverflow.com/questions/2/new-a"}],
            [{"title": "Flask request.json returns None for an empty body", "link": "https://stackoverflow.com/questions/3/new-b"}],
        ]
        results = web.stackoverflow_seed_candidates(
            exclude_links={"https://stackoverflow.com/questions/1/old"}
        )
        self.assertEqual(len(results), 2)
        self.assertEqual(search.call_count, 3)
        self.assertEqual([item["link"] for item in results], [
            "https://stackoverflow.com/questions/2/new-a",
            "https://stackoverflow.com/questions/3/new-b",
        ])

    @patch.object(web, "TROUBLESHOOTING_TARGET_CANDIDATES", 1)
    @patch.object(web, "TROUBLESHOOTING_MAX_SEED_QUERIES", 2)
    @patch.object(web, "TROUBLESHOOTING_SEEDS_PER_RUN", 1)
    @patch.object(web, "TROUBLESHOOTING_PER_SEED", 1)
    @patch.object(web.random, "shuffle", lambda items: None)
    @patch.object(web, "stackoverflow_common_errors", return_value=[])
    @patch.object(web, "stackoverflow_for_seed", side_effect=[[], [
        {"title": "TypeError: object is not callable", "link": "https://stackoverflow.com/questions/9/typeerror"}
    ]])
    def test_relaxes_filters_after_initial_seed(self, search, _broad):
        web.stackoverflow_seed_candidates()
        self.assertEqual(search.call_args_list[0].kwargs["min_score"], web.TROUBLESHOOTING_MIN_SCORE)
        self.assertEqual(search.call_args_list[1].kwargs["min_score"], max(0, min(5, web.TROUBLESHOOTING_MIN_SCORE)))
        self.assertTrue(search.call_args_list[1].kwargs["relaxed_title"])


    @patch.object(web, "TROUBLESHOOTING_BROAD_LANES", ("votes",))
    @patch.object(web, "TROUBLESHOOTING_TARGET_CANDIDATES", 2)
    @patch.object(web, "TROUBLESHOOTING_MAX_SEED_QUERIES", 0)
    @patch.object(web, "TROUBLESHOOTING_SEEDS", [])
    @patch.object(web, "_broad_discovery_page")
    def test_broad_discovery_adds_unseeded_python_questions(self, broad):
        broad.return_value = (3, [
            {
                "title": "Why does a generator get exhausted after one iteration?",
                "link": "https://stackoverflow.com/questions/901/generator-exhausted",
                "source": "StackOverflow",
            },
            {
                "title": "How do mutable default arguments cause shared state?",
                "link": "https://stackoverflow.com/questions/902/mutable-defaults",
                "source": "StackOverflow",
            },
        ])
        results = web.stackoverflow_seed_candidates()
        self.assertEqual(len(results), 2)
        self.assertEqual(broad.call_args.args[0], "votes")

    def test_problem_title_filter_includes_behavior_questions(self):
        self.assertTrue(web._looks_like_python_problem_title(
            "Why does a generator get exhausted after one iteration?"
        ))
        self.assertFalse(web._looks_like_python_problem_title(
            "Python release party announcement"
        ))
        self.assertFalse(web._looks_like_python_problem_title(
            "How do I make a flat list out of a list of lists?"
        ))
        self.assertFalse(web._looks_like_python_problem_title(
            "How do I merge two dictionaries in one expression?"
        ))


    def test_broad_discovery_persists_and_rotates_page_cursors(self):
        import json
        import tempfile
        from pathlib import Path
        from urllib.parse import parse_qs, urlparse
        import config

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(config, "OUTPUT_DIR", Path(temp_dir)), patch.object(
                web, "_get_json", return_value={"items": [], "has_more": True}
            ) as get_json:
                first_page, first = web._broad_discovery_page("activity")
                second_page, second = web._broad_discovery_page("activity")

            self.assertEqual((first_page, second_page), (1, 2))
            self.assertEqual(first, [])
            self.assertEqual(second, [])
            first_query = parse_qs(urlparse(get_json.call_args_list[0].args[0]).query)
            second_query = parse_qs(urlparse(get_json.call_args_list[1].args[0]).query)
            self.assertEqual(first_query["pagesize"], ["100"])
            self.assertEqual(first_query["page"], ["1"])
            self.assertEqual(second_query["page"], ["2"])
            state = json.loads(
                (Path(temp_dir) / "troubleshooting_discovery_state.json").read_text(encoding="utf-8")
            )
            self.assertEqual(state["activity"], 3)


    @patch.object(troubleshooting.net, "get_text")
    def test_pandas_topic_receives_current_official_cow_document(self, get_text):
        get_text.return_value = (
            "<p>Copy-on-Write is now the default with pandas 3.0.</p>"
            "<p>Copy-on-Write was first introduced in version 1.5.0. "
            "Starting from version 2.0 most optimizations are implemented, "
            "and all optimizations are supported starting from version 2.1. "
            "The behavior ensures that derived objects behave as independent copies "
            "when users modify data through an indexer. This avoids ambiguous chained "
            "assignment and makes mutation semantics more predictable.</p>"
            "<h2>Previous behavior</h2><p>Views and copies had different behavior.</p>"
            "<h2>Migrating to Copy-on-Write</h2><p>Chained assignment will never work. "
            "Use a single .loc assignment on the original DataFrame instead.</p>"
            "<h2>Read-only NumPy arrays</h2><p>Not part of this excerpt.</p>"
        )
        result = troubleshooting._load_official_reference({
            "title": "Correct way to set value on a slice in pandas"
        })
        self.assertEqual(result["platform"], "pandas 공식 문서")
        self.assertIn("Copy-on-Write was first introduced in version 1.5.0", result["text"])
        self.assertIn("Starting from version 2.0", result["text"])
        self.assertIn("default with pandas 3.0", result["text"])
        self.assertNotIn("Not part of this excerpt", result["text"])
        get_text.assert_called_once_with(
            troubleshooting.PANDAS_COW_DOC_URL,
            timeout=15,
            quiet=True,
        )

    @patch.object(troubleshooting.net, "get_text")
    def test_unrelated_topic_does_not_fetch_pandas_docs(self, get_text):
        result = troubleshooting._load_official_reference({
            "title": "UnicodeDecodeError utf-8 codec can't decode byte"
        })
        self.assertEqual(result, {})
        get_text.assert_not_called()



    @patch.object(troubleshooting.net, "get_text")
    @patch.object(troubleshooting, "capture_images", return_value=[])
    @patch.object(troubleshooting, "blog_references", return_value=[])
    @patch.object(troubleshooting, "_load_official_reference", return_value={
        "platform": "pandas 공식 문서",
        "title": "Copy-on-Write (CoW)",
        "url": troubleshooting.PANDAS_COW_DOC_URL,
        "text": "Copy-on-Write was first introduced in version 1.5.0. The default is pandas 3.0.",
    })
    @patch.object(troubleshooting, "stackoverflow_answer_detail", return_value={
        "text": "The original DataFrame was likely sliced earlier. Use .copy() when creating the subset.",
        "raw_body": "",
        "author": "answerer",
    })
    def test_build_context_gives_question_answer_and_docs_to_verifier(
        self, _answer_detail, _official, _blogs, _images, _get_text
    ):
        chosen = {
            "title": "Python: Pandas Dataframe how to multiply entire column with a scalar",
            "link": "https://stackoverflow.com/questions/33768122/python-pandas-dataframe-how-to-multiply-entire-column-with-a-scalar",
            "meta": "StackOverflow · 2015 · pandas 0.16.2",
            "body_excerpt": (
                "df['quantity'] *= -1 gives SettingWithCopyWarning. "
                "The question author reports pandas 0.16.2."
            ),
            "author": "questioner",
            "raw_body": "",
        }
        result = troubleshooting._build_context(chosen)
        self.assertIn("df['quantity'] *= -1", result["context_text"])
        self.assertIn("df[['quantity']] 자체가 원문 경고를 재현한다고 지어내지 말 것", result["context_text"])
        self.assertIn("원문 질문/이슈 본문", result["review_context"])
        self.assertIn("채택 답변/해결 코멘트", result["review_context"])
        self.assertIn("Copy-on-Write was first introduced", result["review_context"])
        self.assertTrue(any(src["platform"] == "pandas 공식 문서" for src in result["sources"]))


    def test_broad_discovery_rejects_generic_list_flattening_howto(self):
        from verify.troubleshooting_eligibility import evaluate_troubleshooting_topic

        result = evaluate_troubleshooting_topic(
            "How do I make a flat list out of a list of lists?",
            "I have a list containing several lists and want to combine the elements into one list.",
            source_type="StackOverflow",
        )
        self.assertFalse(result["eligible"])
        self.assertEqual(result["reason"], "generic_howto_without_observed_problem")


    @patch.object(troubleshooting, "stackoverflow_answer_detail")
    def test_build_context_skips_generic_howto_before_fetching_answer(self, answer_detail):
        chosen = {
            "title": "How do I make a flat list out of a list of lists?",
            "link": "https://stackoverflow.com/questions/952914/how-do-i-make-a-flat-list-out-of-a-list-of-lists",
            "body_excerpt": (
                "I have a list containing several lists and want to combine "
                "the elements into one list."
            ),
            "author": "question author",
        }
        result = troubleshooting._build_context(chosen)
        self.assertEqual(result["context_text"], "")
        self.assertFalse(result["topic_eligibility"]["eligible"])
        self.assertEqual(
            result["topic_eligibility"]["reason"],
            "generic_howto_without_observed_problem",
        )
        self.assertEqual(
            result["failure_reason"],
            "generic_howto_without_observed_problem",
        )
        self.assertNotIn("evidence_excerpt", result["topic_eligibility"])
        answer_detail.assert_not_called()

    @patch.object(troubleshooting, "TROUBLESHOOTING_USE_GITHUB", True)
    @patch.object(troubleshooting, "stackoverflow_technology_candidates", return_value=[])
    @patch.object(troubleshooting, "stackoverflow_seed_candidates", return_value=[
        {"title": "seed-1"}, {"title": "seed-2"}
    ])
    @patch.object(troubleshooting, "stackoverflow_common_errors", return_value=[
        {"title": "broad-1"}, {"title": "broad-2"}
    ])
    @patch.object(troubleshooting, "github_issue_common_errors", return_value=[
        {"title": "github-1"}, {"title": "github-2"}
    ])
    def test_gather_candidates_interleaves_stackoverflow_and_github_sources(
        self, _technology, _github, _broad, _seed
    ):
        candidates = troubleshooting._gather_candidates()
        self.assertEqual(
            [item["title"] for item in candidates],
            ["github-1", "seed-1", "broad-1", "github-2", "seed-2", "broad-2"],
        )


if __name__ == "__main__":
    unittest.main()
