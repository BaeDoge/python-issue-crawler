import unittest

from verify.topic_dedup import find_duplicate_topic, normalize_topic_title


class TopicDuplicateDetectionTests(unittest.TestCase):
    def test_korean_synonyms_for_same_numpy_issue_are_duplicates(self):
        first = "[트러블슈팅] NumPy 배열 원소별 불리언 연산 오류"
        second = "[트러블슈팅] NumPy 배열 요소별 논리 연산 오류"

        self.assertIsNotNone(find_duplicate_topic(second, None, [{"title": first}]))

    def test_relative_import_wording_variants_are_duplicates(self):
        first = "Python 상대 import parent package 오류"
        second = "ImportError: attempted relative import with no known parent package"

        self.assertIsNotNone(find_duplicate_topic(second, None, [{"title": first}]))

    def test_list_sort_nonetype_wording_variants_are_duplicates(self):
        first = "Python 리스트 정렬 결과 NoneType 오류"
        second = "Python list.sort() NoneType 에러"

        self.assertIsNotNone(find_duplicate_topic(second, None, [{"title": first}]))

    def test_different_errors_in_same_library_are_not_duplicates(self):
        first = "Pandas SettingWithCopyWarning 슬라이스 할당"
        second = "Pandas DataFrame에 없는 컬럼을 조회할 때 발생하는 KeyError"

        self.assertIsNone(find_duplicate_topic(second, None, [{"title": first}]))

    def test_different_leetcode_problem_numbers_are_not_semantic_duplicates(self):
        previous = "[코딩테스트] LeetCode 53 Maximum Subarray"
        candidate = "[코딩테스트] LeetCode 1749 Maximum Absolute Sum of Any Subarray"

        self.assertIsNone(find_duplicate_topic(
            candidate, None, [{"title": previous}], topic_key="algorithm"
        ))

    def test_same_leetcode_problem_number_is_duplicate(self):
        previous = "[코딩테스트] LeetCode 1749 Maximum Absolute Sum of Any Subarray"
        candidate = "[코딩테스트] LeetCode 1749 최대 부분 배열 합의 절댓값"

        duplicate = find_duplicate_topic(
            candidate, None, [{"title": previous}], topic_key="algorithm"
        )
        self.assertIsNotNone(duplicate)
        self.assertEqual(duplicate["reason"], "동일한 LeetCode 문제 번호")

    def test_algorithm_without_problem_number_requires_exact_title(self):
        previous = "[코딩테스트] Maximum Subarray Sum"
        candidate = "[코딩테스트] Maximum Absolute Subarray Sum"

        self.assertIsNone(find_duplicate_topic(
            candidate, None, [{"title": previous}], topic_key="algorithm"
        ))

    def test_same_stackoverflow_question_is_duplicate_even_with_query_variants(self):
        first = "List sort returns None"
        second = "Python list.sort NoneType"
        records = [{"title": first, "link": "https://stackoverflow.com/questions/1/example?answertab=oldest#tab-top"}]

        duplicate = find_duplicate_topic(
            second,
            "https://www.stackoverflow.com/questions/1/another-title",
            records,
        )

        self.assertIsNotNone(duplicate)
        self.assertEqual(duplicate["reason"], "동일 원문 링크")

    def test_normalization_keeps_meaningful_library_and_error_terms(self):
        _, tokens = normalize_topic_title("[트러블슈팅] NumPy 배열 원소별 불리언 연산 오류")

        self.assertTrue({"numpy", "array", "elementwise", "logical"}.issubset(tokens))


    def test_related_topic_retrieval_is_bounded_and_not_a_duplicate_verdict(self):
        from verify.topic_dedup import find_related_topics

        existing = [
            {"title": "Python RuntimeError: dictionary changed size during iteration"},
            {"title": "Pandas SettingWithCopyWarning when assigning a slice"},
            {"title": "Flask request.json returns None"},
            {"title": "Python generator exhausted after one iteration"},
        ]
        related = find_related_topics(
            "How to remove dictionary entries safely while iterating",
            existing,
            limit=2,
        )
        self.assertLessEqual(len(related), 2)
        self.assertTrue(any("dictionary" in item["title"].casefold() for item in related))
        # Retrieval is only a prompt hint; distinct topics in the same library stay eligible.
        self.assertIsNone(find_duplicate_topic(
            "Pandas DataFrame KeyError when selecting a missing column",
            None,
            [{"title": "Pandas SettingWithCopyWarning when assigning a slice"}],
        ))


    def test_related_topics_uses_prior_cause_and_solution_context(self):
        from verify.topic_dedup import find_related_topics

        existing = [{
            "title": "Python iterator behaves unexpectedly",
            "topic_context": (
                "A generator iterator is exhausted after it has been consumed once. "
                "Create a new generator when another traversal is required."
            ),
        }]
        related = find_related_topics(
            "Why does this sequence return no items on its second pass?",
            existing,
            context=(
                "The function returns a generator expression. It works on the first "
                "loop, but the iterator has no values on the next traversal."
            ),
            limit=1,
        )
        self.assertEqual(len(related), 1)
        self.assertIn("generator", related[0]["topic_context"])


if __name__ == "__main__":
    unittest.main()
