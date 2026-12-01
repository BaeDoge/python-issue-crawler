import tempfile
import unittest
from pathlib import Path

from output.note import render_note, render_note_en


class ImagePublicationTests(unittest.TestCase):
    def test_renderer_does_not_publish_image_without_vision_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "unreviewed.png"
            source.write_bytes(b"image-bytes")
            result = render_note(
                content_type="troubleshooting",
                title="[트러블슈팅] Example",
                summary="Example summary",
                tag="Troubleshooting",
                sections={"현상": "오류가 발생합니다."},
                out_dir=Path(tmp) / "output",
                images=[{
                    "section": "현상",
                    "local_path": source,
                    "source_url": "https://stackoverflow.com/questions/1",
                    "alt": "Unreviewed screenshot",
                    "alt_en": "Unreviewed screenshot",
                }],
            )
            rendered = Path(result["path"]).read_text(encoding="utf-8")
        self.assertEqual(result["image_files"], [])
        self.assertEqual(result["image_refs"], [])
        self.assertNotIn("unreviewed.png", rendered)
        self.assertNotIn("/blogs/", rendered)

    def test_approved_image_is_inserted_and_english_alt_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "approved.png"
            source.write_bytes(b"image-bytes")
            korean = render_note(
                content_type="troubleshooting",
                title="[트러블슈팅] Example",
                summary="Example summary",
                tag="Troubleshooting",
                sections={"현상": "오류가 발생합니다."},
                out_dir=Path(tmp) / "output",
                images=[{
                    "section": "현상",
                    "local_path": source,
                    "source_url": "https://stackoverflow.com/questions/1",
                    "platform": "StackOverflow",
                    "alt": "pip 설치 오류가 표시된 터미널",
                    "alt_en": "Terminal displaying the pip installation error",
                    "vision_review": {
                        "approved": True,
                        "relevant": True,
                        "directly_relevant": True,
                    },
                }],
            )
            english = render_note_en(
                ko_result=korean,
                title="[Troubleshooting] Example",
                summary="Example summary",
                tag="Troubleshooting",
                sections={"Symptom": "The installation command fails."},
                section_map={"현상": "Symptom"},
                out_dir=Path(tmp) / "output",
            )
            english_text = Path(english["en_path"]).read_text(encoding="utf-8")
        self.assertEqual(len(korean["image_files"]), 1)
        self.assertIn("Terminal displaying the pip installation error", english_text)
        self.assertNotIn("Symptom screenshot", english_text)


if __name__ == "__main__":
    unittest.main()
