"""Deterministic eligibility gate for troubleshooting topics.

A troubleshooting article must be grounded in an observed failure, error,
unexpected behavior, incorrect result, or concrete performance/resource symptom.
Generic usage questions are not converted into incidents by the Writer.
"""
from __future__ import annotations

import re
from typing import Any


_ERROR_CLASS_RE = re.compile(
    r"\b[A-Z][A-Za-z0-9_]*(?:Error|Exception|Warning)\b"
)
_EXPLICIT_ERROR_RE = re.compile(
    r"\b(?:traceback|stack trace|exception raised|raises an exception|"
    r"throws an exception|error message|error when|error occurs|error while|"
    r"error during|error loading|error installing|error importing|error running|"
    r"error starting|error building|error compiling|error connecting|"
    r"raises an error|throws an error|got an error|"
    r"no module named|permission denied|connection refused|"
    r"list index out of range|maximum recursion depth exceeded|"
    r"not callable|not subscriptable|not iterable|has no attribute|"
    r"cannot import name|cannot import|failed to import|"
    r"failed to fetch|blocked by cors policy|cors error|hydration failed|"
    r"econnrefused|econnreset|enotfound|eaddrinuse|eacces|"
    r"connection reset by peer|connection timed out|"
    r"502 bad gateway|503 service unavailable|504 gateway timeout|"
    r"certificate verify failed|tls handshake failed|"
    r"segmentation fault|kernel panic|crashloopbackoff|oomkilled|"
    r"no space left on device|address already in use)\b",
    re.IGNORECASE,
)
_FAILURE_RE = re.compile(
    r"\b(?:does not work|doesn't work|not working|is not working|"
    r"failed to|fails to|failure to|unable to|cannot|can't|could not|"
    r"crashes?|crashed|crashing|hangs?|hung|deadlock|timed out|timeout|"
    r"stops responding|unexpected(?:ly)?|incorrect(?:ly)?|wrong result|"
    r"wrong output|incorrect output|unexpected result|unexpected output|"
    r"not as expected|does not behave|doesn't behave|"
    r"build failed|build is failing|deployment failed|deploy failed|"
    r"cannot connect|can't connect|connection reset|connection refused|"
    r"handshake failed|service unavailable|bad gateway)\b",
    re.IGNORECASE,
)
_RESULT_MISMATCH_RE = re.compile(
    r"\b(?:expected\s+.{1,100}\s+(?:but|,)\s+(?:got|received|returned)\b|"
    r"(?:got|received|returned)\s+.{1,100}\s+(?:instead of|rather than)\b|"
    r"returns?\s+(?:none|null|an? empty|empty|the wrong|unexpected)|"
    r"(?:becomes?|ends up)\s+empty|"
    r"only\s+(?:works?|runs?|happens?)\s+(?:once|the first time)|"
    r"exhausted\s+after\s+(?:one|the first|a single)\s+iteration|"
    r"shared state|state is shared|persists between calls|"
    r"changes?\s+(?:the )?original(?: object| list| dataframe)?\s+unexpectedly)\b",
    re.IGNORECASE,
)
_PERFORMANCE_RE = re.compile(
    r"\b(?:too slow|very slow|extremely slow|runs? slowly|"
    r"takes?\s+(?:too long|more than\s+\d+|about\s+\d+\s*(?:ms|milliseconds?|seconds?|minutes?))|"
    r"performance (?:issue|problem|regression|bottleneck)|"
    r"memory leak|out of memory|memory usage is high|uses? too much memory|"
    r"cpu usage is high|high cpu usage|consumes? too many resources|"
    r"hangs? on large input|high latency|slow query|query timeout|"
    r"request timeout|response timeout|cpu throttling|memory pressure)\b",
    re.IGNORECASE,
)
_BEHAVIOR_SYMPTOM_RE = re.compile(
    r"\b(?:why\s+(?:does|do|is|are|did|has|have)|"
    r"what causes|what makes)\b",
    re.IGNORECASE,
)
_ADVERSE_BEHAVIOR_RE = re.compile(
    r"\b(?:empty|none|null|exhaust(?:ed|s|ing)?|"
    r"disappear(?:s|ed)?|lost|missing|overwrit(?:e|es|ten)|"
    r"duplicate(?:s|d)?|shared|mutat(?:e|es|ed|ing)|"
    r"unchanged|stuck|infinite|recursive|wrong|incorrect|"
    r"unexpected|different result|only once|not updated|"
    r"not changed|remains the same|keeps running)\b",
    re.IGNORECASE,
)
_API_CAPABILITY_RE = re.compile(
    r"\b(?:does not (?:support|provide|implement)\s+.{1,60}\b(?:method|api|predict|feature)|"
    r"doesn't (?:support|provide|implement)\s+.{1,60}\b(?:method|api|predict|feature)|"
    r"has no\s+.{1,60}\bmethod|no\s+.{1,40}\bmethod|"
    r"predicting new points with|no predict method|"
    r"is not available in the api|not part of the api)\b",
    re.IGNORECASE,
)
_GENERIC_HOWTO_RE = re.compile(
    r"^\s*(?:how\s+(?:do|can|to|would)\b|"
    r"what\s+is\b|how\s+does\b|"
    r"best way to\b|way to\b|"
    r"어떻게\b|무엇인가요|무엇인가\b|방법(?:은|을|이)?\s)",
    re.IGNORECASE,
)


