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

# Troubleshooting articles span languages, shells, debuggers, databases, and
# configuration formats. Output/REPL/diagram fences are intentionally absent.
TROUBLESHOOTING_CODE_LANGUAGES = frozenset({
    # Programming languages
    "python", "py", "python3", "javascript", "js", "typescript", "ts",
    "jsx", "tsx", "java", "kotlin", "scala", "groovy", "go", "golang",
    "rust", "rs", "c", "cpp", "c++", "csharp", "cs", "php", "ruby", "rb",
    "perl", "lua", "r", "swift", "dart", "elixir", "erlang", "clojure",
    "haskell", "ocaml", "fsharp", "sql",
    # Shells, debuggers, and command interfaces
    "bash", "sh", "shell", "zsh", "fish", "powershell", "pwsh", "ps1",
    "cmd", "bat", "batch", "gdb", "gdb-cli",
    # Assembly and build/tooling languages
    "asm", "assembly", "nasm", "gas", "makefile", "dockerfile",
    # Configuration, query, and request formats
    "yaml", "yml", "toml", "ini", "properties", "conf", "config", "env",
    "dotenv", "json", "xml", "hcl", "terraform", "nginx", "http",
    "graphql", "mysql", "postgres", "postgresql", "sqlite", "plsql", "tsql",
    "diff", "patch",
})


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
_SOURCE_ERROR_PATTERNS = (
    _ERROR_SIGNATURE_RE,
    re.compile(r"connect\(\)\s+failed\s+\(\d+:\s*[^)]+\)", re.IGNORECASE),
    re.compile(r"\b(?:HTTP\s*)?(?:400|401|403|404|408|409|422|429|500|502|503|504)\s+(?:Bad Request|Unauthorized|Forbidden|Not Found|Request Timeout|Conflict|Unprocessable Entity|Too Many Requests|Internal Server Error|Bad Gateway|Service Unavailable|Gateway Timeout)\b", re.IGNORECASE),
    re.compile(r"\b(?:ECONNREFUSED|ECONNRESET|ETIMEDOUT|ENOTFOUND|EADDRINUSE|EACCES)\b", re.IGNORECASE),
    re.compile(r"\b(?:invalid continuation byte|permission denied|connection refused|no space left on device|address already in use)\b", re.IGNORECASE),
    re.compile(r"Cannot apply unknown utility class\s+[^\n.]{1,100}", re.IGNORECASE),
)


def _extract_source_error_signatures(review_context: str) -> list[str]:
    """Return exact error text from the original question/issue, not from our draft."""
    passages = _source_passages(review_context)
    if not passages:
        return []
    # The first passage is the original question/issue body. Do not collect
    # unrelated exceptions mentioned only in answers or documentation.
    source = passages[0]
    found: list[str] = []
    for pattern in _SOURCE_ERROR_PATTERNS:
        for match in pattern.finditer(source):
            value = " ".join(match.group(0).split()).strip("`\"'")
            if value and all(value.casefold() != item.casefold() for item in found):
                found.append(value)
            if len(found) >= 3:
                return found
    return found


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


def _extract_error_signature(review_context: str, article: str = "") -> str:
    """Use an exception name only when both the source and symptom section contain it."""
    source_errors = {
        match.group(1)
        for match in _ERROR_SIGNATURE_RE.finditer(review_context or "")
    }
    symptom_match = re.search(
        r"(?ms)^##\s*현상\s*\n(.*?)(?=^##\s|\Z)",
        article or "",
    )
    if not symptom_match:
        return ""
    symptom_errors = [
        match.group(1)
        for match in _ERROR_SIGNATURE_RE.finditer(symptom_match.group(1))
    ]
    return next((name for name in symptom_errors if name in source_errors), "")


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
    required_errors = _extract_source_error_signatures(review_context)
    if required_errors:
        manifest["required_error_signatures"] = required_errors
    error_signature = _extract_error_signature(review_context, text)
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

