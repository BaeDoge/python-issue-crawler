"""
Generate an English MDX for every Korean note that targets an English-enabled repository.

Fixed-outline topics use their configured heading map. Flexible-outline topics (paper reviews)
translate the headings actually written by the author, preserving their order and count.
"""

import hashlib
import re
import time
from difflib import SequenceMatcher

from crewai import Task, Crew, Process

from crew_builder import build_translator_agent
from config import llm_translator_fallbacks, TRANSLATOR_CIRCUIT_WAIT_MAX_SECONDS, CREW_VERBOSE, DETAILED_LOGS
from topics.note_format import parse_note_text
from verify.code_blocks import iter_fenced_code_blocks, mask_fenced_code_blocks, replace_fenced_code_blocks
from verify.rich_mdx import (
    extract_markdown_bold_spans,
    count_markdown_bold_spans,
    validate_rich_mdx_attributes,
)
from verify.article_quality import (
    READABILITY,
    validate_editorial_readability,
    validate_algorithm_hints,
)

MAX_ATTEMPTS = 4


def _english_readability_limits() -> tuple[int, int]:
    """Use the same English limits as the article validator."""
    rules = READABILITY["en"]
    return int(rules["max_paragraph_words"]), int(rules["max_sentence_words"])


_HANGUL = re.compile(r"[가-힣]")
_COMMENT_STARTS = ("#", "//", "--", "/*", "*")
_SECTION_MARKER = re.compile(r"^\[SECTION\s+(\d+)\]\s*(?:[-:—]\s*)?(.+?)\s*$", re.IGNORECASE)
_INLINE_COMMENT = re.compile(r"\s+(?:#|//|--)\s.*$")

_VERSION_ANCHOR_RE = re.compile(
    r"\b(?:python|pandas|numpy|django|flask|fastapi|pytorch|torch|node(?:\.js)?|"
    r"postgresql|mysql|cuda|ubuntu|windows|typescript|react|next\.js)\s+v?\d+(?:\.\d+){0,3}(?![\d.])",
    re.IGNORECASE,
)
_EXCEPTION_ANCHOR_RE = re.compile(r"\b[A-Z][A-Za-z0-9]*(?:Error|Exception|Warning)(?![A-Za-z0-9_])")
_CLI_FLAG_ANCHOR_RE = re.compile(r"(?<!\w)--[A-Za-z][A-Za-z0-9-]*")
_INLINE_IDENTIFIER_RE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z_][A-Za-z0-9_.]*(?![A-Za-z0-9_])")


def extract_technical_anchors(text: str) -> set[str]:
    """Return inline-code commands/identifiers, version claims, errors, and CLI flags."""
    value = text or ""
    fence_char = chr(96)
    inline_pattern = re.escape(fence_char) + r"([^" + fence_char + r"\n]{1,140})" + re.escape(fence_char)
    anchors = set()
    for match in re.finditer(inline_pattern, value):
        literal = match.group(1).strip()
        if not literal:
            continue
        if _HANGUL.search(literal):
            # Inline pseudo-code may contain explanatory Korean labels. Translate
            # those labels, but keep embedded ASCII identifiers unchanged.
            anchors.update(token.group(0) for token in _INLINE_IDENTIFIER_RE.finditer(literal))
        else:
            anchors.add(literal)
    anchors.update(match.group(0) for match in _VERSION_ANCHOR_RE.finditer(value))
    anchors.update(match.group(0) for match in _EXCEPTION_ANCHOR_RE.finditer(value))
    anchors.update(match.group(0) for match in _CLI_FLAG_ANCHOR_RE.finditer(value))
    return anchors


def missing_technical_anchors(korean_text: str, english_text: str) -> list[str]:
    """Find technical literals that disappeared during translation."""
    english = (english_text or "").casefold()
    return sorted(
        anchor for anchor in extract_technical_anchors(korean_text)
        if anchor.casefold() not in english
    )



_INLINE_LITERAL_RE = re.compile(r"(?<!\x60)\x60([^\x60\n]{1,180})\x60(?!\x60)")
_LINK_DESTINATION_RE = re.compile(r"\]\(\s*(?:<([^>\n]+)>|([^\s)]+))\s*\)")
# Exclude Markdown backticks from raw URL matches. A URL wrapped in inline
# code is already protected as an inline literal; including its closing
# backtick here creates a second, impossible-to-match URL anchor.
_URL_LITERAL_RE = re.compile(r"https?://[^\s<>()\x60]+")
_MDX_COMPONENT_RE = re.compile(r"</?([A-Z][A-Za-z0-9_.]*)\b")


def _protect_inline_literals_in_note(ko: dict) -> tuple[dict, dict[str, str]]:
    """Replace immutable inline-code spans with opaque markers before LLM translation."""
    protected = dict(ko)
    replacements: dict[str, str] = {}
    counter = 0

    def protect(value: str) -> str:
        nonlocal counter
        value = str(value or "")
        visible = mask_fenced_code_blocks(value)
        matches = list(_INLINE_LITERAL_RE.finditer(visible))
        for match in reversed(matches):
            literal = match.group(1)
            # Korean explanatory pseudo-code may need translation; its ASCII
            # identifiers are still checked by the existing literal-anchor gate.
            if _HANGUL.search(literal):
                continue
            while True:
                marker = f"ZXQINLINECODE{counter:04d}ZXQ"
                counter += 1
                if marker not in value and marker not in replacements:
                    break
            replacements[marker] = match.group(0)
            value = value[:match.start()] + marker + value[match.end():]
        return value

    for field in ("title", "summary"):
        if field in protected:
            protected[field] = protect(protected.get(field, ""))

    sections = protected.get("sections")
    if isinstance(sections, dict):
        protected["sections"] = {
            name: protect(content)
            for name, content in sections.items()
        }
    return protected, replacements


def _restore_inline_literal_markers(
    translated: str,
    replacements: dict[str, str],
) -> tuple[str, list[str]]:
    """Restore each protected source literal once; normalize accidental duplicate tokens."""
    issues: list[str] = []
    value = str(translated or "")
    for marker, literal in replacements.items():
        occurrences = value.count(marker)
        if occurrences == 0:
            issues.append(
                "번역 과정에서 보호된 인라인 코드가 누락되었습니다 "
                f"({marker}). 원문 코드를 해당 문맥에 보존할 것."
            )
            continue
        if occurrences > 1:
            first = value.find(marker)
            after_first = first + len(marker)
            value = value[:after_first] + value[after_first:].replace(marker, "")
        value = value.replace(marker, literal, 1)
    return value, issues