def _joined_text(title: str, question_body: str) -> tuple[str, str]:
    clean_title = re.sub(r"\s+", " ", str(title or "")).strip()
    clean_body = re.sub(r"\s+", " ", str(question_body or "")).strip()
    return clean_title, f"{clean_title}\n{clean_body}"


def evaluate_troubleshooting_topic(
    title: str,
    question_body: str = "",
    *,
    source_type: str = "",
) -> dict[str, Any]:
    """Return a conservative, auditable decision using the question/issue only.

    Accepted answers and comments are intentionally excluded from eligibility:
    they may explain a problem, but they must not invent the user's original
    symptom. Those texts can be considered only after the original question
    establishes a real troubleshooting scenario.
    """
    clean_title, combined = _joined_text(title, question_body)
    if not clean_title:
        return {
            "eligible": False,
            "reason": "missing_title",
            "signals": [],
            "evidence_excerpt": "",
        }

    signals: list[str] = []
    if _ERROR_CLASS_RE.search(combined) or _EXPLICIT_ERROR_RE.search(combined):
        signals.append("explicit_error")
    if _FAILURE_RE.search(combined):
        signals.append("explicit_failure")
    if _RESULT_MISMATCH_RE.search(combined):
        signals.append("unexpected_or_incorrect_behavior")
    if _PERFORMANCE_RE.search(combined):
        signals.append("measured_performance_or_resource_symptom")
    if (
        _BEHAVIOR_SYMPTOM_RE.search(clean_title)
        and _ADVERSE_BEHAVIOR_RE.search(combined)
    ):
        signals.append("unexpected_behavior_question")

    signals = list(dict.fromkeys(signals))
    # API capability questions are not incidents unless the source also reports
    # an observed runtime error, failed operation, wrong result, or resource symptom.
    has_runtime_failure = any(
        signal in signals
        for signal in ("explicit_error", "explicit_failure", "unexpected_or_incorrect_behavior", "measured_performance_or_resource_symptom")
    )
    if _API_CAPABILITY_RE.search(combined) and not has_runtime_failure:
        return {
            "eligible": False,
            "reason": "api_capability_question_without_runtime_failure",
            "signals": signals,
            "source_type": str(source_type or ""),
            "evidence_excerpt": "",
        }
    if signals:
        reason = "source_contains_observable_problem"
        eligible = True
    elif _GENERIC_HOWTO_RE.search(clean_title):
        reason = "generic_howto_without_observed_problem"
        eligible = False
    else:
        reason = "no_observable_problem_evidence"
        eligible = False

    evidence_excerpt = ""
    if eligible:
        # Keep only a compact source excerpt for audit output.
        evidence_excerpt = combined[:420]

    return {
        "eligible": eligible,
        "reason": reason,
        "signals": signals,
        "source_type": str(source_type or ""),
        "evidence_excerpt": evidence_excerpt,
    }
