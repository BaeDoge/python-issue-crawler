import json
import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from sources.images_capture import (
    capture_images,
    extract_content_image_candidates,
    review_image_with_vision,
    sniff_image,
)


def make_png() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (640, 360), "white").save(buffer, format="PNG")
    return buffer.getvalue()


class ImageCaptureQualityTests(unittest.TestCase):
    def test_extracts_markdown_alt_caption_and_nearby_context(self):
        raw = (
            "pip install failed in the container. "
            "![PEP 668 terminal error](https://cdn.example.test/pip-error.png \"terminal output\") "
            "The command was blocked by the external management marker."
        )
        items = extract_content_image_candidates(raw)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["alt"], "PEP 668 terminal error")
        self.assertEqual(items[0]["caption"], "terminal output")
        self.assertIn("pip install failed", items[0]["context"])

    def test_extracts_html_alt_and_figure_caption(self):
        raw = (
            '<figure><img src="https://cdn.example.test/error.png" alt="pip error">'
            "<figcaption>externally-managed-environment terminal output</figcaption></figure>"
        )
        items = extract_content_image_candidates(raw)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["alt"], "pip error")
        self.assertIn("externally-managed-environment", items[0]["caption"])

    def test_rejects_truncated_or_non_image_bytes(self):
        self.assertIsNone(sniff_image(b"<html>not an image</html>"))
        self.assertIsNone(sniff_image(b"\x89PNG\r\n\x1a\n" + b"truncated"))

    def test_accepts_a_fully_decodable_supported_image(self):
        info = sniff_image(make_png())
        self.assertEqual(info, (".png", 640, 360))

    @patch("sources.images_capture.download_image")
    def test_missing_vision_model_fails_closed_without_downloading(self, download):
        with patch.dict(os.environ, {"OMNIROUTE_MODEL_IMAGE_REVIEWER": ""}, clear=False):
            audit = []
            result = capture_images(
                items=[{
                    "section": "현상",
                    "raw_body": "![error](https://cdn.example.test/error.png)",
                    "source_url": "https://stackoverflow.com/questions/1",
                    "source_title": "Example error",
                }],
                out_dir=Path("unused"),
                slug_hint="test",
                audit=audit,
            )
        self.assertEqual(result, [])
        self.assertEqual(audit[0]["reason"], "vision_reviewer_not_configured")
        download.assert_not_called()

    @patch("sources.images_capture.review_image_with_vision")
    @patch("sources.images_capture.download_image")
    def test_only_approved_visual_result_is_returned(self, download, review):
        with tempfile.TemporaryDirectory() as tmp:
            image_path = Path(tmp) / "candidate.png"
            image_path.write_bytes(make_png())
            download.return_value = image_path
            review.return_value = {
                "approved": True,
                "relevant": True,
                "directly_relevant": True,
                "confidence": 0.94,
                "visual_type": "terminal",
                "alt_ko": "pip 설치가 차단된 터미널 오류",
                "alt_en": "Terminal output showing a blocked pip installation",
                "reason": "exact error matches the article",
                "review_model": "vision-test",
            }
            audit = []
            with patch.dict(os.environ, {"OMNIROUTE_MODEL_IMAGE_REVIEWER": "vision-test"}, clear=False):
                result = capture_images(
                    items=[{
                        "section": "현상",
                        "raw_body": "![pip error](https://cdn.example.test/pip.png)",
                        "source_url": "https://stackoverflow.com/questions/1",
                        "source_title": "pip externally-managed-environment",
                    }],
                    out_dir=Path(tmp),
                    slug_hint="test",
                    topic_title="pip externally-managed-environment",
                    audit=audit,
                )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["alt"], "pip 설치가 차단된 터미널 오류")
        self.assertTrue(result[0]["vision_review"]["approved"])
        self.assertTrue(audit[0]["approved"])

    @patch("requests.post")
    @patch("sources.images_capture._make_vision_preview")
    def test_vision_api_requires_direct_relevance_and_generates_alt_text(self, preview, post):
        preview.return_value = ("image/jpeg", "ZmFrZS1pbWFnZQ==")
        response = Mock()
        response.json.return_value = {
            "choices": [{
                "message": {
                    "content": json.dumps({
                        "relevant": True,
                        "directly_relevant": True,
                        "confidence": 0.93,
                        "visual_type": "terminal",
                        "alt_ko": "실제 pip 오류가 표시된 터미널",
                        "alt_en": "Terminal showing the pip error",
                        "evidence": "The exact externally-managed-environment text is visible.",
                        "reason": "The screenshot matches the described error.",
                    })
                }
            }]
        }
        post.return_value = response
        with patch.dict(os.environ, {
            "OMNIROUTE_MODEL_IMAGE_REVIEWER": "vision-test",
            "OMNIROUTE_API_KEY": "test-key",
            "OMNIROUTE_BASE_URL": "http://localhost:20128/v1",
        }, clear=False):
            verdict = review_image_with_vision(
                Path("unused.png"),
                topic_title="pip externally-managed-environment",
                section="현상",
                source_title="pip install error",
                source_url="https://stackoverflow.com/questions/1",
            )
        self.assertTrue(verdict["approved"])
        self.assertEqual(verdict["visual_type"], "terminal")
        self.assertTrue(verdict["alt_en"])
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "vision-test")
        self.assertEqual(payload["messages"][1]["content"][1]["type"], "image_url")

    @patch("requests.post")
    @patch("sources.images_capture._make_vision_preview")
    def test_decorative_illustration_is_rejected_even_with_high_confidence(self, preview, post):
        preview.return_value = ("image/jpeg", "ZmFrZS1pbWFnZQ==")
        response = Mock()
        response.json.return_value = {
            "choices": [{
                "message": {
                    "content": json.dumps({
                        "relevant": True,
                        "directly_relevant": True,
                        "confidence": 0.99,
                        "visual_type": "illustration",
                        "alt_ko": "파이썬 캐릭터",
                        "alt_en": "Python character",
                        "evidence": "A cartoon character is visible.",
                        "reason": "Decorative illustration.",
                    })
                }
            }]
        }
        post.return_value = response
        with patch.dict(os.environ, {
            "OMNIROUTE_MODEL_IMAGE_REVIEWER": "vision-test",
            "OMNIROUTE_API_KEY": "test-key",
        }, clear=False):
            verdict = review_image_with_vision(
                Path("unused.png"),
                topic_title="IndentationError",
                section="현상",
                source_title="IndentationError",
                source_url="https://stackoverflow.com/questions/1",
            )
        self.assertFalse(verdict["approved"])
        self.assertEqual(verdict["visual_type"], "illustration")


if __name__ == "__main__":
    unittest.main()
