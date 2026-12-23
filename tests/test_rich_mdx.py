import unittest

from verify.rich_mdx import (
    extract_markdown_bold_spans,
    validate_rich_mdx_attributes,
    validate_rich_mdx_components,
)


class RichMdxComponentTests(unittest.TestCase):
    def test_accepts_well_formed_editorial_layout(self):
        source = (
            '<Callout type="warning" title="핵심 원인">\n'
            '**원인:** 누락된 키가 요청에 포함되지 않습니다.\n'
            '</Callout>\n\n'
            '<Steps>\n'
            '  <Step title="입력 확인">필드 이름을 확인합니다.</Step>\n'
            '  <Step title="기본값 지정">누락된 값을 처리합니다.</Step>\n'
            '</Steps>\n\n'
            '**권장 방법**은 명시적인 기본값을 사용하는 것입니다.\n'
            '**주의할 점**은 데이터 타입을 확인하는 것입니다.\n'
        )
        self.assertEqual(validate_rich_mdx_components(source), [])

    def test_counts_double_underscore_bold_emphasis(self):
        source = (
            '<Callout type="info" title="Key point">__important term__ matters.</Callout>\n'
            '<Steps><Step title="Check">Review the input.</Step></Steps>\n'
            '__final conclusion__ follows.'
        )
        self.assertEqual(extract_markdown_bold_spans(source), ["important term", "final conclusion"])
        self.assertEqual(validate_rich_mdx_components(source), [])

    def test_ignores_bold_markers_inside_code(self):
        source = (
            '<Callout type="info" title="Key point">**visible phrase**</Callout>\n'
            '<Steps><Step title="Check">Review the input.</Step></Steps>\n'
            '~~~text\n**not emphasis**\n~~~'
        )
        self.assertEqual(extract_markdown_bold_spans(source), ["visible phrase"])

    def test_accepts_plain_paragraph_only_article(self):
        source = "일반 설명입니다.\n\n**중요한 내용**입니다."
        self.assertEqual(validate_rich_mdx_components(source), [])

    def test_rejects_markdown_imitation_of_callout(self):
        source = "> [!NOTE] 중요한 내용입니다.\n> 일반 인용문입니다.\n"
        issues = validate_rich_mdx_components(source)
        self.assertTrue(any("Markdown 인용문" in issue for issue in issues))

    def test_rejects_invalid_compare_props_and_children(self):
        source = (
            '<Callout type="info" title="핵심">핵심입니다.</Callout>\n'
            '<Compare>\n'
            '  <ComparePanel label="기존 방식" description="설명입니다." />\n'
            '</Compare>\n'
            '**핵심 용어**입니다. **주의 사항**입니다.\n'
        )
        issues = validate_rich_mdx_components(source)
        self.assertTrue(any("title 속성" in issue for issue in issues))

    def test_attribute_validator_does_not_require_editorial_style_minimums(self):
        self.assertEqual(validate_rich_mdx_attributes("A plain translated paragraph."), [])
        self.assertEqual(
            validate_rich_mdx_attributes(
                '<Callout type="info" title="Key point">A translated explanation.</Callout>'
            ),
            [],
        )

    def test_attribute_validator_checks_existing_components_without_requiring_more_blocks(self):
        source = (
            '<Callout type="invalid" title="">Explanation.</Callout>'
        )
        issues = validate_rich_mdx_attributes(source)
        self.assertTrue(any("title 속성" in issue for issue in issues))
        self.assertTrue(any("type은 info" in issue for issue in issues))
        self.assertFalse(any("시각 구조" in issue or "시각 블록" in issue for issue in issues))

    def test_accepts_spoiler_with_title(self):
        self.assertEqual(
            validate_rich_mdx_components('<Spoiler title="Hint 1">A useful clue.</Spoiler>'),
            [],
        )

    def test_rejects_spoiler_without_title(self):
        issues = validate_rich_mdx_components('<Spoiler>A useful clue.</Spoiler>')
        self.assertTrue(any("Spoiler" in issue and "title" in issue for issue in issues))

    def test_env_example_enables_spoiler_component(self):
        from pathlib import Path

        env_example = Path(__file__).resolve().parents[1] / ".env.example"
        lines = [
            line.strip()
            for line in env_example.read_text(encoding="utf-8").splitlines()
            if line.strip().startswith("MDX_ALLOWED_COMPONENTS=")
        ]
        self.assertEqual(len(lines), 1)
        allowed = lines[0].split("=", 1)[1].split(",")
        self.assertIn("Spoiler", {item.strip() for item in allowed})

    def test_ignores_component_examples_inside_code(self):
        fence = chr(96) * 3
        source = fence + "mdx\n<Callout>literal example</Callout>\n" + fence + "\n일반 설명입니다."
        self.assertEqual(validate_rich_mdx_components(source), [])


if __name__ == "__main__":
    unittest.main()
