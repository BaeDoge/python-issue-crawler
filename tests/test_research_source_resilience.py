import base64
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import requests

import history
from sources import net, papers
from sources import github_trending
from topics.translate import missing_literal_anchors


class _Response:
    status_code = 200
    headers = {}
    text = '{"ok": true}'
    reason = "OK"


class _FlakySession:
    def __init__(self):
        self.calls = 0

    def request(self, *args, **kwargs):
        self.calls += 1
        if self.calls == 1:
            raise requests.ConnectionError("temporary connection reset")
        return _Response()


class ResearchSourceResilienceTests(unittest.TestCase):
    def test_network_request_retries_transient_connection_error(self):
        session = _FlakySession()
        with patch("sources.net.time.sleep"):
            response = net.request(
                "GET",
                "https://api.example.test/works",
                session=session,
                quiet=True,
                record=False,
            )
        self.assertIsNotNone(response)
        self.assertEqual(session.calls, 2)

    def test_inline_url_does_not_capture_closing_markdown_backtick(self):
        tick = chr(96)
        korean = (
            "로컬 API 주소는 " + tick + "url:http://127.0.0.1:3080" + tick
            + "에서 확인합니다."
        )
        english = (
            "Check the local API address " + tick
            + "url:http://127.0.0.1:3080" + tick + "."
        )
        self.assertEqual(missing_literal_anchors(korean, english), [])

    def test_context_unavailable_attempt_has_short_cooldown(self):
        now = datetime.now()
        current = {
            "status": "context_unavailable",
            "attempt_count": 1,
            "last_attempt_at": now.isoformat(timespec="seconds"),
        }
        self.assertTrue(history._attempt_is_blocking(current, now=now))
        self.assertFalse(
            history._attempt_is_blocking(
                current,
                now=now + timedelta(minutes=31),
            )
        )

    def test_github_file_uses_contents_api_when_raw_host_fails(self):
        encoded = base64.b64encode(b"def answer():\\n    return 42\\n").decode("ascii")
        with patch(
            "sources.github_trending.SESSION.get",
            side_effect=requests.ConnectionError("raw host unavailable"),
        ), patch(
            "sources.github_trending._request",
            return_value={"encoding": "base64", "content": encoded},
        ):
            content = github_trending._fetch_repository_file_text(
                "owner/repository", "main", "src/example.py"
            )
        self.assertEqual(content, "def answer():\\n    return 42\\n")

    def test_arxiv_fallback_extracts_recent_developer_paper_without_fake_citations(self):
        abstract = (
            "We study retrieval augmented generation for large language models. "
            "The system retrieves relevant documents, ranks evidence, and conditions "
            "generation on selected passages. We evaluate retrieval quality, latency, "
            "and answer correctness across several information retrieval benchmarks. "
            "Our analysis discusses indexing, query construction, reranking, and the "
            "trade-offs between retrieval depth and generation cost."
        )
        xml = f"""<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <id>https://arxiv.org/abs/2612.12345</id>
            <published>{datetime.now().year}-12-01T00:00:00Z</published>
            <title>Retrieval Augmented Generation for Large Language Models</title>
            <summary>{abstract}</summary>
            <author><name>Example Author</name></author>
            <link title="pdf" type="application/pdf" href="https://arxiv.org/pdf/2612.12345"/>
          </entry>
        </feed>"""
        with patch("sources.papers.net.get_text", return_value=xml):
            candidates = papers._discover_arxiv_fallback()
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual(candidate["source"], "arXiv")
        self.assertIsNone(candidate["cited_by_count"])
        self.assertIn("인용 지표 미제공", candidate["signal"])
        self.assertEqual(candidate["authors"], ["Example Author"])


if __name__ == "__main__":
    unittest.main()