def extract_literal_anchors(text: str) -> set[str]:
    """Extract exact literals that translation must preserve, excluding fenced examples."""
    value = mask_fenced_code_blocks(text or "")
    anchors = set()
    for match in _INLINE_LITERAL_RE.finditer(value):
        literal = match.group(1)
        if _HANGUL.search(literal):
            # Korean explanatory tokens are language, not immutable code.
            # Preserve any ASCII identifiers embedded in the same pseudo-code span.
            anchors.update(
                f"inline-id:{token.group(0)}"
                for token in _INLINE_IDENTIFIER_RE.finditer(literal)
            )
        else:
            anchors.add(f"inline:{literal}")
    for match in _LINK_DESTINATION_RE.finditer(value):
        target = match.group(1) or match.group(2)
        if target:
            anchors.add(f"url:{target}")
    anchors.update(f"url:{match.group(0)}" for match in _URL_LITERAL_RE.finditer(value))
    anchors.update(f"component:{match.group(1)}" for match in _MDX_COMPONENT_RE.finditer(value))
    return anchors


def missing_literal_anchors(korean_text: str, english_text: str) -> list[str]:
    """Return inline-code, URL, and MDX component literals changed or missing."""
    english = mask_fenced_code_blocks(english_text or "")
    missing = []
    for anchor in extract_literal_anchors(korean_text):
        literal = anchor.split(":", 1)[1]
        if literal not in english:
            missing.append(anchor)
    return sorted(missing)


_GENERIC_TITLE_PLACEHOLDERS = {
    "core keyword", "core keywords", "key concept", "key concepts",
    "general overview", "overview", "introduction", "summary", "main topic",
}


def _title_specificity_issue(title: str, prefix: str) -> str | None:
    value = (title or "").strip()
    if value.startswith(prefix):
        value = value[len(prefix):].strip(" :：-–—")
    normalized = re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
    if normalized in _GENERIC_TITLE_PLACEHOLDERS:
        return "영문 제목이 일반적인 임시 제목입니다. 실제 문제명이나 알고리즘 주제를 구체적으로 번역할 것"
    if len(normalized.split()) == 1 and normalized in {"keyword", "keywords", "topic", "problem"}:
        return "영문 제목이 실제 소재를 식별하지 못합니다. 문제명이나 구체적인 기술 주제를 제목에 포함할 것"
    return None



def _blocks(text: str) -> list[str]:
    return [block.raw for block in iter_fenced_code_blocks(text or "")]

def _code_signature(block: str) -> list[str]:
    """Compare executable lines while ignoring comments that may be translated."""
    parsed = list(iter_fenced_code_blocks(block or ""))
    if not parsed:
        return []
    lines = []
    for line in parsed[0].body.splitlines():
        value = _INLINE_COMMENT.sub("", line.strip())
        if value and not value.startswith(_COMMENT_STARTS):
            lines.append(value)
    return lines

def _outside_code(text: str) -> str:
    text = mask_fenced_code_blocks(text or "")
    return re.sub(r"`[^`]*`", " ", text)

def _block_language(block: str) -> str:
    parsed = list(iter_fenced_code_blocks(block or ""))
    return parsed[0].language if parsed else ""

def _flow_structure(block: str) -> tuple:
    """Keep flow diagram line/arrow structure while allowing labels to be translated."""
    parsed = list(iter_fenced_code_blocks(block or ""))
    if not parsed:
        return (0, ())
    lines = parsed[0].body.splitlines()
    connectors = re.compile(r"(?:→|->|-->|⇒|⇢)")
    return len(lines), tuple(tuple(connectors.findall(line)) for line in lines)


def _code_block_signature(block: str) -> tuple:
    """Compare executable code exactly and flow diagrams by their structural connectors."""
    language = _block_language(block)
    if language == "flow":
        return language, _flow_structure(block)
    return language, tuple(_code_signature(block))

def restore_code_blocks(en_text: str, ko_text: str) -> str:
    """Preserve executable code; allow flow labels to be translated without changing diagram structure."""
    ko_blocks = iter(_blocks(ko_text))

    def replace(block):
        original = next(ko_blocks, None)
        if original is None:
            return block.raw
        if _block_language(block.raw) != _block_language(original):
            return original
        if _block_language(original) == "flow":
            return block.raw if _flow_structure(block.raw) == _flow_structure(original) else original
        return block.raw if _code_signature(block.raw) == _code_signature(original) else original

    return replace_fenced_code_blocks(en_text, replace)

def _ko_markdown(spec, ko: dict) -> str:
    parts = [f"제목: {ko['title']}", f"요약: {ko['summary']}", ""]
    for name, body in ko["sections"].items():
        parts.append(f"## {name}\n{body}\n")
    return "\n".join(parts)


_VISUAL_COMPONENT_NAMES = {
    "Callout", "Spoiler", "Steps", "Step", "Compare", "ComparePanel", "Checklist",
    "StatGrid", "Stat", "Terminal", "FileTree", "Timeline", "TimelineItem",
}
_COMPONENT_TAG_SEQUENCE_RE = re.compile(r"</?([A-Z][A-Za-z0-9_.]*)\b[^<>]*?/?>", re.DOTALL)


def _visual_structure_contract(ko: dict) -> str:
    """Describe the exact component sequence the English translation must retain."""
    lines = [
        "",
        "--- REQUIRED MDX STRUCTURE CONTRACT ---",
        "This is a structural translation, not a redesign. Preserve the exact component tag sequence "
        "for every section. The sequence below is extracted from the Korean source outside code; "
        "the English section must contain the same opening/closing tags, nesting, and counts. "
        "Do not add components to sections whose Korean source has no components.",
    ]
    for heading, body in (ko.get("sections") or {}).items():
        source = mask_fenced_code_blocks(str(body or ""))
        source = re.sub(r"<!--[\s\S]*?-->", " ", source)
        source = _INLINE_LITERAL_RE.sub(" ", source)
        sequence = []
        counts: dict[str, int] = {}
        for match in _COMPONENT_TAG_SEQUENCE_RE.finditer(source):
            whole = match.group(0)
            name = match.group(1)
            if name not in _VISUAL_COMPONENT_NAMES:
                continue
            counts[name] = counts.get(name, 0) + 1
            if whole.startswith("</"):
                token = f"</{name}>"
            elif whole.rstrip().endswith("/>"):
                token = f"<{name} />"
            else:
                token = f"<{name}>"
            sequence.append(token)
        bold_count = count_markdown_bold_spans(body)
        if sequence:
            count_text = ", ".join(f"{name}={count}" for name, count in sorted(counts.items()))
            lines.append(
                f"- Section '{heading}': {' → '.join(sequence)} (counts: {count_text}). "
                "Reproduce this sequence exactly; do not flatten nested components into Markdown."
            )
        lines.append(
            f"- Section '{heading}': the Korean source has exactly {bold_count} bold span(s). "
            "Preserve exactly this count in the English section; do not add or remove emphasis."
        )
    lines.extend([
        "- Do not omit a block because its inner text appears repetitive. Translate its text in place.",
        "- Do not move a component to another section or replace Steps/Compare/Checklist with a plain list or table.",
        "- Keep component tag names, self-closing syntax, nesting, and attribute names unchanged. Translate only human-readable attribute values.\n"
        "- Translate algorithm Spoiler titles exactly: '힌트 1' to 'Hint 1', '힌트 2' to 'Hint 2', and '풀이 순서' to 'Solution Outline'.",
    ])
    return "\n".join(lines)


