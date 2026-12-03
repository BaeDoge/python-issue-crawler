import unittest
from types import SimpleNamespace
from unittest.mock import patch

from topics import translate


class _FakeTask:
    def __init__(self, **kwargs):
        self.output = SimpleNamespace(raw="")


class _FakeCrew:
    calls = []

    def __init__(self, *, agents, tasks, **kwargs):
        self.agent = agents[0]
        self.tasks = tasks

    def kickoff(self):
        self.calls.append(self.agent)
        if self.agent is PRIMARY_AGENT:
            raise RuntimeError(
                "Error code: 503 - {'error': {'message': "
                "'Provider openai-compatible circuit breaker is open', "
                "'code': 'provider_circuit_open', 'retry_after': 238}}"
            )
        self.tasks[0].output = SimpleNamespace(raw=(
            "Title: [Troubleshooting] Example failure\n"
            "Summary: This note explains the failure.\n\n"
            "## Symptoms\n"
            "The application raises a documented exception.\n"
        ))


PRIMARY_AGENT = object()
FALLBACK_AGENT = object()


class TranslatorProviderFallbackTests(unittest.TestCase):
    def setUp(self):
        _FakeCrew.calls = []

    def _spec(self):
        return SimpleNamespace(
            flexible_sections=False,
            section_names=["현상"],
            section_names_en=("Symptoms",),
            category_prefix_en="[Troubleshooting]",
        )

    def _ko(self):
        return {
            "title": "[트러블슈팅] Example failure",
            "summary": "문제가 발생하는 상황입니다.",
            "sections": {"현상": "애플리케이션에서 예외가 발생합니다."},
        }

    def test_circuit_open_skips_primary_retries_and_uses_fallback(self):
        diagnostics = []
        with patch.object(translate, "build_translator_agent", side_effect=[PRIMARY_AGENT, FALLBACK_AGENT]), \
             patch.object(translate, "llm_translator_fallbacks", [object()]), \
             patch.object(translate, "Task", _FakeTask), \
             patch.object(translate, "Crew", _FakeCrew), \
             patch.object(translate, "_fixed_translation_issues", return_value=[]):
            result = translate.translate_note(self._spec(), self._ko(), diagnostics=diagnostics)

        self.assertIsNotNone(result)
        self.assertEqual(_FakeCrew.calls, [PRIMARY_AGENT, FALLBACK_AGENT])
        self.assertEqual(diagnostics[0]["code"], "provider_circuit_open")
        self.assertEqual(diagnostics[0]["retry_after_seconds"], 238)
        self.assertEqual(diagnostics[0]["route"], "primary")
        self.assertTrue(diagnostics[-1]["passed"])

    def test_circuit_open_without_fallback_is_deferred_without_repeated_calls(self):
        diagnostics = []
        with patch.object(translate, "build_translator_agent", return_value=PRIMARY_AGENT), \
             patch.object(translate, "llm_translator_fallbacks", []), \
             patch.object(translate, "TRANSLATOR_CIRCUIT_WAIT_MAX_SECONDS", 300), \
             patch.object(translate.time, "sleep") as sleep, \
             patch.object(translate, "Task", _FakeTask), \
             patch.object(translate, "Crew", _FakeCrew):
            result = translate.translate_note(self._spec(), self._ko(), diagnostics=diagnostics)

        self.assertIsNone(result)
        self.assertEqual(_FakeCrew.calls, [PRIMARY_AGENT, PRIMARY_AGENT])
        sleep.assert_called_once_with(238)
        self.assertEqual(diagnostics[0]["retry_after_seconds"], 238)
        self.assertEqual(diagnostics[1]["retry_after_seconds"], 238)
        self.assertTrue(diagnostics[-1]["deferred"])
        self.assertEqual(diagnostics[-1]["retry_after_seconds"], 238)

    def test_long_retry_after_is_deferred_without_sleeping(self):
        diagnostics = []

        class LongWaitCrew:
            def __init__(self, *, agents, tasks, **kwargs):
                self.agent = agents[0]

            def kickoff(self):
                _FakeCrew.calls.append(self.agent)
                raise RuntimeError(
                    "provider_circuit_open circuit breaker is open retry_after: 900"
                )

        with patch.object(translate, "build_translator_agent", return_value=PRIMARY_AGENT), \
             patch.object(translate, "llm_translator_fallbacks", []), \
             patch.object(translate, "TRANSLATOR_CIRCUIT_WAIT_MAX_SECONDS", 300), \
             patch.object(translate.time, "sleep") as sleep, \
             patch.object(translate, "Task", _FakeTask), \
             patch.object(translate, "Crew", LongWaitCrew):
            result = translate.translate_note(self._spec(), self._ko(), diagnostics=diagnostics)

        self.assertIsNone(result)
        self.assertEqual(_FakeCrew.calls, [PRIMARY_AGENT])
        sleep.assert_not_called()
        self.assertEqual(diagnostics[-1]["retry_after_seconds"], 900)
        self.assertTrue(diagnostics[-1]["deferred"])

    def test_non_circuit_errors_keep_bounded_same_route_retries(self):
        diagnostics = []

        class FailingCrew:
            def __init__(self, *, agents, tasks, **kwargs):
                self.agent = agents[0]

            def kickoff(self):
                _FakeCrew.calls.append(self.agent)
                raise RuntimeError("temporary connection reset")

        with patch.object(translate, "build_translator_agent", return_value=PRIMARY_AGENT), \
             patch.object(translate, "llm_translator_fallbacks", []), \
             patch.object(translate, "Task", _FakeTask), \
             patch.object(translate, "Crew", FailingCrew):
            result = translate.translate_note(self._spec(), self._ko(), diagnostics=diagnostics)

        self.assertIsNone(result)
        self.assertEqual(_FakeCrew.calls, [PRIMARY_AGENT] * translate.MAX_ATTEMPTS)
        self.assertEqual(len(diagnostics), translate.MAX_ATTEMPTS)
        self.assertFalse(any(item.get("deferred") for item in diagnostics))

    def test_provider_circuit_info_parses_retry_after_from_sdk_error(self):
        info = translate.provider_circuit_open_info(
            RuntimeError("provider_circuit_open retry_after: 238")
        )
        self.assertEqual(info["code"], "provider_circuit_open")
        self.assertEqual(info["retry_after_seconds"], 238)

    def test_regular_503_without_circuit_code_is_not_misclassified(self):
        info = translate.provider_circuit_open_info(
            RuntimeError("HTTP 503 Service Unavailable")
        )
        self.assertIsNone(info)


if __name__ == "__main__":
    unittest.main()
