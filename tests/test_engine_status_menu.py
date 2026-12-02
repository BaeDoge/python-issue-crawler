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


if __name__ == "__main__":
    unittest.main()
