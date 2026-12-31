import unittest

from verify.troubleshooting_eligibility import evaluate_troubleshooting_topic


class TroubleshootingEligibilityTests(unittest.TestCase):
    def test_rejects_normal_list_flattening_howto(self):
        result = evaluate_troubleshooting_topic(
            "How do I make a flat list out of a list of lists?",
            "I have a list containing several lists and want to combine the elements into one list.",
            source_type="StackOverflow",
        )
        self.assertFalse(result["eligible"])
        self.assertEqual(result["reason"], "generic_howto_without_observed_problem")
        self.assertEqual(result["signals"], [])

    def test_rejects_generic_usage_question_even_if_body_says_problem(self):
        result = evaluate_troubleshooting_topic(
            "How can I sort a list of dictionaries by a key?",
            "My problem is that I do not know which built-in function to use. I want an example.",
        )
        self.assertFalse(result["eligible"])

    def test_accepts_explicit_exception(self):
        result = evaluate_troubleshooting_topic(
            "TypeError: 'NoneType' object is not subscriptable",
            "The traceback points to response['items'] and the request returned None.",
        )
        self.assertTrue(result["eligible"])
        self.assertIn("explicit_error", result["signals"])

    def test_accepts_error_while_loading_rule_as_an_observed_failure(self):
        result = evaluate_troubleshooting_topic(
            "Bug: Error while loading rule '@typescript-eslint/no-unused-expressions'",
            "The ESLint CLI reports an error while loading this rule and stops linting.",
            source_type="StackOverflow",
        )
        self.assertTrue(result["eligible"])
        self.assertIn("explicit_error", result["signals"])

    def test_accepts_observed_failure_without_named_exception(self):
        result = evaluate_troubleshooting_topic(
            "Why does request.json return None?",
            "The request has a JSON body but request.json is None when I access it.",
        )
        self.assertTrue(result["eligible"])

    def test_accepts_generator_exhaustion_as_unexpected_behavior(self):
        result = evaluate_troubleshooting_topic(
            "Why does a generator get exhausted after one iteration?",
            "I expected to iterate over it more than once, but the second loop is empty.",
        )
        self.assertTrue(result["eligible"])
        self.assertIn("unexpected_or_incorrect_behavior", result["signals"])

    def test_accepts_mutable_default_shared_state_pitfall(self):
        result = evaluate_troubleshooting_topic(
            "How do mutable default arguments cause shared state?",
            "The default list persists between calls and values from one call appear in the next.",
        )
        self.assertTrue(result["eligible"])

    def test_accepts_concrete_performance_symptom(self):
        result = evaluate_troubleshooting_topic(
            "Why is this Python function too slow on large input?",
            "The function takes about 12 seconds for 100000 records and is slower than expected.",
        )
        self.assertTrue(result["eligible"])
        self.assertIn("measured_performance_or_resource_symptom", result["signals"])

    def test_rejects_performance_as_a_concept_without_a_symptom(self):
        result = evaluate_troubleshooting_topic(
            "How can I improve Python list performance?",
            "I am comparing list comprehensions, loops, and built-in functions for learning.",
        )
        self.assertFalse(result["eligible"])

    def test_does_not_use_answer_text_to_invent_question_symptom(self):
        # Accepted-answer/comment text is intentionally not an argument to this API.
        result = evaluate_troubleshooting_topic(
            "How do I flatten a nested list?",
            "I want to combine inner lists into one list.",
        )
        self.assertFalse(result["eligible"])

    def test_rejects_dbscan_predict_capability_question_as_non_incident(self):
        result = evaluate_troubleshooting_topic(
            "scikit-learn: Predicting new points with DBSCAN",
            "DBSCAN does not provide a predict method for assigning new samples. How can I assign new points to existing clusters?",
            source_type="StackOverflow",
        )
        self.assertFalse(result["eligible"])
        self.assertEqual(result["reason"], "api_capability_question_without_runtime_failure")

    def test_runtime_attribute_error_is_still_eligible_for_missing_api(self):
        result = evaluate_troubleshooting_topic(
            "AttributeError: 'DBSCAN' object has no attribute 'predict'",
            "Calling dbscan.predict(Y) raises AttributeError and stops the job.",
            source_type="StackOverflow",
        )
        self.assertTrue(result["eligible"])
        self.assertIn("explicit_error", result["signals"])

    def test_records_the_exact_source_excerpt_that_triggered_eligibility(self):
        question = "I get a ValueError when converting an empty string to an integer."
        result = evaluate_troubleshooting_topic(
            "ValueError when converting string to int",
            question,
            source_type="StackOverflow",
        )
        self.assertTrue(result["eligible"])
        self.assertEqual(result["source_type"], "StackOverflow")
        self.assertIn("ValueError", result["evidence_excerpt"])


if __name__ == "__main__":
    unittest.main()