def _visual_component_sequence(text: str) -> list[str]:
    """Return real visual MDX tags in order, excluding code and inline literals."""
    source = mask_fenced_code_blocks(text or "")
    source = re.sub(r"<!--[\s\S]*?-->", " ", source)
    source = _INLINE_LITERAL_RE.sub(" ", source)
    sequence = []
    for match in _COMPONENT_TAG_SEQUENCE_RE.finditer(source):
        whole = match.group(0)
        name = match.group(1)
        if name not in _VISUAL_COMPONENT_NAMES:
            continue
        if whole.startswith("</"):
            sequence.append(f"</{name}>")
        elif whole.rstrip().endswith("/>"):
            sequence.append(f"<{name}/>")
        else:
            sequence.append(f"<{name}>")
    return sequence


def _visual_component_counts(text: str) -> dict[str, int]:
    """Count actual opening/self-closing visual component tags."""
    counts: dict[str, int] = {}
    for token in _visual_component_sequence(text):
        if token.startswith("</"):
            continue
        name = token[1:].split("/", 1)[0].split(">", 1)[0]
        counts[name] = counts.get(name, 0) + 1
    return dict(sorted(counts.items()))


def _visual_structure_issues(source: str, translated: str, section_name: str) -> list[str]:
    """Require the translation to retain exactly the source's visual component sequence."""
    expected = _visual_component_sequence(source)
    actual = _visual_component_sequence(translated)
    if expected == actual:
        return []
    expected_preview = " → ".join(expected[:12]) or "(없음)"
    actual_preview = " → ".join(actual[:12]) or "(없음)"
    return [
        f"'{section_name}' 섹션의 실제 MDX 컴포넌트 순서·중첩이 원문과 다름 "
        f"(원문: {expected_preview} / 번역: {actual_preview})."
    ]


def _source_bold_emphasis_guidance(ko: dict) -> str:
    """Tell the translator exactly which Korean emphasis spans must remain emphasized."""
    spans = []
    for body in (ko.get("sections") or {}).values():
        spans.extend(extract_markdown_bold_spans(body))
    items = "\n".join(f"{index}. {span}" for index, span in enumerate(spans, 1))
    guidance = [
        "",
        "--- PRESERVE SOURCE EMPHASIS; DO NOT REDESIGN ---",
        "Keep exactly the same number of Markdown bold spans in each section as the Korean source.",
        "Translate text inside existing **...** spans and keep those markers; keep each translated phrase bold. Do not add bold spans "
        "where the source has none, and do not remove emphasis that already exists.",
        "where the source has none, and do not remove emphasis that already exists.",
    ]
    if spans:
        guidance.extend([
            f"The Korean source marks exactly {len(spans)} phrase(s) as bold. Translate each phrase "
            "into English and preserve its existing bold markers without adding or removing emphasis.",
            items,
        ])
    else:
        guidance.append(
            "The source has no detectable bold spans. Keep the English translation unbolded; "
            "do not invent emphasis that was not present in the source."
        )
    return "\n".join(guidance)


def _fixed_translation_issues(spec, ko: dict, en: dict | None) -> list:
    if not en:
        return ["형식 파싱 실패 — Title/Summary와 지정된 영어 섹션 헤더 형식을 확인할 것"]
    issues = []
    if not en["title"].startswith(spec.category_prefix_en):
        issues.append(f"Title must start with '{spec.category_prefix_en}'")
    if not en.get("summary", "").strip():
        issues.append("영문 Summary가 비어 있음")
    ko_heading = (ko.get("title") or "") + " " + (ko.get("summary") or "")
    en_heading = (en.get("title") or "") + " " + (en.get("summary") or "")
    head_technical = missing_technical_anchors(ko_heading, en_heading)
    if head_technical:
        issues.append("Title/Summary의 기술 식별자·버전·명령이 누락되거나 변경됨: " + ", ".join(head_technical[:5]))
    head_literals = missing_literal_anchors(ko_heading, en_heading)
    if head_literals:
        issues.append("Title/Summary의 인라인 코드 또는 링크가 변경되거나 누락됨: " + ", ".join(head_literals[:5]))
    title_issue = _title_specificity_issue(en["title"], spec.category_prefix_en)
    if title_issue:
        issues.append(title_issue)
    if _HANGUL.search(_outside_code(en["title"] + " " + en["summary"])):
        issues.append("Title/Summary에 한글이 남아 있음")
    for ko_name, en_name in zip(spec.section_names, spec.section_names_en):
        ko_text = ko["sections"].get(ko_name, "")
        en_text = en["sections"].get(en_name, "")
        issues.extend(_visual_structure_issues(ko_text, en_text, en_name))
        # Bold emphasis is editorial formatting, not a publish-blocking quality gate.
        # Counts are retained in attempt diagnostics so visual drift remains observable.
        if not en_text.strip():
            issues.append(f"'## {en_name}' 섹션이 비어 있음")
            continue
        if any(not block.complete for block in iter_fenced_code_blocks(en_text)):
            issues.append(f"'{en_name}' 섹션에 닫히지 않은 코드 펜스가 있습니다.")
        if len(_blocks(en_text)) != len(_blocks(ko_text)):
            issues.append(f"'{en_name}' 섹션의 코드블록 개수가 원문({len(_blocks(ko_text))}개)과 다름")
        if _HANGUL.search(_outside_code(en_text)):
            issues.append(f"'{en_name}' 섹션의 코드 밖 문장에 한글이 남아 있음")
        missing_anchors = missing_technical_anchors(ko_text, en_text)
        if missing_anchors:
            preview = ", ".join(missing_anchors[:5])
            issues.append(f"'{en_name}' 섹션에서 기술 식별자/버전/명령이 누락되거나 변형됨: {preview}")
        missing_literals = missing_literal_anchors(ko_text, en_text)
        if missing_literals:
            preview = ", ".join(missing_literals[:5])
            issues.append(f"'{en_name}' 섹션에서 인라인 코드/링크/MDX 컴포넌트가 변경되거나 누락됨: {preview}")
    korean_body = "\\n\\n".join((ko.get("sections") or {}).values())
    if _visual_component_sequence(korean_body):
        english_body = "\\n\\n".join((en.get("sections") or {}).values())
        # The Korean source already passed the editorial gate. Recheck component
        # attributes/enums in English without using this gate to invent new blocks.
        issues.extend(validate_rich_mdx_attributes(english_body))
    return list(dict.fromkeys(issues))


def _translated_editorial_issues(spec, translated: dict | None) -> list[str]:
    """Run the same editorial gates before an English translation is accepted."""
    if not translated:
        return []
    sections = translated.get("sections") or {}
    issues = validate_editorial_readability(sections, language="en")
    if getattr(spec, "key", "") == "algorithm":
        issues.extend(validate_algorithm_hints(sections, language="en"))
    return list(dict.fromkeys(issues))


