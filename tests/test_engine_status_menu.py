import unittest
from unittest.mock import patch

import engine
import inquirer


class EngineStatusMenuTests(unittest.TestCase):
    def test_generation_summary_separates_remote_pushes_from_local_commits(self):
        items = [
            {"ok": True, "generated": True, "review_passed": True,
             "publish_attempted": True, "publish_ok": True,
             "publish_committed": True, "publish_pushed": True},
            {"ok": False, "generated": True, "review_passed": False,
             "publish_attempted": False, "publish_ok": False},
            {"ok": False, "generated": True, "review_passed": False,
             "publish_attempted": False, "publish_ok": False},
            {"ok": True, "generated": True, "review_passed": True,
             "publish_attempted": True, "publish_ok": True,
             "publish_committed": True, "publish_pushed": True},
            {"ok": True, "generated": True, "review_passed": True,
             "publish_attempted": True, "publish_ok": True,
             "publish_committed": True, "publish_pushed": True},
            {"ok": True, "generated": True, "review_passed": True,
             "publish_attempted": True, "publish_ok": True,
             "publish_committed": True, "publish_pushed": True},
            {"ok": True, "generated": True, "review_passed": True,
             "publish_attempted": True, "publish_ok": True,
             "publish_committed": True, "publish_pushed": False},
            {"ok": False, "generated": False, "review_passed": False,
             "publish_attempted": False, "publish_ok": False,
             "reason": "FileExistsError: same slug already exists"},
            {"ok": False, "generated": True, "review_passed": True,
             "publish_attempted": True, "publish_ok": False,
             "publish_committed": False, "publish_pushed": False},
        ]
        counts = engine._generation_summary_counts(items, publish=True)
        self.assertEqual(counts["requested"], 9)
        self.assertEqual(counts["generated"], 8)
        self.assertEqual(counts["review_passed"], 6)
        self.assertEqual(counts["review_failed"], 2)
        self.assertEqual(counts["published"], 4)
        self.assertEqual(counts["committed_pending_push"], 1)
        self.assertEqual(counts["generation_failed"], 1)
        self.assertEqual(counts["publication_incomplete"], 1)
        self.assertEqual(counts["held"], 0)
        self.assertEqual(counts["failed_or_incomplete"], 4)

    def test_task_oriented_top_level_menu_is_compact(self):
        with patch.object(inquirer, "list_input", side_effect=["종료"]) as choose:
            selected = engine._resolve_via_inquirer()

        self.assertEqual(selected, "exit")
        self.assertEqual(
            choose.call_args.kwargs["choices"],
            [
                "새 글 만들기",
                "새 주제 찾기",
                "기존 글 관리",
                "게시 상태 확인",
                "초안 정리",
                "연결 점검",
                "검수 통과 글 발행",
                "배포하기",
                "종료",
            ],
        )


    def test_manual_deploy_menu_is_available(self):
        with patch.object(
            inquirer,
            "list_input",
            side_effect=["배포하기"],
        ) as choose:
            selected = engine._resolve_via_inquirer()

        self.assertEqual(selected, "deploy")
        self.assertIn("누적 작성분 빌드 검사 후 배포", choose.call_args.kwargs["choices"])

    def test_status_audit_is_available_under_status_menu(self):
        with patch.object(
            inquirer,
            "list_input",
            side_effect=[
                "게시 상태 확인",
                "저장된 정보로 빠르게 확인",
            ],
        ) as choose:
            selected = engine._resolve_via_inquirer()

        self.assertEqual(selected, "status")
        status_choices = choose.call_args_list[1].kwargs["choices"]
        self.assertIn("저장된 정보로 빠르게 확인", status_choices)
        self.assertIn(
            "원격에서 최신 정보 받아 확인",
            status_choices,
        )

    def test_status_refresh_menu_choice_is_distinct(self):
        with patch.object(
            inquirer,
            "list_input",
            side_effect=[
                "게시 상태 확인",
                "원격에서 최신 정보 받아 확인",
            ],
        ):
            selected = engine._resolve_via_inquirer()

        self.assertEqual(selected, "status-refresh")

    def test_local_cleanup_is_available_from_top_level_menu(self):
        with patch.object(inquirer, "list_input", return_value="초안 정리") as choose:
            selected = engine._resolve_via_inquirer()

        self.assertEqual(selected, "cleanup")
        self.assertIn("초안 정리", choose.call_args.kwargs["choices"])

    def test_backlog_menu_separates_translation_publish_and_full_maintenance(self):
        options = [
            ("영문 번역만", "translate-pending"),
            ("검수 통과 글 발행", "publish-ready"),
            (
                "미발행 초안 정비",
                "maintenance",
            ),
        ]
        for label, expected in options:
            with self.subTest(label=label), patch.object(
                inquirer,
                "list_input",
                side_effect=["기존 글 관리", label],
            ) as choose:
                selected = engine._resolve_via_inquirer()
                self.assertEqual(selected, expected)
                self.assertIn(label, choose.call_args_list[1].kwargs["choices"])

    def test_candidate_review_menu_is_available_without_starting_generation(self):
        with patch.object(
            inquirer,
            "list_input",
            side_effect=["새 주제 찾기"],
        ):
            selected = engine._resolve_via_inquirer()

        self.assertEqual(selected, "candidate-review")

    def test_generation_submenu_keeps_topic_choices(self):
        with patch.object(
            inquirer,
            "list_input",
            side_effect=[
                "새 글 만들기",
                "트러블슈팅 + 알고리즘",
            ],
        ) as choose:
            selected = engine._resolve_via_inquirer()
        self.assertEqual(selected, "both")
        topic_choices = choose.call_args_list[1].kwargs["choices"]
        for label in ("트러블슈팅", "알고리즘", "오픈소스", "논문"):
            self.assertIn(label, topic_choices)

    def test_interactive_engine_returns_to_menu_after_each_action(self):
        fake_stdin = type("FakeStdin", (), {"isatty": lambda self: True})()
        with patch("sys.argv", ["engine.py"]), \
             patch("sys.stdin", fake_stdin), \
             patch.object(engine, "_resolve_via_inquirer", side_effect=["cleanup", "status", "exit"]) as menu, \
             patch.object(engine, "_run_selected_topic") as run_action:
            engine.main()
        self.assertEqual(menu.call_count, 3)
        self.assertEqual(run_action.call_count, 2)
        self.assertEqual(run_action.call_args_list[0].args[1], "cleanup")
        self.assertEqual(run_action.call_args_list[1].args[1], "status")

    def test_interactive_generation_prompts_for_count_and_one_target(self):
        with patch.object(engine, "PUBLISH_TARGETS", [
            {"name": "blog-a", "branch": "main"},
            {"name": "portfolio", "branch": "main"},
        ]), patch.object(
            inquirer, "list_input", side_effect=["5편", "portfolio (main)"]
        ) as choose:
            count, publish, target_names = engine._prompt_generation_settings()

        self.assertEqual((count, publish, target_names), (5, True, ["portfolio"]))
        self.assertIn("1편", choose.call_args_list[0].kwargs["choices"])
        self.assertIn("직접 입력", choose.call_args_list[0].kwargs["choices"])

    def test_interactive_generation_can_publish_everywhere_or_keep_local(self):
        targets = [{"name": "blog-a", "branch": "main"}]
        with patch.object(engine, "PUBLISH_TARGETS", targets), patch.object(
            inquirer, "list_input", side_effect=["2편", "전체 저장소"]
        ):
            count, publish, target_names = engine._prompt_generation_settings()
        self.assertEqual((count, publish, target_names), (2, True, None))

        with patch.object(engine, "PUBLISH_TARGETS", targets), patch.object(
            inquirer, "list_input", side_effect=["2편", "로컬에만 저장"]
        ):
            count, publish, target_names = engine._prompt_generation_settings()
        self.assertEqual((count, publish, target_names), (2, False, []))

    def test_interactive_generation_allows_custom_article_count(self):
        targets = [{"name": "blog-a", "branch": "main"}]
        with patch.object(engine, "PUBLISH_TARGETS", targets), \
             patch.object(inquirer, "list_input", side_effect=["직접 입력", "blog-a (main)"]), \
             patch("builtins.input", return_value="7"):
            count, publish, target_names = engine._prompt_generation_settings()
        self.assertEqual((count, publish, target_names), (7, True, ["blog-a"]))

    def test_candidate_review_cli_flag_accepts_optional_topic(self):
        with patch("sys.argv", ["engine.py", "--review-candidates"]):
            args = engine._parse_args()
        self.assertEqual(args.review_candidates, "all")

        with patch("sys.argv", ["engine.py", "--review-candidates", "troubleshooting"]):
            args = engine._parse_args()
        self.assertEqual(args.review_candidates, "troubleshooting")

    def test_backlog_cli_flags_are_available(self):
        with patch("sys.argv", ["engine.py", "--translate-pending", "--backlog-limit", "3"]):
            args = engine._parse_args()
        self.assertTrue(args.translate_pending)
        self.assertEqual(args.backlog_limit, 3)

        with patch("sys.argv", ["engine.py", "--publish-ready"]):
            args = engine._parse_args()
        self.assertTrue(args.publish_ready)

        with patch("sys.argv", ["engine.py", "--maintenance"]):
            args = engine._parse_args()
        self.assertTrue(args.maintenance)

        with patch("sys.argv", ["engine.py", "--deploy"]):
            args = engine._parse_args()
        self.assertTrue(args.deploy)

    def test_cleanup_cli_flags_are_available(self):
        with patch("sys.argv", ["engine.py", "--cleanup-preview"]):
            args = engine._parse_args()

        self.assertTrue(args.cleanup_preview)
        self.assertFalse(args.cleanup)


    def test_retry_failed_cli_flag_is_available(self):
        with patch("sys.argv", ["engine.py", "--retry-failed", "--backlog-limit", "40"]):
            args = engine._parse_args()
        self.assertTrue(args.retry_failed)
        self.assertEqual(args.backlog_limit, 40)

    def test_backlog_menu_can_select_only_failed_or_held_drafts(self):
        with patch.object(
            inquirer,
            "list_input",
            side_effect=[
                "기존 글 관리",
                "실패·보류 초안 재시도",
            ],
        ) as choose:
            selected = engine._resolve_via_inquirer()

        self.assertEqual(selected, "retry-failed")
        self.assertIn(
            "실패·보류 초안 재시도",
            choose.call_args_list[1].kwargs["choices"],
        )


if __name__ == "__main__":
    unittest.main()
