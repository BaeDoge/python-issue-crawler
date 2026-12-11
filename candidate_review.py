"""Preview newly discovered topic candidates before starting any LLM writing work."""
from __future__ import annotations

from history import filter_candidates, known_topics
from verify.topic_dedup import find_related_topics


def _candidate_context(candidate: dict) -> str:
    """Build compact local context for related-topic retrieval."""
    values = (
        candidate.get("body_excerpt"),
        candidate.get("description"),
        candidate.get("summary"),
        candidate.get("abstract"),
        candidate.get("meta"),
        " ".join(str(tag) for tag in (candidate.get("tags") or [])),
    )
    return "\n".join(str(value) for value in values if value)[:2400]


def collect_candidate_preview(spec, *, limit: int = 24) -> dict:
    """Gather and deduplicate candidates without invoking Scout, Writer, or Verifier.

    The preview is deliberately read-only with respect to topic history: it does not
    mark candidates as attempted. Discovery sources may still advance their own
    pagination cursors so the next preview can explore a different search window.
    """
    discovered = list(spec.gather_candidates() or [])
    existing = known_topics(spec.key)
    candidates, duplicate_skips = filter_candidates(
        spec.key,
        discovered,
        existing_records=existing,
    )

    preview_items = []
    for index, candidate in enumerate(candidates[:max(1, limit)], start=1):
        item = dict(candidate)
        item["review_related_topics"] = find_related_topics(
            str(candidate.get("title") or ""),
            existing,
            context=_candidate_context(candidate),
            limit=3,
        )
        item["preview_index"] = index
        preview_items.append(item)

    return {
        "topic_key": spec.key,
        "topic_label": spec.label,
        "discovered_count": len(discovered),
        "candidate_count": len(candidates),
        "duplicate_skips": duplicate_skips,
        "candidates": preview_items,
        "existing_topic_count": len(existing),
    }