def _flexible_translation_prompt(spec, ko: dict) -> str:
    sections = list(ko["sections"].items())
    output_sections = "\n\n".join(
        f"## [SECTION {index}] English heading translated naturally\n(Translate this section without adding or omitting information.)"
        for index, _ in enumerate(sections, 1)
    )
    source_sections = "\n\n".join(
        f"## [SECTION {index}] {heading}\n{body}"
        for index, (heading, body) in enumerate(sections, 1)
    )
    return (
        "Translate this Korean technical paper review into natural, readable English for software and AI developers.\n\n"
        "Rules:\n"
        "- Translate the actual section headings supplied below. Do not replace them with a generic fixed outline.\n"
        "- Preserve exactly the same number and order of sections. Do not merge, split, add, or omit sections.\n"
        "- Every output heading MUST begin with its matching marker, exactly '[SECTION N] ', followed by a concise English heading.\n"
        "- Keep executable code blocks (Python, shell, JSON, etc.) exactly as written. For fenced 'flow' diagrams only, translate visible labels into English while preserving every line and arrow connector in the same order.\n"
        "- Opaque markers beginning with ZXQINLINECODE and ending with ZXQ protect exact inline-code literals. Copy every marker exactly once; the original code is restored after translation. Never translate, edit, omit, or duplicate these markers.\n"
        "- Preserve all custom MDX component tag names, opening/closing structure, nesting, and attribute names exactly as the Korean source. These components are required document structure, not optional decoration.\n"
        "- Preserve the source's component structure and counts. When the source contains Callout plus Steps, Compare, StatGrid, Terminal, FileTree, Timeline, or Checklist, keep the matching components in the English output. Never flatten them into plain paragraphs.\n"
        "- Preserve only the visual components that exist in the source. Keep their exact order, nesting, and counts; never add a new Callout, Steps, Compare, or other block just to change the style.\n"
        "- Preserve the source's Markdown bold emphasis exactly. Translate text inside existing **...** spans and keep their markers; do not add bold spans when the source has none or remove existing ones.\n"
        "- Preserve non-linguistic enum and technical values exactly, especially Callout type and ComparePanel tone.\n"
        "- Translate human-readable string attribute values such as title, label, detail, alt, and date into natural English, just like the surrounding prose. Never leave Korean UI text in these attributes.\n"
        "- Do not remove components, rename attributes, alter enum values, or replace a real Callout with a Markdown blockquote.\n"
        "- Translate the actual subject/problem name in the title. Never use generic placeholders such as Core Keywords, Core Keyword, Overview, or Key Concepts.\n"
        "- Do not add facts, examples, metrics, or claims. Translate only the supplied content.\n"
        f"- Preserve paragraph breaks and keep prose paragraphs at {_english_readability_limits()[0]} words or fewer and sentences at {_english_readability_limits()[1]} words or fewer. Split long prose at natural boundaries without deleting information.\n"
        "- Use clear, natural English. No Korean characters outside code blocks.\n"
        f"- The title must start with '{spec.category_prefix_en}'.\n"
        "- Keep links, URLs, identifiers, filenames, model names, and technical terms accurate.\n\n"
        "Output only this format, with no preface:\n"
        f"Title: {spec.category_prefix_en} ...\nSummary: one sentence\n\n"
        f"{output_sections}\n\n--- SOURCE ---\n"
        f"Title: {ko['title']}\nSummary: {ko['summary']}\n\n{source_sections}"
        + _source_bold_emphasis_guidance(ko)
        + "\n\n" + _visual_structure_contract(ko)
    )


def _fixed_translation_prompt(spec, ko: dict) -> str:
    header_map = "\n".join(
        f"- '## {ko_name}' -> '## {en_name}'"
        for ko_name, en_name in zip(spec.section_names, spec.section_names_en)
    )
    output_sections = "\n\n".join(
        f"## {name}\n(Translate this section.)" for name in spec.section_names_en
    )
    return (
        "Translate the following Korean developer note into natural English.\n\n"
        "Rules:\n"
        "- Keep executable code blocks exactly as is. In fenced 'flow' diagrams, translate visible labels but preserve line count and arrow connectors. Never change commands, error messages, filenames, or identifiers.\n"
        "- Opaque markers beginning with ZXQINLINECODE and ending with ZXQ protect exact inline-code literals. Copy every marker exactly once; the original code is restored after translation. Never translate, edit, omit, or duplicate these markers.\n"
        "- In mixed inline pseudo-code, translate Korean explanatory labels naturally while preserving every embedded ASCII identifier and executable expression.\n"
        "- Preserve all custom MDX component tag names, opening/closing structure, nesting, and attribute names exactly as the Korean source. These components are required document structure, not optional decoration.\n"
        "- Preserve the source's component structure and counts. When the source contains Callout plus Steps, Compare, StatGrid, Terminal, FileTree, Timeline, or Checklist, keep the matching components in the English output. Never flatten them into plain paragraphs.\n"
        "- Preserve only the visual components that exist in the source. Keep their exact order, nesting, and counts; never add a new Callout, Steps, Compare, or other block just to change the style.\n"
        "- Preserve the source's Markdown bold emphasis exactly. Translate text inside existing **...** spans and keep their markers; do not add bold spans when the source has none or remove existing ones.\n"
        "- Preserve non-linguistic enum and technical values exactly, especially Callout type and ComparePanel tone.\n"
        "- Translate human-readable string attribute values such as title, label, detail, alt, and date into natural English, just like the surrounding prose. Never leave Korean UI text in these attributes.\n"
        "- Do not remove components, rename attributes, alter enum values, or replace a real Callout with a Markdown blockquote.\n"
        "- Translate the actual subject/problem name in the title. Never use generic placeholders such as Core Keywords, Core Keyword, Overview, or Key Concepts.\n"
        "- Do not add or remove information. Keep the same number of code blocks in every section.\n"
        "- Preserve every existing paragraph break from the Korean source; never merge separate source paragraphs. If English wording makes one translated paragraph too long, split it at a natural sentence boundary into multiple paragraphs without omitting, summarizing, or adding content. "
        f"Keep every English prose paragraph at {_english_readability_limits()[0]} words or fewer and every sentence at {_english_readability_limits()[1]} words or fewer. These are readability limits, not a reason to delete or summarize content.\n"
        f"- The title must start with '{spec.category_prefix_en}'.\n"
        "- Section headers must use this exact mapping:\n" + header_map + "\n"
        "- Write concise English. No Korean characters outside code.\n\n"
        "Output format (nothing else):\n"
        f"Title: {spec.category_prefix_en} ...\nSummary: one sentence\n\n"
        f"{output_sections}\n\n--- SOURCE ---\n"
        f"{_ko_markdown(spec, ko)}"
        + _source_bold_emphasis_guidance(ko)
        + "\n\n" + _visual_structure_contract(ko)
    )


