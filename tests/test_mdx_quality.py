import unittest

from verify.mdx import validate_mdx_markup


class MdxMarkupQualityTests(unittest.TestCase):
    def test_rejects_custom_component_not_available_in_targets(self):
        issues = validate_mdx_markup("<Callout title=\"Warning\">내용</Callout>")
        self.assertTrue(any("허용 목록" in issue and "Callout" in issue for issue in issues))

    def test_accepts_component_when_explicitly_allowlisted(self):
        issues = validate_mdx_markup(
            "<Callout title=\"Warning\">내용</Callout>",
            allowed_components={"Callout"},
        )
        self.assertEqual(issues, [])

    def test_rejects_unclosed_component(self):
        issues = validate_mdx_markup("<Callout>내용")
        self.assertTrue(any("닫히지 않았습니다" in issue for issue in issues))

    def test_rejects_mismatched_nested_tags(self):
        issues = validate_mdx_markup("<Card><Callout>내용</Card></Callout>")
        self.assertTrue(any("일치하지 않습니다" in issue for issue in issues))

    def test_ignores_tags_inside_fenced_and_inline_code(self):
        inline = chr(96) + "<Callout>" + chr(96)
        fence = chr(96) * 3
        source = (
            "예시는 " + inline + "입니다.\n\n"
            + fence + "mdx\n<Callout>\n미리보기\n</Callout>\n" + fence + "\n"
        )
        self.assertEqual(validate_mdx_markup(source), [])

    def test_ignores_hidden_test_manifest(self):
        source = (
            "{/* ALGORITHM_TESTS\n"
            "{\"html\": \"<Callout>literal</Callout>\"}\n"
            "*/}\n"
            "## 본문\n설명입니다.\n"
        )
        self.assertEqual(validate_mdx_markup(source), [])

    def test_ignores_legacy_bare_troubleshooting_manifest(self):
        source = (
            "/* TROUBLESHOOTING_CHECKS { \\"source_quote\\": \\"ValueError\\" } */\n"
            "## 현상\n"
            "NumPy 배열에서 오류가 발생합니다.\n"
        )
        self.assertEqual(validate_mdx_markup(source), [])

    def test_supports_standard_html_and_fragments(self):
        source = "<>\n<strong>강조</strong>\n<br />\n</>"
        self.assertEqual(validate_mdx_markup(source), [])


    def test_rejects_unescaped_braces_in_prose(self):
        issues = validate_mdx_markup("문장에 {value}가 그대로 들어 있습니다.")
        self.assertTrue(any("중괄호" in issue for issue in issues))

    def test_ignores_braces_in_inline_code_or_escaped_prose(self):
        inline = chr(96) + "{'key': 1}" + chr(96)
        source = "코드 " + inline + "와 이스케이프 \\{value\\}입니다."
        self.assertEqual(validate_mdx_markup(source), [])


if __name__ == "__main__":
    unittest.main()
