"""Small MDX text-safety helpers shared by rendering and publishing."""

import re
from urllib.parse import quote

from verify.code_blocks import mask_fenced_code_blocks

_FENCE_START_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_INLINE_CODE_RE = re.compile(r"(?<!`)(`+)(?!`)([^`\n]*?)\1(?!`)")
_MDX_TAG_RE = re.compile(r"</?([A-Za-z][A-Za-z0-9._:-]*)(?:\s+[^<>]*?)?\s*/?>|<>|</>")
_MARKDOWN_LINK_RE = re.compile(r"(?P<prefix>!?\[[^\]\n]*\]\()(?P<url><[^>\n]*>|[^)\s]+)(?P<suffix>\))")
_COMPARISON_RE = re.compile(r"(?<=\w)(\s*)<(?=\s|=|\d)")
_ADJACENT_COMPARISON_RE = re.compile(r"(?<=\w)<(?=[A-Za-z0-9])")

# Preserve ordinary HTML phrasing/layout tags that MDX can safely render.
# Script/style/iframe and arbitrary unknown lowercase tags are treated as
# literal text, not executable markup. Uppercase tags are project MDX components.
_SAFE_HTML_TAGS = {
    "a", "abbr", "b", "blockquote", "br", "caption", "cite", "code", "dd",
    "del", "details", "div", "dl", "dt", "em", "figcaption", "figure", "h1",
    "h2", "h3", "h4", "h5", "h6", "hr", "i", "kbd", "li", "mark", "ol",
    "p", "pre", "q", "s", "small", "span", "strong", "sub", "summary",
    "sup", "table", "tbody", "td", "th", "thead", "tr", "u", "ul",
}


def _encode_markdown_link_angles(value: str) -> str:
    """Percent-encode angle brackets in Markdown link destinations.

    Markdown link destinations are not ordinary prose: HTML entities inside a
    URL may change its meaning. Keep optional CommonMark angle delimiters while
    encoding angle brackets that are part of the URL itself.
    """
    def replace(match: re.Match) -> str:
        raw_url = match.group("url")
        if raw_url.startswith("<") and raw_url.endswith(">"):
            inner = raw_url[1:-1]
            safe_url = quote(inner, safe=":/?#[]@!$&'()*+,;=%")
            return match.group("prefix") + "<" + safe_url + ">" + match.group("suffix")
        safe_url = quote(raw_url, safe=":/?#[]@!$&'()*+,;=%")
        return match.group("prefix") + safe_url + match.group("suffix")

    return _MARKDOWN_LINK_RE.sub(replace, value)


def normalize_mdx_text(text: str) -> tuple[str, int]:
    """Normalize prose that could be parsed as JSX while preserving code.

    Comparison operators and unknown/lowercase HTML-like tags are escaped as
    text. Known safe HTML tags and uppercase project MDX components are kept.
    Code fences, inline code, and YAML frontmatter are preserved verbatim.
    Markdown link destinations are URL-encoded before tag detection.
    """
    lines = text.splitlines(keepends=True)
    output: list[str] = []
    replacements = 0
    in_frontmatter = bool(lines and lines[0].strip() == "---")
    in_fence = False
    fence_char = ""
    fence_size = 0

    for index, line in enumerate(lines):
        if in_frontmatter:
            output.append(line)
            if index > 0 and line.strip() == "---":
                in_frontmatter = False
            continue

        fence_match = _FENCE_START_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_size = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_size:
                in_fence = False
                fence_char = ""
                fence_size = 0
            output.append(line)
            continue
        if in_fence:
            output.append(line)
            continue

        protected: list[str] = []

        def hold(match: re.Match) -> str:
            protected.append(match.group(0))
            return f"\x00MDXSAFE{len(protected) - 1}\x00"

        value = _INLINE_CODE_RE.sub(hold, line)
        value = _encode_markdown_link_angles(value)

        def keep_or_escape_tag(match: re.Match) -> str:
            nonlocal replacements
            whole = match.group(0)
            tag_match = re.match(r"</?([A-Za-z][A-Za-z0-9._:-]*)", whole)
            if whole in {"<>", "</>"}:
                return hold(match)
            tag_name = tag_match.group(1) if tag_match else ""
            if tag_name[:1].isupper() or tag_name.casefold() in _SAFE_HTML_TAGS:
                return hold(match)
            replacements += 1
            return whole.replace("<", "&lt;").replace(">", "&gt;")

        value = _MDX_TAG_RE.sub(keep_or_escape_tag, value)

        def escape_comparison(match: re.Match) -> str:
            nonlocal replacements
            replacements += 1
            return match.group(1) + "&lt;"

        value = _COMPARISON_RE.sub(escape_comparison, value)

        def escape_adjacent_comparison(match: re.Match) -> str:
            nonlocal replacements
            replacements += 1
            return "&lt;"

        value = _ADJACENT_COMPARISON_RE.sub(escape_adjacent_comparison, value)

        for token_index, original in enumerate(protected):
            value = value.replace(f"\x00MDXSAFE{token_index}\x00", original)
        output.append(value)

    return "".join(output), replacements