def _translate_flexible_result(spec, ko: dict, raw: str) -> tuple[dict | None, list[str]]:
    parsed = parse_note_text(raw, [], allow_dynamic_sections=True)
    if not parsed:
        return None, ["영문 결과를 Markdown 섹션 형식으로 파싱하지 못함"]
    issues = []
    if not parsed["title"].startswith(spec.category_prefix_en):
        issues.append(f"Title must start with '{spec.category_prefix_en}'")
    title_issue = _title_specificity_issue(parsed["title"], spec.category_prefix_en)
    if title_issue:
        issues.append(title_issue)
    if not parsed["summary"].strip():
        issues.append("영문 Summary가 비어 있음")
    ko_heading = (ko.get("title") or "") + " " + (ko.get("summary") or "")
    en_heading = (parsed.get("title") or "") + " " + (parsed.get("summary") or "")
    head_technical = missing_technical_anchors(ko_heading, en_heading)
    if head_technical:
        issues.append("Title/Summary의 기술 식별자·버전·명령이 누락되거나 변경됨: " + ", ".join(head_technical[:5]))
    head_literals = missing_literal_anchors(ko_heading, en_heading)
    if head_literals:
        issues.append("Title/Summary의 인라인 코드 또는 링크가 변경되거나 누락됨: " + ", ".join(head_literals[:5]))
    if _HANGUL.search(_outside_code(parsed["title"] + " " + parsed["summary"])):
        issues.append("Title/Summary에 한글이 남아 있음")

    ko_items = list(ko["sections"].items())
    en_items = list(parsed["sections"].items())
    if len(en_items) != len(ko_items):
        issues.append(f"섹션 수가 원문({len(ko_items)}개)과 다름: 번역 결과 {len(en_items)}개")

    translated_sections = {}
    section_map = {}
    for index, (ko_heading, ko_body) in enumerate(ko_items, 1):
        if index > len(en_items):
            continue
        marker_heading, en_body = en_items[index - 1]
        marker = _SECTION_MARKER.match(marker_heading)
        if not marker or int(marker.group(1)) != index:
            issues.append(f"{index}번째 영어 섹션에 [SECTION {index}] 마커가 없거나 순서가 바뀜")
            continue
        en_heading = marker.group(2).strip()
        issues.extend(_visual_structure_issues(ko_body, en_body, en_heading))
        if not en_heading:
            issues.append(f"{index}번째 영어 섹션 제목이 비어 있음")
            continue
        if _HANGUL.search(_outside_code(en_heading + " " + en_body)):
            issues.append(f"'{en_heading}' 섹션에 코드 밖 한글이 남아 있음")
        source_bold_count = count_markdown_bold_spans(ko_body)
        translated_bold_count = count_markdown_bold_spans(en_body)
        if translated_bold_count != source_bold_count:
            issues.append(
                f"'{en_heading}' 섹션의 굵은 강조 개수가 원문({source_bold_count}개)과 다름 "
                f"(번역 {translated_bold_count}개); 원문의 강조만 그대로 보존할 것"
            )
        if any(not block.complete for block in iter_fenced_code_blocks(en_body)):
            issues.append(f"'{en_heading}' 섹션에 닫히지 않은 코드 펜스가 있습니다.")
        if len(_blocks(en_body)) != len(_blocks(ko_body)):
            issues.append(f"'{en_heading}' 섹션의 코드블록 개수가 원문과 다름")
        missing_technical = missing_technical_anchors(ko_body, en_body)
        if missing_technical:
            issues.append(f"'{en_heading}' 섹션의 기술 식별자/버전/명령이 누락되거나 변형됨: " + ", ".join(missing_technical[:5]))
        missing_literals = missing_literal_anchors(ko_body, en_body)
        if missing_literals:
            issues.append(f"'{en_heading}' 섹션의 인라인 코드/링크/MDX 컴포넌트가 변경되거나 누락됨: " + ", ".join(missing_literals[:5]))
        translated_sections[en_heading] = restore_code_blocks(en_body, ko_body)
        section_map[ko_heading] = en_heading

    if len(translated_sections) != len(ko_items):
        issues.append("영문 섹션 제목을 모두 추출하지 못함")
    korean_body = "\\n\\n".join(body for _, body in ko_items)
    if translated_sections and _visual_component_sequence(korean_body):
        issues.extend(validate_rich_mdx_attributes("\\n\\n".join(translated_sections.values())))
    if issues:
        return None, list(dict.fromkeys(issues))
    return {
        "title": parsed["title"],
        "summary": parsed["summary"],
        "sections": translated_sections,
        "section_map": section_map,
    }, []


def _normalize_translation_issue(issue: str) -> str:
    """Ignore changing paragraph positions/counts while retaining technical token identity."""
    value = str(issue or "").casefold()
    value = re.sub(r"\d+(?=(?:번째|자|단어|개|회|문단|문장|라운드))", "<n>", value)
    value = re.sub(r"[^0-9a-z가-힣<>]+", " ", value)
    return " ".join(value.split())


def _translation_issue_progress(previous: list[str], current: list[str]) -> dict:
    """Track persistent findings independently of unrelated structure/format metrics."""
    previous_values = [
        (str(issue), _normalize_translation_issue(issue))
        for issue in (previous or [])
        if _normalize_translation_issue(issue)
    ]
    current_values = [
        (str(issue), _normalize_translation_issue(issue))
        for issue in (current or [])
        if _normalize_translation_issue(issue)
    ]
    unmatched_previous = set(range(len(previous_values)))
    unmatched_current = set(range(len(current_values)))
    pairs: list[tuple[int, int]] = []

    current_by_key: dict[str, list[int]] = {}
    for index, (_original, key) in enumerate(current_values):
        current_by_key.setdefault(key, []).append(index)
    for previous_index, (_original, key) in enumerate(previous_values):
        candidate = next(
            (index for index in current_by_key.get(key, []) if index in unmatched_current),
            None,
        )
        if candidate is not None:
            pairs.append((previous_index, candidate))
            unmatched_previous.discard(previous_index)
            unmatched_current.discard(candidate)

    fuzzy = []
    for previous_index in unmatched_previous:
        old_key = previous_values[previous_index][1]
        for current_index in unmatched_current:
            new_key = current_values[current_index][1]
            score = SequenceMatcher(None, old_key, new_key).ratio()
            if score >= 0.90:
                fuzzy.append((score, previous_index, current_index))
    for _score, previous_index, current_index in sorted(fuzzy, reverse=True):
        if previous_index in unmatched_previous and current_index in unmatched_current:
            pairs.append((previous_index, current_index))
            unmatched_previous.discard(previous_index)
            unmatched_current.discard(current_index)

    return {
        "resolved": [previous_values[index][0] for index in sorted(unmatched_previous)],
        "persistent": [current_values[current][0] for _old, current in pairs],
        "introduced": [current_values[index][0] for index in sorted(unmatched_current)],
    }


