import unittest
from unittest.mock import patch

import engine
import inquirer


class EngineStatusMenuTests(unittest.TestCase):
    def test_status_audit_is_available_from_the_interactive_menu(self):
        with patch.object(inquirer, "list_input", return_value="게시글 상태 점검 (status)") as choose:
            selected = engine._resolve_via_inquirer()

        self.assertEqual(selected, "status")
        choices = choose.call_args.kwargs["choices"]
        self.assertIn("게시글 상태 점검 (status)", choices)
        self.assertIn("게시글 상태 점검 + 원격 새로고침 (status-refresh)", choices)

    def test_status_refresh_menu_choice_is_distinct(self):
        with patch.object(inquirer, "list_input", return_value="게시글 상태 점검 + 원격 새로고침 (status-refresh)"):
            selected = engine._resolve_via_inquirer()

        self.assertEqual(selected, "status-refresh")


    def test_local_cleanup_and_restore_are_available_from_the_menu(self):
        with patch.object(inquirer, "list_input", return_value="로컬 게시글 파일 정리/복구 (cleanup)") as choose:
            selected = engine._resolve_via_inquirer()

        self.assertEqual(selected, "cleanup")
        choices = choose.call_args.kwargs["choices"]
        self.assertIn("로컬 게시글 파일 정리/복구 (cleanup)", choices)


    def test_backlog_recovery_options_are_available_from_the_menu(self):
        labels = {
            "영문 번역 누락분만 재처리 (translate-pending)": "translate-pending",
            "기존 초안 재검수 및 자동 발행 (publish-backlog)": "publish-backlog",
            "누적 초안 전체 자동 정비 (maintenance)": "maintenance",
        }
        for label, expected in labels.items():
            with self.subTest(label=label), patch.object(inquirer, "list_input", return_value=label) as choose:
                selected = engine._resolve_via_inquirer()
                self.assertEqual(selected, expected)
                self.assertIn(label, choose.call_args.kwargs["choices"])

    def test_backlog_cli_flags_are_available(self):
        with patch("sys.argv", ["engine.py", "--translate-pending", "--backlog-limit", "3"]):
            args = engine._parse_args()
        self.assertTrue(args.translate_pending)
        self.assertEqual(args.backlog_limit, 3)

        with patch("sys.argv", ["engine.py", "--maintenance"]):
            args = engine._parse_args()
        self.assertTrue(args.maintenance)

    def test_cleanup_cli_flags_are_available(self):
        with patch("sys.argv", ["engine.py", "--cleanup-preview"]):
            args = engine._parse_args()

        self.assertTrue(args.cleanup_preview)
        self.assertFalse(args.cleanup)


if __name__ == "__main__":
    unittest.main()
