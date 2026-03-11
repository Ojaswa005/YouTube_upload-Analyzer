import unittest
from unittest.mock import Mock, patch

from PIL import Image

from yt_uploader.services.thumbnail_generation_service import ThumbnailGenerationService


class ThumbnailGenerationServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = ThumbnailGenerationService(
            hf_token="hf_test_token",
            pollinations_base_url="https://image.pollinations.ai/prompt",
            hf_model_url="https://api-inference.huggingface.co/models/black-forest-labs/FLUX.1-schnell",
        )

    def test_build_prompt_from_description(self) -> None:
        prompt = self.service.build_prompt_from_description(
            description="Deep tutorial on building a home studio setup with clear step-by-step guidance.",
            title_hint="Home Studio Setup",
        )
        self.assertIn("YouTube thumbnail", prompt)
        self.assertIn("Home Studio Setup", prompt)
        self.assertLessEqual(len(prompt), 320)

    @patch("yt_uploader.services.thumbnail_generation_service.InferenceClient")
    def test_generate_thumbnail_uses_hf_primary(self, mock_client_cls: Mock) -> None:
        client = Mock()
        client.text_to_image.return_value = Image.new("RGB", (768, 768), color=(120, 40, 90))
        mock_client_cls.return_value = client

        image, source, content_type = self.service.generate_thumbnail("test prompt")
        self.assertTrue(image)
        self.assertTrue(source.startswith("huggingface/"))
        self.assertEqual(content_type, "image/png")

    @patch("yt_uploader.services.thumbnail_generation_service.requests.get")
    @patch("yt_uploader.services.thumbnail_generation_service.InferenceClient")
    def test_generate_thumbnail_falls_back_to_pollinations_when_hf_fails(
        self,
        mock_client_cls: Mock,
        mock_get: Mock,
    ) -> None:
        client = Mock()
        client.text_to_image.side_effect = Exception("404 model not found")
        mock_client_cls.return_value = client

        pollinations_response = Mock()
        pollinations_response.status_code = 200
        pollinations_response.headers = {"content-type": "image/png"}
        pollinations_response.content = b"\x89PNG\r\n\x1a\npollinations-bytes"
        mock_get.return_value = pollinations_response

        image, source, content_type = self.service.generate_thumbnail("fallback prompt")
        self.assertEqual(image, pollinations_response.content)
        self.assertEqual(source, "pollinations")
        self.assertEqual(content_type, "image/png")

    @patch("yt_uploader.services.thumbnail_generation_service.requests.get")
    @patch("yt_uploader.services.thumbnail_generation_service.InferenceClient")
    def test_generate_thumbnail_raises_when_all_providers_fail(
        self,
        mock_client_cls: Mock,
        mock_get: Mock,
    ) -> None:
        client = Mock()
        client.text_to_image.side_effect = Exception("404 model not found")
        mock_client_cls.return_value = client

        pollinations_response = Mock()
        pollinations_response.status_code = 503
        pollinations_response.headers = {"content-type": "text/plain"}
        pollinations_response.content = b""
        mock_get.return_value = pollinations_response

        with self.assertRaises(RuntimeError):
            self.service.generate_thumbnail("no provider works")


if __name__ == "__main__":
    unittest.main()