def _translation_retry_prompt(
    base: str,
    issues: list[str],
    previous_output: str | None = None,
    *,
    structure_guidance: str = "",
) -> str:
    """Build a repair prompt that carries the exact failed draft into the next attempt."""
    parts = [base, "--- PREVIOUS TRANSLATION FAILED VALIDATION ---"]
    parts.extend(f"- {issue}" for issue in issues)
    if previous_output:
        parts.extend([
            "--- PREVIOUS TRANSLATION DRAFT TO REPAIR ---",
            previous_output.strip(),
            "--- REPAIR INSTRUCTIONS ---",
            "Repair the previous English draft above rather than starting from an unrelated rewrite. "
            "Keep every correct translation, section, technical literal, link, and MDX component. "
            "Change only what is needed to resolve the listed validation issues.",
        ])
    else:
        parts.append(
            "Regenerate from the original Korean source in the base prompt. "
            "Do not copy or continue a malformed previous translation. Preserve all source sections, "
            "technical literals, code blocks, links, and the exact MDX component structure."
        )
    parts.append(
        "Preserve exactly the bold spans and technical emphasis that exist in the Korean source. "
        "Do not add emphasis where the source has none or impose a minimum number of bold spans. "
        "Keep every MDX wrapper, nesting relationship, code block, link destination, and technical identifier "
        "aligned with the source. "
        "When a finding concerns sentence or paragraph length, repair only the affected sentence or paragraph: "
        "preserve every idea, fact, example, and technical detail in the same order, and split at natural boundaries. "
        f"Keep paragraphs at {_english_readability_limits()[0]} words or fewer and sentences at {_english_readability_limits()[1]} words or fewer. "
        "Do not merge existing paragraphs or rewrite unrelated sections."
    )
    if structure_guidance and "--- REQUIRED MDX STRUCTURE CONTRACT ---" not in base:
        parts.append(structure_guidance)
    return "\n\n".join(parts)


def _translation_attempt_metrics(raw: str, spec, flexible: bool, ko: dict | None = None) -> dict:
    """Record output identity, emphasis, and real MDX structure for each attempt."""
    parsed = parse_note_text(
        raw,
        [] if flexible else list(spec.section_names_en),
        allow_dynamic_sections=flexible,
    )
    body = (
        "\n\n".join((parsed.get("sections") or {}).values())
        if parsed else raw
    )
    source_sections = (ko or {}).get("sections") or {}
    translated_sections = (parsed.get("sections") or {}) if parsed else {}
    source_section_values = list(source_sections.values())
    translated_section_values = list(translated_sections.values())
    source_body = "\n\n".join(source_section_values)
    component_sequence = _visual_component_sequence(body)
    source_component_sequence = _visual_component_sequence(source_body)
    source_code_blocks = _blocks(source_body)
    output_code_blocks = _blocks(body)
    source_code_signatures = [_code_block_signature(block) for block in source_code_blocks]
    output_code_signatures = [_code_block_signature(block) for block in output_code_blocks]
    section_component_sequences_match = (
        len(source_section_values) == len(translated_section_values)
        and all(
            _visual_component_sequence(source_section) == _visual_component_sequence(translated_section)
            for source_section, translated_section in zip(source_section_values, translated_section_values)
        )
    ) if parsed is not None else False
    section_code_blocks_match = (
        len(source_section_values) == len(translated_section_values)
        and all(
            [_code_block_signature(block) for block in _blocks(source_section)]
            == [_code_block_signature(block) for block in _blocks(translated_section)]
            for source_section, translated_section in zip(source_section_values, translated_section_values)
        )
    ) if parsed is not None else False
    return {
        "output_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        "output_chars": len(raw),
        "parse_succeeded": parsed is not None,
        "section_count_matches_source": (
            len(source_section_values) == len(translated_section_values)
            if parsed is not None else False
        ),
        "section_component_sequences_match_source": section_component_sequences_match,
        "section_code_blocks_match_source": section_code_blocks_match,
        "bold_span_count": count_markdown_bold_spans(body),
        "source_bold_span_count": count_markdown_bold_spans(source_body),
        "bold_span_delta": (
            count_markdown_bold_spans(body) - count_markdown_bold_spans(source_body)
            if ko else 0
        ),
        "component_counts": _visual_component_counts(body),
        "source_component_counts": _visual_component_counts(source_body),
        "component_sequence": component_sequence,
        "component_sequence_matches_source": (
            component_sequence == source_component_sequence
            if parsed is not None else False
        ),
        "code_block_sequence_matches_source": (
            source_code_signatures == output_code_signatures
            if parsed is not None else False
        ),
        "missing_literal_anchors": missing_literal_anchors(source_body, body),
        "missing_technical_anchors": missing_technical_anchors(source_body, body),
    }


def _translation_requires_source_regeneration(
    metrics: dict,
    inline_literal_issues: list[str] | None = None,
) -> bool:
    """Choose source regeneration from measured structural loss, never validator wording."""
    return bool(
        inline_literal_issues
        or not metrics.get("parse_succeeded")
        or metrics.get("section_count_matches_source") is False
        or metrics.get("component_sequence_matches_source") is False
        or metrics.get("section_component_sequences_match_source") is False
        or metrics.get("code_block_sequence_matches_source") is False
        or metrics.get("section_code_blocks_match_source") is False
        or metrics.get("missing_literal_anchors")
        or metrics.get("missing_technical_anchors")
    )


def _object_field(value, name: str):
    if isinstance(value, dict):
        return value.get(name)
    return getattr(value, name, None)


def _translation_call_metrics(prompt: str, crew_output=None, task_output=None) -> dict:
    """Collect prompt size and provider token/finish metadata when CrewAI exposes it."""
    token_usage = None
    for holder in (crew_output, task_output):
        usage = _object_field(holder, "token_usage")
        if usage is None:
            continue
        if hasattr(usage, "model_dump"):
            try:
                usage = usage.model_dump()
            except Exception:
                usage = None
        if isinstance(usage, dict):
            selected = {
                key: usage[key]
                for key in (
                    "prompt_tokens", "completion_tokens", "total_tokens",
                    "input_tokens", "output_tokens", "successful_requests",
                )
                if isinstance(usage.get(key), (int, float))
            }
        else:
            selected = {
                key: getattr(usage, key)
                for key in (
                    "prompt_tokens", "completion_tokens", "total_tokens",
                    "input_tokens", "output_tokens", "successful_requests",
                )
                if isinstance(getattr(usage, key, None), (int, float))
            }
        if selected:
            token_usage = selected
            break

    finish_reason = None
    for holder in (task_output, crew_output):
        for key in ("finish_reason", "stop_reason", "completion_reason"):
            value = _object_field(holder, key)
            if isinstance(value, str) and value.strip():
                finish_reason = value.strip()
                break
        if finish_reason:
            break

    return {
        "prompt_chars": len(prompt),
        "prompt_words": len(prompt.split()),
        "token_usage": token_usage,
        "finish_reason": finish_reason,
    }


