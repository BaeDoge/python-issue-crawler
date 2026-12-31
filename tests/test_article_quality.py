import unittest
from unittest.mock import patch

from verify.article_quality import (
    validate_article_prose, validate_unreviewed_images, validate_korean_polite_style,
    validate_editorial_readability, validate_algorithm_hints,
    build_plain_text_for_style, validate_opensource_introduction,
)
from verify.quality import detect_foreign_language_mixing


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



    def test_rejects_paragraphs_that_are_too_long(self):
        paragraph = "핵심 원리를 설명합니다. " * 50
        issues = validate_editorial_readability({"원인": paragraph})
        self.assertTrue(any("너무 깁니다" in issue for issue in issues))

    def test_accepts_a_standalone_checklist_component(self):
        content = (
            "<Checklist>\n"
            "- [ ] 입력을 확인합니다.\n"
            "- [ ] 결과를 검증합니다.\n"
            "- [ ] 오류를 기록합니다.\n"
            "- [ ] 처리를 종료합니다.\n"
            "</Checklist>"
        )
        self.assertEqual(validate_editorial_readability({"확인 항목": content}), [])

    def test_rejects_sections_that_are_only_a_list(self):
        content = "\n".join([
            "- 첫 번째 항목입니다.",
            "- 두 번째 항목입니다.",
            "- 세 번째 항목입니다.",
            "- 네 번째 항목입니다.",
        ])
        issues = validate_editorial_readability({"추가 참고사항": content})
        self.assertTrue(any("목록 항목만 나열" in issue for issue in issues))

    def test_accepts_explained_lists_and_short_paragraphs(self):
        content = (
            "각 단계는 서로 다른 검증을 수행합니다. 먼저 입력을 확인한 뒤 결과를 처리합니다. "
            "이 순서를 지키면 경계 조건에서 발생하는 오류를 줄일 수 있습니다.\n\n"
            "- 첫 번째 단계는 입력 형식을 검사합니다.\n"
            "- 두 번째 단계는 결과를 검증합니다.\n"
            "- 세 번째 단계는 오류를 기록합니다.\n"
            "- 마지막 단계는 처리를 종료합니다."
        )
        self.assertEqual(validate_editorial_readability({"절차": content}), [])

    def test_requires_progressive_algorithm_spoilers(self):
        sections = {"접근 방법": (
            '<Spoiler title="힌트 1">배열을 한 번에 처리하지 말고 조건을 만족하는 구간을 생각합니다.</Spoiler>\n'
            '<Spoiler title="힌트 2">비트별 등장 횟수를 유지하면 원소를 제거할 때 OR 값을 복원할 수 있습니다.</Spoiler>\n'
            '<Spoiler title="풀이 순서">오른쪽 포인터를 이동하고 조건을 만족하면 왼쪽 포인터를 줄입니다.</Spoiler>'
        )}
        self.assertEqual(validate_algorithm_hints(sections), [])

    def test_accepts_english_progressive_algorithm_spoilers(self):
        sections = {"Approach": (
            '<Spoiler title="Hint 1">Consider the monotonic property of the target operation.</Spoiler>\n'
            '<Spoiler title="Hint 2">Track how many active values contain each bit.</Spoiler>\n'
            '<Spoiler title="Solution Outline">Expand the right edge and shrink the left edge when valid.</Spoiler>'
        )}
        self.assertEqual(validate_algorithm_hints(sections, language="en"), [])

    def test_rejects_missing_or_reordered_algorithm_hints(self):
        sections = {"접근 방법": '<Spoiler title="힌트 2">핵심 자료구조를 설명합니다.</Spoiler>'}
        issues = validate_algorithm_hints(sections)
        self.assertTrue(any("Spoiler" in issue for issue in issues))

