"""Evidence-linked consistency checks for generated troubleshooting notes.

The hidden manifest ties the source question/answer to the symptom, diagnosis,
and repair sections. It is a deterministic consistency gate, not a substitute
for the LLM reviewer or for executing environment-specific shell commands.
"""

from __future__ import annotations

import html
import json
import re
import unicodedata
from typing import Any

from verify.code_blocks import iter_fenced_code_blocks


MANIFEST_MARKER = "TROUBLESHOOTING_CHECKS"
MAX_MANIFEST_CHARS = 16_000
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,79}$")


def _normalize_evidence(value: str) -> str:
    """Normalize case, whitespace, Markdown, HTML entities, and punctuation."""
    text = unicodedata.normalize("NFKC", html.unescape(value or "")).casefold()
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\x60+", " ", text)
    return " ".join(re.findall(r"[0-9a-z가-힣]+", text))


_EVIDENCE_LABELS = (
    "채택 답변/해결 코멘트:",
    "원문 질문/이슈 본문:",
    "공식 문서 발췌:",
)
_ERROR_SIGNATURE_RE = re.compile(
    r"\b([A-Za-z_][A-Za-z0-9_]*(?:Error|Exception|Warning))\b"
)


def _source_passages(review_context: str) -> list[str]:
    """Extract fetched primary passages without source labels or URLs."""
    text = review_context or ""
    positions = []
    for label in _EVIDENCE_LABELS:
        position = text.find(label)
        if position >= 0:
            positions.append((position, label))
    positions.sort()
    passages: list[str] = []
    for index, (position, label) in enumerate(positions):
        start = position + len(label)
        end = positions[index + 1][0] if index + 1 < len(positions) else len(text)
        value = text[start:end]
        value = re.sub(r"https?://\S+", " ", value)
        value = re.sub(r"\s+", " ", value).strip()
        if value:
            passages.append(value)
    if passages:
        return passages
    fallback = re.sub(r"https?://\S+", " ", text)
    fallback = re.sub(r"(?m)^\s*(?:1차 출처|출처|원문 URL).*?$", " ", fallback)
    fallback = re.sub(r"\s+", " ", fallback).strip()
    return [fallback] if fallback else []


def _choose_source_quote(review_context: str) -> str:
    """Pick a verbatim sentence from already fetched source text."""
    for passage in _source_passages(review_context):
        candidates = re.split(r"(?<=[.!?。])\s+", passage)
        candidates = [
            item.strip(" \t\r\n-•")
            for item in candidates
            if len(_normalize_evidence(item)) >= 24
        ]
        if candidates:
            return max(candidates, key=len)[:500].strip()
    return ""


def _extract_error_signature(review_context: str) -> str:
    match = _ERROR_SIGNATURE_RE.search(review_context or "")
    return match.group(1) if match else ""


def prepare_troubleshooting_manifest(raw: str, review_context: str) -> str:
    """Create the small hidden evidence manifest from fetched context, not from the LLM."""
    text = raw or ""
    for pattern in (
        re.compile(r"\{/\*\s*" + re.escape(MANIFEST_MARKER) + r"\b[\s\S]*?\*/\}", re.IGNORECASE),
        re.compile(r"<!--\s*" + re.escape(MANIFEST_MARKER) + r"\b[\s\S]*?-->", re.IGNORECASE),
        _LEGACY_MANIFEST_RE,
    ):
        text = pattern.sub("", text)
    quote = _choose_source_quote(review_context)
    if not quote:
        return text.lstrip()
    manifest = {"source_quote": quote}
    error_signature = _extract_error_signature(review_context)
    if error_signature:
        manifest["error_signature"] = error_signature
    comment = (
        "{/* " + MANIFEST_MARKER + " "
        + json.dumps(manifest, ensure_ascii=False)
        + " */}\n"
    )
    return comment + text.lstrip()


_LEGACY_MANIFEST_RE = re.compile(
    r"(?<!\{)/\*\s*" + re.escape(MANIFEST_MARKER) + r"\b([\s\S]*?)\*/(?!\})",
    re.IGNORECASE,
)


def normalize_troubleshooting_manifest(raw: str) -> str:
    """Convert the legacy bare block comment into a valid hidden MDX JSX comment."""
    text = raw or ""
    return _LEGACY_MANIFEST_RE.sub(
        lambda match: "{/* " + MANIFEST_MARKER + match.group(1) + "*/}",
        text,
    )


