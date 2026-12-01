import unittest

from sources.blogs import is_relevant_blog_article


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
