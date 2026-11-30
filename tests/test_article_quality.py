import unittest

from verify.article_quality import validate_article_prose


class ArticleProseQualityTests(unittest.TestCase):
    def test_rejects_long_repeated_paragraph_across_sections(self):
        paragraph = (
            "이 기능은 입력 데이터를 먼저 확인하고 필요한 값만 처리합니다. "
            "그 다음 결과를 저장하며 오류가 발생하면 원인을 확인할 수 있도록 상태를 유지합니다. "
            "이 과정은 불필요한 변경을 줄이고 결과를 예측하기 쉽게 만드는 데 도움이 됩니다."
        )
        issues = validate_article_prose({
            "원인": paragraph,
            "해결 방법": paragraph,
        })
        self.assertEqual(len(issues), 1)
        self.assertIn("반복됩니다", issues[0])

    def test_ignores_code_examples(self):
        paragraph = (
            "이 기능은 입력 데이터를 먼저 확인하고 필요한 값만 처리합니다. "
            "그 다음 결과를 저장하며 오류가 발생하면 원인을 확인할 수 있도록 상태를 유지합니다. "
            "이 과정은 불필요한 변경을 줄이고 결과를 예측하기 쉽게 만드는 데 도움이 됩니다."
        )
        fence = chr(96) * 3
        issues = validate_article_prose({
            "풀이": fence + "text\n" + paragraph + "\n" + fence,
            "추가 참고사항": fence + "text\n" + paragraph + "\n" + fence,
        })
        self.assertEqual(issues, [])

    def test_ignores_short_repeated_sentences(self):
        issues = validate_article_prose({
            "원인": "이름이 없습니다.",
            "해결 방법": "이름이 없습니다.",
        })
        self.assertEqual(issues, [])

    def test_rejects_manual_reference_heading_inside_article_section(self):
        issues = validate_article_prose({
            "실험 결과": "결과를 설명합니다.\n\n---\n**출처 및 참고 자료**\n- 논문 원문: https://example.org/paper"
        })
        self.assertEqual(len(issues), 1)
        self.assertIn("수동 출처", issues[0])

    def test_ignores_reference_words_in_normal_prose_and_code(self):
        fence = chr(96) * 3
        issues = validate_article_prose({
            "한계": "참고 자료를 확인할 때는 원문 버전도 함께 살펴보는 것이 좋습니다.",
            "예시": fence + "text\n**출처 및 참고 자료**\n" + fence,
        })
        self.assertEqual(issues, [])

    def test_ignores_different_paragraphs(self):
        issues = validate_article_prose({
            "원인": "딕셔너리는 해시 가능한 키를 이용해 값을 조회합니다.",
            "해결 방법": "키가 없을 수 있다면 get 메서드로 기본값을 지정할 수 있습니다.",
        })
        self.assertEqual(issues, [])


if __name__ == "__main__":
    unittest.main()