def _extract_manifest_payload(raw: str) -> str | None:
    """Read JSX/HTML manifests and tolerate the legacy bare block-comment form."""
    text = raw or ""
    marker_patterns = (
        r"\{/\*\s*" + re.escape(MANIFEST_MARKER) + r"\b([\s\S]*?)\*/\}",
        r"<!--\s*" + re.escape(MANIFEST_MARKER) + r"\b([\s\S]*?)-->",
        r"(?<!\{)/\*\s*" + re.escape(MANIFEST_MARKER) + r"\b([\s\S]*?)\*/(?!\})",
    )
    markers = [
        match
        for pattern in marker_patterns
        for match in re.finditer(pattern, text, re.IGNORECASE)
    ]
    marker_tokens = re.findall(re.escape(MANIFEST_MARKER), text, re.IGNORECASE)
    if len(markers) != 1 or len(marker_tokens) != 1:
        return None

    marker = markers[0]
    first_heading = re.search(r"(?m)^\s{0,3}##\s+", text)
    if first_heading and marker.start() > first_heading.start():
        return None

    body = marker.group(1)
    start = body.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(body)):
        char = body[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return body[start:index + 1]
    return None

_NON_EXECUTABLE_LANGUAGES = {"text", "txt", "plain", "plaintext", "console", "output", "traceback", "log"}


def _resolve_code_block(blocks, requested: Any):
    """Prefer the requested executable block, otherwise infer around output blocks."""
    if isinstance(requested, int) and not isinstance(requested, bool) and 0 <= requested < len(blocks):
        selected = blocks[requested]
        if selected.complete and selected.language not in _NON_EXECUTABLE_LANGUAGES and selected.body.strip():
            return selected, requested
    for index, block in enumerate(blocks):
        if block.complete and block.language not in _NON_EXECUTABLE_LANGUAGES and block.body.strip():
            return block, index
    return None, None


def _valid_terms(value: Any, field: str, issues: list[str], *, minimum: int = 1, maximum: int = 3) -> list[str]:
    if (
        not isinstance(value, list)
        or not minimum <= len(value) <= maximum
        or any(not isinstance(item, str) or not _IDENTIFIER_RE.fullmatch(item.strip()) for item in value)
    ):
        issues.append(f"TROUBLESHOOTING_CHECKS: {field}는 영문 식별자/기술 용어 {minimum}~{maximum}개 배열이어야 합니다.")
        return []
    normalized = [item.strip() for item in value]
    if len({item.casefold() for item in normalized}) != len(normalized):
        issues.append(f"TROUBLESHOOTING_CHECKS: {field}에 중복 항목이 있습니다.")
        return []
    return normalized


def _contains_term(text: str, term: str) -> bool:
    source = (text or "").casefold()
    needle = term.casefold()
    if not needle:
        return False
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", term):
        return re.search(r"(?<![A-Za-z0-9_])" + re.escape(needle) + r"(?![A-Za-z0-9_])", source) is not None
    return needle in source


def validate_troubleshooting_consistency(
    raw: str,
    sections: dict[str, str],
    *,
    review_context: str = "",
) -> list[str]:
    """Validate source evidence and the traceability of symptom/cause/fix.

    The manifest's references use zero-based indexes across all fenced blocks
    in each named section, regardless of their language.
    """
    payload = _extract_manifest_payload(raw)
    if not payload:
        return [
            "트러블슈팅 근거 명세가 없습니다. 첫 섹션 제목 앞에 TROUBLESHOOTING_CHECKS JSON 주석을 추가할 것."
        ]
    if len(payload) > MAX_MANIFEST_CHARS:
        return ["TROUBLESHOOTING_CHECKS 명세가 너무 큽니다. 필수 근거와 앵커만 남길 것."]
    try:
        manifest = json.loads(payload)
    except json.JSONDecodeError as exc:
        return [f"TROUBLESHOOTING_CHECKS JSON 오류({exc.lineno}행): 올바른 JSON으로 수정할 것."]
    if not isinstance(manifest, dict):
        return ["TROUBLESHOOTING_CHECKS는 JSON 객체여야 합니다."]

    issues: list[str] = []
    source_quote = manifest.get("source_quote")
    if not isinstance(source_quote, str) or len(source_quote.strip()) < 24:
        issues.append("TROUBLESHOOTING_CHECKS: source_quote에는 원문에서 복사한 24자 이상의 연속 구절이 필요합니다.")
    elif not review_context or _normalize_evidence(source_quote) not in _normalize_evidence(review_context):
        issues.append("TROUBLESHOOTING_CHECKS: source_quote가 실제 질문/답변/공식 문서 근거에서 확인되지 않습니다.")

    error_signature = manifest.get("error_signature")
    symptom = sections.get("현상", "") or ""
    cause = sections.get("원인", "") or ""
    solution = sections.get("해결 방법", "") or ""
    if not isinstance(error_signature, str) or len(error_signature.strip()) < 3:
        issues.append("TROUBLESHOOTING_CHECKS: error_signature에 구체적인 예외명 또는 오류 메시지를 지정할 것.")
    else:
        if not _contains_term(source_quote if isinstance(source_quote, str) else "", error_signature):
            issues.append("TROUBLESHOOTING_CHECKS: error_signature가 source_quote에 없습니다.")
        if not _contains_term(symptom, error_signature):
            issues.append("현상 섹션에 원문 오류 서명(error_signature)이 없습니다.")

    reproduction_index = manifest.get("reproduction_block_index")
    fix_index = manifest.get("fix_block_index")
    for field, value in (("reproduction_block_index", reproduction_index), ("fix_block_index", fix_index)):
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            issues.append(f"TROUBLESHOOTING_CHECKS: {field}는 0 이상의 정수여야 합니다.")

    symptom_blocks = list(iter_fenced_code_blocks(symptom))
    solution_blocks = list(iter_fenced_code_blocks(solution))
    reproduction_block = None
    fix_block = None
    reproduction_block, _resolved_reproduction_index = _resolve_code_block(symptom_blocks, reproduction_index)
    fix_block, _resolved_fix_index = _resolve_code_block(solution_blocks, fix_index)
    if reproduction_block is None:
        issues.append("현상 섹션에 실행 가능한 재현 코드 블록이 없습니다.")
    if fix_block is None:
        issues.append("해결 방법 섹션에 실행 가능한 수정 코드 블록이 없습니다.")

    shared_terms = _valid_terms(manifest.get("shared_terms"), "shared_terms", issues)
    if shared_terms and isinstance(source_quote, str):
        for term in shared_terms:
            if reproduction_block and not _contains_term(reproduction_block.body, term):
                issues.append(f"현상 재현 블록에 원문 핵심 식별자 '{term}'가 없습니다.")

    cause_terms = _valid_terms(manifest.get("cause_terms"), "cause_terms", issues)
    for term in cause_terms:
        # Metadata keywords are hints. Enforce them only when the exact wording
        # occurs in source evidence; otherwise the reviewer handles synonyms.
        if _contains_term(review_context, term) and not _contains_term(cause, term):
            issues.append(f"원인 설명에 원문 근거 키워드 '{term}'가 없습니다.")

    fix_terms = _valid_terms(manifest.get("fix_terms"), "fix_terms", issues)
    for term in fix_terms:
        if len(term) >= 3 and _contains_term(review_context, term) and not _contains_term(solution, term):
            issues.append(f"해결 방법에 원문 근거 키워드 '{term}'가 없습니다.")

    environment = manifest.get("environment", {})
    if not isinstance(environment, dict):
        issues.append("TROUBLESHOOTING_CHECKS: environment는 객체여야 합니다.")
    else:
        for package, version in environment.items():
            if not isinstance(package, str) or not isinstance(version, str) or not package.strip() or not version.strip():
                issues.append("TROUBLESHOOTING_CHECKS: environment의 패키지명과 버전은 문자열이어야 합니다.")
                continue
            claim = f"{package} {version}"
            if not _contains_term(review_context, claim):
                issues.append(f"TROUBLESHOOTING_CHECKS: 버전 주장 '{claim}'이 제공된 원문/공식 문서 근거에 없습니다.")
            if not _contains_term(symptom + "\n" + cause + "\n" + solution, claim):
                issues.append(f"본문에서 원문 환경 버전 '{claim}'을 확인할 수 없습니다.")

    return list(dict.fromkeys(issues))
