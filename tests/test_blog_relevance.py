import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from sources.blogs import (
    blog_references,
    evaluate_blog_relevance,
    is_relevant_blog_article,
)


class BlogRelevanceTests(unittest.TestCase):
    def setUp(self):
        self.query = "파이썬 Pandas DataFrame 열 곱셈 해결"
        self.context = (
            "Python pandas DataFrame df['quantity'] *= -1 "
            "SettingWithCopyWarning pandas 0.16.2 sliced from parent DataFrame"
        )

    def test_rejects_different_pandas_value_error(self):
        self.assertFalse(is_relevant_blog_article(
            query=self.query,
            relevance_context=self.context,
            title="pandas DataFrame: ValueError If using all scalar values",
            text="ValueError: If using all scalar values, you must pass an index.",
        ))

    def test_rejects_generic_series_dataframe_article(self):
        self.assertFalse(is_relevant_blog_article(
            query=self.query,
            relevance_context=self.context,
            title="Python pandas Series and DataFrame basics",
            text="An introduction to Series, DataFrame, rows and columns.",
        ))

    def test_accepts_article_about_the_same_warning_or_concept(self):
        self.assertTrue(is_relevant_blog_article(
            query=self.query,
            relevance_context=self.context,
            topic_title="SettingWithCopyWarning chained assignment",
            title="SettingWithCopyWarning과 chained assignment 정리",
            text=(
                "SettingWithCopyWarning과 chained assignment가 발생하는 조건을 설명합니다. "
                "슬라이스 복사본과 원본 DataFrame을 수정하는 방법을 비교합니다."
            ),
        ))

    def test_accepts_known_elasticsearch_security_alias(self):
        self.assertTrue(is_relevant_blog_article(
            query="ElasticsearchSecurityException when enabling security",
            relevance_context="ElasticsearchSecurityException while enabling X-Pack Security",
            topic_title="ElasticsearchSecurityException X-Pack Security activation",
            title="Elasticsearch X-Pack Security 활성화와 인증 오류 해결",
            text=(
                "Elasticsearch에서 X-Pack Security를 활성화한 뒤 인증이 실패하는 경우를 설명합니다. "
                "security exception과 unauthorized 응답을 확인하고 설정을 수정합니다."
            ),
        ))

    def test_accepts_known_circuit_breaker_alias(self):
        self.assertTrue(is_relevant_blog_article(
            query="Elasticsearch CircuitBreakingException",
            relevance_context="CircuitBreakingException: parent data too large",
            topic_title="Elasticsearch CircuitBreakingException parent data too large",
            title="Elasticsearch circuit breaker와 parent data too large 해결",
            text=(
                "Elasticsearch circuit breaker가 parent data too large 예외를 발생시키는 원인과 "
                "메모리 제한, 집계 크기 조정 방법을 설명합니다."
            ),
        ))

    def test_requires_exact_marker_for_other_exceptions(self):
        self.assertFalse(is_relevant_blog_article(
            query="python TypeError unhashable type dict",
            relevance_context="TypeError: unhashable type: dict",
            title="Python ValueError invalid literal",
            text="ValueError: invalid literal for int().",
        ))

    def test_rejects_wrong_utf8_article_for_pip_environment_topic(self):
        self.assertFalse(is_relevant_blog_article(
            query="Python pip externally-managed-environment",
            relevance_context="pip externally-managed-environment during package installation",
            topic_title="pip externally-managed-environment",
            title="UnicodeDecodeError invalid start byte in Python CSV",
            text="Python CSV encoding errors can be fixed by choosing UTF-8 or cp949.",
        ))

    def test_relevance_result_explains_why_a_candidate_was_rejected(self):
        result = evaluate_blog_relevance(
            query="Elasticsearch X-Pack Security activation error solution",
            relevance_context="Elasticsearch X-Pack Security authentication failed",
            topic_title="Elasticsearch X-Pack Security activation error",
            title="Elasticsearch Nori analyzer setup",
            text="This article explains Nori Korean text analysis and tokenization in Elasticsearch.",
        )
        self.assertFalse(result["relevant"])
        self.assertEqual(result["reason"], "title_topic_terms_missing")

    @patch("sources.blogs.fetch_blog_article")
    @patch("sources.blogs.search_blog_posts")
    def test_searches_a_wider_pool_and_reports_rejection_reasons_without_urls(
        self, search, fetch
    ):
        search.side_effect = lambda query, limit: [
            {"title": f"Unrelated guide {index}", "url": f"https://example.com/{len(query)}/{index}"}
            for index in range(limit)
        ]
        fetch.return_value = {
            "title": "Unrelated Python installation guide",
            "url": "https://example.com/article",
            "text": "This guide explains installing Python packages in a virtual environment.",
            "platform": "Tistory",
            "author": None,
        }
        output = StringIO()
        with redirect_stdout(output):
            articles = blog_references(
                "Elasticsearch X-Pack Security activation error solution",
                max_articles=3,
                search_limit=18,
                relevance_context="Elasticsearch X-Pack Security authentication failed",
                topic_title="Elasticsearch X-Pack Security activation error",
            )

        self.assertEqual(articles, [])
        self.assertEqual(search.call_count, 2)
        self.assertEqual([call.kwargs["limit"] for call in search.call_args_list], [9, 9])
        self.assertEqual(fetch.call_count, 18)
        self.assertIn("검색 2회 / 결과 18건", output.getvalue())
        self.assertIn("제목 주제어 부족 18건", output.getvalue())
        self.assertNotIn("https://example.com", output.getvalue())

    def test_accepts_exact_topic_when_title_and_body_both_match(self):
        self.assertTrue(is_relevant_blog_article(
            query="Python pip externally-managed-environment",
            relevance_context="pip externally-managed-environment",
            topic_title="pip externally-managed-environment",
            title="Docker pip externally-managed-environment 해결",
            text=(
                "pip install이 externally-managed-environment 오류로 차단되는 경우 "
                "PEP 668과 가상환경을 확인합니다. Docker에서 Python 의존성을 분리합니다."
            ),
        ))


if __name__ == "__main__":
    unittest.main()