class EditorialBoilerplateTests(unittest.TestCase):
    def test_rejects_third_person_source_narration_in_troubleshooting_symptom(self):
        issues = validate_editorial_readability({
            "현상": "브라우저에서 502 Bad Gateway가 반환됩니다. 원문에서 보고된 로그는 다음과 같습니다."
        })
        self.assertTrue(any("제3자 시점" in issue for issue in issues), issues)

    def test_accepts_direct_description_of_log_and_error(self):
        issues = validate_editorial_readability({
            "현상": "브라우저에서 502 Bad Gateway가 반환됩니다. nginx error log에는 connect() failed (111: Connection refused)가 기록됩니다."
        })
        self.assertFalse(any("제3자 시점" in issue for issue in issues), issues)

    def test_requires_project_type_and_purpose_in_opensource_first_sentence(self):
        valid = {
            "한눈에 보는 프로젝트와 해결하려는 문제": "luban-h5는 비개발자도 모바일 페이지를 만들 수 있도록 개발된 시각적 페이지 빌더입니다."
        }
        invalid = {
            "한눈에 보는 프로젝트와 해결하려는 문제": "이 저장소는 실행 가능한 라이브러리나 프레임워크가 아닙니다. 주제별 코드가 들어 있습니다."
        }
        self.assertEqual(validate_opensource_introduction(valid), [])
        self.assertTrue(validate_opensource_introduction(invalid))


    def test_rejects_formulaic_korean_closing_but_keeps_reader_guidance(self):
        issues = validate_editorial_readability({
            "추가 참고사항": (
                "이 글이 도움이 되셨길 바랍니다. 실제 배포 전에는 공식 문서에서 지원 버전을 확인하시기 바랍니다."
            )
        })
        self.assertTrue(any("상투적인 면책·마무리" in issue for issue in issues), issues)
        self.assertFalse(any("참고하시기 바랍니다" in issue for issue in issues), issues)

    def test_rejects_formulaic_english_closing_but_keeps_documentation_guidance(self):
        issues = validate_editorial_readability({
            "Additional notes": (
                "I hope this helps. For production deployments, consult the official documentation for supported versions."
            )
        }, language="en")
        self.assertTrue(any("상투적인 면책·마무리" in issue for issue in issues), issues)
        self.assertFalse(any("official documentation" in issue for issue in issues), issues)

    def test_rejects_author_facing_abstract_and_full_paper_request(self):
        content = (
            "현재 확인한 초록에는 사용한 모델과 데이터셋의 상세 구성, 병합 알고리즘의 구체적인 계산 방식, "
            "평가 지표별 수치가 드러나 있지 않습니다. 따라서 실제 구현 방법이나 성능 개선 폭을 재현하려면 "
            "논문 전문의 실험 설정과 방법론을 추가로 확인해야 합니다."
        )
        issues = validate_editorial_readability({"초록만으로는 알 수 없는 점": content})
        self.assertTrue(any("작성자에게 원문·추가 자료 확인" in issue for issue in issues), issues)
        self.assertTrue(any("섹션 제목은 자료 수집·작성 과정" in issue for issue in issues), issues)

    def test_rejects_abstract_gap_followed_by_reproduction_admonition(self):
        issues = validate_editorial_readability({
            "재현성 검증": (
                "초록만으로는 실험 설정의 세부 사항이 부족하므로, "
                "실제 코드와 데이터를 통해 재현 과정을 거쳐야 제안 기술의 유효성을 입증할 수 있습니다."
            )
        })
        self.assertTrue(any("작성자에게 원문·추가 자료 확인" in issue for issue in issues), issues)

    def test_rejects_author_facing_reproduction_checklist_heading(self):
        issues = validate_editorial_readability({
            "재현을 위한 필요 정보(논문 전체에서 확인해야 할 항목)": (
                "- 전문가 풀의 활성화 함수 목록\n- 라우팅 학습률과 가중치 초기화"
            )
        })
        self.assertTrue(any("내부 메모" in issue for issue in issues), issues)

    def test_rejects_english_full_paper_verification_request(self):
        issues = validate_editorial_readability({
            "What the abstract does not tell us": (
                "This review is based on the abstract, which omits the detailed dataset configuration. "
                "To reproduce the implementation, the full paper and its appendix should be reviewed."
            )
        }, language="en")
        self.assertTrue(any("author-facing" in issue or "작성자에게 원문·추가 자료 확인" in issue for issue in issues), issues)

    def test_keeps_reader_directed_full_paper_reference(self):
        sections = {
            "Reader notes": (
                "Readers can consult the full paper and appendix for the exact experimental settings."
            )
        }
        self.assertEqual(validate_editorial_readability(sections, language="en"), [])

    def test_keeps_external_reader_instructions_and_specific_technical_warning(self):
        sections = {
            "배포 조건": (
                "이 서비스는 0.0.0.0에 바인딩하면 외부 네트워크에서 접근할 수 있습니다. "
                "운영자는 인증을 활성화하고 공개 포트를 제한해야 합니다. "
                "호환 버전을 선택할 때는 공식 문서의 지원 범위를 참고하시기 바랍니다. "
                "For production deployments, configure TLS and consult the official guide for supported versions."
            )
        }
        self.assertEqual(validate_editorial_readability(sections), [])

    def test_ignores_boilerplate_inside_fenced_code(self):
        fence = chr(96) * 3
        content = fence + "text\nI hope this helps. 초록만으로는 알 수 없는 점\n" + fence
        self.assertEqual(validate_editorial_readability({"예시": content}), [])




