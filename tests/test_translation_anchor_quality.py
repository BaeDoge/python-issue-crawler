import unittest
from types import SimpleNamespace
from unittest.mock import patch

from topics.translate import (
    _fixed_translation_issues,
    _fixed_translation_prompt,
    _english_readability_limits,
    _translation_requires_source_regeneration,
    _translation_issue_progress,
    extract_technical_anchors,
    missing_technical_anchors,
    extract_literal_anchors,
    translate_note,
    missing_literal_anchors,
    _source_bold_emphasis_guidance,
    _translation_retry_prompt,
    _translation_attempt_metrics,
    _visual_structure_contract,
    _visual_component_sequence,
    _visual_structure_issues,
    _translation_call_metrics,
    _translate_flexible_result,
    _translated_editorial_issues,
    _protect_inline_literals_in_note,
    _restore_inline_literal_markers,
)


class TranslationAnchorQualityTests(unittest.TestCase):
    def test_extracts_inline_code_urls_and_custom_components(self):
        tick = chr(96)
        source = (
            "Use " + tick + "Solution.twoSum" + tick + " and "
            + tick + "python -m pip" + tick + ". "
            "[Docs](https://example.com/guide) "
            "<Callout title=\"Info\">text</Callout>"
        )
        anchors = extract_literal_anchors(source)
        self.assertIn("inline:Solution.twoSum", anchors)
        self.assertIn("inline:python -m pip", anchors)
        self.assertIn("url:https://example.com/guide", anchors)
        self.assertIn("component:Callout", anchors)

    def test_detects_case_sensitive_identifier_changes(self):
        tick = chr(96)
        missing = missing_literal_anchors(
            "Use " + tick + "referenceElement.get" + tick + ".",
            "Use " + tick + "referenceelement.get" + tick + ".",
        )
        self.assertIn("inline:referenceElement.get", missing)

    def test_translates_korean_explanatory_labels_inside_inline_pseudocode(self):
        korean = (
            "상태는 `(현재 시간, 행 좌표, 열 좌표, 이동 횟수 홀짝성)`으로 정의하고 "
            "`max(현재시간, moveTime[목적지])`를 계산합니다."
        )
        english = (
            "The state is `(current time, row, column, and move-count parity)`; "
            "calculate `max(currentTime, moveTime[destination])`."
        )

        self.assertEqual(missing_technical_anchors(korean, english), [])
        self.assertEqual(missing_literal_anchors(korean, english), [])
        self.assertIn("moveTime", extract_technical_anchors(korean))
        self.assertIn("max", extract_technical_anchors(korean))
        self.assertIn("inline-id:moveTime", extract_literal_anchors(korean))

    def test_accepts_preserved_literals(self):
        tick = chr(96)
        self.assertEqual(
            missing_literal_anchors(
                "[Docs](https://example.com/guide) and " + tick + "Solution.twoSum" + tick,
                "[Docs](https://example.com/guide) and " + tick + "Solution.twoSum" + tick,
            ),
            [],
        )

    def test_translation_does_not_add_styles_missing_from_the_korean_source(self):
        spec = SimpleNamespace(
            category_prefix_en="[Troubleshooting]",
            section_names=("현상",),
            section_names_en=("Symptom",),
        )
        ko = {
            "title": "[트러블슈팅] Plain example",
            "summary": "평문 요약입니다.",
            "sections": {"현상": "강조나 컴포넌트 없이 원문 설명만 있습니다."},
        }
        en = {
            "title": "[Troubleshooting] Plain example",
            "summary": "A plain summary.",
            "sections": {"Symptom": "The source contains only plain explanatory text."},
        }
        self.assertEqual(_fixed_translation_issues(spec, ko, en), [])
        en["sections"]["Symptom"] = (
            '<Callout type="info" title="New style">A new callout was added.</Callout>'
        )
        issues = _fixed_translation_issues(spec, ko, en)
        self.assertTrue(any("컴포넌트 순서·중첩" in issue for issue in issues), issues)

    def test_bold_emphasis_count_drift_is_non_blocking(self):
        spec = SimpleNamespace(
            category_prefix_en="[Troubleshooting]",
            section_names=("현상",),
            section_names_en=("Symptom",),
        )
        ko = {
            "title": "[트러블슈팅] Emphasis example",
            "summary": "요약입니다.",
            "sections": {"현상": "**핵심 원인**을 설명합니다."},
        }
        en = {
            "title": "[Troubleshooting] Emphasis example",
            "summary": "A summary.",
            "sections": {"Symptom": "The core cause is explained without emphasis."},
        }
        issues = _fixed_translation_issues(spec, ko, en)
        self.assertFalse(any("굵은 강조 개수" in issue for issue in issues), issues)

    def test_protects_immutable_inline_code_before_translation_and_restores_exactly(self):
        tick = chr(96)
        ko = {
            "title": "[코딩테스트] Example",
            "summary": "Use " + tick + "dp[u] = dp[v]" + tick + " with " + tick + "n = 4" + tick + ".",
            "sections": {
                "풀이": (
                    "The formula is " + tick + "dp[u] = dp[v]" + tick + ". "
                    "The explanatory pseudo-code " + tick + "현재 dp[u]" + tick + " stays translatable.\n"
                    "```python\ndp[u] = dp[v]\n```"
                )
            },
        }

        protected, replacements = _protect_inline_literals_in_note(ko)
        self.assertEqual(len(replacements), 3)
        self.assertNotIn(tick + "dp[u] = dp[v]" + tick, protected["summary"])
        self.assertIn(tick + "현재 dp[u]" + tick, protected["sections"]["풀이"])
        self.assertIn("```python\ndp[u] = dp[v]\n```", protected["sections"]["풀이"])

        translated = protected["summary"] + "\n" + protected["sections"]["풀이"]
        restored, issues = _restore_inline_literal_markers(translated, replacements)

        self.assertEqual(issues, [])
        self.assertEqual(restored.count(tick + "dp[u] = dp[v]" + tick), 2)
        self.assertEqual(restored.count(tick + "n = 4" + tick), 1)

    def test_missing_inline_code_placeholder_is_reported(self):
        _, replacements = _protect_inline_literals_in_note({
            "title": "Example",
            "summary": "Keep " + chr(96) + "dp[u] = dp[v]" + chr(96),
            "sections": {},
        })
        restored, issues = _restore_inline_literal_markers("The value is preserved.", replacements)

        self.assertEqual(restored, "The value is preserved.")
        self.assertEqual(len(issues), 1)
        self.assertIn("누락", issues[0])

    def test_duplicate_inline_code_markers_are_normalized_to_one_source_literal(self):
        tick = chr(96)
        source = {
            "title": "Example",
            "summary": "Keep " + tick + "merge(intervals)" + tick,
            "sections": {},
        }
        protected, replacements = _protect_inline_literals_in_note(source)
        marker = next(iter(replacements))
        duplicated = protected["summary"] + " and again " + marker

        restored, issues = _restore_inline_literal_markers(duplicated, replacements)

        self.assertEqual(issues, [])
        self.assertEqual(restored.count(tick + "merge(intervals)" + tick), 1)
        self.assertNotIn(marker, restored)

    def test_all_fixed_topics_preserve_inline_code_and_links(self):
        tick = chr(96)
        spec = SimpleNamespace(
            key="algorithm",
            category_prefix_en="[Coding Test]",
            section_names=("문제",),
            section_names_en=("Problem",),
        )
        ko = {
            "title": "[코딩테스트] Two Sum",
            "summary": tick + "Solution.twoSum" + tick + "의 동작을 설명합니다.",
            "sections": {
                "문제": "자세한 내용은 [원문](https://example.com/two-sum)을 참고합니다."
            },
        }
        en = {
            "title": "[Coding Test] Two Sum",
            "summary": "This explains " + tick + "Solution.twoSum" + tick + ".",
            "sections": {
                "Problem": "See the [source](https://example.com/two-sum) for details."
            },
        }
        self.assertEqual(_fixed_translation_issues(spec, ko, en), [])

    def test_prompt_translates_human_readable_component_attributes(self):
        spec = SimpleNamespace(
            category_prefix_en="[Troubleshooting]",
            section_names=("현상",),
            section_names_en=("Symptom",),
        )
        ko = {
            "title": "[트러블슈팅] 예시 오류",
            "summary": "예시 요약입니다.",
            "sections": {
                "현상": '<Callout type="warning" title="핵심 원인">오류가 발생합니다.</Callout>'
            },
        }
        prompt = _fixed_translation_prompt(spec, ko)
        self.assertIn("Translate human-readable string attribute values", prompt)
        self.assertIn("Preserve non-linguistic enum and technical values", prompt)
        self.assertIn("Never leave Korean UI text in these attributes", prompt)
        self.assertIn("Preserve the source's Markdown bold emphasis exactly", prompt)
        self.assertIn("Preserve only the visual components that exist in the source", prompt)
        self.assertNotIn("at least two separate bold spans", prompt)
        self.assertNotIn("at least one additional visual component family", prompt)
        self.assertIn("Never flatten them into plain paragraphs", prompt)

    def test_emphasis_guidance_lists_source_phrases_to_translate(self):
        ko = {"sections": {"풀이": "**최소 라운드**를 계산하고 **빈도별 그룹**을 처리합니다."}}
        guidance = _source_bold_emphasis_guidance(ko)
        self.assertIn("최소 라운드", guidance)
        self.assertIn("빈도별 그룹", guidance)
        self.assertIn("keep each translated phrase bold", guidance)

    def test_emphasis_guidance_does_not_add_new_emphasis_when_source_has_one_span(self):
        ko = {"sections": {"풀이": "**최소 라운드**를 계산합니다."}}
        guidance = _source_bold_emphasis_guidance(ko)
        self.assertIn("최소 라운드", guidance)
        self.assertIn("exactly 1 phrase", guidance)
        self.assertIn("Do not add bold spans", guidance)
        self.assertNotIn("at least two separate short Markdown bold spans", guidance)

    def test_retry_prompt_carries_previous_translation_and_specific_repair(self):
        previous = "Title: [Coding Test] Example\nSummary: Summary\n## Solution\nOnly one **bold phrase**."
        prompt = _translation_retry_prompt(
            "BASE PROMPT",
            ["핵심 용어 또는 결론을 두 곳 이상 **굵게 강조**할 것. 문단 전체를 굵게 처리하지 말 것."],
            previous,
        )
        self.assertIn(previous, prompt)
        self.assertIn("Preserve exactly the bold spans", prompt)
        self.assertNotIn("two or more separate short **English phrases**", prompt)
        self.assertIn("Repair the previous English draft", prompt)

    def test_issue_progress_tracks_persistent_long_sentence_finding_across_positions(self):
        previous = [
            "'Problem' 섹션 5번째 문단의 1번째 영문 문장이 47단어로 너무 깁니다 "
            "(문장 기준: 40단어). 검사 대상 문장: \"one long sentence\"."
        ]
        current = [
            "'Problem' 섹션 4번째 문단의 1번째 영문 문장이 48단어로 너무 깁니다 "
            "(문장 기준: 40단어). 검사 대상 문장: \"one long sentence\"."
        ]
        progress = _translation_issue_progress(previous, current)
        self.assertEqual(progress["resolved"], [])
        self.assertEqual(len(progress["persistent"]), 1)
        self.assertEqual(progress["introduced"], [])

    def test_structural_translation_failures_use_measured_source_differences(self):
        healthy = {
            "parse_succeeded": True,
            "component_sequence_matches_source": True,
            "code_block_sequence_matches_source": True,
            "missing_literal_anchors": [],
            "missing_technical_anchors": [],
        }
        self.assertFalse(_translation_requires_source_regeneration(healthy))

        missing_component = {**healthy, "component_sequence_matches_source": False}
        self.assertTrue(_translation_requires_source_regeneration(missing_component))

        missing_section = {**healthy, "section_count_matches_source": False}
        self.assertTrue(_translation_requires_source_regeneration(missing_section))

        moved_component = {**healthy, "section_component_sequences_match_source": False}
        self.assertTrue(_translation_requires_source_regeneration(moved_component))

        missing_code = {**healthy, "code_block_sequence_matches_source": False}
        self.assertTrue(_translation_requires_source_regeneration(missing_code))

        missing_section_code = {**healthy, "section_code_blocks_match_source": False}
        self.assertTrue(_translation_requires_source_regeneration(missing_section_code))

        missing_anchor = {**healthy, "missing_literal_anchors": ["inline:current_end"]}
        self.assertTrue(_translation_requires_source_regeneration(missing_anchor))

        parse_failure = {**healthy, "parse_succeeded": False}
        self.assertTrue(_translation_requires_source_regeneration(parse_failure))

        self.assertTrue(_translation_requires_source_regeneration(healthy, ["missing protected literal"]))

    def test_attempt_metrics_include_hash_and_bold_count(self):
        spec = SimpleNamespace(section_names_en=("Solution",))
        raw = "Title: [Coding Test] Example\nSummary: Summary\n## Solution\n**minimum rounds** matter. **task groups** are counted."
        metrics = _translation_attempt_metrics(raw, spec, False)
        self.assertEqual(metrics["bold_span_count"], 2)
        self.assertEqual(metrics["output_chars"], len(raw))
        self.assertEqual(metrics["output_sha256"], _translation_attempt_metrics(raw, spec, False)["output_sha256"])
        self.assertNotEqual(metrics["output_sha256"], _translation_attempt_metrics(raw + " ", spec, False)["output_sha256"])

    def test_flow_diagram_labels_may_translate_when_connectors_are_preserved(self):
        spec = SimpleNamespace(section_names_en=("Diagram",))
        ko = {
            "title": "[코딩테스트] Example",
            "summary": "요약입니다.",
            "sections": {"도식": "```flow\nA -- 원인 --> B\n```"},
        }
        translated = (
            "Title: [Coding Test] Example\n"
            "Summary: Summary\n"
            "## Diagram\n"
            "```flow\nA -- cause --> B\n```"
        )
        metrics = _translation_attempt_metrics(translated, spec, False, ko=ko)
        self.assertTrue(metrics["parse_succeeded"])
        self.assertTrue(metrics["code_block_sequence_matches_source"])
        self.assertTrue(metrics["section_code_blocks_match_source"])

        broken = translated.replace("A -- cause --> B", "A => B")
        broken_metrics = _translation_attempt_metrics(broken, spec, False, ko=ko)
        self.assertFalse(broken_metrics["code_block_sequence_matches_source"])
        self.assertTrue(_translation_requires_source_regeneration(broken_metrics))

    def test_translation_collects_diagnostics_after_all_attempts_fail(self):
        spec = SimpleNamespace(
            flexible_sections=False,
            category_prefix_en="[Troubleshooting]",
            section_names=("현상",),
            section_names_en=("Symptom",),
        )
        ko = {
            "title": "[트러블슈팅] 예시 오류",
            "summary": "예시 요약입니다.",
            "sections": {"현상": "키가 누락되었습니다."},
        }
        task = SimpleNamespace(output=SimpleNamespace(raw="not a formatted note"))
        diagnostics = []
        with patch("topics.translate.build_translator_agent", return_value=object()), \
             patch("topics.translate.Task", return_value=task), \
             patch("topics.translate.Crew") as crew:
            crew.return_value.kickoff.return_value = None
            translated = translate_note(spec, ko, diagnostics=diagnostics)
        self.assertIsNone(translated)
        self.assertEqual(len(diagnostics), 2)
        self.assertTrue(diagnostics[-1]["identical_failure_repeat"])
        self.assertTrue(all(item["passed"] is False for item in diagnostics))
        self.assertTrue(all(item["issues"] for item in diagnostics))

    def test_fallback_route_starts_from_source_and_receives_prior_validation_feedback(self):
        spec = SimpleNamespace(
            flexible_sections=False,
            category_prefix_en="[Coding Test]",
            section_names=("문제",),
            section_names_en=("Problem",),
        )
        ko = {
            "title": "[코딩테스트] Example",
            "summary": "요약입니다.",
            "sections": {"문제": "문제 설명입니다."},
        }
        outputs = [
            SimpleNamespace(output=SimpleNamespace(raw=(
                "Title: [Coding Test] Example\nSummary: Summary\n## Problem\nDraft " + str(index)
            )))
            for index in range(1, 5)
        ]
        agents = [object(), object()]
        descriptions = []
        finding = "UNIQUE_VALIDATION_FEEDBACK_SENTINEL_9F31"

        def capture_task(*, description, expected_output, agent):
            descriptions.append(description)
            return outputs[len(descriptions) - 1]

        with patch("topics.translate.build_translator_agent", side_effect=agents), \
             patch("topics.translate.llm_translator_fallbacks", ("fallback-model",)), \
             patch("topics.translate.Task", side_effect=capture_task), \
             patch("topics.translate.Crew") as crew, \
             patch("topics.translate._fixed_translation_issues", return_value=[finding]):
            crew.return_value.kickoff.return_value = None
            diagnostics = []
            translated = translate_note(spec, ko, diagnostics=diagnostics)

        self.assertIsNone(translated)
        self.assertEqual(len(descriptions), 4)
        self.assertIn("Draft 1", descriptions[1])
        self.assertNotIn("Draft 2", descriptions[2])
        self.assertIn("[코딩테스트] Example", descriptions[2])
        self.assertIn(finding, descriptions[2])
        self.assertIn("Draft 3", descriptions[3])
        self.assertEqual([item["route"] for item in diagnostics], [
            "primary", "primary", "fallback_1", "fallback_1"
        ])
        self.assertTrue(diagnostics[1]["no_issue_progress"])
        self.assertEqual(diagnostics[1]["failure_classification"], "translation_feedback_not_applied")

    def test_structural_translation_failure_retries_from_source_not_broken_draft(self):
        spec = SimpleNamespace(
            flexible_sections=False,
            category_prefix_en="[Coding Test]",
            section_names=("문제",),
            section_names_en=("Problem",),
        )
        ko = {
            "title": "[코딩테스트] Example",
            "summary": "요약입니다.",
            "sections": {"문제": "문제 설명입니다."},
        }
        outputs = [
            SimpleNamespace(output=SimpleNamespace(raw=(
                "Title: [Coding Test] Example\nSummary: Summary\n## Problem\n"
                + ('<Spoiler title="Hint 1">Broken</Spoiler>' if index == 1 else "Rebuilt source text.")
            )))
            for index in (1, 2)
        ]
        descriptions = []

        def capture_task(*, description, expected_output, agent):
            descriptions.append(description)
            return outputs[len(descriptions) - 1]

        with patch("topics.translate.build_translator_agent", return_value=object()), \
             patch("topics.translate.llm_translator_fallbacks", []), \
             patch("topics.translate.Task", side_effect=capture_task), \
             patch("topics.translate.Crew") as crew:
            crew.return_value.kickoff.return_value = None
            diagnostics = []
            translated = translate_note(spec, ko, diagnostics=diagnostics)

        self.assertIsNotNone(translated)
        self.assertEqual(translated["sections"]["Problem"], "Rebuilt source text.")
        self.assertEqual(len(descriptions), 2)
        self.assertIn("REQUIRED MDX STRUCTURE CONTRACT", descriptions[1])
        self.assertNotIn('<Spoiler title="Hint 1">Broken', descriptions[1])
        self.assertEqual(diagnostics[0]["repair_strategy"], "regenerate_from_source")


    def test_fixed_translation_rejects_korean_component_title_attribute(self):
        spec = SimpleNamespace(
            key="troubleshooting",
            category_prefix_en="[Troubleshooting]",
            section_names=("현상",),
            section_names_en=("Symptom",),
        )
        ko_body = (
            '<Callout type="warning" title="핵심 원인">\\n'
            '**원인**입니다.\\n'
            '</Callout>\\n'
            '<Steps><Step title="입력 확인">입력을 확인합니다.</Step>'
            '<Step title="결과 확인">결과를 확인합니다.</Step></Steps>\\n'
            '**중요한 점**입니다.'
        )
        en_body = (
            '<Callout type="warning" title="핵심 원인">\\n'
            '**The cause**.\\n'
            '</Callout>\\n'
            '<Steps><Step title="Check input">Check the input.</Step>'
            '<Step title="Check result">Check the result.</Step></Steps>\\n'
            '**An important point**.'
        )
        ko = {"title": "[트러블슈팅] Example", "summary": "요약", "sections": {"현상": ko_body}}
        en = {"title": "[Troubleshooting] Example", "summary": "Summary", "sections": {"Symptom": en_body}}
        issues = _fixed_translation_issues(spec, ko, en)
        self.assertTrue(any("한글" in issue for issue in issues))

    def test_fixed_translation_preserves_rich_mdx_components(self):
        spec = SimpleNamespace(
            key="algorithm",
            category_prefix_en="[Coding Test]",
            section_names=("풀이",),
            section_names_en=("Solution",),
        )
        ko_body = (
            '<Callout type="warning" title="주의사항">\n'
            '**핵심 원인**을 먼저 확인합니다.\n'
            '</Callout>\n'
            '<Steps>\n'
            '  <Step title="입력 확인">입력값을 확인합니다.</Step>\n'
            '  <Step title="결과 확인">결과를 확인합니다.</Step>\n'
            '</Steps>\n'
            '**추가 확인**이 필요합니다.'
        )
        en_body = (
            '<Callout type="warning" title="Important note">\n'
            '**Check the core cause** first.\n'
            '</Callout>\n'
            '<Steps>\n'
            '  <Step title="Check input">Validate the input.</Step>\n'
            '  <Step title="Check result">Validate the result.</Step>\n'
            '</Steps>\n'
            '**An additional check** is required.'
        )
        ko = {
            "title": "[코딩테스트] Two Sum",
            "summary": "풀이를 정리합니다.",
            "sections": {"풀이": ko_body},
        }
        en = {
            "title": "[Coding Test] Two Sum",
            "summary": "A solution walkthrough.",
            "sections": {"Solution": en_body},
        }
        self.assertEqual(_fixed_translation_issues(spec, ko, en), [])

    def test_fixed_translation_rejects_invalid_component_attributes(self):
        spec = SimpleNamespace(
            key="algorithm",
            category_prefix_en="[Coding Test]",
            section_names=("풀이",),
            section_names_en=("Solution",),
        )
        ko_body = (
            '<Callout type="warning" title="주의사항">\n'
            '**핵심 원인**입니다.\n'
            '</Callout>\n'
            '<Compare><ComparePanel title="대안 A">설명</ComparePanel>'
            '<ComparePanel title="대안 B">설명</ComparePanel></Compare>\n'
            '**추가 확인**이 필요합니다.'
        )
        en_body = (
            '<Callout type="warning" title="Important note">\n'
            '**Core cause**.\n'
            '</Callout>\n'
            '<Compare><ComparePanel label="Option A">Option A</ComparePanel>'
            '<ComparePanel label="Option B">Option B</ComparePanel></Compare>\n'
            '**Further checks** are needed.'
        )
        ko = {"title": "[코딩테스트] Example", "summary": "요약", "sections": {"풀이": ko_body}}
        en = {"title": "[Coding Test] Example", "summary": "Summary", "sections": {"Solution": en_body}}
        issues = _fixed_translation_issues(spec, ko, en)
        self.assertTrue(any("title 속성" in issue for issue in issues))

    def test_rejects_changed_links_for_non_troubleshooting_topic(self):
        spec = SimpleNamespace(
            key="algorithm",
            category_prefix_en="[Coding Test]",
            section_names=("문제",),
            section_names_en=("Problem",),
        )
        ko = {
            "title": "[코딩테스트] Two Sum",
            "summary": "문제를 설명합니다.",
            "sections": {"문제": "[원문](https://example.com/two-sum)"},
        }
        en = {
            "title": "[Coding Test] Two Sum",
            "summary": "This explains the problem.",
            "sections": {"Problem": "[source](https://example.com/other)"},
        }
        issues = _fixed_translation_issues(spec, ko, en)
        self.assertTrue(any("링크" in issue for issue in issues))

    def test_fixed_translation_requires_summary(self):
        spec = SimpleNamespace(
            key="algorithm",
            category_prefix_en="[Coding Test]",
            section_names=("문제",),
            section_names_en=("Problem",),
        )
        ko = {"title": "[코딩테스트] Example", "summary": "설명", "sections": {"문제": "설명"}}
        en = {"title": "[Coding Test] Example", "summary": " ", "sections": {"Problem": "Description"}}
        issues = _fixed_translation_issues(spec, ko, en)
        self.assertTrue(any("Summary가 비어" in issue for issue in issues))


    def test_visual_structure_contract_lists_exact_component_order(self):
        ko = {
            "sections": {
                "원인": (
                    '<Callout type="warning" title="핵심 원인">**누락된 키**가 원인입니다.</Callout>\n\n'
                    '<Steps><Step title="입력 확인">**입력 값**을 확인합니다.</Step>'
                    '<Step title="결과 확인">결과를 확인합니다.</Step></Steps>'
                )
            }
        }
        guidance = _visual_structure_contract(ko)
        self.assertIn(
            "Section '원인': <Callout> → </Callout> → <Steps> → <Step> → </Step> "
            "→ <Step> → </Step> → </Steps>",
            guidance,
        )
        self.assertIn("counts: Callout=2, Step=4, Steps=2", guidance)
        self.assertIn("exactly 2 bold span(s)", guidance)
        self.assertNotIn("at least two", guidance)

    def test_fixed_translation_prompt_includes_source_structure_contract(self):
        spec = SimpleNamespace(
            category_prefix_en="[Troubleshooting]",
            section_names=("현상",),
            section_names_en=("Symptom",),
        )
        ko = {
            "title": "[트러블슈팅] 예시 오류",
            "summary": "예시 요약입니다.",
            "sections": {
                "현상": (
                    '<Callout type="warning" title="핵심 원인">오류가 발생합니다.</Callout>\n'
                    '<Steps><Step title="입력 확인">입력을 확인합니다.</Step></Steps>\n'
                    '**핵심 원인**과 **해결 방법**을 확인합니다.'
                )
            },
        }
        prompt = _fixed_translation_prompt(spec, ko)
        self.assertIn("--- REQUIRED MDX STRUCTURE CONTRACT ---", prompt)
        self.assertIn("<Steps> → <Step> → </Step> → </Steps>", prompt)


    def test_visual_structure_check_rejects_escaped_or_flattened_mdx(self):
        source = (
            '<Callout type="warning" title="Root cause">Cause.</Callout>\n'
            '<Steps><Step title="Check">Check it.</Step></Steps>'
        )
        escaped = (
            '&lt;Callout type="warning" title="Root cause"&gt;Cause.&lt;/Callout&gt;\n'
            '&lt;Steps&gt;&lt;Step title="Check"&gt;Check it.&lt;/Step&gt;&lt;/Steps&gt;'
        )
        issues = _visual_structure_issues(source, escaped, "Symptoms")
        self.assertEqual(len(issues), 1)
        self.assertIn("MDX 컴포넌트 순서·중첩", issues[0])
        self.assertEqual(_visual_component_sequence(escaped), [])

    def test_fixed_translation_accepts_source_visual_structure_and_real_line_breaks(self):
        spec = SimpleNamespace(
            category_prefix_en="[Troubleshooting]",
            section_names=("현상", "원인"),
            section_names_en=("Symptoms", "Cause"),
        )
        ko_body = (
            '<Callout type="warning" title="원인">원인입니다.</Callout>\n'
            '<Steps><Step title="확인">확인합니다.</Step></Steps>\n'
            '**핵심 원인**과 **수정 사항**을 확인합니다.'
        )
        en_body = (
            '<Callout type="warning" title="Cause">The cause.</Callout>\n'
            '<Steps><Step title="Check">Check it.</Step></Steps>\n'
            '**Root cause** and **the fix** are shown.'
        )
        ko = {
            "title": "[트러블슈팅] Example",
            "summary": "요약",
            "sections": {"현상": ko_body, "원인": "**중요한 원인**입니다."},
        }
        en = {
            "title": "[Troubleshooting] Example",
            "summary": "Summary",
            "sections": {"Symptoms": en_body, "Cause": "**The key cause** matters."},
        }
        self.assertEqual(_fixed_translation_issues(spec, ko, en), [])
        self.assertIn("\n", en_body)
        self.assertNotIn("\\n", en_body)


    def test_attempt_metrics_include_component_counts_and_source_match(self):
        spec = SimpleNamespace(section_names_en=("Symptoms",))
        raw = (
            "Title: [Troubleshooting] Example\nSummary: Summary\n## Symptoms\n"
            '<Callout type="warning" title="Cause">Cause.</Callout>\n'
            '<Steps><Step title="Check">Check it.</Step></Steps>\n'
            '**Root cause** and **the fix**.'
        )
        ko = {
            "sections": {
                "현상": (
                    '<Callout type="warning" title="원인">원인입니다.</Callout>\n'
                    '<Steps><Step title="확인">확인합니다.</Step></Steps>\n'
                    '**핵심 원인**과 **수정 사항**.'
                )
            }
        }
        metrics = _translation_attempt_metrics(raw, spec, False, ko=ko)
        self.assertEqual(metrics["component_counts"], {"Callout": 1, "Step": 1, "Steps": 1})
        self.assertEqual(metrics["source_component_counts"], metrics["component_counts"])
        self.assertTrue(metrics["component_sequence_matches_source"])

    def test_identical_failed_translation_stops_retries_and_advances_to_fallback(self):
        spec = SimpleNamespace(
            flexible_sections=False,
            category_prefix_en="[Coding Test]",
            section_names=("문제",),
            section_names_en=("Problem",),
        )
        ko = {
            "title": "[코딩테스트] Example",
            "summary": "요약입니다.",
            "sections": {"문제": "문제 설명입니다."},
        }
        raw = "Title: wrong prefix\nSummary: summary\n## Problem\nSame failed draft."
        task = SimpleNamespace(output=SimpleNamespace(raw=raw))
        agents = [object(), object()]
        descriptions = []

        def capture_task(*, description, expected_output, agent):
            descriptions.append(description)
            return task

        with patch("topics.translate.build_translator_agent", side_effect=agents), \
             patch("topics.translate.llm_translator_fallbacks", ("fallback-model",)), \
             patch("topics.translate.Task", side_effect=capture_task), \
             patch("topics.translate.Crew") as crew:
            crew.return_value.kickoff.return_value = None
            diagnostics = []
            translated = translate_note(spec, ko, diagnostics=diagnostics)

        self.assertIsNone(translated)
        self.assertEqual(len(descriptions), 4)
        self.assertEqual([item["route"] for item in diagnostics], [
            "primary", "primary", "fallback_1", "fallback_1"
        ])
        self.assertFalse(diagnostics[0].get("identical_failure_repeat", False))
        self.assertTrue(diagnostics[1]["identical_failure_repeat"])
        self.assertFalse(diagnostics[2]["identical_failure_repeat"])
        self.assertTrue(diagnostics[3]["identical_failure_repeat"])


    def test_call_metrics_include_provider_usage_when_exposed(self):
        crew_output = SimpleNamespace(
            token_usage=SimpleNamespace(
                prompt_tokens=321,
                completion_tokens=654,
                total_tokens=975,
            )
        )
        task_output = SimpleNamespace(finish_reason="stop")
        metrics = _translation_call_metrics("one two three", crew_output, task_output)
        self.assertEqual(metrics["prompt_chars"], len("one two three"))
        self.assertEqual(metrics["prompt_words"], 3)
        self.assertEqual(metrics["token_usage"]["prompt_tokens"], 321)
        self.assertEqual(metrics["token_usage"]["completion_tokens"], 654)
        self.assertEqual(metrics["finish_reason"], "stop")


    def test_flexible_translation_keeps_real_line_breaks_without_rich_style_recheck(self):
        spec = SimpleNamespace(
            flexible_sections=True,
            category_prefix_en="[Paper Review]",
        )
        ko = {
            "title": "[논문 리뷰] Example",
            "summary": "논문의 주요 내용을 정리합니다.",
            "sections": {
                "현상": (
                    '<Callout type="info" title="핵심">핵심 내용입니다.</Callout>\n'
                    '<Steps><Step title="첫 단계">확인합니다.</Step></Steps>'
                ),
                "추가 설명": "부가 설명입니다.",
            },
        }
        raw = (
            "Title: [Paper Review] Example\n"
            "Summary: This reviews the main ideas.\n\n"
            "## [SECTION 1] Key points\n"
            '<Callout type="info" title="Key point">The key point.</Callout>\n'
            '<Steps><Step title="First step">Check it.</Step></Steps>\n\n'
            "## [SECTION 2] Additional details\n"
            "A secondary explanation."
        )
        translated, issues = _translate_flexible_result(spec, ko, raw)
        self.assertEqual(issues, [])
        self.assertIsNotNone(translated)
        validated_body = "\n\n".join(translated["sections"].values())
        self.assertIn("\n\n", validated_body)
        self.assertNotIn("\\n\\n", validated_body)


    def test_same_validation_state_stops_after_no_validation_progress(self):
        spec = SimpleNamespace(
            flexible_sections=False,
            category_prefix_en="[Coding Test]",
            section_names=("문제",),
            section_names_en=("Problem",),
        )
        ko = {
            "title": "[코딩테스트] Example",
            "summary": "요약입니다.",
            "sections": {"문제": "문제 설명입니다."},
        }
        outputs = [
            SimpleNamespace(output=SimpleNamespace(raw=(
                "Title: wrong prefix\nSummary: summary\n## Problem\nDifferent prose A."
            ))),
            SimpleNamespace(output=SimpleNamespace(raw=(
                "Title: wrong prefix\nSummary: summary\n## Problem\nDifferent prose B."
            ))),
            SimpleNamespace(output=SimpleNamespace(raw=(
                "Title: wrong prefix\nSummary: summary\n## Problem\nDifferent prose C."
            ))),
            SimpleNamespace(output=SimpleNamespace(raw=(
                "Title: wrong prefix\nSummary: summary\n## Problem\nDifferent prose D."
            ))),
        ]
        descriptions = []

        def capture_task(*, description, expected_output, agent):
            descriptions.append(description)
            return outputs[len(descriptions) - 1]

        with patch("topics.translate.build_translator_agent", return_value=object()), patch("topics.translate.llm_translator_fallbacks", ()), patch("topics.translate.Task", side_effect=capture_task), patch("topics.translate.Crew") as crew:
            crew.return_value.kickoff.return_value = None
            diagnostics = []
            translated = translate_note(spec, ko, diagnostics=diagnostics)

        self.assertIsNone(translated)
        self.assertEqual(len(descriptions), 2)
        self.assertEqual(len(diagnostics), 2)
        self.assertTrue(diagnostics[1]["no_issue_progress"])
        self.assertTrue(diagnostics[1]["no_validation_progress"])
        self.assertEqual(
            diagnostics[1]["failure_classification"],
            "translation_feedback_not_applied",
        )
        self.assertEqual(len(diagnostics[1]["persistent_issues"]), 1)
        self.assertFalse(any(item["identical_failure_repeat"] for item in diagnostics))


