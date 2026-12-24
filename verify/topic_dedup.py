"""Conservative duplicate-topic detection for generated technical posts.

The detector favors precision: exact source URLs and near-identical normalized
titles are blocked; broad topic overlap alone is not enough to reject a post.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import urlsplit, urlunsplit


_TOKEN_RE = re.compile(r"[a-z][a-z0-9_+#-]*|[가-힣]{2,}", re.IGNORECASE)
_CATEGORY_RE = re.compile(r"\[[^\]]{1,40}\]")
_LEETCODE_ID_RE = re.compile(r"\\b(?:leetcode|lc)\\s*#?\\s*(\\d{1,5})\\b", re.IGNORECASE)
_LEETCODE_URL_ID_RE = re.compile(r"/problems/(\\d{1,5})(?:[-/]|$)", re.IGNORECASE)


def extract_leetcode_problem_number(title: str, source_url: str | None = None) -> str | None:
    """Extract a LeetCode problem number from the visible title or a numeric problem URL."""
    match = _LEETCODE_ID_RE.search(str(title or ""))
    if match:
        return str(int(match.group(1)))
    try:
        path = urlsplit(str(source_url or "")).path
    except ValueError:
        path = ""
    match = _LEETCODE_URL_ID_RE.search(path)
    return str(int(match.group(1))) if match else None


_GENERIC = {
    "python", "error", "errors", "exception", "warning", "issue", "fix",
    "solution", "solve", "solving", "how", "to", "the", "a", "an", "of",
    "for", "with", "on", "in", "using", "use", "way", "ways", "방법",
    "해결", "오류", "에러", "경고", "문제", "발생", "하기", "하는",
    "방법과", "해결법", "수정", "원인", "현상", "트러블슈팅",
}
_SYNONYMS = {
    "요소별": "elementwise",
    "원소별": "elementwise",
    "elementwise": "elementwise",
    "불리언": "logical",
    "boolean": "logical",
    "논리": "logical",
    "logical": "logical",
    "배열": "array",
    "array": "array",
    "리스트": "list",
    "목록": "list",
    "정렬": "sort",
    "sorting": "sort",
    "sorted": "sort",
    "가져오기": "import",
    "가져오기오류": "import",
    "relative": "relative",
    "상대": "relative",
    "패키지": "package",
    "noneType": "none",
    "nonetype": "none",
    "none": "none",
    "슬라이스": "slice",
    "slice": "slice",
    "할당": "assign",
    "assignment": "assign",
    "settingwithcopywarning": "settingwithcopy",
}


def canonical_source_url(value: str | None) -> str:
    """Normalize URLs used as source identity, ignoring query strings/fragments."""
    if not value:
        return ""
    try:
        parts = urlsplit(str(value).strip())
        if not parts.scheme or not parts.netloc:
            return str(value).strip().rstrip("/").casefold()
        host = parts.netloc.casefold()
        if host.startswith("www."):
            host = host[4:]
        path = parts.path.rstrip("/")
        if host in {"stackoverflow.com", "www.stackoverflow.com"}:
            match = re.match(r"(/questions/\d+)", path, re.IGNORECASE)
            if match:
                path = match.group(1)
        if host in {"github.com", "www.github.com"}:
            path = path.casefold()
        return urlunsplit((parts.scheme.casefold(), host, path, "", ""))
    except ValueError:
        return str(value).strip().rstrip("/").casefold()


def normalize_topic_title(title: str) -> tuple[str, set[str]]:
    """Normalize Korean/English phrasing into a compact set of topic tokens."""
    value = unicodedata.normalize("NFKC", str(title or "")).casefold()
    value = _CATEGORY_RE.sub(" ", value)
    value = value.replace("settingwithcopywarning", "pandas slice assign")
    raw_tokens = _TOKEN_RE.findall(value)
    tokens = {
        _SYNONYMS.get(token, _SYNONYMS.get(token.casefold(), token.casefold()))
        for token in raw_tokens
        if token.casefold() not in _GENERIC
    }
    tokens = {token for token in tokens if token not in _GENERIC and len(token) > 1}
    normalized = " ".join(sorted(tokens))
    return normalized, tokens


def find_related_topics(
    title: str,
    existing: list[dict],
    *,
    context: str = "",
    limit: int = 2,
) -> list[dict]:
    """Retrieve a bounded set of likely prior topics for semantic Scout review.

    Retrieval uses candidate question text and prior MDX symptom/cause/solution
    summaries. It is only a prompt hint, never an automatic duplicate verdict.
    """
    if limit <= 0:
        return []
    candidate_title_norm, candidate_title_tokens = normalize_topic_title(title)
    candidate_context_norm, candidate_context_tokens = normalize_topic_title(context)
    candidate_tokens = candidate_title_tokens | candidate_context_tokens
    candidate_norm = " ".join(sorted(candidate_tokens))
    if not candidate_tokens:
        return []

    ranked: list[tuple[float, dict]] = []
    seen: set[str] = set()
    for record in existing:
        old_title = str(record.get("title") or record.get("candidate_title") or "").strip()
        old_context = str(record.get("topic_context") or "")
        if not old_title:
            continue
        old_title_norm, old_title_tokens = normalize_topic_title(old_title)
        old_context_norm, old_context_tokens = normalize_topic_title(old_context)
        old_tokens = old_title_tokens | old_context_tokens
        old_norm = " ".join(sorted(old_tokens))
        if not old_norm or old_norm == candidate_norm:
            continue

        identity = old_title_norm or old_norm
        if identity in seen:
            continue
        seen.add(identity)

        common = candidate_tokens & old_tokens
        union = candidate_tokens | old_tokens
        jaccard = len(common) / len(union) if union else 0.0
        containment = len(common) / min(len(candidate_tokens), len(old_tokens)) if common else 0.0
        title_ratio = SequenceMatcher(None, candidate_title_norm, old_title_norm).ratio()
        context_jaccard = (
            len(candidate_context_tokens & old_context_tokens)
            / len(candidate_context_tokens | old_context_tokens)
            if candidate_context_tokens and old_context_tokens else 0.0
        )
        # Content overlap helps retrieve equivalent issues with different titles.
        score = max(title_ratio, jaccard * 0.85, containment * 0.55, context_jaccard)
        if common or title_ratio >= 0.12:
            ranked.append((score, {
                "title": old_title,
                "topic_context": old_context[:240],
                "score": round(score, 3),
            }))

    ranked.sort(key=lambda item: item[0], reverse=True)
    return [record for _, record in ranked[:limit]]


def find_duplicate_topic(
    title: str,
    source_url: str | None,
    existing: list[dict],
    *,
    topic_key: str | None = None,
) -> dict | None:
    """Return the closest existing topic when source/title identity is too strong."""
    candidate_url = canonical_source_url(source_url)
    candidate_norm, candidate_tokens = normalize_topic_title(title)
    if not candidate_norm and not candidate_url:
        return None
    candidate_problem_id = (
        extract_leetcode_problem_number(title, source_url)
        if topic_key == "algorithm" else None
    )

    best: tuple[float, dict] | None = None
    for record in existing:
        old_url = canonical_source_url(record.get("link") or record.get("url"))
        old_title = str(record.get("title") or record.get("candidate_title") or "")
        if candidate_url and old_url and candidate_url == old_url:
            return {"reason": "동일 원문 링크", "title": old_title, "link": old_url, "score": 1.0}

        old_norm, old_tokens = normalize_topic_title(old_title)
        if not candidate_norm or not old_norm:
            continue

        if topic_key == "algorithm":
            old_problem_id = extract_leetcode_problem_number(old_title, old_url)
            if candidate_problem_id or old_problem_id:
                # A known LeetCode number is the problem identity. Different
                # numbers must not be rejected just because they share a pattern.
                if candidate_problem_id and old_problem_id and candidate_problem_id == old_problem_id:
                    return {
                        "reason": "동일한 LeetCode 문제 번호",
                        "title": old_title,
                        "link": old_url,
                        "score": 1.0,
                    }
                continue
            # Without a known problem number, use exact normalized title only;
            # broad semantic similarity is too imprecise for distinct exercises.
            if candidate_norm == old_norm:
                return {"reason": "정규화된 알고리즘 제목이 동일함", "title": old_title, "link": old_url, "score": 1.0}
            continue

        if candidate_norm == old_norm:
            return {"reason": "정규화된 제목이 동일함", "title": old_title, "link": old_url, "score": 1.0}

        ratio = SequenceMatcher(None, candidate_norm, old_norm).ratio()
        common = candidate_tokens & old_tokens
        union = candidate_tokens | old_tokens
        jaccard = len(common) / len(union) if union else 0.0
        containment = len(common) / min(len(candidate_tokens), len(old_tokens)) if common else 0.0

        # Require either a very close title or strong overlap across at least
        # two meaningful terms. A shared library name by itself is not enough.
        duplicate = (
            ratio >= 0.88
            or (len(common) >= 2 and containment >= 0.80 and jaccard >= 0.50)
        )
        score = max(ratio, jaccard)
        if duplicate and (best is None or score > best[0]):
            best = (score, {
                "reason": "핵심 주제 단어가 기존 글과 중복됨",
                "title": old_title,
                "link": old_url,
                "score": round(score, 3),
            })
    return best[1] if best else None