class ForeignLanguageMixingTests(unittest.TestCase):
    def test_rejects_a_single_han_character_in_korean_prose(self):
        issues = detect_foreign_language_mixing("이런 경로는 此类 항목으로 처리됩니다.")
        self.assertTrue(issues, issues)

    def test_rejects_a_single_japanese_kana_character_in_korean_prose(self):
        issues = detect_foreign_language_mixing("이 설정은 あ 값과 다릅니다.")
        self.assertTrue(issues, issues)

    def test_ignores_han_and_kana_inside_inline_and_fenced_code(self):
        text = (
            "문자열 `此类`는 코드 값입니다.\n\n"
            "```python\nlabel = '此类 あ'\n```"
        )
        self.assertEqual(detect_foreign_language_mixing(text), [])

    def test_ignores_markdown_and_html_blockquotes(self):
        text = (
            "정상적인 한국어 설명입니다.\n\n"
            "> 此类文本来自 원문 인용입니다.\n\n"
            "<blockquote>これは引用文です.</blockquote>"
        )
        self.assertEqual(detect_foreign_language_mixing(text), [])

    def test_does_not_treat_english_apostrophes_as_quote_boundaries(self):
        issues = detect_foreign_language_mixing("It's important that 此类 text is rejected.")
        self.assertTrue(issues, issues)

    def test_ignores_single_quoted_source_excerpt(self):
        self.assertEqual(
            detect_foreign_language_mixing("원문 표현은 '此类'로 표시되어 있습니다."),
            [],
        )

    def test_ignores_cjk_inside_quoted_literals(self):
        self.assertEqual(
            detect_foreign_language_mixing('문자열 "此类"는 원문 그대로 인용했습니다.'),
            [],
        )


class LanguageAwareReadabilityTests(unittest.TestCase):
    def test_english_paragraph_uses_word_count_not_korean_character_count(self):
        sentence = " ".join(["implementationdetail"] * 22) + "."
        sections = {"Approach": " ".join([sentence] * 4)}

        self.assertGreater(len(sections["Approach"]), 620)
        self.assertEqual(validate_editorial_readability(sections, language="en"), [])

    def test_english_paragraph_over_90_words_is_rejected(self):
        sentence = " ".join(["implementationdetail"] * 24) + "."
        issues = validate_editorial_readability(
            {"Approach": " ".join([sentence] * 4)},
            language="en",
        )

        self.assertTrue(any("96단어" in issue or "단어로 너무 깁니다" in issue for issue in issues), issues)

    def test_three_sentence_english_paragraph_over_90_words_is_rejected(self):
        sentence = " ".join(["implementationdetail"] * 40) + "."
        issues = validate_editorial_readability(
            {"Approach": " ".join([sentence] * 3)},
            language="en",
        )

        self.assertTrue(any("120단어" in issue for issue in issues), issues)

    def test_english_single_sentence_over_40_words_is_rejected(self):
        sentence = " ".join(["implementationdetail"] * 41) + "."
        issues = validate_editorial_readability({"Approach": sentence}, language="en")

        self.assertTrue(any("영문 문장이" in issue and "41단어" in issue for issue in issues), issues)

    def test_korean_paragraph_and_sentence_limits_are_detected(self):
        sentence = ("가" * 120) + "."
        issues = validate_editorial_readability(
            {"접근 방법": " ".join([sentence] * 4)},
            language="ko",
        )

        self.assertTrue(any("한국어 문단" in issue for issue in issues), issues)
        self.assertTrue(any("한국어 문장이" in issue for issue in issues), issues)

    def test_overlong_sentence_finding_contains_the_exact_repair_target(self):
        sentence = "가" * 120 + "."
        issues = validate_editorial_readability({"다른 풀이 방법": sentence})
        sentence_issue = next((issue for issue in issues if "한국어 문장이" in issue), "")
        self.assertTrue(sentence_issue, issues)
        self.assertIn("검사 대상 문장:", sentence_issue)
        self.assertIn(sentence, sentence_issue)

    def test_legacy_readability_switch_preserves_620_character_rule(self):
        sentence = ("가" * 120) + "."
        sections = {"설명": " ".join([sentence] * 4)}
        with patch.dict("os.environ", {"READABILITY_LANGUAGE_AWARE": "false"}):
            self.assertEqual(validate_editorial_readability(sections), [])

    def test_plain_text_builder_preserves_paragraphs_and_excludes_fenced_code(self):
        sections = {
            "문제": (
                "첫 문단입니다.\n\n이 코드는 잘못된 값을 처리한다.\n\n"
                "```python\n# 이 주석은 테스트를 수행한다.\nprint('ok')\n```"
            )
        }
        plain = build_plain_text_for_style("제목", "요약", sections)

        self.assertIn("첫 문단입니다.\n\n이 코드는 잘못된 값을 처리한다.", plain)
        self.assertNotIn("이 주석은 테스트를 수행한다", plain)
        issues = validate_korean_polite_style(plain)
        self.assertTrue(any("잘못된 값을 처리한다" in issue for issue in issues), issues)


if __name__ == "__main__":
    unittest.main()
