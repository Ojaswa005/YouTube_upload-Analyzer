import pickle
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from yt_comment_analysis.services.youtube_comments_service import YouTubeCommentsService


class ExpiredInvalidGrantCredentials:
    valid = False
    expired = True
    refresh_token = "refresh-token"

    def has_scopes(self, scopes: list[str]) -> bool:
        return True

    def refresh(self, request: object) -> None:
        raise Exception("invalid_grant: Bad Request")


class YouTubeCommentsServiceTests(unittest.TestCase):
    def test_invalid_grant_clears_cached_credentials_and_requests_reauth(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            credentials_file = Path(temp_dir) / "youtube_comment_credentials.pickle"
            with credentials_file.open("wb") as token:
                pickle.dump(ExpiredInvalidGrantCredentials(), token)

            service = YouTubeCommentsService()
            with patch(
                "yt_comment_analysis.services.youtube_comments_service.YOUTUBE_COMMENT_CREDENTIALS_FILE",
                credentials_file,
            ):
                ok, message = service.authenticate()

            self.assertFalse(ok)
            self.assertFalse(credentials_file.exists())
            self.assertIsNone(service.credentials)
            self.assertIn("Authenticate YouTube again", message)


if __name__ == "__main__":
    unittest.main()