_VOID_HTML_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}


def validate_mdx_markup(
    text: str,
    *,
    allowed_components: set[str] | frozenset[str] | tuple[str, ...] = (),
) -> list[str]:
    """Validate generated MDX component compatibility and balanced tags."""
    source = text or ""
    lines = source.splitlines(keepends=True)
    if lines and lines[0].strip() == "---":
        closing = next(
            (index for index in range(1, len(lines)) if lines[index].strip() == "---"),
            None,
        )
        if closing is not None:
            source = "".join(lines[closing + 1:])

    # Legacy Writer output used a bare block comment for the private manifest.
    # It is metadata, not visible prose, and must not trigger MDX brace checks.
    source = re.sub(r"(?<!\{)/\*\s*TROUBLESHOOTING_CHECKS\b[\s\S]*?\*/", " ", source)

    # Escape literal tag-like prose first, then inspect actual markup only.
    source, _ = normalize_mdx_text(source)
    source = mask_fenced_code_blocks(source)
    source = re.sub(r"\{/\*[\s\S]*?\*/\}", " ", source)
    source = re.sub(r"<!--[\s\S]*?-->", " ", source)
    source = _INLINE_CODE_RE.sub(" ", source)

    allowed = set(allowed_components or ())
    issues: list[str] = []
    # MDX treats unescaped braces in prose as JavaScript expressions. Generated
    # notes are static documents, so literal braces must be in code or escaped.
    text_without_tags = _MDX_TAG_RE.sub(" ", source)
    text_without_tags = re.sub(r"\\[{}]", " ", text_without_tags)
    if re.search(r"[{}]", text_without_tags):
        issues.append("MDX 본문에 코드/이스케이프 처리되지 않은 중괄호가 있습니다. 인라인 코드 또는 코드 블록으로 감쌀 것.")
    stack: list[str] = []

    for match in _MDX_TAG_RE.finditer(source):
        whole = match.group(0)
        if whole == "<>":
            stack.append("__fragment__")
            continue
        if whole == "</>":
            if stack and stack[-1] == "__fragment__":
                stack.pop()
            else:
                issues.append("MDX fragment 닫는 태그 </>가 대응하는 여는 태그 <>와 일치하지 않습니다.")
            continue

        tag_match = re.match(r"</?([A-Za-z][A-Za-z0-9._:-]*)", whole)
        if not tag_match:
            continue
        name = tag_match.group(1)
        closing_tag = whole.startswith("</")
        self_closing = whole.rstrip().endswith("/>")
        is_custom = name[:1].isupper() or "." in name

        if is_custom and name not in allowed and not closing_tag:
            issues.append(
                f"MDX 컴포넌트 <{name}>는 허용 목록에 없습니다. "
                "모든 발행 대상에서 지원되는 컴포넌트만 사용하거나 일반 Markdown으로 바꿀 것."
            )

        if closing_tag:
            if stack and stack[-1] == name:
                stack.pop()
            elif stack:
                issues.append(
                    f"MDX 태그 </{name}>가 현재 열린 태그 <{stack[-1]}>와 일치하지 않습니다."
                )
            else:
                issues.append(f"MDX 태그 </{name}>에 대응하는 여는 태그가 없습니다.")
        elif not self_closing and name.casefold() not in _VOID_HTML_TAGS:
            stack.append(name)

    for name in reversed(stack):
        label = "</>" if name == "__fragment__" else f"</{name}>"
        issues.append(f"MDX 태그가 닫히지 않았습니다. 필요한 닫는 태그: {label}")

    return list(dict.fromkeys(issues))[:12]