def _resolve_code_block(blocks, requested: Any = None):
    """Choose a complete domain-appropriate code/command/config block.

    Output, REPL, and diagram fences are excluded by the explicit allowlist.
    The requested index remains a hint into all fences in the section; if it
    points to a log or output block, fall back to the first supported block.
    """
    supported_blocks = [
        (index, block)
        for index, block in enumerate(blocks)
        if (
            block.complete
            and block.language in TROUBLESHOOTING_CODE_LANGUAGES
            and block.body.strip()
        )
    ]
    if isinstance(requested, int) and not isinstance(requested, bool):
        for index, block in supported_blocks:
            if index == requested:
                return block, index
    return supported_blocks[0] if supported_blocks else (None, None)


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
    normalized_quote = _normalize_evidence(source_quote) if isinstance(source_quote, str) else ""
    normalized_context = _normalize_evidence(review_context)
    if len(normalized_quote) < 24:
        issues.append("원문 질문/답변에서 인용할 근거 문장을 확보하지 못했습니다.")
    elif not normalized_context or normalized_quote not in normalized_context:
        issues.append("내부 인용문이 실제로 수집한 질문/답변/공식 문서에 없습니다.")

    symptom = sections.get("현상", "") or ""
    solution = sections.get("해결 방법", "") or ""
    error_signature = manifest.get("error_signature")
    required_errors = manifest.get("required_error_signatures", [])
    if not isinstance(required_errors, list):
        issues.append("required_error_signatures는 문자열 배열이어야 합니다.")
        required_errors = []
    normalized_symptom = _normalize_evidence(symptom)
    for signature in required_errors:
        if not isinstance(signature, str) or not signature.strip():
            issues.append("필수 오류 문구는 비어 있지 않은 문자열이어야 합니다.")
            continue
        normalized_error = _normalize_evidence(signature)
        if normalized_error and normalized_error not in normalized_context:
            issues.append("필수 오류 문구가 수집된 원문 근거에서 확인되지 않습니다.")
        elif normalized_error and normalized_error not in normalized_symptom:
            issues.append(
                f"현상 섹션에 실제 오류 문구가 빠졌습니다: '{signature}'. "
                "원문에 나온 오류명·상태 코드·로그 문구를 그대로 표시할 것."
            )
    if isinstance(error_signature, str) and error_signature.strip():
        normalized_error = _normalize_evidence(error_signature)
        if normalized_error and normalized_error not in normalized_context:
            issues.append("오류 서명이 수집된 원문 근거에서 확인되지 않습니다.")
        elif normalized_error and normalized_error not in normalized_symptom:
            issues.append("현상 섹션에 원문에서 확인된 오류명이나 오류 서명이 나타나지 않습니다.")

    # Legacy indexes are hints only. Select the first supported code, command, or config block.
    reproduction_index = manifest.get("reproduction_block_index")
    fix_index = manifest.get("fix_block_index")
    symptom_blocks = list(iter_fenced_code_blocks(symptom))
    solution_blocks = list(iter_fenced_code_blocks(solution))
    reproduction_block, _ = _resolve_code_block(symptom_blocks, reproduction_index)
    fix_block, _ = _resolve_code_block(solution_blocks, fix_index)
    if reproduction_block is None:
        issues.append(
            "현상 섹션에 문제 입력을 재현하는 실행 코드·명령·설정 블록이 없습니다. "
            "로그와 오류 출력은 text, 대화형 예시는 pycon으로 분리할 것."
        )
    if fix_block is None:
        issues.append(
            "해결 방법 섹션에 해당 기술에 맞는 수정 코드·명령·설정 블록이 없습니다."
        )

    # Backward compatibility: validate explicitly claimed environment versions.
    environment = manifest.get("environment", {})
    if not isinstance(environment, dict):
        issues.append("내부 근거 명세의 environment 형식이 올바르지 않습니다.")
    else:
        for package, version in environment.items():
            if not isinstance(package, str) or not isinstance(version, str) or not package.strip() or not version.strip():
                issues.append("환경의 패키지명과 버전은 문자열이어야 합니다.")
                continue
            claim = f"{package} {version}"
            normalized_claim = _normalize_evidence(claim)
            if normalized_claim not in normalized_context:
                issues.append(f"버전 주장 '{claim}'이 제공된 원문/공식 문서 근거에 없습니다.")
            if normalized_claim not in _normalize_evidence(
                symptom + "\n" + (sections.get("원인", "") or "") + "\n" + solution
            ):
                issues.append(f"본문에서 원문 환경 버전 '{claim}'을 확인할 수 없습니다.")

    return list(dict.fromkeys(issues))
