import os
import unittest

os.environ.setdefault("OMNIROUTE_API_KEY", "unit-test-only")

from topics.troubleshooting import SPEC


class TroubleshootingSafetyGuidanceTests(unittest.TestCase):
    def test_system_changes_preserve_existing_values_and_explain_scope(self):
        guidance = " ".join(
            [
                SPEC.reviewer_checklist,
                SPEC.revision_guidance,
                SPEC.extra_writer_rules,
            ]
        )

        self.assertIn("python -m pip", guidance)
        self.assertIn("임시 세션", guidance)
        self.assertIn("되돌리는 방법", guidance)
        self.assertIn("영구", guidance)
        self.assertIn("기존", guidance)

    def test_shell_commands_must_be_labeled_and_scoped(self):
        guidance = " ".join(
            [
                SPEC.reviewer_checklist,
                SPEC.revision_guidance,
                SPEC.extra_writer_rules,
            ]
        )

        self.assertIn("PowerShell", guidance)
        self.assertIn("Bash", guidance)
        self.assertIn("임시 세션", guidance)
        self.assertIn("기존 값 보존", guidance)
        self.assertIn("되돌리는 방법", guidance)


if __name__ == "__main__":
    unittest.main()
