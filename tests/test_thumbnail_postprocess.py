import unittest
from io import BytesIO

from PIL import Image

from yt_uploader.utils.file_storage import normalize_generated_thumbnail


class ThumbnailPostprocessTests(unittest.TestCase):
    def test_normalize_generated_thumbnail_outputs_1280x720_jpeg(self) -> None:
        source = Image.new("RGB", (1000, 1400), color=(220, 120, 80))
        buffer = BytesIO()
        source.save(buffer, format="PNG")
        payload = buffer.getvalue()

        normalized_bytes, suffix = normalize_generated_thumbnail(payload)
        self.assertEqual(suffix, ".jpg")
        self.assertLessEqual(len(normalized_bytes), 2 * 1024 * 1024)

        normalized = Image.open(BytesIO(normalized_bytes))
        self.assertEqual(normalized.size, (1280, 720))
        self.assertEqual(normalized.format, "JPEG")

    def test_normalize_generated_thumbnail_preserves_top_and_bottom_details(self) -> None:
        source = Image.new("RGB", (900, 900), color=(120, 120, 120))
        for y in range(0, 100):
            for x in range(0, 900):
                source.putpixel((x, y), (240, 20, 20))
        for y in range(800, 900):
            for x in range(0, 900):
                source.putpixel((x, y), (20, 20, 240))

        buffer = BytesIO()
        source.save(buffer, format="PNG")

        normalized_bytes, _ = normalize_generated_thumbnail(buffer.getvalue())
        normalized = Image.open(BytesIO(normalized_bytes)).convert("RGB")
        top_r, top_g, top_b = normalized.getpixel((640, 24))
        bottom_r, bottom_g, bottom_b = normalized.getpixel((640, 696))

        self.assertGreater(top_r, top_g + 20)
        self.assertGreater(top_r, top_b + 20)
        self.assertGreater(bottom_b, bottom_r + 20)
        self.assertGreater(bottom_b, bottom_g + 20)

    def test_normalize_generated_thumbnail_rejects_invalid_payload(self) -> None:
        with self.assertRaises(ValueError):
            normalize_generated_thumbnail(b"not-an-image")


if __name__ == "__main__":
    unittest.main()
