import unittest
from io import BytesIO
from unittest.mock import patch

from PIL import Image

TESTCLIENT_IMPORT_ERROR: Exception | None = None
try:
    from fastapi.testclient import TestClient
except Exception as exc:  # pragma: no cover - environment dependent
    TestClient = None  # type: ignore[assignment]
    TESTCLIENT_IMPORT_ERROR = exc


class UploaderThumbnailRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if TestClient is None:
            raise unittest.SkipTest(
                f"fastapi TestClient unavailable ({TESTCLIENT_IMPORT_ERROR}). Install httpx to run route tests."
            )
        from app import app

        cls.client = TestClient(app)

    def setUp(self) -> None:
        self.client.cookies.clear()

    def tearDown(self) -> None:
        self.client.post("/features/uploader/reset-session", follow_redirects=False)

    def test_generate_thumbnail_route_creates_preview_image(self) -> None:
        sample = Image.new("RGB", (900, 900), color=(40, 150, 200))
        sample_buffer = BytesIO()
        sample.save(sample_buffer, format="PNG")
        sample_png_bytes = sample_buffer.getvalue()
        with patch(
            "yt_uploader.api.routes.web.thumbnail_generator.generate_thumbnail",
            return_value=(sample_png_bytes, "pollinations", "image/png"),
        ):
            response = self.client.post(
                "/features/uploader/generate-thumbnail",
                data={
                    "selected_title": "Home Studio Setup",
                    "final_description": "Step by step setup guide with clean visuals and lighting.",
                    "custom_tags": "studio,setup",
                },
                follow_redirects=False,
            )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers.get("location"), "/features/uploader/")

        status_response = self.client.get("/features/uploader/status")
        self.assertEqual(status_response.status_code, 200)
        payload = status_response.json()
        self.assertTrue(payload.get("thumbnail_selected"))
        self.assertTrue(str(payload.get("thumbnail_image_name", "")).startswith("generated_thumbnail_"))

        preview_response = self.client.get("/features/uploader/thumbnail-preview")
        self.assertEqual(preview_response.status_code, 200)
        self.assertIn("image/jpeg", preview_response.headers.get("content-type", ""))
        normalized = Image.open(BytesIO(preview_response.content))
        self.assertEqual(normalized.size, (1280, 720))
        self.assertLessEqual(len(preview_response.content), 2 * 1024 * 1024)

    def test_generate_thumbnail_requires_description_source(self) -> None:
        with patch("yt_uploader.api.routes.web.thumbnail_generator.generate_thumbnail") as mock_generate:
            response = self.client.post(
                "/features/uploader/generate-thumbnail",
                data={"selected_title": "", "final_description": "", "custom_tags": ""},
                follow_redirects=False,
            )
        self.assertEqual(response.status_code, 303)
        mock_generate.assert_not_called()

        status_response = self.client.get("/features/uploader/status")
        self.assertEqual(status_response.status_code, 200)
        self.assertFalse(status_response.json().get("thumbnail_selected"))


if __name__ == "__main__":
    unittest.main()
