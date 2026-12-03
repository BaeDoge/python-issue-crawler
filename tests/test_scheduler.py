import unittest
from unittest.mock import patch

import scheduler


class SchedulerBacklogTests(unittest.TestCase):
    def test_daily_job_processes_backlog_before_generating_new_articles(self):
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

        with patch.object(scheduler, "TOPICS", {"troubleshooting": object(), "algorithm": object()}), \
             patch.object(scheduler, "run_backlog_maintenance", side_effect=run_backlog), \
             patch.object(scheduler, "run_one", side_effect=run_one), \
             patch.object(scheduler, "_log"):
            scheduler.daily_job()

        self.assertEqual(events[0][0], "backlog")
        self.assertEqual([event[1] for event in events[1:]], ["troubleshooting", "algorithm"])
        self.assertTrue(all(event[2] is True for event in events[1:]))


if __name__ == "__main__":
    unittest.main()
