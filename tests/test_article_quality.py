import unittest

from verify.article_quality import (
    validate_article_prose, validate_unreviewed_images, validate_korean_polite_style,
)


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

    def test_rejects_unfinished_markdown_task_checkbox(self):
        issues = validate_article_prose({
            "다른 풀이 방법": "- [ ] 중복된 풀이를 다시 설명합니다."
        })
        self.assertTrue(any("체크박스" in issue for issue in issues))

    def test_ignores_checkbox_syntax_inside_code_and_mdx_comments(self):
        fence = chr(96) * 3
        newline = chr(10)
        issues = validate_article_prose({
            "예시": (
                fence + "markdown" + newline + "- [ ] literal checklist" + newline + fence
                + newline + "{/* - [ ] hidden metadata */}"
            )
        })
        self.assertEqual(issues, [])

    def test_rejects_stray_single_i_line(self):
        newline = chr(10)
        issues = validate_article_prose({"설명": "문장입니다." + newline + newline + "i" + newline + newline + "다음 설명입니다."})
        self.assertTrue(any("단독 문자" in issue for issue in issues))

    def test_rejects_replacement_character(self):
        issues = validate_article_prose({"설명": "문장에 깨진 문자 �가 포함됩니다."})
        self.assertTrue(any("깨진 문자" in issue for issue in issues))

    def test_rejects_plain_korean_sentence_endings(self):
        issues = validate_korean_polite_style(
            "이 연산은 배열을 순회한다.\n누락된 값은 오류가 된다."
        )
        self.assertEqual(len(issues), 2)
        self.assertIn("존댓말", issues[0])

    def test_accepts_standard_polite_korean(self):
        issues = validate_korean_polite_style(
            "이 연산은 배열을 순회합니다.\n누락된 값은 오류가 됩니다."
        )
        self.assertEqual(issues, [])

    def test_ignores_code_and_inline_identifiers(self):
        fence = chr(96) * 3
        content = (
            "이 함수는 입력을 확인합니다.\n"
            + fence + "python\n"
            + "def run():\n    return '값이다'\n"
            + fence + "\n"
            + "변수명 " + chr(96) + "plain_style" + chr(96) + "은 코드 식별자입니다."
        )
        self.assertEqual(validate_korean_polite_style(content), [])

    def test_rejects_unreviewed_markdown_image(self):
        issues = validate_unreviewed_images(
            "본문 설명입니다.\n\n![임의 이미지](https://example.com/unverified.png)"
        )
        self.assertEqual(len(issues), 1)
        self.assertIn("검수되지 않은 Markdown 이미지", issues[0])

    def test_rejects_unreviewed_html_and_mdx_image_components(self):
        self.assertEqual(
            len(validate_unreviewed_images('<img src="https://example.com/a.png" alt="a">')),
            1,
        )
        self.assertEqual(
            len(validate_unreviewed_images('<Figure src="https://example.com/a.png" />')),
            1,
        )

    def test_ignores_image_syntax_inside_code_or_inline_code(self):
        fence = chr(96) * 3
        content = (
            "문서에서 다음 문법을 설명합니다: "
            + chr(96) + "![example](https://example.com/a.png)" + chr(96)
            + "\n"
            + fence + "markdown\n![example](https://example.com/a.png)\n" + fence
        )
        self.assertEqual(validate_unreviewed_images(content), [])


    def test_rejects_inline_hint_blockquote(self):
        issues = validate_article_prose({
            "풀이": "> **힌트 1:** 핵심 상태를 추적하면 됩니다.\n> **힌트 2:** 카운팅 배열을 사용하면 됩니다."
        })
        self.assertTrue(any("힌트 블록" in issue for issue in issues))

    def test_rejects_details_hint_disclosure(self):
        issues = validate_article_prose({
            "풀이": "<details>\n<summary>Hint 1</summary>\nTrack the relevant state.\n</details>"
        })
        self.assertTrue(any("힌트 블록" in issue for issue in issues))

    def test_rejects_unsupported_spoiler_component(self):
        issues = validate_article_prose({
            "풀이": '<Spoiler title="힌트 1">핵심 관찰입니다.</Spoiler>'
        })
        self.assertTrue(any("Spoiler" in issue for issue in issues))

    def test_rejects_overlong_korean_prose_paragraph(self):
        paragraph = (
            "이 알고리즘은 먼저 입력을 확인하고 모든 데이터를 순회합니다. "
            "각 항목의 상태를 갱신한 뒤 조건을 만족하는지 확인합니다. "
            "조건이 맞으면 결과를 저장하고 다음 항목으로 이동합니다. "
            "마지막에는 저장한 결과를 반환하며 필요하면 예외 상황도 처리합니다. "
            "이 과정에서 같은 데이터를 반복해서 계산하지 않도록 상태를 유지합니다. "
            "따라서 각 단계의 역할을 분리하면 구현과 검증이 쉬워집니다."
        )
        issues = validate_article_prose({"접근 방법": paragraph})
        self.assertTrue(any("문단이 깁니다" in issue for issue in issues))

    def test_rejects_overlong_english_prose_paragraph(self):
        paragraph = (
            "This algorithm first validates the input and traverses every item. "
            "It updates the state for each item and checks whether the current condition is satisfied. "
            "When the condition holds, it records the result and proceeds to the next item. "
            "At the end, it returns the stored result and handles any required edge cases. "
            "The implementation keeps state so that the same data is not recalculated repeatedly. "
            "Separating these responsibilities makes the algorithm easier to understand and test."
        )
        issues = validate_article_prose({"Approach": paragraph})
        self.assertTrue(any("문단이 깁니다" in issue for issue in issues))

    def test_accepts_short_separated_paragraphs(self):
        issues = validate_article_prose({
            "접근 방법": (
                "오른쪽 포인터로 윈도우를 확장합니다.\n\n"
                "조건을 만족하면 왼쪽 포인터를 이동해 길이를 줄입니다."
            )
        })
        self.assertEqual(issues, [])

    def test_ignores_hint_markers_inside_code_fences(self):
        fence = chr(96) * 3
        issues = validate_article_prose({
            "예시": fence + "mdx\n<Spoiler title=\"Hint 1\">example</Spoiler>\n" + fence
        })
        self.assertEqual(issues, [])



if __name__ == "__main__":
    unittest.main()
