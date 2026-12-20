import unittest
from datetime import date
from unittest.mock import patch

import scheduler


class SchedulerBacklogTests(unittest.TestCase):
    def test_default_rotates_one_topic_per_day(self):
        topics = {
            "troubleshooting": object(),
            "algorithm": object(),
            "opensource": object(),
            "paper-review": object(),
        }
        with patch.object(scheduler, "TOPICS", topics), patch.dict(
            "os.environ", {"SCHEDULE_TOPICS": ""}
        ):
            first = scheduler._scheduled_topics(date(2026, 12, 20))
            second = scheduler._scheduled_topics(date(2026, 12, 21))

        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertNotEqual(first, second)

    def test_configured_schedule_topics_rotate_only_through_selected_topics(self):
        topics = {
            "troubleshooting": object(),
            "algorithm": object(),
            "opensource": object(),
        }
        with patch.object(scheduler, "TOPICS", topics), patch.dict(
            "os.environ", {"SCHEDULE_TOPICS": "troubleshooting,algorithm"}
        ):
            selected = scheduler._scheduled_topics(date(2026, 12, 20))

        self.assertEqual(len(selected), 1)
        self.assertIn(selected[0], {"troubleshooting", "algorithm"})

    def test_unknown_scheduled_topic_is_reported(self):
        with patch.object(scheduler, "TOPICS", {"troubleshooting": object()}), patch.dict(
            "os.environ", {"SCHEDULE_TOPICS": "troubleshooting,unknown"}
        ):
            with self.assertRaises(ValueError):
                scheduler._scheduled_topics(date(2026, 12, 20))

    def test_daily_job_processes_backlog_before_generating_only_one_new_article(self):
        events = []

        def run_backlog(**kwargs):
            events.append(("backlog", kwargs))
            return {
                "selected": 2,
                "completed": 1,
                "held": 0,
                "failed": 1,
                "remaining": 3,
            }

        def run_one(topic, *, publish):
            events.append(("new", topic, publish))
            return {"ok": True, "path": f"{topic}.mdx"}

        with patch.object(scheduler, "TOPICS", {"troubleshooting": object()}), patch.dict(
            "os.environ", {"SCHEDULE_TOPICS": "troubleshooting"}
        ), patch.object(scheduler, "run_backlog_maintenance", side_effect=run_backlog), patch.object(
            scheduler, "run_one", side_effect=run_one
        ), patch.object(scheduler, "_log"):
            scheduler.daily_job()

        self.assertEqual(events[0][0], "backlog")
        self.assertEqual([event[1] for event in events[1:]], ["troubleshooting"])
        self.assertTrue(all(event[2] is True for event in events[1:]))


if __name__ == "__main__":
    unittest.main()
