"""Read-only audit of historical Korean and English article readability."""

from __future__ import annotations

import re
from pathlib import Path

from verify.article_quality import READABILITY, _readability_enabled, validate_editorial_readability


_FRONTMATTER_RE = re.compile(
    r"\A---[ \t]*\r?\n.*?\r?\n---[ \t]*\r?\n",
    re.DOTALL,
)
_HEADING_RE = re.compile(r"^##[ \t]+(.+?)\s*$")
_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_SOURCE_HEADINGS = {
    "출처", "출처 및 참고", "참고문헌", "참고 자료",
    "sources", "references",
}


def _extract_readability_sections(mdx: str) -> dict[str, str]:
    """Split an MDX article into H2 sections without treating code headings as real headings."""
    body = _FRONTMATTER_RE.sub("", mdx or "", count=1)
    sections: dict[str, str] = {}
    current_heading: str | None = None
    current_lines: list[str] = []
    skip_current = False
    fence_char = ""
    fence_length = 0

    def flush() -> None:
        if current_heading and not skip_current:
            sections[current_heading] = "\n".join(current_lines).strip()

    for line in body.splitlines():
        fence_match = _FENCE_RE.match(line)
        if fence_char:
            if current_heading and not skip_current:
                current_lines.append(line)
            if fence_match:
                token = fence_match.group(1)
                if token[0] == fence_char and len(token) >= fence_length:
                    fence_char = ""
                    fence_length = 0
            continue

        if fence_match:
            token = fence_match.group(1)
            fence_char = token[0]
            fence_length = len(token)
            if current_heading and not skip_current:
                current_lines.append(line)
            continue

        heading_match = _HEADING_RE.match(line)
        if heading_match:
            flush()
            current_heading = heading_match.group(1).strip()
            current_lines = []
            skip_current = current_heading.casefold().rstrip(":") in _SOURCE_HEADINGS
            continue

        if current_heading and not skip_current:
            current_lines.append(line)

    flush()
    return sections


def _language_for_path(path: Path, root: Path) -> str:
    relative_parts = {part.casefold() for part in path.relative_to(root).parts[:-1]}
    return "en" if "en" in relative_parts else "ko"


def audit_readability(project_root: str | Path) -> dict:
    """Inspect MDX under state/ and output_files/; never modifies or blocks publication."""
    root = Path(project_root).resolve()
    scan_roots = [root / "state", root / "output_files"]
    files: list[dict] = []
    files_scanned = 0
    by_language = {
        "ko": {"files_scanned": 0, "files_with_issues": 0, "issue_count": 0},
        "en": {"files_scanned": 0, "files_with_issues": 0, "issue_count": 0},
    }

    for scan_root in scan_roots:
        if not scan_root.is_dir():
            continue
        for path in sorted(scan_root.rglob("*.mdx")):
            if not path.is_file():
                continue
            try:
                mdx = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue

            language = _language_for_path(path, root)
            sections = _extract_readability_sections(mdx)
            if not sections:
                continue

            issues = validate_editorial_readability(sections, language=language)
            files_scanned += 1
            by_language[language]["files_scanned"] += 1
            by_language[language]["issue_count"] += len(issues)
            if issues:
                by_language[language]["files_with_issues"] += 1
                files.append({
                    "path": path.relative_to(root).as_posix(),
                    "language": language,
                    "issues": issues,
                })

    return {
        "schema_version": 1,
        "mode": "read_only_audit",
        "thresholds_enabled": _readability_enabled(),
        "readability_language_aware": READABILITY,
        "legacy_mode_when_disabled": {
            "paragraph_chars": 620,
            "minimum_sentences": 4,
        },
        "files_scanned": files_scanned,
        "files_with_issues": len(files),
        "issue_count": sum(row["issue_count"] for row in by_language.values()),
        "by_language": by_language,
        "violations": files,
        "scanned_roots": [
            str(path.relative_to(root).as_posix())
            for path in scan_roots
            if path.is_dir()
        ],
        "note": (
            "보고 전용입니다. 파일을 수정하거나 검수 상태·발행 상태를 변경하지 않습니다. "
            "state/에는 이력 JSON만 저장되는 구성이므로 MDX가 없으면 해당 경로는 0건입니다."
        ),
    }