def _log_translation_attempt(route_name: str, attempt: int, metrics: dict, *, passed: bool) -> None:
    status = "통과" if passed else "보완 필요"
    if not DETAILED_LOGS:
        print(f"[번역 {attempt}/{MAX_ATTEMPTS}] {route_name}: {status}")
        return

    counts = metrics.get("component_counts") or {}
    component_text = ", ".join(f"{name}={count}" for name, count in counts.items()) or "none"
    expected_counts = metrics.get("source_component_counts") or {}
    expected_text = ", ".join(
        f"{name}={count}" for name, count in expected_counts.items()
    ) or "none"
    usage = metrics.get("token_usage")
    if usage:
        token_text = "/".join(
            str(usage[key])
            for key in ("prompt_tokens", "completion_tokens", "total_tokens")
            if key in usage
        )
        token_text = f"tokens(in/out/total)={token_text or usage}"
    else:
        token_text = "tokens=provider metadata unavailable"
    structure = metrics.get("component_sequence_matches_source")
    structure_text = "n/a" if structure is None else ("match" if structure else "mismatch")
    finish = metrics.get("finish_reason") or "not exposed"
    model = metrics.get("model") or "model metadata unavailable"
    print(
        f"[번역 {route_name} {attempt}/{MAX_ATTEMPTS}] "
        f"{'통과' if passed else '검수 실패'} | "
        f"model={model} | "
        f"prompt={metrics.get('prompt_chars', 0)}자/{metrics.get('prompt_words', 0)}단어 | "
        f"output={metrics.get('output_chars', 0)}자 | "
        f"components=[{component_text}] expected=[{expected_text}]({structure_text}) | "
        f"bold={metrics.get('bold_span_count', 0)} | "
        f"{token_text} | finish={finish} | "
        f"limits={metrics.get('limitation_diagnostics') or 'none'} | "
        f"sha256={str(metrics.get('output_sha256', ''))[:12]}"
    )


_RETRY_AFTER_RE = re.compile(r"retry_after['\"]?\s*[:=]\s*['\"]?(\d+)", re.IGNORECASE)
_CIRCUIT_OPEN_MARKERS = (
    "provider_circuit_open",
    "circuit breaker is open",
    "circuit breaker open",
)


def _exception_text(exc: Exception) -> str:
    """Collect useful HTTP error details without depending on one SDK exception class."""
    parts = [str(exc)]
    response = getattr(exc, "response", None)
    if response is not None:
        try:
            payload = response.json()
        except Exception:
            payload = None
        if payload is not None:
            parts.append(str(payload))
        body = getattr(response, "text", "")
        if body:
            parts.append(str(body))
        status = getattr(response, "status_code", None)
        if status is not None:
            parts.append(f"HTTP {status}")
    return " ".join(parts)


def provider_circuit_open_info(exc: Exception) -> dict | None:
    """Return circuit-breaker metadata, including OmniRoute retry_after when present."""
    detail = _exception_text(exc)
    lowered = detail.casefold()
    if not any(marker in lowered for marker in _CIRCUIT_OPEN_MARKERS):
        return None
    match = _RETRY_AFTER_RE.search(detail)
    retry_after = int(match.group(1)) if match else None
    return {
        "code": "provider_circuit_open",
        "retry_after_seconds": retry_after,
        "message": detail[:800],
    }