class TranslationEditorialReadabilityTests(unittest.TestCase):
    def test_long_english_paragraph_is_rejected_before_translation_is_accepted(self):
        spec = SimpleNamespace(key="algorithm")
        translated = {
            "sections": {
                "Approach": "The method keeps the relevant state. " * 30,
            }
        }

        issues = _translated_editorial_issues(spec, translated)

        self.assertTrue(any("Approach" in issue and "너무 깁니다" in issue for issue in issues), issues)

    def test_short_english_paragraph_passes_editorial_gate(self):
        spec = SimpleNamespace(key="troubleshooting")
        translated = {
            "sections": {
                "Symptom": "The method checks the input and returns the expected result.",
            }
        }

        self.assertEqual(_translated_editorial_issues(spec, translated), [])

    def test_algorithm_translation_must_keep_three_progressive_spoilers(self):
        spec = SimpleNamespace(key="algorithm")
        translated = {
            "sections": {
                "Approach": "The solution uses a sliding window.",
            }
        }

        issues = _translated_editorial_issues(spec, translated)

        self.assertTrue(any("Hint 1" in issue and "Hint 2" in issue for issue in issues), issues)

    def test_translation_prompt_preserves_paragraphs_and_all_content(self):
        spec = SimpleNamespace(
            category_prefix_en="[Coding Test]",
            section_names=("접근 방법",),
            section_names_en=("Approach",),
        )
        ko = {
            "title": "[코딩테스트] Example",
            "summary": "문제의 핵심 접근을 설명합니다.",
            "sections": {
                "접근 방법": "첫 번째 논점입니다. 두 번째 논점입니다.\n\n다음 논점입니다."
            },
        }

        prompt = _fixed_translation_prompt(spec, ko)

        self.assertIn("Preserve every existing paragraph break", prompt)
        self.assertIn("without omitting, summarizing, or adding content", prompt)
        paragraph_limit, sentence_limit = _english_readability_limits()
        self.assertIn(f"{paragraph_limit} words or fewer", prompt)
        self.assertIn(f"{sentence_limit} words or fewer", prompt)

    def test_translation_prompts_follow_shared_readability_configuration(self):
        spec = SimpleNamespace(
            category_prefix_en="[Coding Test]",
            section_names=("접근 방법",),
            section_names_en=("Approach",),
        )
        ko = {
            "title": "[코딩테스트] Example",
            "summary": "요약입니다.",
            "sections": {"접근 방법": "설명입니다."},
        }
        with patch(
            "topics.translate.READABILITY",
            {"en": {"max_paragraph_words": 73, "max_sentence_words": 31}},
        ):
            fixed_prompt = _fixed_translation_prompt(spec, ko)
            retry_prompt = _translation_retry_prompt(
                "base", ["long sentence"], "previous draft"
            )
        for prompt in (fixed_prompt, retry_prompt):
            self.assertIn("73 words or fewer", prompt)
            self.assertIn("31 words or fewer", prompt)
            self.assertNotIn("90 words or fewer", prompt)
            self.assertNotIn("40 words or fewer", prompt)

    def test_retry_prompt_targets_long_paragraphs_without_shortening_content(self):
        prompt = _translation_retry_prompt(
            "base translation instructions",
            ["'Approach' 섹션 2번째 문단이 676자로 너무 깁니다."],
            "Previous English translation.",
        )

        self.assertIn("When a finding concerns sentence or paragraph length", prompt)
        self.assertIn("preserve every idea, fact, example, and technical detail", prompt)
        self.assertIn("Do not merge existing paragraphs", prompt)
        self.assertNotIn("Alternative Approaches", prompt)


if __name__ == "__main__":
    unittest.main()
