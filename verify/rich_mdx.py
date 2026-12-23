"""Editorial MDX component quality checks for generated articles."""
from __future__ import annotations

import re

from verify.code_blocks import mask_fenced_code_blocks

_TAG_RE = re.compile(r"</?([A-Z][A-Za-z0-9]*)\b([^<>]*?)(/?)>", re.DOTALL)
_ATTR_RE = re.compile(r"""([A-Za-z][A-Za-z0-9_-]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|\{([^}]*)\})""")
_INLINE_CODE_RE = re.compile(chr(96) + r"[^" + chr(96) + r"]*" + chr(96))

_BOLD_SPAN_RE = re.compile(
    r"(?<!\*)\*\*([^*\n]{3,80})\*\*(?!\*)"
    r"|(?<![A-Za-z0-9_])__([^_\n]{3,80})__(?![A-Za-z0-9_])"
)


def extract_markdown_bold_spans(text: str) -> list[str]:
    """Return short Markdown bold spans outside fenced and inline code."""
    source = mask_fenced_code_blocks(text or "")
    source = re.sub(r"<!--[\s\S]*?-->", " ", source)
    source = _INLINE_CODE_RE.sub(" ", source)
    return [
        next(value for value in match.groups() if value is not None).strip()
        for match in _BOLD_SPAN_RE.finditer(source)
    ]


def count_markdown_bold_spans(text: str) -> int:
    """Count valid short Markdown bold spans outside code."""
    return len(extract_markdown_bold_spans(text))

def _attributes(raw: str) -> dict[str, str]:
    result = {}
    for match in _ATTR_RE.finditer(raw or ""):
        result[match.group(1)] = next(
            (value for value in match.groups()[1:] if value is not None), ""
        )
    return result


def validate_rich_mdx_attributes(text: str) -> list[str]:
    """Validate attributes on components that exist without imposing article-wide style minimums."""
    source = mask_fenced_code_blocks(text or "")
    source = re.sub(r"<!--[\s\S]*?-->", " ", source)
    source = _INLINE_CODE_RE.sub(" ", source)

    issues: list[str] = []
    for match in _TAG_RE.finditer(source):
        whole = match.group(0)
        if whole.startswith("</"):
            continue
        name, attrs_raw, _slash = match.groups()
        attrs = _attributes(attrs_raw)

        if name == "Spoiler":
            if not attrs.get("title", "").strip():
                issues.append('<Spoiler>에는 힌트 내용을 설명하는 title 속성이 필요합니다.')
        elif name == "Callout":
            if not attrs.get("title", "").strip():
                issues.append('<Callout>에는 독자가 내용을 즉시 파악할 수 있는 title 속성을 지정할 것.')
            if attrs.get("type") and attrs["type"] not in {"info", "tip", "warning", "success", "important"}:
                issues.append("<Callout>의 type은 info, tip, warning, success, important 중 하나여야 합니다.")
        elif name == "Step":
            if not attrs.get("title", "").strip():
                issues.append('<Step>에는 단계의 행동을 요약하는 title 속성을 지정할 것.')
        elif name == "ComparePanel":
            if not attrs.get("title", "").strip():
                issues.append('<ComparePanel>에는 title 속성을 지정할 것. label/description 속성은 지원하지 않습니다.')
            if attrs.get("tone") and attrs["tone"] not in {"good", "bad", "info", "neutral"}:
                issues.append("<ComparePanel>의 tone은 good, bad, info, neutral 중 하나여야 합니다.")
        elif name == "Stat":
            if not attrs.get("value", "").strip() or not attrs.get("label", "").strip():
                issues.append('<Stat>에는 value와 label 속성이 모두 필요합니다.')

    return list(dict.fromkeys(issues))[:10]


def validate_rich_mdx_components(text: str) -> list[str]:
    """Require scannable editorial structure and reject common fake/malformed blocks."""
    source = mask_fenced_code_blocks(text or "")
    source = re.sub(r"<!--[\s\S]*?-->", " ", source)
    source = _INLINE_CODE_RE.sub(" ", source)

    issues: list[str] = []
    fake_callout = re.compile(
        r"(?im)^\s*>\s*(?:Callout\s*:|Callout\b|\[!(?:NOTE|TIP|IMPORTANT|WARNING|CAUTION)\])"
    )
    if fake_callout.search(source):
        issues.append(
            "Callout을 Markdown 인용문으로 흉내 내지 말고 실제 "
            '<Callout type="..." title="..."> 컴포넌트를 사용할 것.'
        )

    openings: list[tuple[str, dict[str, str]]] = []
    for match in _TAG_RE.finditer(source):
        whole = match.group(0)
        if whole.startswith("</"):
            continue
        name, attrs_raw, _slash = match.groups()
        openings.append((name, _attributes(attrs_raw)))

    counts: dict[str, int] = {}
    for name, _ in openings:
        counts[name] = counts.get(name, 0) + 1

    # Components are optional. Validate structure only when a component is present.

    for name, attrs in openings:
        if name == "Spoiler":
            if not attrs.get("title", "").strip():
                issues.append('<Spoiler>에는 힌트 내용을 설명하는 title 속성이 필요합니다.')
        elif name == "Callout":
            if attrs.get("type") and attrs["type"] not in {"info", "tip", "warning", "success", "important"}:
                issues.append("<Callout>의 type은 info, tip, warning, success, important 중 하나여야 합니다.")
        elif name == "Step":
            if not attrs.get("title", "").strip():
                issues.append('<Step>에는 단계의 행동을 요약하는 title 속성을 지정할 것.')
        elif name == "ComparePanel":
            if not attrs.get("title", "").strip():
                issues.append('<ComparePanel>에는 title 속성을 지정할 것. label/description 속성은 지원하지 않습니다.')
            if attrs.get("tone") and attrs["tone"] not in {"good", "bad", "info", "neutral"}:
                issues.append("<ComparePanel>의 tone은 good, bad, info, neutral 중 하나여야 합니다.")
        elif name == "Stat":
            if not attrs.get("value", "").strip() or not attrs.get("label", "").strip():
                issues.append('<Stat>에는 value와 label 속성이 모두 필요합니다.')

    if counts.get("Steps", 0) and not counts.get("Step", 0):
        issues.append('<Steps> 내부에 하나 이상의 <Step title="...">가 필요합니다.')
    if counts.get("Step", 0) and not counts.get("Steps", 0):
        issues.append("<Step>은 <Steps> 안에 배치할 것.")
    if counts.get("Compare", 0) and not counts.get("ComparePanel", 0):
        issues.append('<Compare> 내부에 하나 이상의 <ComparePanel title="...">가 필요합니다.')
    if counts.get("ComparePanel", 0) and not counts.get("Compare", 0):
        issues.append("<ComparePanel>은 <Compare> 안에 배치할 것.")
    if counts.get("StatGrid", 0) and not counts.get("Stat", 0):
        issues.append('<StatGrid> 내부에 하나 이상의 <Stat value="..." label="..." />가 필요합니다.')
    if counts.get("Stat", 0) and not counts.get("StatGrid", 0):
        issues.append("<Stat>은 <StatGrid> 안에 배치할 것.")

    return list(dict.fromkeys(issues))[:10]