def translate_note(
    spec, ko: dict, *, diagnostics: list[dict] | None = None
) -> dict | None:
    """Translate, measure each attempt, and stop exact repeated failures before fallback."""
    if diagnostics is None:
        diagnostics = []
    flexible = bool(spec.flexible_sections)
    protected_ko, inline_literal_replacements = _protect_inline_literals_in_note(ko)
    base = (
        _flexible_translation_prompt(spec, protected_ko)
        if flexible else _fixed_translation_prompt(spec, protected_ko)
    )
    structure_guidance = _visual_structure_contract(ko)
    routes = [("primary", build_translator_agent())]
    routes.extend(
        (f"fallback_{index}", build_translator_agent(llm_override=llm))
        for index, llm in enumerate(llm_translator_fallbacks, 1)
    )

    previous_route_feedback: list[str] = []
    for route_index, (route_name, agent) in enumerate(routes):
        model_name = getattr(getattr(agent, "llm", None), "model", None)
        if not isinstance(model_name, str) or not model_name.strip():
            model_name = None
        # Every provider route starts cleanly from the Korean source. A damaged
        # primary draft is never fed to a fallback model as its first instruction.
        previous_failure_signature = None
        previous_route_issues: list[str] = []
        route_failed_output: str | None = None
        route_failed_issues: list[str] = []
        route_failed_structural = False
        # Pass known validation findings to the next provider, but never pass the
        # previous provider's malformed translation as its starting draft.
        prompt = (
            _translation_retry_prompt(
                base, previous_route_feedback, None,
                structure_guidance=structure_guidance,
            )
            if previous_route_feedback else base
        )
        waited_for_circuit = False
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                task = Task(
                    description=prompt,
                    expected_output="English note in the requested Markdown format",
                    agent=agent,
                )
                crew_output = Crew(
                    agents=[agent],
                    tasks=[task],
                    process=Process.sequential,
                    verbose=CREW_VERBOSE,
                ).kickoff()
                task_output = getattr(task, "output", None)
                raw_value = getattr(task_output, "raw", None)
                if raw_value is None:
                    raise RuntimeError("번역 작업 결과에 task.output.raw가 없습니다.")
                raw = str(raw_value)
                raw_for_retry = raw
                raw, inline_literal_issues = _restore_inline_literal_markers(
                    raw, inline_literal_replacements
                )
            except Exception as exc:
                circuit_info = provider_circuit_open_info(exc)
                issues = [f"번역 모델 호출 오류: {type(exc).__name__}: {str(exc)[:400]}"]
                item = {
                    "route": route_name,
                    "model": model_name,
                    "attempt": attempt,
                    "passed": False,
                    "issues": issues,
                    "error_type": type(exc).__name__,
                    "prompt_chars": len(prompt),
                    "prompt_words": len(prompt.split()),
                }
                if circuit_info:
                    item.update(circuit_info)
                    item["fallback_triggered"] = True
                diagnostics.append(item)
                print(
                    f"[번역 {route_name} {attempt}/{MAX_ATTEMPTS}] 호출 오류: "
                    f"model={model_name or 'model metadata unavailable'} | {issues[0]} | "
                    f"prompt={len(prompt)}자/{len(prompt.split())}단어"
                )

                if circuit_info:
                    wait = circuit_info.get("retry_after_seconds")
                    wait_text = f"{wait}초 후 재시도 가능" if wait is not None else "재시도 가능 시점 미확인"
                    has_next_route = route_index < len(routes) - 1
                    if has_next_route:
                        print(
                            "[번역 공급자] 회로 차단 감지 — 같은 공급자 재호출을 중단하고 "
                            f"대체 모델로 전환합니다. ({wait_text})"
                        )
                        break
                    can_wait = (
                        isinstance(wait, int)
                        and 0 <= wait <= TRANSLATOR_CIRCUIT_WAIT_MAX_SECONDS
                        and not waited_for_circuit
                    )
                    if can_wait:
                        print(
                            "[번역 공급자] 마지막 경로가 회로 차단 상태입니다. "
                            f"Retry-After에 따라 {wait}초 대기한 뒤 한 번 재시도합니다."
                        )
                        time.sleep(wait)
                        waited_for_circuit = True
                        prompt = (
                            _translation_retry_prompt(
                                base,
                                route_failed_issues,
                                None if route_failed_structural else route_failed_output,
                                structure_guidance=structure_guidance,
                            )
                            if route_failed_issues else base
                        )
                        continue
                    print(
                        "[번역 공급자] 회로 차단 상태입니다. 이 경로를 더 호출하지 않고 "
                        f"다음 실행으로 넘깁니다. ({wait_text})"
                    )
                    break

                # A transient call error does not invalidate the last usable draft.
                # Retry with the same repair instructions rather than accumulating duplicate errors.
                prompt = (
                    _translation_retry_prompt(
                        base,
                        route_failed_issues,
                        None if route_failed_structural else route_failed_output,
                        structure_guidance=structure_guidance,
                    )
                    if route_failed_issues else base
                )
                continue

            call_metrics = _translation_call_metrics(prompt, crew_output, task_output)
            if flexible:
                translated, issues = _translate_flexible_result(spec, ko, raw)
            else:
                en = parse_note_text(raw, list(spec.section_names_en))
                issues = _fixed_translation_issues(spec, ko, en)
                translated = None
                if not issues:
                    for ko_name, en_name in zip(spec.section_names, spec.section_names_en):
                        en["sections"][en_name] = restore_code_blocks(
                            en["sections"][en_name], ko["sections"].get(ko_name, "")
                        )
                    translated = en

            if inline_literal_issues:
                issues = list(dict.fromkeys([*issues, *inline_literal_issues]))
                translated = None

            # Catch English-only paragraph expansion before treating translation as
            # successful, so the translator receives the same readability feedback
            # that the final rendered-MDX gate would otherwise report too late.
            if translated:
                editorial_issues = _translated_editorial_issues(spec, translated)
                if editorial_issues:
                    issues = list(dict.fromkeys([*issues, *editorial_issues]))
                    translated = None

            metrics = {
                **_translation_attempt_metrics(raw, spec, flexible, ko=ko),
                **call_metrics,
                "model": model_name,
            }
            limitation_diagnostics = []
            finish_reason = str(metrics.get("finish_reason") or "").casefold()
            if finish_reason in {"length", "max_tokens", "max_output_tokens", "token_limit"}:
                limitation_diagnostics.append("output_limit_reached")
            token_usage = metrics.get("token_usage") or {}
            completion_tokens = token_usage.get("completion_tokens", token_usage.get("output_tokens"))
            configured_max_tokens = getattr(getattr(agent, "llm", None), "max_tokens", None)
            if (
                isinstance(completion_tokens, (int, float))
                and isinstance(configured_max_tokens, (int, float))
                and configured_max_tokens > 0
                and completion_tokens >= configured_max_tokens * 0.95
                and "output_limit_reached" not in limitation_diagnostics
            ):
                limitation_diagnostics.append("output_limit_near")
            if metrics.get("prompt_chars", 0) >= 50000:
                limitation_diagnostics.append("large_prompt_possible_context_pressure")
            if metrics.get("finish_reason") in (None, "not exposed"):
                limitation_diagnostics.append("finish_reason_not_exposed_by_provider")
            metrics["limitation_diagnostics"] = limitation_diagnostics
            if translated:
                item = {
                    "route": route_name,
                    "attempt": attempt,
                    "passed": True,
                    "issues": [],
                    "output_preview": raw[:5000],
                    "output_truncated": len(raw) > 5000,
                    **metrics,
                }
                diagnostics.append(item)
                _log_translation_attempt(route_name, attempt, metrics, passed=True)
                return translated

            failure_signature = (
                metrics["output_sha256"],
                tuple(sorted(issues)),
            )
            identical_failure = failure_signature == previous_failure_signature
            progress = _translation_issue_progress(previous_route_issues, issues)
            no_issue_progress = bool(
                previous_route_issues
                and progress["persistent"]
                and not progress["resolved"]
            )
            metrics["identical_failure_repeat"] = identical_failure
            metrics["issue_progress"] = progress
            metrics["no_issue_progress"] = no_issue_progress
            diagnostics.append({
                "route": route_name,
                "attempt": attempt,
                "passed": False,
                "issues": list(issues),
                "output_preview": raw[:5000],
                "output_tail": raw[-1000:] if len(raw) > 5000 else "",
                "output_truncated": len(raw) > 5000,
                **metrics,
            })
            _log_translation_attempt(route_name, attempt, metrics, passed=False)
            if DETAILED_LOGS:
                print(f"[번역 {route_name} {attempt}/{MAX_ATTEMPTS}] 지적: {issues}")
            else:
                print(f"[번역 {attempt}/{MAX_ATTEMPTS}] 검수 보완 중 ({len(issues)}건)")

            route_failed_output = raw_for_retry
            route_failed_issues = list(issues)
            route_failed_structural = _translation_requires_source_regeneration(
                metrics,
                inline_literal_issues,
            )
            previous_failure_signature = failure_signature
            previous_route_issues = list(issues)

            if identical_failure or no_issue_progress:
                if identical_failure:
                    classification = "model_repeated_output"
                    stop_reason = "동일한 출력과 검수 지적이 반복됨"
                else:
                    classification = "translation_feedback_not_applied"
                    stop_reason = (
                        f"이전 지적 {len(progress['persistent'])}건이 남았고 "
                        f"해결된 지적은 {len(progress['resolved'])}건입니다."
                    )
                diagnostics[-1]["no_validation_progress"] = True
                diagnostics[-1]["failure_classification"] = classification
                diagnostics[-1]["retry_stopped_reason"] = stop_reason
                diagnostics[-1]["resolved_issues"] = progress["resolved"]
                diagnostics[-1]["persistent_issues"] = progress["persistent"]
                diagnostics[-1]["introduced_issues"] = progress["introduced"]
                print(f"[번역 {route_name}] 개선이 없어 다음 경로로 전환합니다.")
                if DETAILED_LOGS:
                    print(f"  원인: {stop_reason}")
                break

            previous_for_repair = None if route_failed_structural else route_failed_output
            if route_failed_structural:
                diagnostics[-1]["repair_strategy"] = "regenerate_from_source"
            else:
                diagnostics[-1]["repair_strategy"] = "repair_previous_draft"
            prompt = _translation_retry_prompt(
                base,
                route_failed_issues,
                previous_for_repair,
                structure_guidance=structure_guidance,
            )

        if route_failed_issues:
            previous_route_feedback = list(route_failed_issues)

    circuit_open = [
        item for item in diagnostics
        if item.get("code") == "provider_circuit_open"
    ]
    if circuit_open:
        retry_values = [
            item.get("retry_after_seconds")
            for item in circuit_open
            if isinstance(item.get("retry_after_seconds"), int)
        ]
        diagnostics.append({
            "passed": False,
            "deferred": True,
            "reason": "모든 사용 가능한 번역 모델 경로가 회로 차단 상태이거나 일시적으로 사용할 수 없습니다.",
            "retry_after_seconds": min(retry_values) if retry_values else None,
        })
        print("[번역] 사용 가능한 모델이 일시적으로 차단되어 이번 실행을 보류합니다. 다음 자동 실행에서 다시 시도합니다.")
    return None
